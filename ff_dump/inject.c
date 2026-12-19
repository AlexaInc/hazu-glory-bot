/*
 * inject.exe — loads ff_dump.dll into a target process (LoadLibrary remote
 * thread). Built as inject64.exe (targets 64-bit processes, uses
 * ff_dump64.dll) and inject32.exe (32-bit, ff_dump32.dll).
 *
 * Usage:
 *   inject64.exe -l                     list processes
 *   inject64.exe -n dnplayer.exe        inject into every matching process
 *   inject64.exe -p 1234                inject into pid 1234
 *   inject64.exe -n MuMu.exe -dll C:\path\ff_dump64.dll
 *
 * The DLL and this exe must sit in the same folder (default), or pass -dll.
 * The dump log is written NEXT TO THE DLL as ffdump_<pid>_<time>.log.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

static int eq_ci(const char* a, const char* b)
{
    while (*a && *b) {
        char x = *a, y = *b;
        if (x >= 'A' && x <= 'Z') x += 32;
        if (y >= 'A' && y <= 'Z') y += 32;
        if (x != y)
            return 0;
        a++; b++;
    }
    return *a == *b;
}

/* "dnplayer" matches "dnplayer.exe" */
static int name_match(const char* proc, const char* want)
{
    if (eq_ci(proc, want))
        return 1;
    size_t wl = strlen(want), pl = strlen(proc);
    if (pl == wl + 4 && _strnicmp(proc, want, wl) == 0 &&
        memcmp(proc + wl, ".exe", 4) == 0)
        return 1;
    return 0;
}

static void list_processes(void)
{
    HANDLE h = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (h == INVALID_HANDLE_VALUE) {
        printf("snapshot failed: %lu\n", GetLastError());
        return;
    }
    PROCESSENTRY32 pe;
    pe.dwSize = sizeof(pe);
    if (Process32First(h, &pe)) {
        do {
            printf("%6lu  %s\n", (unsigned long)pe.th32ProcessID, pe.szExeFile);
        } while (Process32Next(h, &pe));
    }
    CloseHandle(h);
}

static int inject_one(DWORD pid, const wchar_t* dllpath)
{
    HANDLE h = OpenProcess(PROCESS_CREATE_THREAD | PROCESS_VM_OPERATION |
                           PROCESS_VM_WRITE | PROCESS_QUERY_INFORMATION |
                           SYNCHRONIZE,
                           FALSE, pid);
    if (!h) {
        printf("  [FAIL] pid=%lu OpenProcess err=%lu (run as the same user / admin)\n",
               (unsigned long)pid, GetLastError());
        return 0;
    }

    /* bitness must match this injector */
    BOOL selfWow = FALSE, tgtWow = FALSE;
    IsWow64Process(GetCurrentProcess(), &selfWow);
    if (!IsWow64Process(h, &tgtWow)) {
        printf("  [FAIL] pid=%lu IsWow64Process err=%lu\n",
               (unsigned long)pid, GetLastError());
        CloseHandle(h);
        return 0;
    }
    if (selfWow != tgtWow) {
        printf("  [SKIP] pid=%lu bitness mismatch — use the %s injector\n",
               (unsigned long)pid, selfWow ? "64" : "32");
        CloseHandle(h);
        return 0;
    }

    size_t bytes = (wcslen(dllpath) + 1) * sizeof(wchar_t);
    void* remote = VirtualAllocEx(h, NULL, bytes, MEM_COMMIT | MEM_RESERVE,
                                  PAGE_READWRITE);
    if (!remote) {
        printf("  [FAIL] pid=%lu VirtualAllocEx err=%lu\n",
               (unsigned long)pid, GetLastError());
        CloseHandle(h);
        return 0;
    }
    if (!WriteProcessMemory(h, remote, dllpath, bytes, NULL)) {
        printf("  [FAIL] pid=%lu WriteProcessMemory err=%lu\n",
               (unsigned long)pid, GetLastError());
        VirtualFreeEx(h, remote, 0, MEM_RELEASE);
        CloseHandle(h);
        return 0;
    }

    HMODULE k32 = GetModuleHandleW(L"kernel32.dll");
    FARPROC loadlib = GetProcAddress(k32, "LoadLibraryW");
    if (!loadlib) {
        printf("  [FAIL] LoadLibraryW not found\n");
        VirtualFreeEx(h, remote, 0, MEM_RELEASE);
        CloseHandle(h);
        return 0;
    }

    HANDLE th = CreateRemoteThread(h, NULL, 0,
                                   (LPTHREAD_START_ROUTINE)loadlib,
                                   remote, 0, NULL);
    if (!th) {
        printf("  [FAIL] pid=%lu CreateRemoteThread err=%lu\n",
               (unsigned long)pid, GetLastError());
        VirtualFreeEx(h, remote, 0, MEM_RELEASE);
        CloseHandle(h);
        return 0;
    }
    DWORD wait = WaitForSingleObject(th, 8000);
    DWORD code = 0;
    GetExitCodeThread(th, &code);
    CloseHandle(th);
    VirtualFreeEx(h, remote, 0, MEM_RELEASE);
    CloseHandle(h);

    if (wait == WAIT_OBJECT_0 && code != 0) {
        printf("  [OK] pid=%lu loaded ff_dump (module=0x%lX) — dump starts now\n",
               (unsigned long)pid, (unsigned long)code);
        return 1;
    }
    printf("  [FAIL] pid=%lu LoadLibrary returned %lu (wait=%lu)\n",
           (unsigned long)pid, (unsigned long)code, (unsigned long)wait);
    return 0;
}

