/*
 * ff_dump.dll — passive network + process dumper for the Free Fire emulator.
 *
 * Inject into the Windows process that carries the emulator's traffic
 * (Task Manager -> Network column shows which one). It hooks WinSock2
 * (connect, send, recv, sendto, recvfrom, WSASend, WSARecv, WSASendTo,
 * WSARecvFrom, getaddrinfo) and CreateProcess, appending EVERYTHING to a
 * text log created next to the DLL:  ffdump_<pid>_<timestamp>.log
 *
 * PASSIVE by design: it only reads buffers and writes a log file.
 * It never modifies, delays, drops, or fabricates packets, never touches
 * game memory, and never talks to the game servers itself.
 *
 * Log line format (pipe-separated, one event per line):
 *   2026-12-19 21:05:03.123 | SEND | tcp | 43.156.1.2:443 | sock=0x1a4 | len=512 | hex=0a1b...
 *   ... | RECV | ...          received payload (logged AFTER the call)
 *   ... | CONN | tcp | ip:port | sock=... | ret=0
 *   ... | DNS  | getaddrinfo | node=host | service=443 | -> ip
 *   ... | SPAWN | pid=.. | parent=.. | cmd=...
 *   ... | PROC  | init|tick | pid=.. | name=...
 *   ... | MOD   | init | name=.. | path=..
 *
 * Payloads are hex, capped at FF_DUMP_MAX_HEX bytes per call (default 2048,
 * override with env var). HTTPS/TLS application data stays encrypted in the
 * dump (the TLS runs inside the Android guest); game-protocol framing,
 * endpoints, DNS and timing are all visible in plaintext.
 */
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <tlhelp32.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <MinHook.h>

#define VER "ff_dump v2"
#define CONN_SLOTS 8192
#define HEX_CAP_DEFAULT 2048

static HANDLE g_log = INVALID_HANDLE_VALUE;
static CRITICAL_SECTION g_cs;
static HANDLE g_stop = NULL;
static HMODULE g_self = NULL;
static int g_hexcap = HEX_CAP_DEFAULT;
/* :443 (TLS) sockets are logged UNCAPPED up to this per call so the
   stream can be reassembled and decrypted offline (ff_decrypt.py). */
#define HEX_CAP_TLS_DEFAULT 131072
static int g_hexcap_tls = HEX_CAP_TLS_DEFAULT;
static int g_hookfail = 0;
static int g_hookok = 0;

/* ------------------------------------------------------------------ */
/* logging                                                            */
/* ------------------------------------------------------------------ */
static void log_raw(const char* body)
{
    if (g_log == INVALID_HANDLE_VALUE)
        return;
    SYSTEMTIME st;
    GetLocalTime(&st);
    int m = snprintf(NULL, 0,
                     "%04u-%02u-%02u %02u:%02u:%02u.%03u | %s\r\n",
                     (unsigned)st.wYear, (unsigned)st.wMonth, (unsigned)st.wDay,
                     (unsigned)st.wHour, (unsigned)st.wMinute,
                     (unsigned)st.wSecond, (unsigned)st.wMilliseconds, body);
    if (m <= 0)
        return;
    char* line = (char*)malloc((size_t)m + 1);
    if (!line)
        return;
    snprintf(line, (size_t)m + 1,
             "%04u-%02u-%02u %02u:%02u:%02u.%03u | %s\r\n",
             (unsigned)st.wYear, (unsigned)st.wMonth, (unsigned)st.wDay,
             (unsigned)st.wHour, (unsigned)st.wMinute,
             (unsigned)st.wSecond, (unsigned)st.wMilliseconds, body);
    EnterCriticalSection(&g_cs);
    if (g_log != INVALID_HANDLE_VALUE) {
        DWORD wr = 0;
        WriteFile(g_log, line, (DWORD)m, &wr, NULL);
        FlushFileBuffers(g_log);
    }
    LeaveCriticalSection(&g_cs);
    free(line);
}

static void logf(const char* fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(NULL, 0, fmt, ap);
    va_end(ap);
    if (n <= 0)
        return;
    char* body = (char*)malloc((size_t)n + 1);
    if (!body)
        return;
    va_start(ap, fmt);
    vsnprintf(body, (size_t)n + 1, fmt, ap);
    va_end(ap);
    log_raw(body);
    free(body);
}

/* hex-encode up to cap bytes; returns bytes encoded */
static int hex_encode(char* out, int cap, const unsigned char* p, int n)
{
    static const char* d = "0123456789abcdef";
    int i, used = 0;
    if (n > cap)
        n = cap;
    for (i = 0; i < n; i++) {
        out[used++] = d[(p[i] >> 4) & 0xF];
        out[used++] = d[p[i] & 0xF];
    }
    out[used] = 0;
    return used;
}

