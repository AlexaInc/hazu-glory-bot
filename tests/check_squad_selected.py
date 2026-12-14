#!/usr/bin/env python3
"""Squad-from-selected-accounts validation (pure) + ADB guest parsing."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_mod          # noqa: E402
import adb_guest_flow as adb   # noqa: E402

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


def _rec(uid, region="SG", env="mobile", status="ACTIVE", banned=False,
         password="pw12345678"):
    return {"uid": str(uid), "password": password, "region": region,
            "player_env": env, "status": status, "banned": banned,
            "name": f"P{uid}", "level": 2}


def _expect_err(name, fn):
    try:
        fn()
        check(name, False, "no error raised")
    except ValueError:
        check(name, True)
    except Exception as e:
        check(name, False, f"wrong error: {e!r}")


def t_selected_prepare():
    pool = [_rec(1), _rec(2), _rec(3), _rec(4), _rec(5, region="BD")]
    recs = app_mod.selected_accounts_prepare(
        ["1", "2", "3", "4"], pool, set())
    check("happy path returns 4 in order",
          [r["uid"] for r in recs] == ["1", "2", "3", "4"])

    _expect_err("count != 4 rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "2", "3"], pool, set()))
    _expect_err("duplicate uid collapses -> rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "1", "2", "3"], pool, set()))
    _expect_err("unknown uid rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "2", "3", "999"], pool, set()))
    pool_banned = pool + [_rec(6, banned=True)]
    _expect_err("banned uid rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "2", "3", "6"], pool_banned, set()))
    _expect_err("non-ACTIVE rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "2", "3", "4"],
                    [_rec(1), _rec(2), _rec(3), _rec(4, status="PENDING")],
                    set()))
    _expect_err("taken uid rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "2", "3", "4"], pool, {"4"}))
    _expect_err("mixed region rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "2", "3", "5"], pool, set()))
    _expect_err("mixed env rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "2", "3", "4"],
                    [_rec(1), _rec(2), _rec(3),
                     _rec(4, env="emulator")], set()))
    _expect_err("missing password rejected",
                lambda: app_mod.selected_accounts_prepare(
                    ["1", "2", "3", "4"],
                    [_rec(1), _rec(2), _rec(3),
                     _rec(4, password="")], set()))
    _expect_err("non-list uids rejected",
                lambda: app_mod.selected_accounts_prepare("1,2,3,4",
                                                          pool, set()))


def t_extract_creds_json():
    sample = json.dumps({
        "guest_account_info": {
            "com.garena.msdk.guest_password":
                "5959F529F0D012928D25E8B611B9F2380B4310AB59E0414CC57A8DD68B6C8F21",
            "com.garena.msdk.guest_uid": "8557910196",
        }
    })
    c = adb.extract_guest_creds(sample)
    check("json shape parsed",
          c and c["uid"] == "8557910196"
          and c["password"].startswith("5959F529"), repr(c))

    flat = '{"guest_uid": "8557910001", "guest_password": "' + "AB" * 32 + '"}'
    c2 = adb.extract_guest_creds(flat)
    check("flat json parsed",
          c2 and c2["uid"] == "8557910001", repr(c2))

    text = 'com.garena.msdk.guest_uid=8557910002 ; guest_password: "' + \
        "CD" * 32 + '"'
    c3 = adb.extract_guest_creds(text)
    check("regex fallback parsed",
          c3 and c3["uid"] == "8557910002", repr(c3))

    check("no creds -> None", adb.extract_guest_creds("hello world") is None)
    check("empty -> None", adb.extract_guest_creds("") is None)


def t_guest_dirs_cover_requested_path():
    check("primary dir matches Device storage/com.garena.msdk",
          "/sdcard/com.garena.msdk" in adb.GUEST_DIRS)
    check("package cleared is Free Fire", adb.PKG == "com.dts.freefireth")


if __name__ == "__main__":
    t_selected_prepare()
    t_extract_creds_json()
    t_guest_dirs_cover_requested_path()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
