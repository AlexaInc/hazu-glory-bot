"""C2S UDP_SYNC_SERVER_TIME (cmd2000) clock tick — offline checks (no network).

REF/ZX audit: the phone sends cmd2000 every ~1.85s with body=uleb(tick),
tick starts at0 and +=60 per tick. Our bot never sent it until now.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine as b  # noqa: E402

KEY = bytes.fromhex("68b7b1b0862b8576d4a26fb7fdd887dd")
PASS = 0
FAIL = 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}")


def t_uleb_values():
    check("uleb(0) == 00", b._sync_uleb_encode(0) == b"\x00")
    check("uleb(60) == 3c", b._sync_uleb_encode(60) == b"\x3c")
    check("uleb(120) == 78", b._sync_uleb_encode(120) == b"\x78")
    check("uleb(48000) == 80f702", b._sync_uleb_encode(48000) == b"\x80\xf7\x02")


def t_tick_packets_build():
    for tick in (0, 60, 120, 48000):
        pkt = b._sync_build_packet(104, "0143", 0, b.CMD_CLOCK_TICK, None, 1,
                                   b._sync_uleb_encode(tick), KEY)
        check(f"tick {tick} builds msg_key=104", pkt[0] == 104 and len(pkt) >= 10)
    check("cmd constant is2000 (UDP_SYNC_SERVER_TIME)",
          b.CMD_CLOCK_TICK == 2000)
    check("cadence1.85s step60 (REF/ZX)",
          b.C2S_CLOCK_TICK_SECONDS == 1.85 and b.C2S_CLOCK_TICK_STEP == 60)


def t_wiring():
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "br_engine.py"), encoding="utf-8").read()
    check("loop defined", "async def _c2s_clock_tick_loop():" in src)
    check("started at startup",
          "clock_task = asyncio.create_task(_c2s_clock_tick_loop())" in src)
    check("nonlocal clock_task", "nonlocal ack_state, thunder_sent, clock_task" in src)
    check("bounded + tied to ping_stop",
          "while (not ping_stop.is_set()) and _n < 900:" in src)


if __name__ == "__main__":
    t_uleb_values()
    t_tick_packets_build()
    t_wiring()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