/* hex-encode a WSABUF chain up to cap bytes; *total gets full byte count */
static int hex_wsabuf(char* out, int cap, const WSABUF* bufs, DWORD cnt, int* total)
{
    int used = 0, tot = 0;
    if (!out || cap <= 0) {
        /* size-only pass (total byte count, no encoding) */
        tot = 0;
        for (DWORD i = 0; i < cnt; i++)
            if (bufs[i].buf && bufs[i].len)
                tot += (int)bufs[i].len;
        if (total)
            *total = tot;
        return 0;
    }
    out[0] = 0;
    for (DWORD i = 0; i < cnt; i++) {
        const unsigned char* p = (const unsigned char*)bufs[i].buf;
        int ln = (int)bufs[i].len;
        if (!p || ln <= 0)
            continue;
        tot += ln;
        if (used >= cap)
            continue;
        int room = cap - used;
        if (ln > room)
            ln = room;
        used += hex_encode(out + used, cap - used, p, ln);
    }
    if (total)
        *total = tot;
    return used;
}

/* ------------------------------------------------------------------ */
/* socket -> remote address table                                     */
/* ------------------------------------------------------------------ */
typedef struct {
    SOCKET s;
    char addr[72];
    int used;
} conn_t;
static conn_t g_conns[CONN_SLOTS];

static unsigned conn_hash(SOCKET s)
{
    unsigned h = (unsigned)(s ^ (s >> 16));
    h ^= h >> 7;
    h ^= h >> 5;
    return h;
}

static void conn_set(SOCKET s, const char* addr)
{
    unsigned i = conn_hash(s) % CONN_SLOTS;
    EnterCriticalSection(&g_cs);
    for (int k = 0; k < 16; k++) {
        unsigned idx = (i + k) % CONN_SLOTS;
        if (g_conns[idx].used && g_conns[idx].s == s) {
            strncpy(g_conns[idx].addr, addr, sizeof(g_conns[idx].addr) - 1);
            g_conns[idx].addr[sizeof(g_conns[idx].addr) - 1] = 0;
            break;
        }
        if (!g_conns[idx].used) {
            g_conns[idx].used = 1;
            g_conns[idx].s = s;
            strncpy(g_conns[idx].addr, addr, sizeof(g_conns[idx].addr) - 1);
            g_conns[idx].addr[sizeof(g_conns[idx].addr) - 1] = 0;
            break;
        }
    }
    LeaveCriticalSection(&g_cs);
}

static void conn_del(SOCKET s)
{
    unsigned i = conn_hash(s) % CONN_SLOTS;
    EnterCriticalSection(&g_cs);
    for (int k = 0; k < 16; k++) {
        unsigned idx = (i + k) % CONN_SLOTS;
        if (g_conns[idx].used && g_conns[idx].s == s) {
            g_conns[idx].used = 0;
            break;
        }
        if (!g_conns[idx].used)
            break;
    }
    LeaveCriticalSection(&g_cs);
}

/* always copies the stored addr into buf ("?" when unknown) and returns buf */
static const char* conn_get(SOCKET s, char* buf, int bufsz)
{
    unsigned i = conn_hash(s) % CONN_SLOTS;
    int found = 0;
    buf[0] = 0;
    EnterCriticalSection(&g_cs);
    for (int k = 0; k < 16; k++) {
        unsigned idx = (i + k) % CONN_SLOTS;
        if (g_conns[idx].used && g_conns[idx].s == s) {
            strncpy(buf, g_conns[idx].addr, bufsz - 1);
            buf[bufsz - 1] = 0;
            found = 1;
            break;
        }
        if (!g_conns[idx].used)
            break;
    }
    LeaveCriticalSection(&g_cs);
    if (!found) {
        strncpy(buf, "?", bufsz - 1);
        buf[bufsz - 1] = 0;
    }
    return buf;
}

/* ------------------------------------------------------------------ */
/* per-socket stream byte offsets for :443 TLS (send and recv tracked  */
/* separately so ff_decrypt.py can verify stream continuity via off=). */
/* ------------------------------------------------------------------ */
#define OFF_SLOTS 2048
typedef struct {
    SOCKET s;
    unsigned long long off;
    int used;
} streamoff_t;
static streamoff_t g_offs_send[OFF_SLOTS];
static streamoff_t g_offs_recv[OFF_SLOTS];

