#!/usr/bin/env python3
"""Squad room-consensus freshness (offline, no network).

Regression for the requeue churn: members adopted the leader's PREVIOUS
match room (stale 'at') and were force-redirected there with the old token
while the leader moved to the new room — server disbanded the room within
seconds, the squad re-formed with a new group id, forever (Match #13->#19
in 30s on the user's PC).
"""
import inspect
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name} {detail}")


def t_freshness():
    now = time.time()
    check("fresh publish accepted",
          br_engine._leader_room_fresh({'at': now - 0.5}, now=now) is True)
    check("publish within window accepted",
          br_engine._leader_room_fresh({'at': now - 3.9}, now=now) is True)
    check("stale previous-match publish rejected",
          br_engine._leader_room_fresh({'at': now - 5.0}, now=now) is False)
    check("missing dict rejected",
          br_engine._leader_room_fresh(None, now=now) is False)
    check("zero timestamp rejected",
          br_engine._leader_room_fresh({'at': 0}, now=now) is False)
    check("garbage timestamp rejected",
          br_engine._leader_room_fresh({'at': 'x'}, now=now) is False)
    check("non-dict rejected",
          br_engine._leader_room_fresh('room', now=now) is False)
    check("custom window honored",
          br_engine._leader_room_fresh({'at': now - 6}, now=now,
                                       window=10) is True)


def t_wiring():
    src = inspect.getsource(br_engine)
    check("member wait loop uses the freshness gate",
          "_leader_room_fresh(cand)" in src)
    check("helper exported", callable(br_engine._leader_room_fresh))
    check("window constant present", br_engine._LEADER_ROOM_FRESH_S > 0)


if __name__ == "__main__":
    t_freshness()
    t_wiring()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
