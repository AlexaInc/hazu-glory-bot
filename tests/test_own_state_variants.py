#!/usr/bin/env python3
"""
Own-state phase variants (2026-12-15 live freeze fix).

The server switches the player-state body when a CS round goes live:
cmd2001 keeps arriving with a changed head (decoder strips it) and the
real state rides cmd2038 (WAITINGPHASE) / cmd2054 (InLeague). Before the
fix MoveState.starved (server_pos frozen ~2 min into every match) while
cs_state kept refreshing last_own_state_at off empty 2001 frames.

Covers:
  1  needed_cmds keeps content for 1900 / 2038 / 2054
  2  strict-layout 2054 with OUR slot updates server_pos
  3  strict-layout 2054 with a FOREIGN slot is ignored
  4  relaxed-layout body (marker != 0,2) with our slot updates pos
  5  relaxed-layout body with foreign slot / unknown slot is ignored
  6  stripped 2001 frames expose strippedHead
  7  cs_state treats 2038/2054 as own-state (ROUND_END -> ACTIVE)
  8  GRI unparsed diagnostic hook (parse None does not crash the loop)

Run:  python3 tests/test_own_state_variants.py
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import br_engine as E                     # noqa: E402
import cs_state as CS                      # noqa: E402

PASS = FAIL = 0
FAILURES = []


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  [FAIL] {name} {extra}")


def enc_varints(vals):
    out = bytearray()
    for n in vals:
        n = int(n)
        while True:
            b = n & 0x7F
            n >>= 7
            out.append(b | (0x80 if n else 0))
            if not n:
                break
    return bytes(out)


def own_state_body(slot, pos, marker2=2, vel_y=0, physx=0):
    """cmd2001-style body: varints [0, marker2, slot, zz(x), zz(y), zz(z),
    0,0,0,0,0,0, zz(vel_y), 0, physx, 0]. _sync_zigzag_encode returns
    varint BYTES, so plain ints and zigzag bodies are spliced together."""
    zz = E._sync_zigzag_encode
    out = bytearray(enc_varints([0, marker2, slot]))
    for c in pos:
        out += zz(int(round(c)))
    out += enc_varints([0, 0, 0, 0, 0, 0])
    out += zz(vel_y)
    out += enc_varints([0, physx, 0])
    return bytes(out)


def frame(cmd, content, **kw):
    f = {"cmd": cmd, "content": content, "kind": "RUDP", "orderId": None}
    f.update(kw)
    return f


def main():
    print("\n[1] needed_cmds keeps phase/PRI content")
    for c in (1900, 2038, 2054, 1901, 415, 416, 463):
        name = E.MESSAGE_ID_TO_NAME.get(c, "?")
        check(f"cmd {c} ({name}) in _UDP_NEEDED_CMDS", c in E._UDP_NEEDED_CMDS)

    print("\n[2] strict-layout 2054 with OUR slot updates server_pos")
    ms = E.MoveState()
    ms._on_own_state(own_state_body(3, (1000, 2000, 3000)), cmd=2001)
    check("baseline 2001 set slot+pos",
          ms.slot == 3 and ms.server_pos == (1000, 2000, 3000),
          f"slot={ms.slot} pos={ms.server_pos}")
    seq = ms.server_update_seq
    ms._on_own_state(own_state_body(3, (1111, 2222, 3333)), cmd=2054, guard_slot=True)
    check("own 2054 strict updates pos",
          ms.server_pos == (1111, 2222, 3333) and ms.server_update_seq == seq + 1,
          f"pos={ms.server_pos} seq={ms.server_update_seq}")

    print("\n[3] strict-layout 2054 with FOREIGN slot is ignored")
    seq = ms.server_update_seq
    ms._on_own_state(own_state_body(7, (9, 9, 9)), cmd=2054, guard_slot=True)
    check("foreign slot rejected",
          ms.server_pos == (1111, 2222, 3333) and ms.server_update_seq == seq,
          f"pos={ms.server_pos} seq={ms.server_update_seq}")

    print("\n[4] relaxed-layout body (marker != 0,2), our slot, updates pos")
    ms._on_own_state(own_state_body(3, (4444, 5555, 6666), marker2=3),
                     cmd=2054, guard_slot=True)
    check("marker-3 variant accepted for our slot",
          ms.server_pos == (4444, 5555, 6666),
          f"pos={ms.server_pos} head={ms.last_2001_head}")

    print("\n[5] relaxed foreign slot / unknown slot rejected")
    seq = ms.server_update_seq
    ms._on_own_state(own_state_body(9, (1, 2, 3), marker2=3),
                     cmd=2054, guard_slot=True)
    check("relaxed foreign slot rejected",
          ms.server_pos == (4444, 5555, 6666) and ms.server_update_seq == seq)
    ms2 = E.MoveState()  # slot never learned
    ms2._on_own_state(own_state_body(2, (5, 6, 7), marker2=3),
                      cmd=2054, guard_slot=True)
    check("relaxed with unknown slot rejected",
          ms2.server_pos is None and ms2.server_update_seq == 0,
          f"pos={ms2.server_pos}")
    ms2._on_own_state(b"\x01\x02" + b"\x00" * 30, cmd=2054, guard_slot=True)
    check("garbage head (v[0]!=0) rejected",
          ms2.server_pos is None)

    print("\n[6] stripped 2001 frames expose strippedHead")
    import inspect
    src = inspect.getsource(E._sync_decode_packet)
    check("decode carries strippedHead on strip paths", src.count("strippedHead") >= 2)

    print("\n[7] cs_state treats 2038/2054 as own-state")
    sm = CS.CSMatchStateMachine(account_id="123")
    sm.state = CS.ROUND_END
    sm.round_no = 1
    sm.on_frame(CS.CMD_OWN_STATE_INLEAGUE, b"", now=100.0)
    check("2054 refreshes last_own_state_at",
          sm.last_own_state_at == 100.0, f"t={sm.last_own_state_at}")
    check("ROUND_END + own-state variant -> next round ACTIVE",
          sm.round_no == 2 and sm.state == CS.ACTIVE,
          f"round={sm.round_no} state={sm.state}")
    sm.state = CS.ROUND_END
    sm.on_frame(CS.CMD_OWN_STATE_WAITING, b"", now=110.0)
    check("2038 also advances ROUND_END -> ACTIVE",
          sm.round_no == 3 and sm.state == CS.ACTIVE,
          f"round={sm.round_no} state={sm.state}")

    print("\n[8] GRI unparsed path is diagnostic-only (parse None)")
    check("parse_gri_phase(None-safe short body) -> None",
          CS.parse_gri_phase(b"\x00") is None)
    check("cmd1900/2038/2054 ids wired",
          E.CMD_OWN_STATE_WAITING == 2038 and E.CMD_OWN_STATE_INLEAGUE == 2054)

    print(f"\n== {PASS} passed, {FAIL} failed ==")
    if FAIL:
        for f in FAILURES:
            print(f"  FAILED: {f}")
        sys.exit(1)


if __name__ == "__main__":
    main()