static unsigned off_hash(SOCKET s, int dir)
{
    unsigned h = (unsigned)(s ^ (s >> 16)) * 2654435761u + (unsigned)(dir + 1);
    h ^= h >> 13;
    return h;
}

/* returns the byte offset THIS chunk starts at, then advances by n */
static unsigned long long off_add(SOCKET s, int dir, unsigned long long n)
{
    streamoff_t* tab = dir ? g_offs_recv : g_offs_send;
    unsigned i = off_hash(s, dir) % OFF_SLOTS;
    unsigned long long prev = 0;
    EnterCriticalSection(&g_cs);
    for (int k = 0; k < 32; k++) {
        unsigned idx = (i + k) % OFF_SLOTS;
        if (tab[idx].used && tab[idx].s == s) {
            prev = tab[idx].off;
            tab[idx].off += n;
            LeaveCriticalSection(&g_cs);
            return prev;
        }
        if (!tab[idx].used) {
            tab[idx].used = 1;
            tab[idx].s = s;
            tab[idx].off = n;
            LeaveCriticalSection(&g_cs);
            return 0;
        }
    }
    LeaveCriticalSection(&g_cs);
    return 0; /* table full - degrade: off=0 (decryptor notes gap) */
}

static void off_del(SOCKET s)
{
    EnterCriticalSection(&g_cs);
    for (int k = 0; k < OFF_SLOTS; k++) {
        if (g_offs_send[k].used && g_offs_send[k].s == s)
            g_offs_send[k].used = 0;
        if (g_offs_recv[k].used && g_offs_recv[k].s == s)
            g_offs_recv[k].used = 0;
    }
    LeaveCriticalSection(&g_cs);
}

static int is_tls_port(const char* addr)
{
    size_t n = addr ? strlen(addr) : 0;
    return n >= 4 && strcmp(addr + n - 4, ":443") == 0;
}

static void fmt_addr(char* out, int outsz, const struct sockaddr* sa, int len)
{
    if (!sa || len < (int)sizeof(struct sockaddr_in)) {
        strncpy(out, "?", outsz - 1);
        out[outsz - 1] = 0;
        return;
    }
    if (sa->sa_family == AF_INET) {
        const struct sockaddr_in* s = (const struct sockaddr_in*)sa;
        char b[46];
        if (inet_ntop(AF_INET, &s->sin_addr, b, sizeof(b))) {
            snprintf(out, outsz, "%s:%u", b, (unsigned)ntohs(s->sin_port));
            return;
        }
    } else if (sa->sa_family == AF_INET6) {
        const struct sockaddr_in6* s = (const struct sockaddr_in6*)sa;
        char b[66];
        if (inet_ntop(AF_INET6, &s->sin6_addr, b, sizeof(b))) {
            snprintf(out, outsz, "[%s]:%u", b, (unsigned)ntohs(s->sin6_port));
            return;
        }
    }
    snprintf(out, outsz, "fam%d", (int)sa->sa_family);
}

/* ------------------------------------------------------------------ */
/* originals (filled by MinHook)                                      */
/* ------------------------------------------------------------------ */
static int (WSAAPI* o_send)(SOCKET, const char*, int, int);
static int (WSAAPI* o_recv)(SOCKET, char*, int, int);
static int (WSAAPI* o_sendto)(SOCKET, const char*, int, int, const struct sockaddr*, int);
static int (WSAAPI* o_recvfrom)(SOCKET, char*, int, int, struct sockaddr*, int*);
static int (WSAAPI* o_connect)(SOCKET, const struct sockaddr*, int);
static int (WSAAPI* o_closesocket)(SOCKET);
static int (WSAAPI* o_WSASend)(SOCKET, LPWSABUF, DWORD, LPDWORD, DWORD, LPWSAOVERLAPPED, LPWSAOVERLAPPED_COMPLETION_ROUTINE);
static int (WSAAPI* o_WSARecv)(SOCKET, LPWSABUF, DWORD, LPDWORD, LPDWORD, LPWSAOVERLAPPED, LPWSAOVERLAPPED_COMPLETION_ROUTINE);
static int (WSAAPI* o_WSASendTo)(SOCKET, LPWSABUF, DWORD, LPDWORD, DWORD, const struct sockaddr*, int, LPWSAOVERLAPPED, LPWSAOVERLAPPED_COMPLETION_ROUTINE);
static int (WSAAPI* o_WSARecvFrom)(SOCKET, LPWSABUF, DWORD, LPDWORD, LPDWORD, struct sockaddr*, LPINT, LPWSAOVERLAPPED, LPWSAOVERLAPPED_COMPLETION_ROUTINE);
static INT (WSAAPI* o_getaddrinfo)(PCSTR, PCSTR, const ADDRINFOA*, PADDRINFOA*);
static INT (WSAAPI* o_GetAddrInfoW)(PCWSTR, PCWSTR, const ADDRINFOW*, PADDRINFOW*);
static BOOL (WINAPI* o_CreateProcessA)(LPCSTR, LPSTR, LPSECURITY_ATTRIBUTES, LPSECURITY_ATTRIBUTES, BOOL, DWORD, LPVOID, LPCSTR, LPSTARTUPINFOA, LPPROCESS_INFORMATION);
static BOOL (WINAPI* o_CreateProcessW)(LPCWSTR, LPWSTR, LPSECURITY_ATTRIBUTES, LPSECURITY_ATTRIBUTES, BOOL, DWORD, LPVOID, LPCWSTR, LPSTARTUPINFOW, LPPROCESS_INFORMATION);

