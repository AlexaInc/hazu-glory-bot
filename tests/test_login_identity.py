#!/usr/bin/env python3
"""Login-identity unification + cache freshness gate (offline, no network).

Root-cause regression for the MajorLogin ban investigation:
  1. br_engine get_payload / build_majorlogin_payload must delegate to the
     generator's payload family (the builder that registered the account).
  2. The generator builder must pin screen 1666x750 (registration blob
     FIELD_22), carry the account's device_id into field 19 and claim WIFI.
  3. cache_get must refuse fallback jwts past the ~6h server TTL
     (accounts.json age-gated by date_created; group-file copies always
     re-issued) — the age-blind resurrection fed the 401 equip storms.
"""
import asyncio
import inspect
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine  # noqa: E402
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


def _fget(d, k):
    """Field lookup tolerant of str/int keys; unwraps {'type','data'}."""
    v = None
    if k in d:
        v = d[k]
    elif str(k) in d:
        v = d[str(k)]
    elif isinstance(k, str) and k.isdigit() and int(k) in d:
        v = d[int(k)]
    if isinstance(v, dict) and "data" in v:
        return v["data"]
    return v


def t_delegation():
    src1 = inspect.getsource(br_engine.get_payload)
    src2 = inspect.getsource(br_engine.build_majorlogin_payload)
    check("get_payload delegates to generator builder",
          "build_login_and_data_payloads" in src1)
    check("build_majorlogin_payload delegates to generator builder",
          "build_login_and_data_payloads" in src2)
    check("get_payload no longer calls the divergent builder",
          "_build_real_login_fields(" not in src1)
    check("build_majorlogin_payload no longer calls the divergent builder",
          "_build_real_login_fields(" not in src2)


def t_get_payload_passes_device():
    rec = {}
    orig_build = guest_generator.build_login_and_data_payloads
    orig_dev = br_engine.get_device_for_account

    def spy(*a, **k):
        rec["args"] = a
        rec["kwargs"] = k
        return (b"ML", b"LD")

    guest_generator.build_login_and_data_payloads = spy
    br_engine.get_device_for_account = lambda uid: {
        "unique_device_id": "Google|tid", "client_ip": "103.1.2.3",
        "screen_width": 1666, "screen_height": 750,
    }
    try:
        out = asyncio.run(br_engine.get_payload(
            "AT", "OID", "4", "1.132.21", region="BD", uid_hint="u9"))
    finally:
        guest_generator.build_login_and_data_payloads = orig_build
        br_engine.get_device_for_account = orig_dev
    check("get_payload returns builder output unchanged", out == (b"ML", b"LD"),
          repr(out))
    a = rec.get("args", ())
    k = rec.get("kwargs", {})
    check("get_payload forwards tokens/version positionally",
          len(a) >= 6 and a[0] == "AT" and a[1] == "OID" and a[3] == "1.132.21",
          repr(a))
    check("get_payload forwards lang/region",
          len(a) >= 6 and a[4] == "en" and a[5] == "BD", repr(a[:6]))
    check("get_payload forwards account device_id",
          k.get("device_id") == "Google|tid", repr(k))
    check("get_payload forwards client_ip + device_profile",
          k.get("client_ip") == "103.1.2.3"
          and isinstance(k.get("device_profile"), dict), repr(k))


def t_generator_builder_pins():
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
    dev = {"screen_width": 2400, "screen_height": 1080,
           "system_software": "Android OS 13 / API-33",
           "processor_details": "ARM64 FP ASIMD AES | 3000 | 8",
           "brand": "Xiaomi", "model": "2201122G"}
    ml, ld = guest_generator.build_login_and_data_payloads(
        "AT", "OID", "4", "1.132.21", "en", "BD",
        client_ip="103.9.9.9", device_id="Google|tid", device_profile=dev)
    cipher = AES.new(guest_generator.Config.AES_KEY,
                     AES.MODE_CBC, guest_generator.Config.AES_IV)
    fields = guest_generator.decode_protobuf_dict(unpad(cipher.decrypt(ml), 16))
    check("builder returns encrypted pair", isinstance(ml, bytes)
          and isinstance(ld, bytes) and len(ml) >= 16)
    check("screen pinned to registration 1666x750",
          _fget(fields, "12") == 1666 and _fget(fields, "13") == 750,
          f"12={_fget(fields, '12')} 13={_fget(fields, '13')}")
    check("device_id carried into field 19",
          _fget(fields, "19") == "Google|tid", repr(_fget(fields, "19")))
    check("network type WIFI (matches registration)",
          _fget(fields, "11") == "WIFI", repr(_fget(fields, "11")))
    check("open_id/region/access_token present",
          _fget(fields, "22") == "OID" and _fget(fields, "26") == "BD"
          and _fget(fields, "29") == "AT")


