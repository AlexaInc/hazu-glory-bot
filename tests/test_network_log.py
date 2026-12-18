#!/usr/bin/env python3
"""Data-upload channel (NetworkLogEvent) — the missing presence signal
behind the2026 'Disabling data upload' bans.

Offline: stubs br_engine.client, asserts URL/headers/body/throttle/
error-tolerance and the login/worker wiring. No network.
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine  # noqa: E402
import guest_generator as _gg  # noqa: E402
# RCA §23: cold-config path does a bounded ver.php fetch — never in tests
_gg.fetch_version_config = lambda *a, **k: None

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


class _Resp:
    def __init__(self, code=200):
        self.status_code = code


class _StubClient:
    def __init__(self, code=200, raise_exc=None):
        self.calls = []
        self.code = code
        self.raise_exc = raise_exc

    async def post(self, url, headers=None, data=None):
        self.calls.append({"url": url, "headers": dict(headers or {}),
                           "data": data})
        if self.raise_exc:
            raise self.raise_exc
        return _Resp(self.code)


def _run(coro):
    return asyncio.run(coro)


def t_send_and_throttle():
    old_client = br_engine.client
    old_last = dict(br_engine._NLE_LAST)
    old_logged = set(br_engine._NLE_LOGGED)
    stub = _StubClient(code=200)
    br_engine.client = stub
    br_engine._NLE_LAST.clear()
    br_engine._NLE_LOGGED.clear()
    try:
        ok = _run(br_engine.network_log_event(
            "8557910196", "https://clientbp.ggblueshark.com/", "JWT.TOK",
            region="BD"))
        check("first call sent + HTTP200 -> True", ok is True)
        check("two POSTs (NetworkLogEvent + LogEvent)",
              len(stub.calls) == 2, len(stub.calls))
        c = stub.calls[0]
        check("URL is dedicated network_log host /NetworkLogEvent "
              "(RCA §23: server_url/loginbp never used; ggblueshark is "
              "NXDOMAIN -> migrated to the live ggpolarbear sibling)",
              c["url"] == "https://bdnetwork.ggpolarbear.com/NetworkLogEvent",
              c["url"])
        check("second path is dedicated /LogEvent",
              stub.calls[1]["url"] ==
              "https://bdnetwork.ggpolarbear.com/LogEvent",
              stub.calls[1]["url"])
        check("Bearer JWT header", c["headers"].get("Authorization")
              == "Bearer JWT.TOK", c["headers"].get("Authorization"))
        check("official default headers (UnityHttpRequest.Start set)",
              c["headers"].get("Content-Type")
              == "application/octet-stream"
              and str(c["headers"].get("User-Agent", "")).startswith(
                  "UnityPlayer/")
              and "X-GA" in c["headers"]
              and "ReleaseVersion" in c["headers"]
              and "X-Unity-Version" not in c["headers"]
              and "X-GA-SV" not in c["headers"],
              (c["headers"].get("Content-Type"),
               c["headers"].get("User-Agent")))
        body = c["data"]
        check("JSON body (edge-accepted schema: event_type str, "
              "event_payload str)",
              isinstance(body, bytes) and body.startswith(b"{")
              and json.loads(body.decode())["event_type"] == "EventType_NONE"
              and isinstance(json.loads(body.decode())["event_payload"],
                             str),
              body[:80] if body is not None else None)
        # second call inside the60s window is throttled
        ok2 = _run(br_engine.network_log_event(
            "8557910196", "https://clientbp.ggblueshark.com/", "JWT.TOK",
            region="BD"))
        check("throttled inside window", ok2 is False
              and len(stub.calls) == 2, len(stub.calls))
        # force bypasses the throttle
        ok3 = _run(br_engine.network_log_event(
            "8557910196", "https://clientbp.ggblueshark.com/", "JWT.TOK",
            region="BD", force=True))
        check("force bypasses throttle", ok3 is True
              and len(stub.calls) == 4, len(stub.calls))
        # missing args -> no request
        _run(br_engine.network_log_event("8557910196", "", "JWT.TOK"))
        _run(br_engine.network_log_event("8557910196",
                                         "https://x/", ""))
        check("missing server_url/jwt -> no request",
              len(stub.calls) == 4, len(stub.calls))
    finally:
        br_engine.client = old_client
        br_engine._NLE_LAST.clear()
        br_engine._NLE_LAST.update(old_last)
        br_engine._NLE_LOGGED.clear()
        br_engine._NLE_LOGGED.update(old_logged)


def t_error_tolerance():
    old_client = br_engine.client
    old_last = dict(br_engine._NLE_LAST)
    old_logged = set(br_engine._NLE_LOGGED)
    try:
        stub = _StubClient(code=500)
        br_engine.client = stub
        br_engine._NLE_LAST.clear()
        br_engine._NLE_LOGGED.clear()
        ok = _run(br_engine.network_log_event(
            "u1", "https://h/", "j", force=True))
        check("HTTP500 tolerated (returns False, no raise)", ok is False)

        stub2 = _StubClient(raise_exc=RuntimeError("boom"))
        br_engine.client = stub2
        br_engine._NLE_LAST.clear()
        ok2 = _run(br_engine.network_log_event(
            "u2", "https://h/", "j", force=True))
        check("network exception tolerated (returns False, no raise)",
              ok2 is False)
    finally:
        br_engine.client = old_client
        br_engine._NLE_LAST.clear()
        br_engine._NLE_LAST.update(old_last)
        br_engine._NLE_LOGGED.clear()
        br_engine._NLE_LOGGED.update(old_logged)


def t_dual_target_sg():
    """SG sessions use ONLY the dedicated sgnetwork host x both paths
    (RCA §23: official URL = config NetworkLogServerAddr; server_url
    cluster candidates removed after live loginbp/cluster 404s)."""
    old_client = br_engine.client
    old_last = dict(br_engine._NLE_LAST)
    old_logged = set(br_engine._NLE_LOGGED)
    stub = _StubClient(code=404)
    br_engine.client = stub
    br_engine._NLE_LAST.clear()
    br_engine._NLE_LOGGED.clear()
    try:
        ok = _run(br_engine.network_log_event(
            "u9", "https://clientbp.ggblueshark.com/", "JWT",
            region="SG", force=True))
        urls = [c["url"] for c in stub.calls]
        check("one host x two paths (server_url ignored)",
              len(urls) == 2, urls)
        check("dedicated sgnetwork host (both paths; ggblueshark NXDOMAIN "
              "migrated to ggpolarbear)",
              urls == ["https://sgnetwork.ggpolarbear.com/NetworkLogEvent",
                       "https://sgnetwork.ggpolarbear.com/LogEvent"],
              urls)
        check("cluster/loginbp never contacted",
              all("clientbp" not in u and "loginbp" not in u for u in urls),
              urls)
        check("all-404 -> False (no raise)", ok is False)
        # config side-channel overrides the pattern when present
        import guest_generator as _gg
        _gg._EXTRA_CONFIG["SG"] = {
            "network_log_server": "https://custom.example.net/"}
        br_engine._NLE_LAST.clear()
        _run(br_engine.network_log_event(
            "u9", "https://clientbp.ggblueshark.com/", "JWT",
            region="SG", force=True))
        urls2 = [c["url"] for c in stub.calls][2:]
        check("config network_log_server wins",
              urls2 and urls2[0] ==
              "https://custom.example.net/NetworkLogEvent", urls2[:1])
        _gg._EXTRA_CONFIG.pop("SG", None)
    finally:
        br_engine.client = old_client
        br_engine._NLE_LAST.clear()
        br_engine._NLE_LAST.update(old_last)
        br_engine._NLE_LOGGED.clear()
        br_engine._NLE_LOGGED.update(old_logged)


def t_wiring():
    src_path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "br_engine.py")
    with open(src_path, "r", encoding="utf-8") as f:
        src = f.read()
    check("login path registers live session",
          "_LIVE_SESSIONS[str(uid)] = {" in src)
    check("login path fires an immediate NetworkLogEvent",
          "uid, eff_srv_url, mresp.token," in src
          and "force=True" in src)
    check("worker iterates live sessions",
          "async def network_log_worker" in src
          and "for uid, s in list(_LIVE_SESSIONS.items())" in src)
    app_path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "app.py")
    with open(app_path, "r", encoding="utf-8") as f:
        app_src = f.read()
    check("app main starts the network-log worker",
          "asyncio.create_task(br_engine.network_log_worker())" in app_src)


if __name__ == "__main__":
    t_send_and_throttle()
    t_error_tolerance()
    t_dual_target_sg()
    t_wiring()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