/* ------------------------------------------------------------------ */
/* detours                                                            */
/* ------------------------------------------------------------------ */
static int WSAAPI h_send(SOCKET s, const char* buf, int len, int flags)
{
    char a[72];
    const char* ca = conn_get(s, a, sizeof(a));
    int full = is_tls_port(ca);
    int cap = full ? g_hexcap_tls : g_hexcap;
    char* hex = (char*)malloc((size_t)2 * cap + 8);
    if (hex) {
        hex[0] = 0;
        if (buf && len > 0)
            hex_encode(hex, cap, (const unsigned char*)buf, len);
    }
    if (full) {
        unsigned long long o = off_add(s, 0, (unsigned long long)(len > 0 ? len : 0));
        logf("SEND | tcp | %s | sock=%p | len=%d%s | off=%llu | hex=%s",
             ca, (void*)(uintptr_t)s, len,
             (buf && len > cap) ? " (TRUNC)" : "", o,
             hex ? hex : "(alloc-fail)");
    } else {
        logf("SEND | tcp | %s | sock=%p | len=%d%s | hex=%s",
             ca, (void*)(uintptr_t)s, len,
             (buf && len > cap) ? " (TRUNC)" : "", hex ? hex : "(alloc-fail)");
    }
    free(hex);
    return o_send(s, buf, len, flags);
}

static int WSAAPI h_recv(SOCKET s, char* buf, int len, int flags)
{
    int r = o_recv(s, buf, len, flags);
    DWORD err = WSAGetLastError();
    if (r > 0 && buf) {
        char a[72];
        const char* ca = conn_get(s, a, sizeof(a));
        int full = is_tls_port(ca);
        int cap = full ? g_hexcap_tls : g_hexcap;
        char* hex = (char*)malloc((size_t)2 * cap + 8);
        if (hex) {
            hex[0] = 0;
            hex_encode(hex, cap, (const unsigned char*)buf, r);
        }
        if (full) {
            unsigned long long o = off_add(s, 1, (unsigned long long)r);
            logf("RECV | tcp | %s | sock=%p | len=%d%s | off=%llu | hex=%s",
                 ca, (void*)(uintptr_t)s, r,
                 (r > cap) ? " (TRUNC)" : "", o,
                 hex ? hex : "(alloc-fail)");
        } else {
            logf("RECV | tcp | %s | sock=%p | len=%d%s | hex=%s",
                 ca, (void*)(uintptr_t)s, r,
                 (r > cap) ? " (TRUNC)" : "", hex ? hex : "(alloc-fail)");
        }
        free(hex);
    }
    WSAGetLastError(); /* touch to keep compiler from eliding */
    SetLastError(err);
    return r;
}

static int WSAAPI h_sendto(SOCKET s, const char* buf, int len, int flags,
                           const struct sockaddr* to, int tolen)
{
    char dst[72] = "?";
    if (to)
        fmt_addr(dst, sizeof(dst), to, tolen);
    else {
        char a[72];
        strncpy(dst, conn_get(s, a, sizeof(a)), sizeof(dst) - 1);
        dst[sizeof(dst) - 1] = 0;
    }
    char hex[2 * HEX_CAP_DEFAULT + 8] = "";
    if (buf && len > 0)
        hex_encode(hex, g_hexcap, (const unsigned char*)buf, len);
    logf("SEND | udp | %s | sock=%p | len=%d%s | hex=%s",
         dst, (void*)(uintptr_t)s, len,
         (buf && len > g_hexcap) ? " (TRUNC)" : "", hex);
    return o_sendto(s, buf, len, flags, to, tolen);
}

