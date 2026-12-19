#!/usr/bin/env python3
"""One-shot: create4 fresh SG accounts (SG-only policy) and merge them
into accounts.json for the test flow. Prints uid/name/status ONLY —
never passwords."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guest_generator import AccountGenerator  # noqa: E402


def cb(msg):
    print(msg, flush=True)


def main():
    res = AccountGenerator.generate_batch(
        count=4, region="SG", prefix="HZU", callback=cb)
    if not res:
        print("RESULT: 0 accounts created", flush=True)
        return 1
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "accounts.json")
    with open(path, encoding="utf-8") as fh:
        pool = json.load(fh)
    if not isinstance(pool, list):
        pool = pool.get("accounts", [])
    have = {str(r.get("uid")) for r in pool}
    added = 0
    for rec in res:
        uid = str(rec.get("uid"))
        if uid in have:
            continue
        rec["region"] = str(rec.get("region") or "SG").upper()
        pool.append(rec)
        added += 1
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(pool, fh, indent=2, ensure_ascii=False)
    sg = [r for r in pool if str(r.get("region", "")).upper() == "SG"]
    print(f"RESULT: created={len(res)} merged={added} "
          f"sg_in_pool={len(sg)} total={len(pool)}", flush=True)
    for r in res:
        print(f"  SG-ACCOUNT uid={r.get('uid')} name={r.get('name')} "
              f"status={r.get('status')} region={r.get('region')}",
              flush=True)
    return 0 if len(res) >= 4 else 2


if __name__ == "__main__":
    sys.exit(main())
