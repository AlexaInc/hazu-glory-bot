#!/usr/bin/env python3
"""Byte-exact tests for match_pb (pb8006/dispatch signaling).

Every fixture in match_pb_fixtures.json is raw wire data captured from the
official OB56 SG client (ffdump_pulled.log, match 16:03:57-16:04:36 on
2026-12-20). Builders must reproduce those bytes bit-for-bit given the
capture's inputs; decoders must recover the documented fields.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import match_pb as mp  # noqa: E402

_FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "match_pb_fixtures.json")
with open(_FIX) as f:
    FX = json.load(f)

ROOM = mp.CLIENT_HASH + "SG_2134598170805469185"
UUID = "1dbfc2f3-04fc-4e0a-92f9-e1c4ee891e7e"
UID = "19484459340"
PB_IP = "148.222.66.230"


def _hx(s):
    return bytes.fromhex(s)


def test_dispatch_join_byte_exact():
    assert mp.build_dispatch_join(ROOM, UUID) == _hx(FX["dispatch_join_body"])


def test_pb_join_byte_exact():
    assert mp.build_pb_join(ROOM, UID, UUID) == _hx(FX["pb_join_body"])


def test_ping_byte_exact():
    assert mp.build_ping(mp.DEFAULT_ROOM_PORT, UUID) == _hx(FX["pb_ping_body"])


def test_leave_byte_exact():
    assert mp.build_leave(ROOM, mp.DEFAULT_ROOM_PORT, UUID) == _hx(FX["pb_leave_body"])


def test_state24_byte_exact():
    # init state frame (capture 2026-12-19 @17.424 frame1): {4:0, 5:1}.
    # The fixture tail {4:4,5:0} is the LATER keepalive frame (same dump
    # @22:23:20.041, +2.4s after roster) — runs #20-#24 wrongly sent it
    # at init and never got f1{36}.
    exp = _hx(FX["state24_body"])[:-4] + bytes.fromhex("20002801")
    assert mp.build_state24(mp.DEFAULT_ROOM_PORT, "19336007002", UUID) == exp


def test_state24b_and_state35_capture_values():
    # frame2 = {4:1, 5:0}; frame3 = kind35 with f5=-1 (10-byte varint)
    b = mp.build_state24b(mp.DEFAULT_ROOM_PORT, "19336007002", UUID)
    d = mp.pb_decode(b)
    assert d[4] == 1 and d[5] == 0
    t = mp.build_state35(mp.DEFAULT_ROOM_PORT, "19336007002", UUID)
    dt = mp.pb_decode(t)
    assert dt[1][1] == 35
    assert dt[3] == mp.CLIENT_HASH
    assert dt[5] == (1 << 64) - 1 or dt[5] == -1  # ffffffffffffffffff01
    assert dt[6] == 1


def test_id_frame_byte_exact():
    body = mp.build_id_frame(UUID, UID, ROOM, PB_IP, port=8006,
                             state=mp.DEFAULT_ROOM_PORT, nonce=0xA3F1E354)
    assert body == _hx(FX["idframe_self"])


def test_dispatch_assign_decode():
    frame = _hx(FX["dispatch_assign_frame"])
    ln = int.from_bytes(frame[:4], "big")
    assert ln == len(frame) - 4
    ip, port = mp.parse_dispatch_assign(frame[4:])
    assert ip == "148.222.66.230"
    assert port == 8006


def test_config_decode():
    frame = _hx(FX["config_frame"])
    body = frame[4:]
    d = mp.pb_decode(body)
    inner = d[1]
    assert inner[1] == 7
    assert d[2] == 8008          # heartbeat port
    assert d[3] == 3831          # room port (ping f2)
    assert d[5] == 8020          # voice


def test_roster_decode():
    frame = _hx(FX["roster_frame"])
    d = mp.pb_decode(frame[4:])
    assert d[1][1] == 36
    uids = d[2]
    assert isinstance(uids, list) and len(uids) == 3
    assert uids == ["19336007002", "19472408373", "19484459340"]
    assert d[3] == ROOM


def test_pong_decode():
    frame = _hx(FX["pong_frame"])
    d = mp.pb_decode(frame[4:])
    assert d[1][1] == 9


def test_event25_decode():
    frame = _hx(FX["event25_frame"])
    d = mp.pb_decode(frame[4:])
    assert d[1][1] == 25
    assert d[2] == "19336007002"


def test_end33_decode():
    frame = _hx(FX["end33_frame"])
    d = mp.pb_decode(frame[4:])
    assert d[1][1] == 33
    assert d[2][1] == 2582
    assert d[2][2] == "19336007002"


def test_leave37_decode():
    frame = _hx(FX["leave37_frame"])
    d = mp.pb_decode(frame[4:])
    assert d[1][1] == 37
    assert d[2] == ROOM
    assert d[3][1] == "15214403223"
    assert d[3][2] == 1


def test_id_frame_parse_peer():
    info = mp.parse_id_frame(_hx(FX["idframe_peer"]))
    assert info is not None
    assert info["uuid"] == "ac1a58cb-fb50-4d7d-a4f4-c618c63ba751"
    assert info["uid"] == "19336007002"
    assert info["room"] == "SG_2134598170805469185"
    assert info["ip"] == "148.222.66.230"
    assert info["port"] == 8006


def test_id_frame_roundtrip():
    body = mp.build_id_frame(UUID, UID, ROOM, PB_IP, nonce=0x11223344)
    info = mp.parse_id_frame(body)
    assert info["uuid"] == UUID
    assert info["uid"] == UID
    assert info["room"] == "SG_2134598170805469185"
    assert info["ip"] == PB_IP
    assert info["port"] == 8006


def test_frame_iter_split():
    a = mp.frame(mp.build_ping(mp.DEFAULT_ROOM_PORT, UUID))
    b = mp.frame(b"\x0a\x06\x08\x09\x10\x00\x18\x00")
    stream = a + b + b"\x00\x00"  # trailing partial
    bodies, rest = mp.frame_iter(stream)
    assert len(bodies) == 2
    assert bodies[0] == a[4:]
    assert bodies[1] == b[4:]
    assert rest == b"\x00\x00"


def test_normalize_room():
    assert mp.normalize_room(ROOM) == ROOM
    assert mp.normalize_room("SG_2134598170805469185") == ROOM
    assert mp.normalize_room("2134598170805469185") == ROOM
    assert mp.room_short(ROOM) == "SG_2134598170805469185"


def test_uuid_stable():
    assert mp.uuid_for("12345") == mp.uuid_for("12345")
    assert mp.uuid_for("12345") != mp.uuid_for("12346")


def test_dispatch_pool_from_capture():
    # deduped list from the official udp/8001 device-registration packet
    assert len(mp.DISPATCH_POOL) == 11
    assert "148.222.67.12" in mp.DISPATCH_POOL
    assert mp.DISPATCH_PORT == 6674


if __name__ == "__main__":
    import traceback
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception:
                fails += 1
                print(f"FAIL {name}")
                traceback.print_exc()
    print(f"\n{fails} failed")
    sys.exit(1 if fails else 0)