static int WSAAPI h_recvfrom(SOCKET s, char* buf, int len, int flags,
                             struct sockaddr* from, int* fromlen)
{
    int r = o_recvfrom(s, buf, len, flags, from, fromlen);
    DWORD err = WSAGetLastError();
    if (r > 0 && buf) {
        char src[72] = "?";
        if (from && fromlen)
            fmt_addr(src, sizeof(src), from, *fromlen);
        char hex[2 * HEX_CAP_DEFAULT + 8] = "";
        hex_encode(hex, g_hexcap, (const unsigned char*)buf, r);
        logf("RECV | udp | %s | sock=%p | len=%d%s | hex=%s",
             src, (void*)(uintptr_t)s, r,
             (r > g_hexcap) ? " (TRUNC)" : "", hex);
    }
    SetLastError(err);
    return r;
}

static int WSAAPI h_connect(SOCKET s, const struct sockaddr* name, int namelen)
{
    char a[72] = "?";
    if (name)
        fmt_addr(a, sizeof(a), name, namelen);
    off_del(s); /* new connection generation for this socket handle */
    conn_set(s, a);
    logf("CONN | sock=%p | %s", (void*)(uintptr_t)s, a);
    return o_connect(s, name, namelen);
}

static int WSAAPI h_closesocket(SOCKET s)
{
    char a[72];
    const char* ca = conn_get(s, a, sizeof(a));
    logf("CLOSE | sock=%p | %s", (void*)(uintptr_t)s, ca);
    conn_del(s);
    off_del(s);
    return o_closesocket(s);
}

static int WSAAPI h_WSASend(SOCKET s, LPWSABUF bufs, DWORD cnt, LPDWORD sent,
                            DWORD flags, LPWSAOVERLAPPED ov, LPWSAOVERLAPPED_COMPLETION_ROUTINE cr)
{
    char a[72];
    const char* ca = conn_get(s, a, sizeof(a));
    int full = is_tls_port(ca);
    int cap = full ? g_hexcap_tls : g_hexcap;
    char* hex = (char*)malloc((size_t)2 * cap + 8);
    int total = 0;
    if (hex) {
        hex[0] = 0;
        hex_wsabuf(hex, cap, bufs, cnt, &total);
    } else {
        int dummy = 0;
        hex_wsabuf(NULL, 0, bufs, cnt, &dummy);
        total = dummy;
    }
    if (full) {
        unsigned long long o = off_add(s, 0, (unsigned long long)total);
        logf("SEND | tcp | %s | sock=%p | len=%d%s | off=%llu | hex=%s",
             ca, (void*)(uintptr_t)s, total,
             (total > cap) ? " (TRUNC)" : "", o,
             hex ? hex : "(alloc-fail)");
    } else {
        logf("SEND | tcp | %s | sock=%p | len=%d%s | hex=%s",
             ca, (void*)(uintptr_t)s, total,
             (total > cap) ? " (TRUNC)" : "", hex ? hex : "(alloc-fail)");
    }
    free(hex);
    return o_WSASend(s, bufs, cnt, sent, flags, ov, cr);
}

static int WSAAPI h_WSARecv(SOCKET s, LPWSABUF bufs, DWORD cnt, LPDWORD recvd,
                            LPDWORD flags, LPWSAOVERLAPPED ov, LPWSAOVERLAPPED_COMPLETION_ROUTINE cr)
{
    int r = o_WSARecv(s, bufs, cnt, recvd, flags, ov, cr);
    DWORD err = WSAGetLastError();
    DWORD n = (recvd && *recvd) ? *recvd : 0;
    if (r == 0 && n > 0 && bufs) {
        char a[72];
        const char* ca = conn_get(s, a, sizeof(a));
        int full = is_tls_port(ca);
        int cap = full ? g_hexcap_tls : g_hexcap;
        char* hex = (char*)malloc((size_t)2 * cap + 8);
        int total = 0;
        if (hex) {
            hex[0] = 0;
            hex_wsabuf(hex, cap, bufs, cnt, &total);
        } else {
            int dummy = 0;
            hex_wsabuf(NULL, 0, bufs, cnt, &dummy);
            total = dummy;
        }
        if (full) {
            unsigned long long o = off_add(s, 1, (unsigned long long)n);
            logf("RECV | tcp | %s | sock=%p | len=%lu%s | off=%llu | hex=%s",
                 ca, (void*)(uintptr_t)s, (unsigned long)n,
                 ((int)n > cap) ? " (TRUNC)" : "", o,
                 hex ? hex : "(alloc-fail)");
        } else {
            logf("RECV | tcp | %s | sock=%p | len=%lu%s | hex=%s",
                 ca, (void*)(uintptr_t)s, (unsigned long)n,
                 ((int)n > cap) ? " (TRUNC)" : "", hex ? hex : "(alloc-fail)");
        }
        free(hex);
    } else if (r == WSA_IO_PENDING) {
        char a[72];
        const char* ca = conn_get(s, a, sizeof(a));
        logf("RECV-PENDING | tcp | %s | sock=%p | bufs=%lu (overlapped: bytes logged at completion not captured)",
             ca, (void*)(uintptr_t)s, (unsigned long)cnt);
    }
    SetLastError(err);
    return r;
}

