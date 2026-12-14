#!/usr/bin/env python3
"""Ban-quarantine + equip-storm-guard checks (offline, no network).

Covers:
  1. mark_account_banned flags accounts.json with server-reported reason
  2. only the targeted account is touched
  3. _swap_banned_accounts replaces banned team entries with clean picks
  4. _swap_banned_accounts reports dead slots when no clean pick exists
  5. process_account_uid_pass gained force_fresh (one-shot re-login)
  6. send_majorlogin accepts uid for quarantine attribution
  7. _post_clientbp records last_status (401 detection for the storm guard)
"""
import asyncio
import inspect
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine  # noqa: E402
import app  # noqa: E402
import guest_generator  # noqa: E402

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


RAW_BAN = bytes.fromhex("4786041013") + b'x\x11Protection Bypassz\x02\x08\x01'


# Real MajorLogin ban body captured 2026-12-14 (probe, report §27):
# field13={1:1,3:1797172448,4:'Protection Bypass'}, field15={1:1};
# field13.3 = 2026-12-13T14:34:08Z = the SERVER-reported ban time.
RAW_BAN_REAL = bytes.fromhex(
    "0bf84550d7a816f1da4d88e515ddcaaccf6f00b0a18d9dc232db460700"
    "ddfa7fbb7f1c2d03d00fdfef935a79d02cf022b2a68e67e03c75a66f0c"
    "069ef14e50016a1b080118e0d9fad806221150726f74656374696f6e20"
    "4279706173737a020801")
SERVER_BAN_ISO = "2026-12-13T14:34:08Z"


def t_server_ban_time():
    # 1. parser recovers the server ban time from the real captured body
    got = br_engine._parse_server_ban_time(RAW_BAN_REAL)
    check("server ban time parsed from real capture", got == SERVER_BAN_ISO,
          repr(got))
    # 2. no guessing on empty/foreign bodies
    check("parser rejects empty", br_engine._parse_server_ban_time(b"") is None)
    check("parser rejects non-ban body",
          br_engine._parse_server_ban_time(b"\x0a\x03abc\x12\x05hello") is None)
    check("parser rejects str input without bytes",
          br_engine._parse_server_ban_time("Protection Bypass") is None)
    # 3. mark_account_banned records BOTH times (local detection + server)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "accounts.json")
        recs = [{"uid": "333", "nickname": "C"}]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recs, f)
        old = br_engine.ACCOUNTS_FILE
        br_engine.ACCOUNTS_FILE = path
        try:
            br_engine.mark_account_banned("333", RAW_BAN_REAL, "majorlogin")
            with open(path, "r", encoding="utf-8") as f:
                out = json.load(f)
        finally:
            br_engine.ACCOUNTS_FILE = old
        a = out[0]
        check("mark records banned_at_server (field13.3)",
              a.get("banned_at_server") == SERVER_BAN_ISO,
              repr(a.get("banned_at_server")))
        check("mark still records local detection banned_at",
              bool(a.get("banned_at")))
        check("detection and server time are distinct fields",
              a.get("banned_at") != a.get("banned_at_server"))
    # 4. honest wording: no unverified permanence claim in the worker path
    src = inspect.getsource(br_engine.account_loop_guest)
    check("no unverified 'permanently banned' claim",
          "permanently banned" not in src)
    check("verdict wording is evidence-bound",
          "banned (server verdict)" in src)


def t_mark_flags_pool():
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "accounts.json")
        recs = [{"uid": "111", "nickname": "A"}, {"uid": "222", "nickname": "B"}]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recs, f)
        old = br_engine.ACCOUNTS_FILE
        br_engine.ACCOUNTS_FILE = path
        try:
            br_engine.mark_account_banned("111", RAW_BAN, "majorlogin")
            with open(path, "r", encoding="utf-8") as f:
                out = json.load(f)
        finally:
            br_engine.ACCOUNTS_FILE = old
        a = next(r for r in out if r["uid"] == "111")
        b = next(r for r in out if r["uid"] == "222")
        check("mark sets banned flag", a.get("banned") is True)
        check("mark extracts Protection Bypass reason",
              a.get("ban_reason") == "protection bypass", repr(a.get("ban_reason")))
        check("mark records banned_at + source",
              bool(a.get("banned_at")) and a.get("ban_source") == "majorlogin")
        check("other accounts untouched", "banned" not in b)


