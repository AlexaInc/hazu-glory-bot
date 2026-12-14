#!/usr/bin/env python3
"""Root-cause regression — BR-ranked assignment must be joined as RANKED.

Live evidence (2026-12-13, squad hz1, all four workers):
the found frame carried ``"7":1, "8":2`` — the server ASSIGNED a ranked
match (game_mode=1, match_mode=2) — while build_match_startup_packets
always emitted the CLASSIC join: csoversea match-type byte 1 and the
871-byte join token split at 660 (mid-JWT). The match server therefore
received a classic join preparation for a ranked match, never accepted
the join, and never initialized the players:

    [CS-DIAG] cmds[...] | undecoded 0 | 2001 seq 0 | slot 0 | srv_ack=3
    [LOADING_END] cmd899 x2 retry (still no own-state)   (forever)

Reference contract (FFGuildGloryBot-ref br_engine.nggl_build_match_
startup_packets): "For an assigned ranked match, also signal type 2 in
the legacy compatibility body and use the observed 1060-byte split"
(br_rank_startup.TOKEN_SPLIT=1060, split_br_rank_token = split_token).
The reference caller passes match_mode_id from found-frame field 8.

Pinned here:
  * ranked (match_mode_id=2): type byte 2 + WHOLE token in cmd-447
    (871 <= 1060 -> empty tail in cmd-448)
  * classic (default): byte-identical legacy behaviour (type byte 1,
    split at 660) — existing callers/tests must not change
  * ranked refusals: bad type, game mode !=1, non-printable/oversize token
  * call site passes the found-frame field8 (cs_mm)
"""
import asyncio
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import br_engine as E  # noqa: E402

results = []


def check(name, cond, detail=''):
    results.append((name, bool(cond)))
    print(f"  {'PASS' if cond else 'FAIL'}: {name}"
          + (f" ({detail})" if detail and not cond else ''))


KEY_HEX = '00112233445566778899aabbccddeeff'
MATCH_CODE = '01234'  # five-digit negotiated mask, as in the live found frame
# Representative live join token: the real one was 871 bytes
# (36 + 790 + 43 JWT parts) — keep the same length so both split
# behaviours are exercised exactly as on the wire.
_HEADER = 'eyJhbGciOiJIUzI1NiIsInN2ciOiJIUzI1NiJ9.'
TOKEN = _HEADER + ('p' * (871 - len(_HEADER) - 4)) + '.sig'
assert len(TOKEN) == 871, len(TOKEN)


def build(**kw):
    args = dict(
        token=kw.pop('token', TOKEN),
        udp_key=KEY_HEX,
        match_code=MATCH_CODE,
        account_id=19420330824,
        block_val=2132133956259813383,
        server_ip='43.128.121.149:10017',
        region='BD',
        client_version='1.132.21',
        client_version_code='2019121229',
        access_token='ACCTOK',
        mode_id=1,
        map_id=1,
    )
    args.update(kw)
    return asyncio.run(E.build_match_startup_packets(**args))


def decode(hex_pkt):
    return E._sync_decode_packet(bytes.fromhex(hex_pkt),
                                 bytes.fromhex(KEY_HEX), MATCH_CODE)


def zig(b):
    """String-prefix encoder used by the builder (ssan/zig length)."""
    return E._sync_has_ssan_zig(len(b)) + b


TYPE1_MARKER = (bytes.fromhex('000000010000080000010000000000')
                + bytes((1, 0)) + bytes.fromhex('a8a2d7bebd8d8bdf110200'))
TYPE2_MARKER = (bytes.fromhex('000000010000080000010000000000')
                + bytes((2, 0)) + bytes.fromhex('a8a2d7bebd8d8bdf110200'))


def main():
    # ----1) ranked assignment (found-frame field8=2) -------------------
    th, sh = build(match_mode_id=2)
    d447, d448 = decode(th), decode(sh)
    check('ranked:447 decodes', d447 is not None and d447.get('cmd') == 447,
          str(d447 and d447.get('cmd')))
    check('ranked:448 decodes', d448 is not None and d448.get('cmd') == 448,
          str(d448 and d448.get('cmd')))
    c447 = (d447 or {}).get('content') or b''
    c448 = (d448 or {}).get('content') or b''
    check('ranked: WHOLE token in447 (1060 boundary, no mid-JWT split)',
          c447 == zig(TOKEN.encode()), f'len={len(c447)}')
    check('ranked: token absent from448 (empty tail preserved)',
          TOKEN.encode() not in c448)
    check('ranked: csoversea match-type byte =2 (ranked)',
          TYPE2_MARKER in c448)
    check('ranked: classic type-byte marker absent',
          TYPE1_MARKER not in c448)

    # ----2) classic default stays byte-compatible ----------------------
    thc, shc = build()
    d447c, d448c = decode(thc), decode(shc)
    c447c = (d447c or {}).get('content') or b''
    c448c = (d448c or {}).get('content') or b''
    check('classic:447 head = token[:660] (legacy split)',
          c447c == zig(TOKEN.encode()[:660]), f'len={len(c447c)}')
    check('classic: token tail in448 (legacy split)',
          TOKEN.encode()[660:] in c448c)
    check('classic: csoversea match-type byte =1',
          TYPE1_MARKER in c448c)
    check('classic: type2 marker absent',
          TYPE2_MARKER not in c448c)

    # match_mode_id=1 explicitly == classic
    th1, sh1 = build(match_mode_id=1)
    check('explicit match_mode_id=1 == default classic output',
          (th1, sh1) == (thc, shc))

    # ----3) ranked refusals (reference semantics) ----------------------
    def raises(fn):
        try:
            fn()
            return False
        except ValueError:
            return True

    check('ranked: invalid type rejected (3)',
          raises(lambda: build(match_mode_id=3)))
    check('ranked: bool type rejected',
          raises(lambda: build(match_mode_id=True)))
    check('ranked: game mode !=1 rejected',
          raises(lambda: build(match_mode_id=2, mode_id=15)))
    check('ranked: token with space rejected',
          raises(lambda: build(match_mode_id=2, token='bad token with spaces')))
    check('ranked: token >2120 rejected',
          raises(lambda: build(match_mode_id=2, token='T' * 2121)))
    check('ranked: non-ASCII token rejected',
          raises(lambda: build(match_mode_id=2, token='tökén'.encode('latin1').decode('latin1'))))

    # ----4) call site plumbing ----------------------------------------
    src = (ROOT / 'br_engine.py').read_text(encoding='utf-8')
    check('BR call site passes found-frame field8 (match_mode_id=cs_mm)',
          'match_mode_id=cs_mm' in src)
    check('BR call site passes found-frame game mode / map',
          'cs_gm if isinstance(cs_gm, int)' in src
          and 'cs_map if isinstance(cs_map, int)' in src)

    failed = [n for n, ok in results if not ok]
    print(f"\nbr-rank-join: {len(results) - len(failed)}/{len(results)} PASS")
    if failed:
        print('FAILED:', '; '.join(failed))
        sys.exit(1)


if __name__ == '__main__':
    main()