static int WSAAPI h_WSASendTo(SOCKET s, LPWSABUF bufs, DWORD cnt, LPDWORD sent,
                              DWORD flags, const struct sockaddr* to, int tolen,
                              LPWSAOVERLAPPED ov, LPWSAOVERLAPPED_COMPLETION_ROUTINE cr)
{
    char dst[72] = "?";
    if (to)
        fmt_addr(dst, sizeof(dst), to, tolen);
    char hex[2 * HEX_CAP_DEFAULT + 8] = "";
    int total = 0;
    hex_wsabuf(hex, g_hexcap, bufs, cnt, &total);
    logf("SEND | udp | %s | sock=%p | len=%d%s | hex=%s",
         dst, (void*)(uintptr_t)s, total,
         (total > g_hexcap) ? " (TRUNC)" : "", hex);
    return o_WSASendTo(s, bufs, cnt, sent, flags, to, tolen, ov, cr);
}

static int WSAAPI h_WSARecvFrom(SOCKET s, LPWSABUF bufs, DWORD cnt, LPDWORD recvd,
                                LPDWORD flags, struct sockaddr* from, LPINT fromlen,
                                LPWSAOVERLAPPED ov, LPWSAOVERLAPPED_COMPLETION_ROUTINE cr)
{
    int r = o_WSARecvFrom(s, bufs, cnt, recvd, flags, from, fromlen, ov, cr);
    DWORD err = WSAGetLastError();
    DWORD n = (recvd && *recvd) ? *recvd : 0;
    if (r == 0 && n > 0 && bufs) {
        char src[72] = "?";
        if (from && fromlen)
            fmt_addr(src, sizeof(src), from, *fromlen);
        char hex[2 * HEX_CAP_DEFAULT + 8] = "";
        int total = 0;
        hex_wsabuf(hex, g_hexcap, bufs, cnt, &total);
        logf("RECV | udp | %s | sock=%p | len=%lu%s | hex=%s",
             src, (void*)(uintptr_t)s, (unsigned long)n,
             ((int)n > g_hexcap) ? " (TRUNC)" : "", hex);
    }
    SetLastError(err);
    return r;
}

static INT WSAAPI h_getaddrinfo(PCSTR node, PCSTR svc, const ADDRINFOA* hints, PADDRINFOA* res)
{
    INT r = o_getaddrinfo(node, svc, hints, res);
    DWORD err = WSAGetLastError();
    if (r == 0 && res && *res && (*res)->ai_addr) {
        char a[72];
        fmt_addr(a, sizeof(a), (*res)->ai_addr, (int)(*res)->ai_addrlen);
        logf("DNS | getaddrinfo | node=%s | service=%s | -> %s",
             node ? node : "(null)", svc ? svc : "(null)", a);
    } else {
        logf("DNS | getaddrinfo | node=%s | service=%s | -> err=%d",
             node ? node : "(null)", svc ? svc : "(null)", (int)r);
    }
    SetLastError(err);
    return r;
}

static INT WSAAPI h_GetAddrInfoW(PCWSTR node, PCWSTR svc, const ADDRINFOW* hints, PADDRINFOW* res)
{
    INT r = o_GetAddrInfoW(node, svc, hints, res);
    DWORD err = WSAGetLastError();
    char nbuf[512] = "(null)", sbuf[128] = "(null)";
    if (node)
        WideCharToMultiByte(CP_UTF8, 0, node, -1, nbuf, sizeof(nbuf), NULL, NULL);
    if (svc)
        WideCharToMultiByte(CP_UTF8, 0, svc, -1, sbuf, sizeof(sbuf), NULL, NULL);
    if (r == 0 && res && *res && (*res)->ai_addr) {
        char a[72];
        fmt_addr(a, sizeof(a), (*res)->ai_addr, (int)(*res)->ai_addrlen);
        logf("DNS | GetAddrInfoW | node=%s | service=%s | -> %s", nbuf, sbuf, a);
    } else {
        logf("DNS | GetAddrInfoW | node=%s | service=%s | -> err=%d", nbuf, sbuf, (int)r);
    }
    SetLastError(err);
    return r;
}

