"""cmd899 RUDP_C2S_LOADING_END — offline frame-build checks (no network).

The match-start signal the client sends after loading (REF/ZX audit:
sent at match startup, on inbound cmd130 and on inbound JOIN_MATCH).
Empty body is the ZX-audit guess (phone-unproven) — same as REF.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine as b  # noqa: E402

KEY = bytes.fromhex("68b7b1b0862b8576d4a26fb7fdd887dd")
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


def t_builds_on_nr_layouts():
    # nr layouts never contain field 2 (oid), so oid=None is safe —
    # exactly what play_game passes (nr_mask_s from _sync_layouts_from_mask).
    for lay in ("0143", "0134", "014"):
        pkt = b._sync_build_packet(104, lay, 0, 899, None, 1, b"", KEY)
        check(f"layout {lay} builds", isinstance(pkt, (bytes, bytearray)))
        check(f"layout {lay} msg_key=104 (0x68)", pkt[0] == 104)
        check(f"layout {lay} non-trivial length", len(pkt) >= 10)


def t_empty_body_smaller_than_payload():
    a = b._sync_build_packet(104, "0143", 0, 899, None, 1, b"", KEY)
    c = b._sync_build_packet(104, "0143", 0, 899, None, 1, b"\x01\x02", KEY)
    # PKCS7 pads both to one16-byte TEA block -> equal frame length,
    # but the ciphertext must differ with the plaintext.
    check("both bodies -> one padded block (equal length)", len(a) == len(c))
    check("different plaintext -> different ciphertext", a != c)


def t_deterministic():
    a = b._sync_build_packet(104, "0143", 0, 899, None, 1, b"", KEY)
    c = b._sync_build_packet(104, "0143", 0, 899, None, 1, b"", KEY)
    check("deterministic under fixed key (TEA-CBC, no IV)", a == c)


def t_reference_pair_frames():
    # autoshow-style pair: msg_key 0x60, full ru layout (01432),
    # so=2, flags=1, oid=2 and oid=8, empty body.
    ru = "01432"
    a = b._sync_build_packet(0x60, ru, 2, 899, 2, 1, b"", KEY)
    c = b._sync_build_packet(0x60, ru, 2, 899, 8, 1, b"", KEY)
    check("oid2 frame builds", isinstance(a, (bytes, bytearray)) and len(a) >= 10)
    check("msg_key=0x60", a[0] == 0x60 and c[0] == 0x60)
    check("oid2 != oid8 (different header)", a != c)
    check("deterministic", a == b._sync_build_packet(0x60, ru, 2, 899, 2, 1, b"", KEY))


def t_call_sites_present():
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "br_engine.py"), encoding="utf-8").read()
    check("helper defined", "def _send_loading_end(point):" in src)
    check("pair helper defined", "def _send_loading_end_pair():" in src)
    check("startup hook", "_send_loading_end('startup')" in src)
    check("cmd130 hook", "_send_loading_end('cmd130')" in src)
    check("JOIN_MATCH hook", "_send_loading_end('join_match')" in src)
    check("cmd899 pair oids", "for _oid in (2, 8):" in src)
    check("cmd899 msg_key 0x60", "_sync_build_packet(0x60, _ru_s, 2, 899, _oid, 1, b''" in src)
    check("retry loop present", "def _loading_end_retry_loop():" in src)
    check("retry started at startup", "_loading_end_retry_loop()))" in src)


if __name__ == "__main__":
    t_builds_on_nr_layouts()
    t_empty_body_smaller_than_payload()
    t_deterministic()
    t_reference_pair_frames()
    t_call_sites_present()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
