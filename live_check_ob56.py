#!/usr/bin/env python3
"""Single live end-to-end check — explicit user override of constraint (7)
for exactly ONE fresh registration/login run (2026-12-17).

Scope: the HTTP pipeline only — MajorRegister -> guest token:grant ->
NLE pre-login guard -> MajorLogin -> GetLoginData -> newbie handshakes.
NO TCP init probe (the Garena-side {4:2} init wall is a separate,
isolated blocker and each attempt burns account strikes).

Prints no secrets: only lengths/booleans for jwt/aes material.
"""
import os
import sys
import time

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guest_generator as G  # noqa: E402


def main() -> int:
    t0 = time.time()
    try:
        # callback=print surfaces every [WARN]/[FAIL]/[LOGIN-GUARD] line —
        # silent runs made the 2026-12-18 origin outage undiagnosable.
        rec = G.AccountGenerator.create_one(region="BD", active_mode=True,
                                            callback=print)
    except Exception as e:  # noqa: BLE001 — report, never retry
        print("LIVE-CHECK EXCEPTION:", type(e).__name__, str(e)[:300])
        return 2

    if not rec:
        print("LIVE-CHECK FAILED: create_one returned None")
        return 1

    jwt = str(rec.get("jwt_token") or "")
    ak = str(rec.get("aes_ak") or "")
    print("LIVE-CHECK OK")
    print("uid:", rec.get("uid"))
    print("name:", rec.get("name"))
    print("region:", rec.get("region"))
    print("status:", rec.get("status"))
    print("activation:", rec.get("activation"), "activated:", rec.get("activated"))
    print("level:", rec.get("level"), "exp:", rec.get("exp"))
    print("server_url:", rec.get("server_url"))
    print("jwt present:", bool(jwt), "len:", len(jwt))
    print("aes_ak 32hex:", len(ak) == 32)
    print("iv_i present:", bool(rec.get("iv_i")))
    print("server_time present:", bool(rec.get("server_time")))
    print("account_id present:", bool(rec.get("account_id")))
    print("elapsed_s:", round(time.time() - t0, 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
