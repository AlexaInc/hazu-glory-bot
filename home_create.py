#!/usr/bin/env python3
"""Home-network account creator (run on YOUR machine, not a datacenter).

Creates ONE Free Fire guest account from a residential IP, prints the record
as JSON, and watches the ban fuse for ~6 minutes (support checker, no logins).

Usage:
    python3 home_create.py            # region BD (the proven stack —
                                      # third-party script defaults BD too)
    HOME_REGION=NA python3 home_create.py   # override

Output: one JSON line to stdout + appended to home_accounts.json
(send that file/paste the JSON back so the record can join the pool).
"""
import json
import os
import socket
import ssl
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from guest_generator import AccountGenerator  # noqa: E402
except ModuleNotFoundError as exc:
    print(f"missing dependency: {exc.name}\n"
          "run:  pip install -r requirements.txt\n"
          "then rerun:  python home_create.py", flush=True)
    raise SystemExit(4)

REGION = os.environ.get("HOME_REGION", "BD")

HDR = {
    "X-Requested-With": "B6FksShzIgjfrYImLpTsadjS86sddhFH",
    "User-Agent": ("Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 "
                   "Chrome/120.0 Mobile Safari/537.36"),
    "Referer": "https://ff.garena.com/en/support",
}


def check(game_id: str) -> str:
    """Ban check by IN-GAME id (login uid gives wrong answers - see ref §27.10)."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    url = f"https://ff.garena.com/api/antihack/check_banned?lang=en&uid={game_id}"
    req = urllib.request.Request(url, headers=HDR)
    with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
        data = json.loads(resp.read())
    if data.get("status") != "success":
        return f"ERR:{data.get('msg')}"
    return "BANNED" if data["data"].get("is_banned") == 1 else "FREE"


def main() -> int:
    print(f"creating1 account (region={REGION}) from {socket.gethostname()} ...",
          flush=True)
    batch = AccountGenerator.generate_batch(
        count=1, region=REGION, prefix="",
        active_mode=True, player_env="mobile",
        callback=lambda m: print("   ", m, flush=True),
    )
    if not batch:
        print("CREATE FAILED (paste this whole output)", flush=True)
        return 2
    acc = batch[0]
    game_id = str(acc.get("account_id") or "")
    record = {
        "uid": acc.get("uid"),
        "account_id": game_id,
        "name": acc.get("name"),
        "region": acc.get("region"),
        "password": acc.get("password"),
        "t0": check(game_id),
    }
    print("RECORD " + json.dumps(record), flush=True)
    with open("home_accounts.json", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")

    # Watch the fuse: poll every20s for ~6 min (no logins, checker only).
    t0 = time.time()
    last = None
    while time.time() - t0 < 360:
        state = check(game_id)
        if state != last:
            print(f"  [{int(time.time() - t0):>3}s] {state}", flush=True)
            last = state
        if state == "BANNED":
            print(f"VERDICT: BANNED at {int(time.time() - t0)}s", flush=True)
            return 3
        time.sleep(20)
    print("VERDICT: STILL FREE after360s - account usable", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
