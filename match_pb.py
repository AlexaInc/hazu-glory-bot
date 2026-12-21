"""pb8006/dispatch match-signaling client (OB56 SG).

Wire spec reverse-engineered byte-exact from the official client capture
`ffdump_pulled.log` (2026-12-20, SG ranked match 16:03:57-16:04:36) and
`ffdump_1708_20261219` — see ffdump_pull/CAPTURE_ANALYSIS_20261220.md.

Flow (official order, both captures):

    match found (gateway)
      -> TCP dispatch  :6674   [u32BE len][pb {f1=room, f2=device(17), f3=2, f4="sg"}]
      <-               assign  [u32BE len][pb {f1="<ip>", f2=8006, f3=0}]
      -> TCP {ip,8006} join    [u32BE len][pb {f1=device(7), f2=room, f4=5, ... f11=uid}]
      <-               config  [u32BE len][pb {f1={1:7}, f2=hb(8008), f3=room_port(3831),
                                              f4=10, f5=voice(8020), ...}]
      <->             ID-frame (custom, magic feffff7f): uuid/hash/room/uid + ip:port
      ->              ping     [u32BE len][pb {f1=device(9), f2=room_port}] every ~5 s
      <-              pong     [u32BE len][pb {f1={1:9}}]
      <-               roster  [u32BE len][pb {f1={1:36}, f2=[uid,...], f3=room}]  = player list
      <-               event   [u32BE len][pb {f1={1:25}, f2=uid, f3=state, f4=flag}]
      <-               leave   [u32BE len][pb {f1={1:37}, f2=room, f3={f1=uid, f2=1}}]
      <-               end     [u32BE len][pb {f1={1:33}, f2={f1=code(2582/3430), f2=uid}}]
      ->              leave    [u32BE len][pb {f1=device(8), f2=room, f3=room_port}]

The dispatch pool comes from the client's own device-registration packet
(udp/8001, semicolon list) in the same capture. This module is standalone
(no br_engine import) so both app.py and tests can use it.
"""

from __future__ import annotations

import asyncio
import random
import socket
import struct
import time
import uuid as _uuid_mod
from typing import Any, Callable, Dict, List, Optional, Tuple

# OB56 SG client build hash (42 hex chars) — appears in the dispatch join,
# every ID-frame and the room-id prefix. Public build identifier from the
# official capture; not a signature/auth value.
CLIENT_HASH = "FFD58FB4F76F648C2A5E21EBCFA3AAE81B4C9B7D97"

# Dispatch server pool — verbatim from the official client's udp/8001
# device-registration packet (16:04:00.107, ff sdk grtc), deduped.
DISPATCH_POOL = [
    "148.222.66.252",
    "148.222.67.12",
    "148.222.66.219",
    "148.222.66.211",
    "148.222.66.243",
    "148.222.66.218",
    "143.92.112.32",
    "148.222.66.222",
    "143.92.112.23",
    "148.222.67.11",
    "148.222.66.238",
]
DISPATCH_PORT = 6674


