#!/usr/bin/env python3
"""Offline checks for the UDP match-auth datagram (cmd0x65).

Ported from REF skilluse.build_auth_datagram and sent before HELLO at
match connect (br_engine.play_game) — the packet skipped during the CS
port as "unobtainable". Structural + round-trip checks only; no network.
"""
import inspect
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Crypto.Cipher import AES  # noqa: E402

import br_engine as br  # noqa: E402

PASSED = 0
FAILED = 0


def check(name, cond, extra=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  ok  {name}")
    else:
        FAILED += 1
        print(f" FAIL {name} {extra}")


def main():
    # --- constants -------------------------------------------------------
    check("AUTH_CMD == 0x65", br.AUTH_CMD == 0x65, f"got {br.AUTH_CMD!r}")
    check("AUTH_AES_KEY is 16 bytes", len(br.AUTH_AES_KEY) == 16)
    check("AUTH_AES_IV is 16 bytes", len(br.AUTH_AES_IV) == 16)
    check(
        "REF .env zero key/IV",
        br.AUTH_AES_KEY == bytes(16) and br.AUTH_AES_IV == bytes(16),
    )

    # --- builder structure ----------------------------------------------
    jwt = "eyJhbGciOiJIUzI1NiJ9.abc123.signature-part"
    aid = 8554281632
    ts = 1796000000
    pkt = br.build_match_auth_datagram(jwt, aid, region="SG", ts=ts)
    check("header is plaintext cmd+region", pkt[0] == 0x65, f"byte0={pkt[0]:#x}")
    check("SG region byte == 0x15", pkt[1] == 0x15, f"byte1={pkt[1]:#x}")
    check("SG-only: BD input byte == 0x15",
          br.build_match_auth_datagram(jwt, aid, "BD", ts)[1] == 0x15)
    check("SG-only: IND input byte == 0x15",
          br.build_match_auth_datagram(jwt, aid, "IND", ts)[1] == 0x15)
    check("account_id big-endian u64 at [2:10]",
          struct.unpack(">Q", pkt[2:10])[0] == aid,
          f"got {struct.unpack('>Q', pkt[2:10])[0]}")
    check("timestamp big-endian u32 at [10:14]",
          struct.unpack(">I", pkt[10:14])[0] == ts)
    ct_len = struct.unpack(">i", pkt[14:18])[0]
    check("length prefix matches ciphertext", ct_len == len(pkt) - 18)
    check("ciphertext is AES-block multiple", (len(pkt) - 18) % 16 == 0)

    # --- round-trip decrypt (zero key/IV, PKCS7) -------------------------
    ct = pkt[18:]
    pt = AES.new(br.AUTH_AES_KEY, AES.MODE_CBC, br.AUTH_AES_IV).decrypt(ct)
    pad = pt[-1]
    check("PKCS7 pad in range1..16", 1 <= pad <= 16, f"pad={pad}")
    check("PKCS7 padding consistent", pt[-pad:] == bytes([pad]) * pad)
    check("plaintext recovers JWT",
          pt[:-pad] == jwt.encode("utf-8"),
          f"got {pt[:-pad]!r}")

    # --- input variants ---------------------------------------------------
    pkt_bytes = br.build_match_auth_datagram(jwt.encode("utf-8"), aid, "SG", ts)
    check("bytes token == str token", pkt_bytes == pkt)
    pkt_now = br.build_match_auth_datagram(jwt, aid, "SG")
    check("default ts = now (±5s)",
          abs(struct.unpack(">I", pkt_now[10:14])[0] - time.time()) <= 5)

    # --- wiring -----------------------------------------------------------
    sig = inspect.signature(br.play_game)
    check("play_game accepts auth_token", "auth_token" in sig.parameters)
    check("auth_token defaults to None",
          sig.parameters["auth_token"].default is None)
    src = open(br.__file__, encoding="utf-8").read()
    check("play_game call passes auth_token=token",
          "auth_token=token)" in src or "auth_token=token," in src)
    check("send site present (before hello)",
          "build_match_auth_datagram(auth_token, account_id, player_region)"
          in src)

    print(f"\nRESULT: {PASSED}/{PASSED + FAILED} match-auth checks passed"
          + ("   ✅ ALL GREEN" if FAILED == 0 else f"   ❌ {FAILED} FAILED"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
