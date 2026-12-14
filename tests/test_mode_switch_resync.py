#!/usr/bin/env python3
"""Phase-4 regression: a squad mode switch must reach EVERY worker.

Live failure (2026-12-13, squad hz1): request_mode_switch('BR_RANKED')
queued ts['mode_pending']; the first worker to start a match cycle
consumed it and updated only its own local mode binding + launch
profile. The leader's gateway session restarted seconds later via the
session-refresh path (pending already cleared, ts['mode_active'] set)
and kept queueing Normal Clash Squad (mode=15) — the switch never took
effect for the squad, so the leader searched a dead CS queue while the
team file already said BR_RANKED.

apply_squad_mode_resync() re-reads ts['mode_active'] inside every
mode-consuming scope: _team_coordinator (create_team / start_match /
search label), _member_match_trigger (CS equip), and the match-found
read loop (map ids / play_game cs_mode). This test pins that contract.
"""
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


def main():
    prof = {}
    orig_set = E.set_account_launch_profile
    orig_get = E.get_account_launch_profile
    E.set_account_launch_profile = lambda uid, mode=E.DEFAULT_MODE, player_env=E.DEFAULT_ENV: prof.__setitem__(uid, {'mode': mode, 'env': player_env})
    E.get_account_launch_profile = lambda uid: prof.get(uid, {'mode': E.DEFAULT_MODE, 'env': E.DEFAULT_ENV})
    try:
        gid = 'mode-resync-test'
        # 1) switch queued, then consumed by the FIRST worker (the live bug)
        ts = E._get_team_state(gid)
        res = E.request_mode_switch(gid, mode='BR_RANKED')
        check('request_mode_switch queues BR_RANKED',
              res.get('ok') and res.get('mode') == 'BR_RANKED', str(res))
        pend = ts.get('mode_pending')
        check('mode_pending set',
              isinstance(pend, dict) and pend.get('mode') == 'BR_RANKED')
        # mimic the pending-consumption block at session start
        _mode = 'CS_NORMAL'
        _pend = ts.get('mode_pending')
        if _pend and _pend.get('mode') and _pend['mode'] != _mode:
            _mode = _pend['mode']
            ts['mode_active'] = _mode
            ts['mode_pending'] = None
            E.set_account_launch_profile('worker-A', mode=_mode, player_env='mobile')
        check('first worker consumed pending',
              ts.get('mode_pending') is None
              and ts.get('mode_active') == 'BR_RANKED')

        # 2) THE REGRESSION: leader has stale local mode, pending is gone
        new_mode, changed = E.apply_squad_mode_resync(
            ts, 'CS_NORMAL', uid='leader-uid')
        check('stale leader re-syncs to BR_RANKED',
              changed and new_mode == 'BR_RANKED',
              f'got mode={new_mode} changed={changed}')
        check('leader launch profile updated to BR_RANKED',
              prof.get('leader-uid', {}).get('mode') == 'BR_RANKED',
              str(prof.get('leader-uid')))

        # 3) idempotent for an already-synced worker
        m2, c2 = E.apply_squad_mode_resync(ts, 'BR_RANKED', uid='worker-A')
        check('already-synced worker unchanged (idempotent)',
              (not c2) and m2 == 'BR_RANKED', f'got {m2}/{c2}')

        # 4) no mode_active in ts -> keep current mode
        m3, c3 = E.apply_squad_mode_resync({}, 'CS_NORMAL')
        check('empty ts keeps current mode',
              (not c3) and m3 == 'CS_NORMAL', f'got {m3}/{c3}')

        # 5) junk mode_active is ignored
        m4, c4 = E.apply_squad_mode_resync({'mode_active': 'NOT_A_MODE'},
                                            'CS_NORMAL')
        check('invalid mode_active ignored',
              (not c4) and m4 == 'CS_NORMAL', f'got {m4}/{c4}')

        # 6) junk current mode normalizes to default (never a crash)
        m5, c5 = E.apply_squad_mode_resync({}, 'GARBAGE')
        check('invalid current mode -> DEFAULT_MODE',
              (not c5) and m5 == E.DEFAULT_MODE, f'got {m5}/{c5}')

        # 7) the ids start_match/create_team would send stay consistent
        check('BR_RANKED mode_ids',
              E.mode_ids('BR_RANKED') == (1, 1, 0),
              str(E.mode_ids('BR_RANKED')))
        check('CS_NORMAL mode_ids (queue that was live before the fix)',
              E.mode_ids('CS_NORMAL') == (15, 1, 1),
              str(E.mode_ids('CS_NORMAL')))
        # 8) the resynced mode must resolve to BR ids end-to-end
        mid, mm, csf = E.mode_ids(new_mode)
        check('resynced mode -> start_match ids (1,1,0)',
              (mid, mm, csf) == (1, 1, 0), str((mid, mm, csf)))
    finally:
        E.set_account_launch_profile = orig_set
        E.get_account_launch_profile = orig_get

    failed = [n for n, ok in results if not ok]
    print(f"\nmode-switch-resync: {len(results) - len(failed)}/{len(results)} PASS")
    if failed:
        print("FAILED:", "; ".join(failed))
        sys.exit(1)


if __name__ == '__main__':
    main()