def _temp_env(accounts=None, teams=None):
    td = tempfile.mkdtemp()
    accts_path = os.path.join(td, "accounts.json")
    tok_path = os.path.join(td, "token_cache.json")
    teams_dir = os.path.join(td, "teams")
    os.makedirs(teams_dir, exist_ok=True)
    if accounts is not None:
        with open(accts_path, "w", encoding="utf-8") as f:
            json.dump(accounts, f)
    if teams:
        for name, data in teams.items():
            with open(os.path.join(teams_dir, name), "w", encoding="utf-8") as f:
                json.dump(data, f)
    return td, accts_path, tok_path, teams_dir


def _patch_cache_env(accts_path, tok_path, teams_dir):
    old = (br_engine.ACCOUNTS_FILE, br_engine.TOKEN_CACHE_FILE,
           br_engine.TEAMS_DIR, br_engine._token_cache_memo,
           br_engine._token_cache_memo_time)
    br_engine.ACCOUNTS_FILE = accts_path
    br_engine.TOKEN_CACHE_FILE = tok_path
    br_engine.TEAMS_DIR = teams_dir
    br_engine._token_cache_memo = None
    br_engine._token_cache_memo_time = 0
    return old


def _restore_cache_env(old):
    (br_engine.ACCOUNTS_FILE, br_engine.TOKEN_CACHE_FILE,
     br_engine.TEAMS_DIR, br_engine._token_cache_memo,
     br_engine._token_cache_memo_time) = old
    br_engine._token_cache_memo = None
    br_engine._token_cache_memo_time = 0


def _rec(uid, created_dt):
    return {"uid": uid, "account_id": "777", "password": "pw",
            "region": "BD", "nickname": "N", "jwt_token": "jwt-x",
            "token": "jwt-x",
            "date_created": created_dt.strftime("%Y-%m-%d %H:%M:%S")}


def t_cache_freshness_gate():
    now = datetime.now()
    # fresh record -> jwt accepted
    td, a1, t1, m1 = _temp_env(accounts=[_rec("u1", now - timedelta(minutes=5))])
    old = _patch_cache_env(a1, t1, m1)
    try:
        e = br_engine.cache_get("u1")
    finally:
        _restore_cache_env(old)
    check("fresh accounts.json jwt accepted",
          isinstance(e, dict) and e.get("token") == "jwt-x", repr(e))
    try:
        import shutil
        shutil.rmtree(td, ignore_errors=True)
    except Exception:
        pass

    # stale record (older than 6h TTL) -> refused, forces re-login
    td, a2, t2, m2 = _temp_env(accounts=[_rec("u2", now - timedelta(hours=7))])
    old = _patch_cache_env(a2, t2, m2)
    try:
        e2 = br_engine.cache_get("u2")
    finally:
        _restore_cache_env(old)
    check("expired accounts.json jwt refused (forces MajorLogin)",
          e2 is None, repr(e2))
    try:
        import shutil
        shutil.rmtree(td, ignore_errors=True)
    except Exception:
        pass

    # group-file copy (no issuance time) -> always re-issued
    teams = {"group_x.json": {
        "clan_id": "c1", "region": "BD", "group_id": "c1",
        "created_at": time.time(),
        "accounts": [{"uid": "u3", "password": "pw", "jwt_token": "g-jwt"}],
    }}
    td, a3, t3, m3 = _temp_env(accounts=[], teams=teams)
    old = _patch_cache_env(a3, t3, m3)
    try:
        e3 = br_engine.cache_get("u3")
    finally:
        _restore_cache_env(old)
    check("group-file jwt copy refused (no trustworthy issuance time)",
          e3 is None, repr(e3))
    try:
        import shutil
        shutil.rmtree(td, ignore_errors=True)
    except Exception:
        pass