int main(int argc, char** argv)
{
    const char* want = NULL;
    DWORD pid = 0;
    const char* dllarg = NULL;
    int listmode = 0;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "-l") == 0)
            listmode = 1;
        else if (strcmp(argv[i], "-n") == 0 && i + 1 < argc)
            want = argv[++i];
        else if (strcmp(argv[i], "-p") == 0 && i + 1 < argc)
            pid = (DWORD)strtoul(argv[++i], NULL, 10);
        else if (strcmp(argv[i], "-dll") == 0 && i + 1 < argc)
            dllarg = argv[++i];
        else {
            printf("usage: %s -l | -n <process.exe> [-dll path] | -p <pid> [-dll path]\n",
                   argv[0]);
            return 2;
        }
    }

    if (listmode) {
        list_processes();
        return 0;
    }
    if (!want && !pid) {
        printf("nothing to do: pass -n <name> or -p <pid> (or -l to list)\n");
        return 2;
    }

    /* resolve DLL path: -dll, else next to this exe with the arch name */
    wchar_t dllpath[MAX_PATH];
    if (dllarg) {
        if (!MultiByteToWideChar(CP_ACP, 0, dllarg, -1, dllpath, MAX_PATH)) {
            printf("bad -dll path\n");
            return 2;
        }
    } else {
        wchar_t self[MAX_PATH];
        GetModuleFileNameW(NULL, self, MAX_PATH);
        wchar_t* slash = wcsrchr(self, L'\\');
        if (slash)
            *slash = 0;
#ifdef _WIN64
        const wchar_t* fname = L"\\ff_dump64.dll";
#else
        const wchar_t* fname = L"\\ff_dump32.dll";
#endif
        wcsncpy(dllpath, self, MAX_PATH - 1);
        dllpath[MAX_PATH - 1] = 0;
        wcsncat(dllpath, fname, MAX_PATH - wcslen(dllpath) - 1);
    }

    DWORD attr = GetFileAttributesW(dllpath);
    if (attr == INVALID_FILE_ATTRIBUTES) {
        printf("DLL not found: %ls\n", dllpath);
        return 1;
    }
    printf("target dll: %ls\n", dllpath);

    int ok = 0, tried = 0;

    if (pid) {
        tried++;
        ok += inject_one(pid, dllpath);
    } else {
        HANDLE h = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if (h == INVALID_HANDLE_VALUE) {
            printf("snapshot failed: %lu\n", GetLastError());
            return 1;
        }
        PROCESSENTRY32 pe;
        pe.dwSize = sizeof(pe);
        if (Process32First(h, &pe)) {
            do {
                if (name_match(pe.szExeFile, want)) {
                    tried++;
                    printf("match: %s (pid=%lu)\n", pe.szExeFile,
                           (unsigned long)pe.th32ProcessID);
                    ok += inject_one(pe.th32ProcessID, dllpath);
                }
            } while (Process32Next(h, &pe));
        }
        CloseHandle(h);
        if (!tried)
            printf("no process named '%s' is running (use -l to list)\n", want);
    }

    printf("done: %d/%d injected\n", ok, tried);
    return ok > 0 ? 0 : 1;
}
