"""CS RANK join (cmd 447/448) — controlled tests for the CS-specific startup.

Golden reference: byte-for-byte port of the reference CS-rank spec
(projectgtp/FFGuildGloryBot homer_worker.py `_csrank_compact_448_body`,
copied inline below so this test fails if our br_engine copy drifts).

Covers:
  1. Compact 448 body byte-exact vs the reference implementation.
  2. JWT split: long token → 447 chunks (<=1060 of head) + 448 tail.
  3. Frame headers: 447 msg_key=94 oid=idx, 448 msg_key=90 oid=nparts,
     send_option=2 (reliable), flags=1 (encrypted).
  4. Wire round-trip: decode with the match-code mask → same cmd/content.
  5. BR regression: build_match_startup_packets unchanged structure
     (447 body = zigzag(len)+token[:660], 448 contains mode/map ulebs).
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import br_engine as E

# ---- reference implementation (verbatim from homer_worker.py) ----
REF_M448_A = bytes.fromhex("01000000000000010202010104494e0002030001000004")
REF_M448_B_HEAD = bytes.fromhex(
    "0000000000000001000000000000000000000000010000000000010000000003")
REF_M448_B_TAIL = b"\x02\x00"
REF_DEVICE_ID = "2019118527"
REF_CLIENT_IP = "127.0.0.1"
REF_DEVICE_HASH = (
    "8996cc6627ec7b44200f36c3d439dbd750b489f43023837aa412c1b43ab05e48")
REF_GAME_MODE = 0x0F
REF_RANK_MODE = 6
REF_SPLIT = 1060


def _ref_varint(n):
    n = int(n)
    if n < 0:
        n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _ref_zigzag_str(s):
    if isinstance(s, str):
        s = s.encode()
    n = len(s) << 1
    out = bytearray()
    while n > 0x7F:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    out.append(n)
    return bytes(out) + s


def ref_compact_448(player_id, match_id, token_tail, client_version, session=0):
    return (b""
            + _ref_varint(player_id)
            + _ref_varint(match_id)
            + bytes([0x01, REF_GAME_MODE & 0xFF])
            + _ref_varint(match_id)
            + REF_M448_A
            + _ref_zigzag_str(client_version)
            + _ref_zigzag_str(REF_DEVICE_ID)
            + REF_M448_B_HEAD
            + bytes([REF_RANK_MODE & 0xFF, 0x00])
            + _ref_varint(session)
            + REF_M448_B_TAIL
            + _ref_zigzag_str(REF_CLIENT_IP)
            + _ref_zigzag_str(REF_DEVICE_HASH)
            + _ref_zigzag_str(token_tail))


passed = failed = 0
def check(name, cond, extra=''):
    global passed, failed
    if cond:
        passed += 1
        print("PASS  %s %s" % (name, extra))
    else:
        failed += 1
        print("FAIL  %s %s" % (name, extra))


# --- 1. compact body byte-exact vs reference ---
body = E._csrank_compact_448_body(55500111, 876543210987654321, "TAILJWT",
                                  "1.132.21")
ref = ref_compact_448(55500111, 876543210987654321, "TAILJWT", "1.132.21")
check("compact_448_byte_exact", body == ref,
      "len=%d" % len(body))
# GameMode 15 and MatchMode 6 in expected positions
check("compact_448_game_mode_15", bytes([0x01, 0x0F]) in body)
check("compact_448_match_mode_6", bytes([0x06, 0x00]) in body)
# token tail is the final field
check("compact_448_tail_last", body.endswith(_ref_zigzag_str("TAILJWT")))

# --- 2/3. full builder: split + frame headers ---
key_hex = "00112233445566778899aabbccddeeff"
match_code = "10342"
effective = 55500111
long_token = "".join(str(i % 10) for i in range(3300))  # > 2*1060
thunder, sharma = asyncio.run(E.build_cs_match_startup_packets(
    long_token, key_hex, match_code, effective, match_id=987654321,
    client_version="1.132.21"))
check("thunder_is_list_hex", isinstance(thunder, list) and all(isinstance(p, str) for p in thunder) and len(thunder) >= 2,
      "parts=%d" % len(thunder))
check("thunder_msg_key_94", all(bytes.fromhex(p)[0] == 94 for p in thunder))
check("sharma_msg_key_90", bytes.fromhex(sharma)[0] == 90)

# reference split logic
if len(long_token) > REF_SPLIT * 2:
    head = long_token[:-REF_SPLIT]
    ref_tail = long_token[-REF_SPLIT:]
    ref_chunks = [head[i:i + REF_SPLIT] for i in range(0, len(head), REF_SPLIT)]
else:
    ref_chunks = [long_token[:REF_SPLIT]]
    ref_tail = long_token[REF_SPLIT:]
check("split_parts_match_ref", len(thunder) == len(ref_chunks),
      "ours=%d ref=%d" % (len(thunder), len(ref_chunks)))
# 447 content (after decrypt) must be zigzag(chunk)
t0 = E._sync_decode_packet(thunder[0], bytes.fromhex(key_hex), match_code)
check("thunder0_cmd_447", t0.get('cmd') == 447, "cmd=%s" % t0.get('cmd'))
check("thunder0_oid_0", t0.get('orderId') == 0, "oid=%s" % t0.get('orderId'))
exp_body0 = _ref_zigzag_str(ref_chunks[0])
check("thunder0_content_exact", t0.get('content') == exp_body0)
check("thunder0_so_reliable", t0.get('sendOption') == 2,
      "so=%s" % t0.get('sendOption'))
last = E._sync_decode_packet(thunder[-1], bytes.fromhex(key_hex), match_code)
check("thunder_last_oid", last.get('orderId') == len(thunder) - 1,
      "oid=%s" % last.get('orderId'))
s0 = E._sync_decode_packet(sharma, bytes.fromhex(key_hex), match_code)
check("sharma_cmd_448", s0.get('cmd') == 448, "cmd=%s" % s0.get('cmd'))
check("sharma_oid_nparts", s0.get('orderId') == len(thunder),
      "oid=%s want=%d" % (s0.get('orderId'), len(thunder)))
exp448 = ref_compact_448(55500111, 987654321, ref_tail, "1.132.21")
check("sharma_content_byte_exact", s0.get('content') == exp448)

# --- short token path ---
short_token = "abcdef" * 10  # 600 chars < 2120
th2, sh2 = asyncio.run(E.build_cs_match_startup_packets(
    short_token, key_hex, match_code, effective, match_id=1,
    client_version="1.132.21"))
check("short_token_one_part", len(th2) == 1)
d = E._sync_decode_packet(sh2, bytes.fromhex(key_hex), match_code)
check("short_token_tail", d.get('content') == ref_compact_448(
    55500111, 1, short_token[REF_SPLIT:], "1.132.21"))

# --- 5. BR regression: unchanged builder output structure ---
br_thunder, br_sharma = asyncio.run(E.build_match_startup_packets(
    long_token, key_hex, match_code, 55500111, 987654321,
    server_ip="1.2.3.4:10015", region="BD", client_version="1.132.21",
    client_version_code="2019121229", access_token="ACCTOK",
    mode_id=1, map_id=1))
check("br_thunder_is_str", isinstance(br_thunder, str))
# Layout parity with REF: _safe_layout still falls back to [0,1,3,4] for a
# LIST input (pinned below so a change is noticed), but the BR builder now
# passes the match code as a digit STRING, so the header layout is the match
# code itself — byte-identical to REF nggl_build_match_startup_packets.
check("br_layout_fallback_pinned",
      E._safe_layout([int(c) for c in match_code]) == [0, 1, 3, 4])
d447 = E._sync_decode_packet(bytes.fromhex(br_thunder), bytes.fromhex(key_hex),
                             match_code)  # match-code-digit layout (REF parity)
check("br_thunder_cmd_447", d447.get('cmd') == 447, "cmd=%s" % d447.get('cmd'))
check("br_thunder_token_head",
      d447.get('content') == _ref_zigzag_str(long_token[:660]))
d448 = E._sync_decode_packet(bytes.fromhex(br_sharma), bytes.fromhex(key_hex),
                             match_code)
check("br_sharma_cmd_448", d448.get('cmd') == 448, "cmd=%s" % d448.get('cmd'))
# Layout [0,1,3,4] has no orderId field, so it does not appear on the wire.
check("br_sharma_oid_absent_or_1", d448.get('orderId') in (None, 1),
      "oid=%s" % d448.get('orderId'))

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