def t_legacy_builder_retained():
    check("_build_real_login_fields retained for legacy field tests",
          callable(getattr(br_engine, "_build_real_login_fields", None)))


def t_native_regional_fields_present():
    """Working login config: NO foreign profile fields (FIELD_22
    cross-check rejects them with BR_AUTH_ABNORMAL_GAME_CLIENT)."""
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
    dev = {"screen_width": 2400, "screen_height": 1080,
           "system_software": "Android OS 13 / API-33",
           "processor_details": "ARM64 FP ASIMD AES | 3000 | 8",
           "brand": "Xiaomi", "model": "2201122G"}
    ml, ld = guest_generator.build_login_and_data_payloads(
        "AT", "OID", "4", "1.132.21", "en", "BD",
        client_ip="103.9.9.9", device_id="Google|tid", device_profile=dev)
    cipher = AES.new(guest_generator.Config.AES_KEY,
                     AES.MODE_CBC, guest_generator.Config.AES_IV)
    fields = guest_generator.decode_protobuf_dict(unpad(cipher.decrypt(ml), 16))
    # the accepted payload family: WIFI + original _REAL_CLIENT_PROFILE
    # values (overwriting94/104/105/106 with REGION_PROFILES values
    # triggered BR_AUTH_ABNORMAL_GAME_CLIENT via the FIELD_22 check)
    check("net_type=WIFI (accepted config, not profile Carrier)",
          _fget(fields, "11") == "WIFI", repr(_fget(fields, "11")))
    check("net_type_a=WIFI", _fget(fields, "42") == "WIFI",
          repr(_fget(fields, "42")))
    for k in ("10", "41", "70"):
        check(f"field {k} absent (never part of this builder)",
              _fget(fields, k) is None, repr(_fget(fields, k)))
    check("memory_sig_94 original value kept",
          str(_fget(fields, "94") or "").startswith("KqsHT"),
          repr(_fget(fields, "94"))[:44])
    check("field_104 original25589 kept", _fget(fields, "104") == 25589,
          repr(_fget(fields, "104")))
    check("field_105=1 original", _fget(fields, "105") == 1,
          repr(_fget(fields, "105")))
    check("field_106 original hotfix hash kept",
          "a4332cb1c1a84e51dd77441e4856ed5a"
          in str(_fget(fields, "106") or ""),
          repr(_fget(fields, "106"))[:72])
    check("screen pins intact",
          _fget(fields, "12") == 1666 and _fget(fields, "13") == 750,
          (_fget(fields, "12"), _fget(fields, "13")))


def t_register_cookie_and_version():
    """Historical baseline: no injected cookie, UA/live version intact.

    The effe9fd additions (DataDome cookie, UA 1.132.21) were withdrawn
    in 4e18f3c+: the cookie's premise (flag-at-registration) was never
    proven — fresh accounts reached ACTIVE/login fine with it, and the
    bans surface pre-match at queue level (server-side association)."""
    with open(guest_generator.__file__, "r", encoding="utf-8") as fh:
        src = fh.read()
    check("no injected register cookie (baseline restored)",
          "GEN_SHARED_COOKIE" not in src)
    check("no Cookie header injected into register",
          '"Cookie": GEN_SHARED_COOKIE' not in src)
    check("UA app version = live version (app 1.134.21)",
          "app 1.134.21" in src, f"count={src.count('app 1.134.21')}")
    check("no stale 1.132.21 UA/fallback strings",
          "1.132.21" not in src, f"count={src.count('1.132.21')}")


if __name__ == "__main__":
    t_delegation()
    t_get_payload_passes_device()
    t_generator_builder_pins()
    t_cache_freshness_gate()
    t_legacy_builder_retained()
    t_native_regional_fields_present()
    t_register_cookie_and_version()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