static BOOL WINAPI h_CreateProcessA(LPCSTR app, LPSTR cmd, LPSECURITY_ATTRIBUTES pa,
                                    LPSECURITY_ATTRIBUTES ta, BOOL inh, DWORD flags,
                                    LPVOID env, LPCSTR cwd, LPSTARTUPINFOA si,
                                    LPPROCESS_INFORMATION pi)
{
    BOOL r = o_CreateProcessA(app, cmd, pa, ta, inh, flags, env, cwd, si, pi);
    DWORD err = GetLastError();
    if (r && pi)
        logf("SPAWN | pid=%lu | parent=%lu | cmd=%s",
             (unsigned long)pi->dwProcessId, (unsigned long)GetCurrentProcessId(),
             cmd ? cmd : (app ? app : "(unknown)"));
    SetLastError(err);
    return r;
}

static BOOL WINAPI h_CreateProcessW(LPCWSTR app, LPWSTR cmd, LPSECURITY_ATTRIBUTES pa,
                                    LPSECURITY_ATTRIBUTES ta, BOOL inh, DWORD flags,
                                    LPVOID env, LPCWSTR cwd, LPSTARTUPINFOW si,
                                    LPPROCESS_INFORMATION pi)
{
    BOOL r = o_CreateProcessW(app, cmd, pa, ta, inh, flags, env, cwd, si, pi);
    DWORD err = GetLastError();
    if (r && pi) {
        char cbuf[4096] = "(unknown)";
        if (cmd)
            WideCharToMultiByte(CP_UTF8, 0, cmd, -1, cbuf, sizeof(cbuf), NULL, NULL);
        else if (app)
            WideCharToMultiByte(CP_UTF8, 0, app, -1, cbuf, sizeof(cbuf), NULL, NULL);
        logf("SPAWN | pid=%lu | parent=%lu | cmd=%s",
             (unsigned long)pi->dwProcessId, (unsigned long)GetCurrentProcessId(), cbuf);
    }
    SetLastError(err);
    return r;
}

/* ------------------------------------------------------------------ */
/* snapshots                                                          */
/* ------------------------------------------------------------------ */
static void snapshot_processes(const char* tag)
{
    HANDLE h = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (h == INVALID_HANDLE_VALUE)
        return;
    PROCESSENTRY32 pe;
    pe.dwSize = sizeof(pe);
    if (Process32First(h, &pe)) {
        do {
            logf("PROC | %s | pid=%lu | name=%s", tag,
                 (unsigned long)pe.th32ProcessID, pe.szExeFile);
        } while (Process32Next(h, &pe));
    }
    CloseHandle(h);
}

static void snapshot_modules(void)
{
    HANDLE h = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32,
                                        GetCurrentProcessId());
    if (h == INVALID_HANDLE_VALUE)
        return;
    MODULEENTRY32 me;
    me.dwSize = sizeof(me);
    int n = 0;
    if (Module32First(h, &me)) {
        do {
            logf("MOD | init | name=%s | path=%s", me.szModule, me.szExePath);
            if (++n >= 500)
                break;
        } while (Module32Next(h, &me));
    }
    CloseHandle(h);
}

/* ------------------------------------------------------------------ */
/* worker thread: log file + periodic process snapshot                */
/* ------------------------------------------------------------------ */
static void build_log_path(char* out, int outsz)
{
    char dir[MAX_PATH] = "";
    GetModuleFileNameA(g_self, dir, sizeof(dir));
    char* slash = strrchr(dir, '\\');
    if (slash)
        *slash = 0;
    else
        strncpy(dir, ".", sizeof(dir) - 1);
    SYSTEMTIME st;
    GetLocalTime(&st);
    snprintf(out, outsz, "%s\\ffdump_%lu_%04u%02u%02u_%02u%02u%02u.log",
             dir, (unsigned long)GetCurrentProcessId(),
             (unsigned)st.wYear, (unsigned)st.wMonth, (unsigned)st.wDay,
             (unsigned)st.wHour, (unsigned)st.wMinute, (unsigned)st.wSecond);
}

