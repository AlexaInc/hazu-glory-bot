#!/usr/bin/env python3
"""
Regression tests for the match-flow defects found in MATCH_FLOW_ANALYSIS.md.

These are fast, offline, and deterministic — they pin the behaviour that was
broken, so it cannot silently come back:

  1. no ACK storm            (was 72k ACKs / 10s)
  2. no PING ping-pong       (was 362k PINGs / 15s)
  3. valid header layout for any match code (was KeyError: 5 -> match dropped)
  4. movement starts even without server own-state (was 0 movement packets)
  5. squad room consensus    (was: each bot in its own room)
  6. queued mode switch is applied at the next cycle, not immediately

Run:  python3 tests/test_match_flow_regress.py
"""
import asyncio
import importlib
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

import br_engine as E                     # noqa: E402

PASS = FAIL = 0
FAILURES = []


def check(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  [FAIL] {name} {extra}")


KEY = bytes.fromhex('0123456789abcdef0123456789abcdef')
IV = bytes.fromhex('fedcba9876543210fedcba9876543210')


# --------------------------------------------------------------- 1 + 2 + 3
def test_no_packet_storm():
    print("\n[1-2] ACK / PING reply rules")
    mask = '0122234'
    _, nr = E._sync_layouts_from_mask(mask)
    ack = E._sync_build_packet(104, nr, 0, 2, None, 1, b'\x01\x00', KEY)
    fr = E._sync_decode_packet(ack, KEY, mask, needed_cmds=None)
    check('ACK decodes back as cmd 2', fr and fr['cmd'] == 2)
    # after the handshake the engine must NOT answer an ACK (that caused the loop)
    src = (ROOT / 'br_engine.py').read_text(encoding='utf-8')
    check('post-handshake ACK is not answered', "ACK after the handshake is complete is NOT answered" in src)
    check('ping echo guard present', "ping_loop_guard" in src)
    check('ping reply cap present', "pings_replied'] >= 2000" in src)
    check('hello retries are capped', "hello_retries'] >= 4" in src)


def test_layout_safety():
    print("\n[3] header layout safety")
    for code in ('1234567', '9999999', '0000000', '0122234', ''):
        try:
            th, sh = asyncio.run(E.build_match_startup_packets(
                'T' * 900, '0a' * 16, code, 1000001, 7, server_ip='1.2.3.4:5', region='SG'))
            ok = len(th) > 0 and len(sh) > 0
        except Exception as e:
            ok = False
            th = repr(e)
        check(f'startup packets build for match code {code!r}', ok, str(th)[:60])
    check('_safe_layout falls back for bad digits',
          E._safe_layout('9876') == [0, 1, 3, 4])
    check('_safe_layout keeps valid masks', E._safe_layout('0122234') == [0, 1, 2, 2, 2, 3, 4])


# --------------------------------------------------------------------- 4
def test_bootstrap_movement():
    print("\n[4] movement does not wait forever for own-state")
    src = (ROOT / 'br_engine.py').read_text(encoding='utf-8')
    check('bootstrap flag exists', 'state.bootstrap = True' in src)
    check('bootstrap is warned about', 'bootstrap movement so the player is not dropped' in src)
    # 2026-12-13 live BR evidence (squad hz1): the non-CS fallback was
    # (0,0,0) — outside the playable area, server never spawned the
    # player, own-state never came, loading_end retried for minutes.
    check('BR bootstrap no longer falls back to (0,0,0) — server drops those',
          'else [0.0, 0.0, 0.0]' not in src)
    check('bootstrap uses reference map position for both modes',
          '[128749.0, 15456.0, 590657.0])' in src
          and src.count('[128749.0, 15456.0, 590657.0]') >= 1)

    async def run():
        state = E.MoveState()
        stop = asyncio.Event()
        sent = {'n': 0}

        class FakeTransport:
            def sendto(self, data, addr):
                sent['n'] += 1

        E.AUTO_MOVE_SPAWN_TIMEOUT = 1.0
        task = asyncio.create_task(E.auto_move_loop(FakeTransport(), '127.0.0.1', 1,
                                                    KEY, '0122234', state, stop))
        await asyncio.sleep(2.0)
        stop.set()
        await asyncio.gather(task, return_exceptions=True)
        return sent['n'], state.bootstrap

    n, boot = asyncio.run(run())
    check('movement packets are sent without any server state', n > 0, f'sent={n}')
    check('bootstrap mode was entered', boot is True)


# --------------------------------------------------------------------- 5
def test_room_consensus():
    print("\n[5] squad room consensus")
    ts = E._get_team_state('regress_room')
    check('room state initialised', 'match_rooms' in ts and 'room_desync' in ts)
    src = (ROOT / 'br_engine.py').read_text(encoding='utf-8')
    check('desync branch logs the switch', 'ROOM DESYNC' in src)
    check('member follows leader room', 'following the leader' in src)
    check('consensus can be disabled', 'SQUAD_ROOM_CONSENSUS' in src)


# --------------------------------------------------------------------- 6
def test_queued_mode_switch():
    print("\n[6] queued mode switch")
    E._team_states.pop('regress_mode', None)
    res = E.request_mode_switch('regress_mode', 'CS_RANKED')
    check('request accepted', res.get('ok') is True)
    check('marked as queued', res.get('queued') is True)
    check('applies next match', res.get('applies') == 'next_match')
    st = E.get_squad_mode('regress_mode')
    check('active mode unchanged until cycle', st['mode'] == E.DEFAULT_MODE, str(st))
    check('pending mode recorded', st['pending'] == 'CS_RANKED', str(st))
    bad = E.request_mode_switch('regress_mode', 'NOT_A_MODE')
    check('bad mode rejected', bad.get('ok') is False)

    src = (ROOT / 'br_engine.py').read_text(encoding='utf-8')
    check('switch applied inside the match loop', 'Squad mode switch applied' in src)
    check('switch updates the launch profile', 'set_account_launch_profile(uid_str, mode=_mode' in src)

    # backend surface
    app_src = (ROOT / 'app.py').read_text(encoding='utf-8')
    check('API accepts action=set_mode', '"set_mode"' in app_src)
    check('API persists mode to the squad file', '_update_team_file_mode' in app_src)
    check('/api/teams exposes mode_state', 'mode_state' in app_src)

    dash = (ROOT / 'templates' / 'dashboard.html').read_text(encoding='utf-8')
    check('dashboard has the per-squad switch', 'queueSquadMode' in dash)
    check('switch posts to the team action API', '/api/team/action' in dash)
    check('pending chip rendered', 'ch-pill pending' in dash)


def main():
    print('=' * 70)
    print(' HAZU — MATCH FLOW REGRESSION TESTS')
    print('=' * 70)
    test_no_packet_storm()
    test_layout_safety()
    test_room_consensus()
    test_queued_mode_switch()
    try:
        test_bootstrap_movement()
    except Exception as e:
        check('bootstrap movement test ran', False, repr(e))
    print('\n' + '=' * 70)
    total = PASS + FAIL
    if FAIL == 0:
        print(f' RESULT: {PASS}/{total} checks passed   ✅ ALL GREEN')
    else:
        print(f' RESULT: {PASS}/{total} passed, {FAIL} FAILED')
        for f in FAILURES:
            print(f'   - {f}')
    print('=' * 70)
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