def _tcp_connect(ip: str, port: int, timeout: float):
    """Blocking TCP connect for asyncio.to_thread.

    live 14:20-14:28: in-panel asyncio.open_connection(ip) hit its wait_for
    timeout on EVERY dispatch/pb candidate while the same connects from a
    fresh process (sync AND asyncio) returned in 0.00s — sidestep the
    panel's loop path with a plain blocking socket, then hand it back to
    asyncio via open_connection(sock=...).
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((ip, int(port)))
    except Exception:
        s.close()
        raise
    return s

# Device identity block — identical across join/ping/leave/state messages;
# only f1 (kind) changes: 17=dispatch join, 7=pb join, 9=ping, 8=leave,
# 24=state. f6 (562151506) and the model/soc fields are the capture's
# official values (server does not appear to validate them).
_DEVICE_BASE = {
    2: 11,
    3: 1,
    4: "samsung",
    5: "9",
    6: 562151506,
    7: "armeabi-v7a",
    8: b"",
    10: CLIENT_HASH,
    11: "voice",
    12: "SM-S908E",
    13: 2,
    14: "qcom",
}

_ID_MAGIC = b"\xfe\xff\xff\x7f"
_ID_HDR = b"\x04\xb5\x00\x01"

DEFAULT_ROOM_PORT = 3831  # config f3 from the capture
DEFAULT_HB_PORT = 8008    # config f2 from the capture
PING_INTERVAL_S = 5.0
IDFRAME_INTERVAL_S = 10.0


# ------------------------------------------------------------------ pb wire

def _varint(n: int) -> bytes:
    n = int(n)
    if n < 0:
        n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_varint(buf: bytes, i: int) -> Tuple[Optional[int], int]:
    r = s = 0
    while i < len(buf):
        c = buf[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if not c & 0x80:
            return r, i
    return None, i


def _encode_value(fid: int, v: Any, out: bytearray) -> None:
    if isinstance(v, bool):
        v = int(v)
    if isinstance(v, int):
        out += _varint((fid << 3) | 0)
        out += _varint(v)
    elif isinstance(v, (bytes, bytearray)):
        b = bytes(v)
        out += _varint((fid << 3) | 2)
        out += _varint(len(b))
        out += b
    elif isinstance(v, str):
        b = v.encode("utf-8")
        out += _varint((fid << 3) | 2)
        out += _varint(len(b))
        out += b
    elif isinstance(v, dict):
        sub = pb_encode(v)
        out += _varint((fid << 3) | 2)
        out += _varint(len(sub))
        out += sub
    elif isinstance(v, (list, tuple)):
        for item in v:
            _encode_value(fid, item, out)
    else:
        raise TypeError(f"cannot pb-encode field {fid}: {type(v)}")


def pb_encode(fields: Dict[int, Any]) -> bytes:
    """Encode a nested field dict in insertion order (matches the capture)."""
    out = bytearray()
    for fid, v in fields.items():
        _encode_value(int(fid), v, out)
    return bytes(out)


def _looks_nested(data: bytes) -> bool:
    if not data or data[0] == 0:
        return False
    fid0 = data[0] >> 3
    wt0 = data[0] & 7
    if not (1 <= fid0 <= 60) or wt0 not in (0, 1, 2, 5):
        return False
    # must consume the whole buffer as valid pb with sane fields
    i = 0
    n = 0
    while i < len(data):
        t, i2 = _read_varint(data, i)
        if t is None or i2 == i:
            return False
        wt = t & 7
        fid = t >> 3
        if not (1 <= fid <= 100000):
            return False
        if wt == 0:
            v, i = _read_varint(data, i2)
            if v is None:
                return False
        elif wt == 2:
            l, i = _read_varint(data, i2)
            if l is None or i + l > len(data):
                return False
            i += l
        elif wt == 5:
            i = i2 + 4
            if i > len(data):
                return False
        elif wt == 1:
            i = i2 + 8
            if i > len(data):
                return False
        else:
            return False
        n += 1
        if n > 4096:
            return False
    return n > 0


def _classify(data: bytes) -> Any:
    if not data:
        return ""
    # printable utf-8 first: digit-strings like '19336007002' can fake a
    # full pb parse (0x31 = fixed64 tag), so strings must win the heuristic.
    try:
        s = data.decode("utf-8")
        if all(32 <= ord(c) < 127 or c in "\r\n\t" for c in s):
            return s
    except Exception:
        pass
    if _looks_nested(data):
        d = pb_decode(data)
        if d:
            return d
    return bytes(data)


def _add(out: Dict[int, Any], fid: int, v: Any) -> None:
    if fid not in out:
        out[fid] = v
    else:
        prev = out[fid]
        if isinstance(prev, list):
            prev.append(v)
        else:
            out[fid] = [prev, v]


def pb_decode(buf: bytes) -> Dict[int, Any]:
    """Decode a protobuf message into {field_id: value} (repeated -> list)."""
    out: Dict[int, Any] = {}
    i = 0
    n = len(buf)
    while i < n:
        t, i2 = _read_varint(buf, i)
        if t is None or i2 == i:
            break
        wt = t & 7
        fid = t >> 3
        if wt == 0:
            v, i = _read_varint(buf, i2)
            if v is None:
                break
            _add(out, fid, v)
        elif wt == 2:
            l, i = _read_varint(buf, i2)
            if l is None or i + l > n:
                break
            _add(out, fid, _classify(buf[i:i + l]))
            i += l
        elif wt == 5:
            if i2 + 4 > n:
                break
            _add(out, fid, int.from_bytes(buf[i2:i2 + 4], "little"))
            i = i2 + 4
        elif wt == 1:
            if i2 + 8 > n:
                break
            _add(out, fid, int.from_bytes(buf[i2:i2 + 8], "little"))
            i = i2 + 8
        else:
            break
    return out


def frame(body: bytes) -> bytes:
    """[u32BE length][pb body] — the framing both directions on6674/8006."""
    return struct.pack(">I", len(body)) + body


def frame_iter(buf: bytes) -> Tuple[List[bytes], bytes]:
    """Split a stream buffer into complete frames -> (bodies, leftover)."""
    out: List[bytes] = []
    i = 0
    while i + 4 <= len(buf):
        ln = struct.unpack_from(">I", buf, i)[0]
        if ln > 1_000_000:
            # corrupt — drop a byte and resync (should never happen)
            i += 1
            continue
        if i + 4 + ln > len(buf):
            break
        out.append(buf[i + 4:i + 4 + ln])
        i += 4 + ln
    return out, buf[i:]


# ------------------------------------------------------------- builders

def device_fields(kind: int, dev_uuid: str) -> Dict[int, Any]:
    d = {1: int(kind)}
    d.update(_DEVICE_BASE)
    d[9] = str(dev_uuid)
    # keep capture order: f1 then f2..f14 with f9 (uuid) in its slot
    ordered: Dict[int, Any] = {1: int(kind)}
    for k in (2, 3, 4, 5, 6, 7, 8):
        ordered[k] = d[k]
    ordered[9] = str(dev_uuid)
    for k in (10, 11, 12, 13, 14):
        ordered[k] = d[k]
    return ordered


def normalize_room(match_code: str) -> str:
    """Official room id = <CLIENT_HASH>SG_<digits>; accept all observed
    match_code shapes (full, 'SG_...', bare digits) and normalize."""
    mc = str(match_code or "").strip()
    if mc.startswith(CLIENT_HASH):
        return mc
    if mc.startswith("SG_"):
        return CLIENT_HASH + mc
    return CLIENT_HASH + "SG_" + mc


def room_short(room_full: str) -> str:
    r = str(room_full or "")
    if r.startswith(CLIENT_HASH):
        return r[len(CLIENT_HASH):]
    return r


def uuid_for(uid: str) -> str:
    """Stable per-account device uuid (deterministic across sessions)."""
    return str(_uuid_mod.uuid5(_uuid_mod.NAMESPACE_DNS, f"hazu-ff-{uid}"))


def build_dispatch_join(room_full: str, dev_uuid: str) -> bytes:
    """dispatch C->S join (221 B with the capture's inputs):
    {f1=room, f2=device(kind=17), f3=2, f4='sg'}."""
    return pb_encode({
        1: str(room_full),
        2: device_fields(17, dev_uuid),
        3: 2,
        4: "sg",
    })


def parse_dispatch_assign(body: bytes) -> Tuple[Optional[str], int]:
    d = pb_decode(body)
    ip = d.get(1)
    port = d.get(2)
    if isinstance(ip, str) and ip:
        return ip, int(port or 8006)
    return None, 0


def build_pb_join(room_full: str, uid: str, dev_uuid: str) -> bytes:
    """pb8006 C->S join (248 B with the capture's inputs)."""
    return pb_encode({
        1: device_fields(7, dev_uuid),
        2: str(room_full),
        4: 5,
        5: 1,
        6: 1104,
        7: 0,
        8: 0,
        10: 1,
        11: str(uid),
        12: 0,
        14: 0,
        16: 1,
    })


def build_ping(room_port: int, dev_uuid: str) -> bytes:
    return pb_encode({1: device_fields(9, dev_uuid), 2: int(room_port)})


def build_state24(room_port: int, uid: str, dev_uuid: str) -> bytes:
    # capture 2026-12-19 @17.424 frame1 — {4:0, 5:1}. Runs #20-#24 sent
    # {4:4, 5:0} (guessed): the f1{36} roster never arrived even with all4
    # pb-joined in the same room (run#24 roster empty ×4).
    return pb_encode({
        1: device_fields(24, dev_uuid),
        2: int(room_port),
        3: str(uid),
        4: 0,
        5: 1,
    })


def build_state24b(room_port: int, uid: str, dev_uuid: str) -> bytes:
    # capture @17.424 frame2 — {4:1, 5:0} (state flip after frame1).
    return pb_encode({
        1: device_fields(24, dev_uuid),
        2: int(room_port),
        3: str(uid),
        4: 1,
        5: 0,
    })


def build_state35(room_port: int, uid: str, dev_uuid: str) -> bytes:
    # capture @17.424 frame3 — kind35, f3=CLIENT_HASH(64), f4=0,
    # f5=-1 (10-byte varint ffffffffffffffffff01), f6=1. Roster lands
    # +234ms after this triple.
    return pb_encode({
        1: device_fields(35, dev_uuid),
        2: int(room_port),
        3: CLIENT_HASH,
        4: 0,
        5: -1,
        6: 1,
    })


def build_leave(room_full: str, room_port: int, dev_uuid: str) -> bytes:
    return pb_encode({
        1: device_fields(8, dev_uuid),
        2: str(room_full),
        3: int(room_port),
    })


# ------------------------------------------------------------- ID-frame
# custom (non-pb) identity frame: magic + fixed hdr + [00 len data] records
# + fixed tail. Layout from the capture's self frame (170 B):
#   feffff7f 04 b50001 | 00<len>uuid | 00<len>hash | 00<len>room |
#   00<len>uid | 0000 0000 | u16BE state | 00<len>"0.0.0.0" |
#   00<len>ip | u32BE port | u32BE nonce | 00000000

def _rec(data: bytes) -> bytes:
    if len(data) > 255:
        raise ValueError("id-frame record too long")
    return b"\x00" + bytes([len(data)]) + data


def build_id_frame(dev_uuid: str, uid: str, room_full: str, server_ip: str,
                   port: int = 8006, state: int = DEFAULT_ROOM_PORT,
                   nonce: Optional[int] = None) -> bytes:
    # state = THIS session's room_port (config f3) — the capture's3831
    # was both the config value and the announce field, so a constant
    # default silently announced the wrong port on sessions whose config
    # room_port != 3831 (ours: 4732/6413/3927...). nonce = fresh random
    # per announce (official regenerates every send: ff3d1fc1 → ff65ebf1
    # → …; a fixed value makes every later announce look like a dup).
    if nonce is None:
        nonce = random.getrandbits(32)
    out = bytearray()
    out += _ID_MAGIC + _ID_HDR
    out += _rec(str(dev_uuid).encode())
    out += _rec(CLIENT_HASH.encode())
    out += _rec(room_short(room_full).encode())
    out += _rec(str(uid).encode())
    out += b"\x00\x00\x00\x00"
    out += struct.pack(">H", int(state) & 0xFFFF)
    out += _rec(b"0.0.0.0")
    out += _rec(str(server_ip).encode())
    out += struct.pack(">I", int(port))
    out += struct.pack(">I", int(nonce) & 0xFFFFFFFF)
    out += b"\x00\x00\x00\x00"
    return bytes(out)


def parse_id_frame(body: bytes) -> Optional[Dict[str, Any]]:
    if not body.startswith(_ID_MAGIC + _ID_HDR):
        return None
    i = len(_ID_MAGIC + _ID_HDR)

    def rec():
        nonlocal i
        if i >= len(body) or body[i] != 0:
            return None
        if i + 1 >= len(body):
            return None
        l = body[i + 1]
        if i + 2 + l > len(body):
            return None
        data = body[i + 2:i + 2 + l]
        i += 2 + l
        return data

    dev = rec()
    h = rec()
    room = rec()
    uid = rec()
    if dev is None or uid is None:
        return None
    # skip the two empty records + u16 state (best effort)
    state = None
    try:
        if i + 4 <= len(body) and body[i:i + 2] == b"\x00\x00":
            i += 2
        if i + 2 <= len(body) and body[i:i + 2] == b"\x00\x00":
            i += 2
        if i + 2 <= len(body) and body[i] != 0:
            state = struct.unpack_from(">H", body, i)[0]
            i += 2
        local = rec()
        ip = rec()
        port = None
        if ip is not None and i + 4 <= len(body):
            port = struct.unpack_from(">I", body, i)[0]
    except Exception:
        local = ip = None
        port = None
    return {
        "uuid": dev.decode("utf-8", "replace"),
        "hash": (h or b"").decode("utf-8", "replace"),
        "room": (room or b"").decode("utf-8", "replace"),
        "uid": uid.decode("utf-8", "replace"),
        "state": state,
        "ip": (ip or b"").decode("utf-8", "replace") if ip else None,
        "port": port,
    }


def is_id_frame(body: bytes) -> bool:
    return body.startswith(_ID_MAGIC)


# ------------------------------------------------------------- session

async def _read_frame(reader: asyncio.StreamReader, buf: bytearray,
                      timeout: float) -> Optional[bytes]:
    """Read one [u32][body] frame (consumes from buf first)."""
    while True:
        bodies, rest = frame_iter(bytes(buf))
        if bodies:
            buf.clear()
            buf.extend(rest)
            return bodies[0]
        if len(rest) != len(buf):  # resync dropped corrupt bytes
            buf.clear()
            buf.extend(rest)
        try:
            chunk = await asyncio.wait_for(reader.read(65536), timeout=timeout)
        except asyncio.TimeoutError:
            return None
        if not chunk:
            return None
        buf.extend(chunk)


async def pb_match_session(
    room_full: str,
    uid: str,
    dev_uuid: str,
    log: Callable[..., None],
    on_roster: Optional[Callable[[List[str]], None]] = None,
    stop: Optional[asyncio.Event] = None,
    label: str = "",
    pool: Optional[List[str]] = None,
) -> Optional[List[str]]:
    """Run the dispatch + pb8006 signaling session for one match.

    Returns the last roster list (or None). Never raises: every failure is
    logged and treated as non-fatal — the game-UDP path continues regardless.
    """
    tag = f"[PB8006{':' + label if label else ''}]"
    stop = stop or asyncio.Event()
    roster: List[str] = []
    hb_task: Optional[asyncio.Task] = None
    try:
        # ----1. dispatch: try pool candidates until one assigns a pb server
        assign = None
        dispatch_ip = None
        cands = list(pool or DISPATCH_POOL)
        random.shuffle(cands)
        # live 14:20:26-14:21:14: every pool candidate failed once while a
        # manual probe30s later assigned on the2nd candidate — log each
        # outcome (the bare `except: pass` hid whether it was connect/RST/
        # silence) and give the pool a second round before giving up.
        for _round in range(2):
            for dip in cands:
                if stop.is_set():
                    return None
                _why = ""
                try:
                    _sock = await asyncio.to_thread(
                        _tcp_connect, dip, DISPATCH_PORT, 3.0)
                    reader, writer = await asyncio.open_connection(sock=_sock)
                except Exception as _ce:
                    log(f"{tag} dispatch {dip}: connect {type(_ce).__name__}",
                        "info")
                    continue
                try:
                    writer.write(frame(build_dispatch_join(room_full, dev_uuid)))
                    await writer.drain()
                    buf = bytearray()
                    body = await _read_frame(reader, buf, timeout=5.0)
                    if body:
                        ip, port = parse_dispatch_assign(body)
                        if ip:
                            assign = (ip, port)
                            dispatch_ip = dip
                            break
                        _why = "unparseable assign"
                    else:
                        _why = "no assign frame in5s"
                except Exception as _se:
                    _why = f"{type(_se).__name__}: {_se}"
                finally:
                    try:
                        writer.close()
                    except Exception:
                        pass
                log(f"{tag} dispatch {dip}: {_why}", "info")
            if assign:
                break
        if not assign:
            log(f"{tag} dispatch assign failed (pool {len(cands)} candidates x2 rounds)", "warning")
            return None
        pb_ip, pb_port = assign
        log(f"{tag} dispatch {dispatch_ip}:{DISPATCH_PORT} -> pb {pb_ip}:{pb_port}", "success")

        # ----2. pb8006 connect + join + wait config
        # live 14:08:57: connect hit the 4.0s wait_for with an empty-str
        # TimeoutError while a later manual probe to the same ip:port was
        # instant — treat it as a transient SYN drop: one retry, and always
        # name the exception type (str() alone logged an empty message).
        reader = writer = None
        for _attempt in range(2):
            try:
                _sock = await asyncio.to_thread(
                    _tcp_connect, pb_ip, pb_port, 4.0)
                reader, writer = await asyncio.open_connection(sock=_sock)
                break
            except Exception as _ce:
                log(f"{tag} pb connect attempt {_attempt + 1}/2 failed "
                    f"{pb_ip}:{pb_port}: {type(_ce).__name__}: {_ce}",
                    "warning")
                await asyncio.sleep(1.0)
        if writer is None:
            log(f"{tag} pb connect failed {pb_ip}:{pb_port} — roster unavailable",
                "warning")
            return None
        buf = bytearray()

        async def send(body: bytes) -> None:
            writer.write(frame(body))
            await writer.drain()

        try:
            await send(build_pb_join(room_full, uid, dev_uuid))
        except Exception as _je:
            log(f"{tag} pb join send failed: {type(_je).__name__}: {_je}",
                "warning")
            try:
                writer.close()
            except Exception:
                pass
            return None
        room_port = DEFAULT_ROOM_PORT
        hb_port = DEFAULT_HB_PORT
        cfg = await _read_frame(reader, buf, timeout=5.0)
        if cfg and not is_id_frame(cfg):
            d = pb_decode(cfg)
            inner = d.get(1)
            if isinstance(inner, dict) and int(inner.get(1) or 0) == 7:
                hb_port = int(d.get(2) or DEFAULT_HB_PORT)
                room_port = int(d.get(3) or DEFAULT_ROOM_PORT)
                log(f"{tag} config hb={hb_port} room_port={room_port} "
                    f"voice={d.get(5)}", "info")
            else:
                # unexpected first frame — still proceed with defaults
                log(f"{tag} first frame not config: keys={sorted(d)}", "warning")
        else:
            log(f"{tag} no config within5s — using defaults", "warning")

        # ----3. identity + first ping + state (capture order: ping@+175ms,
        # idframe@+245ms after config)
        # ----3. identity sequence (dump-timed): official sends the PB
        # kind9 id at +7 ms after config, the server pushes peer events at
        # +9 ms, and ONLY THEN the client sends its raw announce (+48 ms)
        # before the first heartbeat. Runs #19 blasted ping+announce+
        # state24 at t=0: hb echoed with challenge=0B (session unbound —
        # official echo = 16 B + 32 B uuid/hash challenge) and zero
        # f1{25}/f1{36} ever. Send kind9 first, give the server its
        # beat to bind + push peers, then announce + state.
        await send(build_ping(room_port, dev_uuid))
        await asyncio.sleep(0.15)
        await send(build_id_frame(dev_uuid, uid, room_full, pb_ip, pb_port,
                                  state=room_port))
        # capture @17.424 (+384ms after announce): official writes THREE
        # state frames in ONE segment — state24{4:0,5:1},
        # state24{4:1,5:0}, kind35{hash,-1,1} — and the f1{36} roster
        # arrives +234ms later (17.658). Runs #20-#24 sent one
        # wrong-valued state24 immediately: zero roster ever.
        await asyncio.sleep(0.38)
        await send(build_state24(room_port, uid, dev_uuid))
        await send(build_state24b(room_port, uid, dev_uuid))
        await send(build_state35(room_port, uid, dev_uuid))
        log(f"{tag} join sent uid={uid} room={room_full[-24:]}", "success")

        # ----3b. UDP heartbeat to {pb_ip, hb_port} (error #3 root cause).
        # Raw dump ffdump_1708 (2026-12-19): the official client sends a
        # 16 B datagram EVERY ~5 s starting +1.2 s after join — and its
        # first heartbeat (22:23:17.051) lands 0.6 s BEFORE the f1{36}
        # roster broadcast (22:23:17.658). Packet = 71 | time[2:]+'\0'
        # (7 B; first 2 packets of the capture used a binary variant) |
        # 4 B session tag (not in any plaintext frame — client-side) |
        # u32BE room_port (00000ef7 = 3831 = config f3). The server
        # ECHOES our exact 16 B and appends a 32 B challenge (uuid +
        # client hash). Runs #10-#18 sent no heartbeat: config only, then
        # silence — zero f1{25}/f1{36} ever, "roster empty after 20s",
        # spawn 0/4. Sessions that stay mute never get roster pushes.
        _hb_ip, _hb_port = pb_ip, hb_port
        _hb_tag = struct.pack(">I", random.getrandbits(32))
        _hb_loop = asyncio.get_running_loop()

        async def _hb_worker() -> None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setblocking(False)
            sent = 0
            echoed = 0
            last_send = 0.0
            try:
                while not stop.is_set():
                    now = _hb_loop.time()
                    if now - last_send >= 5.0:
                        pkt = (b"\x71"
                               + time.strftime("%H:%M:%S").encode()[2:] + b"\x00"
                               + _hb_tag
                               + struct.pack(">I", room_port & 0xFFFFFFFF))
                        try:
                            await _hb_loop.sock_sendto(sock, pkt, (_hb_ip, _hb_port))
                            sent += 1
                            last_send = now
                        except Exception as _he:
                            log(f"{tag} hb send failed {type(_he).__name__}: {_he}",
                                "info")
                            await asyncio.sleep(1.0)
                    try:
                        data, _src = await asyncio.wait_for(
                            _hb_loop.sock_recvfrom(sock, 512), timeout=0.3)
                        echoed += 1
                        if len(data) != 16:
                            # official's echo carries pong+peer-announce
                            # relays appended (cap1 @17.138: 16B + f1{9} +
                            # announce structs) — never silently drop one
                            log(f"{tag} hb echo #{echoed} len={len(data)} "
                                f"challenge={max(0, len(data) - 16)}B "
                                f"(sent {sent}) hex={data[:64].hex()}",
                                "success")
                        elif echoed == 1:
                            log(f"{tag} hb echo #{echoed} len={len(data)} "
                                f"challenge={max(0, len(data) - 16)}B "
                                f"(sent {sent})", "success")
                        elif echoed % 20 == 0:
                            log(f"{tag} hb alive sent={sent} echo={echoed}",
                                "info")
                    except asyncio.TimeoutError:
                        pass
                    except Exception as _hr:
                        log(f"{tag} hb recv {type(_hr).__name__}: {_hr}", "info")
                        await asyncio.sleep(0.5)
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=0.2)
                    except asyncio.TimeoutError:
                        pass
            finally:
                try:
                    sock.close()
                except Exception:
                    pass
                log(f"{tag} hb stopped sent={sent} echo={echoed}", "info")

        hb_task = asyncio.create_task(_hb_worker())

        # ----4. read loop + keepalive (proceed with defaults even when the
        # config frame is late/missing — capture room_port == 3831 anyway)
        last_ping = asyncio.get_running_loop().time()
        last_idf = last_ping
        got_config = True
        while not stop.is_set():
            body = await _read_frame(reader, buf, timeout=2.0)
            now = asyncio.get_running_loop().time()
            if body is None:
                if stop.is_set():
                    break
                # timeout: keepalive on schedule
            elif is_id_frame(body):
                info = parse_id_frame(body)
                if info and info.get("uid") and info["uid"] != str(uid):
                    log(f"{tag} peer id-frame uid={info['uid']} "
                        f"uuid={info['uuid'][:8]}…", "info")
            else:
                d = pb_decode(body)
                inner = d.get(1)
                code = None
                if isinstance(inner, dict):
                    try:
                        code = int(inner.get(1) or 0)
                    except Exception:
                        code = None
                if code == 7:
                    got_config = True
                    try:
                        room_port = int(d.get(3) or room_port)
                    except Exception:
                        pass
                elif code == 36:
                    # full roster broadcast — the player list (cmd101 eq.)
                    u2 = d.get(2)
                    uids = u2 if isinstance(u2, list) else ([u2] if u2 else [])
                    roster = [str(x) for x in uids]
                    log(f"{tag} ROSTER {len(roster)}: {roster} "
                        f"keys={sorted(d)} raw={body[:100].hex()}", "success")
                    if on_roster:
                        try:
                            on_roster(list(roster))
                        except Exception:
                            pass
                elif code == 25:
                    ev_uid = d.get(2)
                    log(f"{tag} event uid={ev_uid} state={d.get(3)} "
                        f"flag={d.get(4)}", "info")
                elif code == 37:
                    sub = d.get(3)
                    left = None
                    if isinstance(sub, dict):
                        left = sub.get(1)
                    log(f"{tag} player-left uid={left}", "warning")
                elif code == 33:
                    sub = d.get(2)
                    end_code = None
                    if isinstance(sub, dict):
                        end_code = sub.get(1)
                    log(f"{tag} END code={end_code} (teardown)", "warning")
                    try:
                        await send(build_leave(room_full, room_port, dev_uuid))
                    except Exception:
                        pass
                    break
                elif code == 9:
                    pass  # pong
                elif code is not None:
                    log(f"{tag} msg f1{{{code}}} keys={sorted(d)}", "info")

            # keepalives
            if got_config and now - last_ping >= PING_INTERVAL_S:
                try:
                    await send(build_ping(room_port, dev_uuid))
                    last_ping = now
                except Exception as ex:
                    log(f"{tag} ping failed: {ex}", "warning")
                    break
            if now - last_idf >= IDFRAME_INTERVAL_S:
                try:
                    await send(build_id_frame(dev_uuid, uid, room_full,
                                              pb_ip, pb_port,
                                              state=room_port))
                    last_idf = now
                except Exception:
                    pass
            if body is None and stop.is_set():
                break

        if hb_task is not None:
            hb_task.cancel()
        try:
            writer.close()
        except Exception:
            pass
        log(f"{tag} session closed roster={roster}", "info")
        return roster
    except asyncio.CancelledError:
        raise
    except Exception as ex:
        if hb_task is not None:
            hb_task.cancel()
        log(f"{tag} session error: {type(ex).__name__}: {ex}", "warning")
        return None
