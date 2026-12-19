#!/usr/bin/env python3
"""
Offline harness: drive the REAL br_engine match flow against mock Garena servers.

Produces an analysis report of what actually happens to a 4-bot squad:
  * do all 4 bots create/join one team?
  * when matchmaking succeeds, does each bot get its own match, or do they
    share one room?  (this is the "1 player in Bermuda, rest stay in team" bug)
  * does the queued mode switch land on the correct boundary?

Run:  python3 tests/harness_match_flow.py [scenario]
      scenarios: all | leader-only | mode-switch
"""
import asyncio
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

import br_engine as E
import os
SOLO = os.environ.get('SOLO', '1') == '1'                       # noqa: E402
from mock_garena import MockGarena          # noqa: E402

KEY = bytes.fromhex('0123456789abcdef0123456789abcdef')
IV = bytes.fromhex('fedcba9876543210fedcba9876543210')

# keep the harness fast but realistic
E.TEAM_MODE = not SOLO        # solo run isolates gateway/UDP; SOLO=0 exercises the squad
E.MATCH_SEARCH_TIMEOUT = 12.0
E.MATCH_WATCHDOG_CHECK = 2.0
E.TEAM_INVITE_MAX_TIME = 5.0
E.TEAM_FINAL_WAIT = 0.1
E.TEAM_READY_DELAY = 0.1
E.MAX_SEARCH_ATTEMPTS = 3
E.MATCH_IDLE_TIMEOUT = 8.0
E.MAX_MATCH_DURATION = 30


def make_account(uid: int, region='SG'):
    return {
        'account_id': uid, 'auth_uid': str(uid), 'token': 'T' * 900,
        'server_time': 1234567890, 'aes_ak': KEY, 'iv_i': IV,
        'region': region, 'client_version': '1.132.21',
        'functional_addrs': '__MOCK__', 'access_token': 'ACC_TOKEN',
        'uid': str(uid), 'level': 2,
    }


async def start_bot(uid: int, addrs: str, group_id: str, mode='BR_RANKED'):
    ad = make_account(uid)
    ad['functional_addrs'] = addrs
    # use the REAL startup packet shape (7xxx envelope) so the mock sees what production sends
    starter = await E.build_tcp_startup_packet(uid, ad['token'], ad['server_time'], KEY, IV, region='SG', typ='OnLine')
    _pb = bytes.fromhex(starter[:4])
    assert 101 <= _pb[0] <= 149 and _pb[1] == 0x15, starter[:8]
    E.set_account_launch_profile(uid, mode=mode, player_env='mobile')
    task = asyncio.create_task(E.functional_battle_royale(
        addrs, starter, 'SG', '1.132.21', KEY, IV,
        account_id=uid, account_data=ad, account_level=2,
        group_id=group_id, mode=mode, player_env='mobile'))
    return task


async def scenario_squad_match(squad=4, mode_controller='all', seconds=22, room_per_bot=False):
    """All 4 bots online; the gateway sends match-found to every bot (real behaviour)."""
    mock = MockGarena()
    mock.mode = mode_controller
    mock.room_per_bot = room_per_bot
    await mock.start()
    print(f"\n=== mock gateway {mock.addr} · udp 127.0.0.1:{mock.udp_port} · match {mock.match_code} ===")

    group = f'harness_{int(time.time())}'
    ts = E._get_team_state(group)
    E.TEAM_SIZE = squad
    if SOLO:
        squad = 1
    E.TEAM_BOTS = squad

    tasks = []
    for i in range(squad):
        uid = 1000001 + i
        tasks.append(await start_bot(uid, mock.addr, group))
        mock.register_uid(uid, None)     # placeholder, real writer handled by engine
    await asyncio.sleep(seconds)

    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await mock.stop()

    # ---------------------------------------------------------------- report
    print("\n------------- EVENT REPORT -------------")
    counts = {}
    for ev in mock.events:
        counts[ev['kind']] = counts.get(ev['kind'], 0) + 1
    for k, v in sorted(counts.items()):
        print(f"  {k:26} x{v}")

    found = mock.udp_events('match_found_sent')
    hellos = mock.udp_events('udp_hello_reply')
    startups = mock.udp_events('udp_startup')
    moves = mock.udp_events('udp_in')
    print(f"\n  match_found frames sent : {len(found)}  uids={[e.get('uid') for e in found]}")
    print(f"  UDP handshakes answered : {len(hellos)}")
    print(f"  UDP startup (447/448)   : {len(startups)}")
    print(f"  movement packets        : {sum(1 for e in moves if e.get('cmd') == E.MSG_PLAYER_STATE_SYNC)}")
    print(f"  match_end sent          : {len(mock.udp_events('match_end_sent'))}")

    ts_dump = {
        'members': sorted(ts['members']),
        'confirmed': sorted(ts.get('confirmed_members', [])),
        'team_code': ts.get('team_code'),
        'epoch': ts.get('epoch'),
        'searching': ts.get('searching'),
    }
    print(f"  team state              : {json.dumps(ts_dump)}")

    # the crucial check: how many DISTINCT rooms did the squad get?
    rooms = {}
    for e in startups:
        rooms.setdefault(e['addr'], []).append(e['cmd'])
    print(f"  distinct UDP rooms      : {len(rooms)}")
    result = {
        'match_found_sent': len(found),
        'udp_rooms': len(rooms),
        'startups': len(startups),
        'movement_packets': sum(1 for e in moves if e.get('cmd') == E.MSG_PLAYER_STATE_SYNC),
        'team_members': sorted(ts['members']),
        'team_code': ts.get('team_code'),
        'room_desync': ts.get('room_desync', 0),
        'room_shared': ts.get('room_shared', 0),
        'rooms_seen': {str(k): v.get('match_code') for k, v in (ts.get('match_rooms') or {}).items()},
    }
    return result, mock


async def main():
    scenario = sys.argv[1] if len(sys.argv) > 1 else 'all'
    print("=" * 78)
    print(f" HAZU MATCH-FLOW HARNESS  ·  scenario={scenario}")
    print("=" * 78)
    if scenario == 'leader-only':
        res, mock = await scenario_squad_match(squad=4, mode_controller='leader-only', seconds=30)
    elif scenario == 'room-desync':
        res, mock = await scenario_squad_match(squad=4, mode_controller='all', seconds=30, room_per_bot=True)
    else:
        res, mock = await scenario_squad_match(mode_controller='all', seconds=22)
    out = ROOT / 'tests' / '_harness_report.json'
    out.write_text(json.dumps(res, indent=2))
    print(f"\n  -> {out}")


if __name__ == '__main__':
    asyncio.run(main())
