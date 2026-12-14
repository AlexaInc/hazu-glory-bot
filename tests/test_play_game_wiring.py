#!/usr/bin/env python3
"""play_game <-> configure_skill wiring (offline, no network).

Regression for the crash where br_engine.play_game passed mode_label=...
to CSMatchStateMachine.configure_skill while the parameter existed only
in an UNCOMMITTED working-tree change — every play_game task died with
TypeError at match start (found -> crash -> rejoin churn).
"""
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine  # noqa: E402
import cs_state  # noqa: E402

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


def t_signatures_match():
    pg = inspect.signature(br_engine.play_game)
    cfg = inspect.signature(cs_state.CSMatchStateMachine.configure_skill)
    check("play_game accepts mode_label", "mode_label" in pg.parameters)
    check("configure_skill accepts mode_label",
          "mode_label" in cfg.parameters,
          f"params={list(cfg.parameters)}")
    src = inspect.getsource(br_engine.play_game)
    check("play_game forwards mode_label to configure_skill",
          "configure_skill(SKILL_HOMER, equipped=True, mode_label=mode_label)" in src)


def t_live_call():
    sm = cs_state.CSMatchStateMachine("u1", log=lambda *a, **k: None)
    try:
        sm.configure_skill(5506, equipped=True, mode_label="Normal Clash Squad")
        ok_kw = True
    except TypeError as e:
        ok_kw = False
        print(f"       TypeError: {e}")
    check("configure_skill call with mode_label works", ok_kw)
    check("mode_label stored on instance",
          getattr(sm, "mode_label", None) == "Normal Clash Squad",
          repr(getattr(sm, "mode_label", None)))
    summ = sm.summary() if hasattr(sm, "summary") else {}
    check("summary() reports mode", summ.get("mode") == "Normal Clash Squad",
          repr(summ.get("mode")))
    sm2 = cs_state.CSMatchStateMachine("u2", log=lambda *a, **k: None)
    try:
        sm2.configure_skill(5506)  # legacy call without kwarg
        ok_legacy = True
    except TypeError:
        ok_legacy = False
    check("legacy call without mode_label still works", ok_legacy)
    check("legacy default mode_label empty",
          getattr(sm2, "mode_label", None) == "")


if __name__ == "__main__":
    t_signatures_match()
    t_live_call()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
