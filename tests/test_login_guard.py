"""LOGIN-GUARD: MajorLogin must not fire while pre-login NLE upload fails.

Ban evidence (report): all6 "protection bypass" bans occurred at a full
MajorLogin whose pre-login EventLogger upload had failed; cached-token
logins never banned. This test proves the gate: NLE failure -> no
MajorLogin call; NLE success -> MajorLogin proceeds.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine as b  # noqa: E402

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


class _ReachedMajorLogin(Exception):
    """Sentinel: the flow reached send_majorlogin (success path)."""


def _run(nle_result, force_env=None):
    calls = {"majorlogin": 0}

    async def _vc(region):
        return ("rel-1", "cv-1", "https://client.us.freefiremobile.com", "gv", "1.132.21")

    async def _tok(uid, password):
        return ("oid-1", "at-1", "pf-1")

    async def _payload(at, oid, pf, cv, lang_code=None, region=None, uid_hint=None):
        return ({"x": 1}, {"y": 1})

    async def _nle(uid, su, at, region="", force=False, **kw):
        return nle_result

    async def _major(p, rel, su, uid=None):
        calls["majorlogin"] += 1
        return None   # code path: mresp is None -> return None (stops the flow)

    saved = {k: getattr(b, k) for k in (
        "version_config", "get_access_token", "get_payload",
        "network_log_event", "send_majorlogin", "get_device_for_account")}
    old_env = os.environ.get("HAZU_FORCE_LOGIN")
    old_err = b.LAST_LOGIN_ERROR
    b.version_config = _vc
    b.get_access_token = _tok
    b.get_payload = _payload
    b.network_log_event = _nle
    b.send_majorlogin = _major
    b.get_device_for_account = lambda uid: {}
    if force_env is None:
        os.environ.pop("HAZU_FORCE_LOGIN", None)
    else:
        os.environ["HAZU_FORCE_LOGIN"] = force_env
    try:
        res = asyncio.run(b.process_account_uid_pass(
            "guardtestuid", "pw", region_hint="NA", force_fresh=True))
        return res, calls["majorlogin"], b.LAST_LOGIN_ERROR
    finally:
        for k, v in saved.items():
            setattr(b, k, v)
        if old_env is None:
            os.environ.pop("HAZU_FORCE_LOGIN", None)
        else:
            os.environ["HAZU_FORCE_LOGIN"] = old_env
        b.LAST_LOGIN_ERROR = old_err


def test_nle_failure_blocks_majorlogin():
    res, ml_calls, err = _run(nle_result=False)
    check("returns None on NLE failure", res is None)
    check("MajorLogin NEVER called", ml_calls == 0)
    check("LAST_LOGIN_ERROR mentions NLE", "NLE" in (err or ""))


def test_nle_success_allows_majorlogin():
    res, ml_calls, _ = _run(nle_result=True)
    check("MajorLogin called when NLE ok", ml_calls == 1)


def test_breakglass_override():
    res, ml_calls, _ = _run(nle_result=False, force_env="1")
    check("HAZU_FORCE_LOGIN=1 forces MajorLogin despite NLE failure",
          ml_calls == 1)




# ---------------------------------------------------------------------------
# Day-1 (5-day ban review) additions: the SAME gate must hold on every
# fresh-MajorLogin path, not just process_account_uid_pass.
# ---------------------------------------------------------------------------

def _run_token(nle_result, force_env=None):
    calls = {"majorlogin": 0}

    async def _vc():
        return ("rel-1", "cv-1", "https://client.us.freefiremobile.com",
                "gv", "1.132.21")

    async def _payload(at, oid, pf, cv, region=None, uid_hint=None):
        return ({"x": 1}, {"y": 1})

    async def _nle(uid, su, at, region="", force=False, **kw):
        return nle_result

    async def _major(p, rel, su, uid=None):
        calls["majorlogin"] += 1
        return None

    class _Resp:
        def json(self):
            return {"open_id": "oid-1", "platform": 4}

    import requests as _requests
    saved = {k: getattr(b, k) for k in (
        "version_config", "get_payload", "network_log_event",
        "send_majorlogin", "get_device_for_account", "cache_get")}
    old_env = os.environ.get("HAZU_FORCE_LOGIN")
    old_err = b.LAST_LOGIN_ERROR
    old_reqget = _requests.get
    b.version_config = _vc
    b.get_payload = _payload
    b.network_log_event = _nle
    b.send_majorlogin = _major
    b.get_device_for_account = lambda uid: {}
    b.cache_get = lambda k: None
    _requests.get = lambda *a, **k: _Resp()
    if force_env is None:
        os.environ.pop("HAZU_FORCE_LOGIN", None)
    else:
        os.environ["HAZU_FORCE_LOGIN"] = force_env
    try:
        res = asyncio.run(b.process_account_token("tok_test_aaaaaaaa"))
        return res, calls["majorlogin"], b.LAST_LOGIN_ERROR
    finally:
        for k, v in saved.items():
            setattr(b, k, v)
        _requests.get = old_reqget
        if old_env is None:
            os.environ.pop("HAZU_FORCE_LOGIN", None)
        else:
            os.environ["HAZU_FORCE_LOGIN"] = old_env
        b.LAST_LOGIN_ERROR = old_err


def test_token_path_nle_failure_blocks_majorlogin():
    res, ml_calls, err = _run_token(nle_result=False)
    check("token: returns None on NLE failure", res is None)
    check("token: MajorLogin NEVER called", ml_calls == 0)
    check("token: LAST_LOGIN_ERROR mentions NLE", "NLE" in (err or ""))


def test_token_path_nle_success_allows_majorlogin():
    res, ml_calls, _ = _run_token(nle_result=True)
    check("token: MajorLogin called when NLE ok", ml_calls == 1)


def test_token_path_breakglass_override():
    res, ml_calls, _ = _run_token(nle_result=False, force_env="1")
    check("token: HAZU_FORCE_LOGIN=1 forces MajorLogin", ml_calls == 1)


def test_sync_wrapper_passes_result():
    async def _fake(uid, su, jwt, region="", force=False, _client=None,
                    **kw):
        return True
    orig = b.network_log_event
    b.network_log_event = _fake
    try:
        check("network_log_event_sync(True) -> True",
              b.network_log_event_sync("u", "https://x", "j") is True)
    finally:
        b.network_log_event = orig

    async def _fakef(*a, **k):
        return False
    b.network_log_event = _fakef
    try:
        check("network_log_event_sync(False) -> False",
              b.network_log_event_sync("u", "https://x", "j") is False)
    finally:
        b.network_log_event = orig


def test_every_majorlogin_path_has_guard_marker():
    import os as _os
    root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    ge = _open_text(_os.path.join(root, "guest_generator.py"))
    ap = _open_text(_os.path.join(root, "app.py"))
    check("guest_generator: NLE guard before first MajorLogin",
          ge.find("network_log_event_sync") != -1
          and ge.find("network_log_event_sync") < ge.find("# 4. MajorLogin"))
    check("guest_generator: LOGIN-GUARD marker present",
          "LOGIN-GUARD" in ge)
    check("app.py: LOGIN-GUARD before gl_major_login",
          ap.find("[LOGIN-GUARD]") != -1
          and ap.find("[LOGIN-GUARD]") < ap.find(
              "res_json = await gl_major_login"))
    br = _open_text(_os.path.join(root, "br_engine.py"))
    tok = br[br.find("async def process_account_token"):
             br.find("async def run_account_worker")]
    check("br_engine token path: awaited NLE guard inside function",
          "LOGIN-GUARD] token-path" in tok
          and "asyncio.wait_for" in tok)
    check("br_engine token path: no fire-and-forget NLE left",
          "ensure_future(network_log_event" not in tok)


def _open_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    test_nle_failure_blocks_majorlogin()
    test_nle_success_allows_majorlogin()
    test_breakglass_override()
    test_token_path_nle_failure_blocks_majorlogin()
    test_token_path_nle_success_allows_majorlogin()
    test_token_path_breakglass_override()
    test_sync_wrapper_passes_result()
    test_every_majorlogin_path_has_guard_marker()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