static DWORD WINAPI worker(LPVOID arg)
{
    (void)arg;
    char path[MAX_PATH];
    build_log_path(path, sizeof(path));

    EnterCriticalSection(&g_cs);
    g_log = CreateFileA(path, GENERIC_WRITE, FILE_SHARE_READ, NULL,
                        CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    LeaveCriticalSection(&g_cs);

    if (g_log == INVALID_HANDLE_VALUE) {
        OutputDebugStringA("ff_dump: cannot open log file");
        return 0;
    }
    OutputDebugStringA(path);

    char dll[MAX_PATH] = "?";
    GetModuleFileNameA(g_self, dll, sizeof(dll));
    logf("INIT | %s | pid=%lu | arch=%s | dll=%s | hooks_ok=%d hooks_failed=%d | hex_cap=%d",
         VER, (unsigned long)GetCurrentProcessId(),
#ifdef _WIN64
         "x64",
#else
         "x86",
#endif
         dll, g_hookok, g_hookfail, g_hexcap);

    snapshot_processes("init");
    snapshot_modules();

    for (;;) {
        DWORD w = WaitForSingleObject(g_stop, 30000);
        if (w != WAIT_TIMEOUT)
            break;
        snapshot_processes("tick");
    }

    logf("STOP | shutting down");
    EnterCriticalSection(&g_cs);
    if (g_log != INVALID_HANDLE_VALUE) {
        CloseHandle(g_log);
        g_log = INVALID_HANDLE_VALUE;
    }
    LeaveCriticalSection(&g_cs);
    return 0;
}

/* ------------------------------------------------------------------ */
/* hook installation                                                  */
/* ------------------------------------------------------------------ */
static void add_hook(const char* dll, const char* name, void* det, void** orig)
{
    HMODULE h = GetModuleHandleA(dll);
    if (!h)
        h = LoadLibraryA(dll);
    if (!h) {
        g_hookfail++;
        return;
    }
    void* target = (void*)GetProcAddress(h, name);
    if (!target) {
        g_hookfail++;
        return;
    }
    MH_STATUS st = MH_CreateHook(target, det, orig);
    if (st != MH_OK) {
        g_hookfail++;
        logf("HOOK-FAIL | %s!%s | mh_status=%d", dll, name, (int)st);
        return;
    }
    g_hookok++;
}

BOOL WINAPI DllMain(HMODULE hModule, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = hModule;
        DisableThreadLibraryCalls(hModule);
        InitializeCriticalSection(&g_cs);

        const char* et = getenv("FF_DUMP_MAX_HEX_TLS");
        if (et && *et) {
            int v = atoi(et);
            if (v >= 4096 && v <= 1048576)
                g_hexcap_tls = v;
        }
        const char* e = getenv("FF_DUMP_MAX_HEX");
        if (e) {
            int v = atoi(e);
            if (v >= 64 && v <= 65536)
                g_hexcap = v;
        }
        g_stop = CreateEventW(NULL, TRUE, FALSE, NULL);

        if (MH_Initialize() == MH_OK) {
            add_hook("ws2_32.dll", "send", h_send, (void**)&o_send);
            add_hook("ws2_32.dll", "recv", h_recv, (void**)&o_recv);
            add_hook("ws2_32.dll", "sendto", h_sendto, (void**)&o_sendto);
            add_hook("ws2_32.dll", "recvfrom", h_recvfrom, (void**)&o_recvfrom);
            add_hook("ws2_32.dll", "connect", h_connect, (void**)&o_connect);
            add_hook("ws2_32.dll", "closesocket", h_closesocket, (void**)&o_closesocket);
            add_hook("ws2_32.dll", "WSASend", h_WSASend, (void**)&o_WSASend);
            add_hook("ws2_32.dll", "WSARecv", h_WSARecv, (void**)&o_WSARecv);
            add_hook("ws2_32.dll", "WSASendTo", h_WSASendTo, (void**)&o_WSASendTo);
            add_hook("ws2_32.dll", "WSARecvFrom", h_WSARecvFrom, (void**)&o_WSARecvFrom);
            add_hook("ws2_32.dll", "getaddrinfo", h_getaddrinfo, (void**)&o_getaddrinfo);
            add_hook("ws2_32.dll", "GetAddrInfoW", h_GetAddrInfoW, (void**)&o_GetAddrInfoW);
            add_hook("kernel32.dll", "CreateProcessA", h_CreateProcessA, (void**)&o_CreateProcessA);
            add_hook("kernel32.dll", "CreateProcessW", h_CreateProcessW, (void**)&o_CreateProcessW);
            MH_EnableHook(MH_ALL_HOOKS);
        } else {
            g_hookfail = -1;
        }

        CreateThread(NULL, 0, worker, NULL, 0, NULL);
    } else if (reason == DLL_PROCESS_DETACH) {
        if (g_stop)
            SetEvent(g_stop);
        MH_DisableHook(MH_ALL_HOOKS);
    }
    return TRUE;
}