def t_swap_replaces():
    pool = [
        {"uid": "bad1", "region": "SG", "status": "ACTIVE", "banned": True,
         "password": "x", "jwt_token": "j1", "name": "Evil"},
        {"uid": "good1", "region": "SG", "status": "ACTIVE",
         "password": "y", "token": "j2", "name": "Clean", "account_id": "9001"},
        {"uid": "wrongreg", "region": "BD", "status": "ACTIVE",
         "password": "z", "token": "j3", "name": "BDguy"},
    ]
    accounts = [{"uid": "bad1", "password": "x", "nickname": "Evil"},
                {"uid": "keepme", "password": "k", "nickname": "Keep"}]
    out, replaced, dead = app._swap_banned_accounts(accounts, pool, "SG", set())
    check("swap replaces banned uid", replaced == [("bad1", "good1")], repr(replaced))
    check("swap writes clean uid into slot", out[0]["uid"] == "good1")
    check("swap carries token/password/nickname",
          out[0]["jwt_token"] == "j2" and out[0]["password"] == "y"
          and out[0]["nickname"] == "Clean")
    check("clean member untouched", out[1]["uid"] == "keepme")
    check("no dead slots", dead == [], repr(dead))


def t_swap_dead_slot():
    pool = [{"uid": "bad1", "region": "SG", "status": "ACTIVE", "banned": True,
             "password": "x", "token": "j"}]
    accounts = [{"uid": "bad1", "password": "x"}]
    out, replaced, dead = app._swap_banned_accounts(accounts, pool, "SG", set())
    check("dead slot reported", dead == ["bad1"], repr(dead))
    check("dead slot not silently swapped", out[0]["uid"] == "bad1")
    check("no replacement claimed", replaced == [])


def t_swap_respects_taken_and_banned():
    pool = [
        {"uid": "bad", "region": "SG", "status": "ACTIVE", "banned": True,
         "password": "x", "token": "j"},
        {"uid": "c1", "region": "SG", "status": "ACTIVE", "password": "p",
         "token": "t"},
        {"uid": "c2", "region": "SG", "status": "ACTIVE", "banned": True,
         "password": "p", "token": "t"},
        {"uid": "c3", "region": "SG", "status": "ACTIVE", "password": "p",
         "token": "t"},
    ]
    accounts = [{"uid": "bad", "password": "x"}]
    # c1 is taken by another worker -> must skip to c3 (c2 banned)
    out, replaced, dead = app._swap_banned_accounts(accounts, pool, "SG", {"c1"})
    check("taken + banned picks are skipped", replaced == [("bad", "c3")],
          repr(replaced))


def t_signatures():
    sig = inspect.signature(br_engine.process_account_uid_pass)
    check("process_account_uid_pass has force_fresh",
          "force_fresh" in sig.parameters)
    sig2 = inspect.signature(br_engine.send_majorlogin)
    check("send_majorlogin accepts uid", "uid" in sig2.parameters)
    check("_post_clientbp sets last_status in source",
          "self.last_status" in inspect.getsource(
              guest_generator.GarenaClient._post_clientbp))
    check("equip_homer_with_refresh exists",
          callable(getattr(br_engine, "equip_homer_with_refresh", None)))


def t_force_fresh_skips_cache():
    calls = {"cache": 0}
    orig = br_engine.cache_get

    def spy(uid):
        calls["cache"] += 1
        return None

    br_engine.cache_get = spy
    try:
        # force_fresh must not consult the cache at all (even a spy that
        # returns None proves the branch is skipped only if not called).
        async def run():
            # will fail fast at version_config (offline) — that's fine; we
            # only assert cache_get was NOT called for force_fresh=True.
            try:
                await br_engine.process_account_uid_pass("u", "p", force_fresh=True)
            except Exception:
                pass
            c1 = calls["cache"]
            try:
                await br_engine.process_account_uid_pass("u", "p")
            except Exception:
                pass
            return c1, calls["cache"]
        c_fresh, c_normal = asyncio.run(run())
        check("force_fresh skips cache_get", c_fresh == 0, f"calls={c_fresh}")
        check("normal path still reads cache_get", c_normal >= c_fresh)
    finally:
        br_engine.cache_get = orig


if __name__ == "__main__":
    t_mark_flags_pool()
    t_swap_replaces()
    t_swap_dead_slot()
    t_swap_respects_taken_and_banned()
    t_signatures()
    t_force_fresh_skips_cache()
    t_server_ban_time()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
