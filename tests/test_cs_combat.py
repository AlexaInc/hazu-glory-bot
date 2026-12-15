"""Gun-play (combat) units: ref-parity fire/buy bodies, pickup tracking,
raw-GRI phase storage, and nearest-enemy selection for the fire reach gate.

Body hex expectations are derived from the reference implementation
(homer_player/tools.py put_varint = plain unsigned uleb, byte-verified
against FFGuildGloryBot-ref before this file existed).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cs_state import (  # noqa: E402
    CSMatchStateMachine, CMD_PICKUP, CMD_START_FIRE, CMD_STOP_FIRE,
    CMD_PURCHASE, CMD_CHANGE_INVENTORY, PHASE_PREPARE, PHASE_FIGHT,
    build_purchase, build_switch_weapon, build_start_fire, build_stop_fire,
    parse_pickup, WEAPON_ITEM_MAX, CLIP_SIZE, CS_BUY_ITEMS,
)
from br_engine import nearest_enemy, enemy_chase_target  # noqa: E402


# --------------------------------------------------------------------- #
# ref tools.py builders — byte parity

def test_build_purchase_ref_bytes():
    assert build_purchase(25, 1) == bytes.fromhex('00021901')
    assert build_purchase(33, 2) == bytes.fromhex('00022102')
    assert build_purchase(305, 2) == bytes.fromhex('0002b10202')


def test_build_switch_ref_bytes():
    assert build_switch_weapon(0x1234567, 0x51) == bytes.fromhex('e78a8d0951')


def test_build_start_fire_ref_bytes():
    # pid=0x1234567 uid=0x51 tick=99999 state=1 + 4 zero bytes
    assert build_start_fire(0x1234567, 0x51, 99999) == bytes.fromhex(
        'e78a8d09519f8d060100000000')


def test_build_stop_fire_ref_bytes():
    # pid=0x1234567 uid=0x51 ammo=27 tick=100005 + 4 zero bytes
    assert build_stop_fire(0x1234567, 0x51, 27, 100005) == bytes.fromhex(
        'e78a8d09511ba58d0600000000')


def test_parse_pickup_roundtrip_and_guards():
    body = bytes.fromhex('e78a8d095165')  # pid, uid=0x51, item=101
    assert parse_pickup(body) == (0x1234567, 0x51, 101)
    assert parse_pickup(b'') is None
    assert parse_pickup(b'\xe7') is None          # truncated first varint
    assert parse_pickup(b'\x01\x02') is None      # only two varints
    # large values (multi-byte uleb) survive
    big = build_start_fire(0x7FFFFFFF, 200, 999999999)
    pid, uid, item = parse_pickup(big[:3] and big) or (None, None, None)
    # parse first three fields of a fire body = (pid, uid, tick) — shape only
    assert (pid, uid) == (0x7FFFFFFF, 200)


def test_cmd_ids_match_catalog():
    assert CMD_PICKUP == 111
    assert CMD_PURCHASE == 413
    assert CMD_CHANGE_INVENTORY == 108
    assert CMD_START_FIRE == 104
    assert CMD_STOP_FIRE == 105
    assert CLIP_SIZE == 30
    assert WEAPON_ITEM_MAX == 200
    assert CS_BUY_ITEMS == ((25, 1), (33, 2), (305, 2))


# --------------------------------------------------------------------- #
# state machine: pickup branch + raw GRI phase

def test_pickup_sets_weapon_for_own_pid_only():
    sm = CSMatchStateMachine(account_id='123', now=1000.0)
    sm.self_full_id = 0x1234567
    own = bytes.fromhex('e78a8d095165')   # pid 0x1234567, uid 0x51, item 101
    sm.on_frame(CMD_PICKUP, own, now=1001.0)
    assert sm.weapon_unique == 0x51
    assert sm.own_pickups == 1
    # another player's pickup must not change our weapon
    other = bytes.fromhex('e78a8d095165')  # same bytes but wrong pid below
    from cs_state import _uleb
    other = _uleb(0x777) + _uleb(0x66) + _uleb(102)
    sm.on_frame(CMD_PICKUP, other, now=1002.0)
    assert sm.weapon_unique == 0x51
    assert sm.own_pickups == 1
    # truncated / empty content is ignored, never raises
    sm.on_frame(CMD_PICKUP, b'', now=1003.0)
    sm.on_frame(CMD_PICKUP, b'\xe7', now=1004.0)
    assert sm.weapon_unique == 0x51


def test_pickup_non_weapon_item_ignored_then_weapon_taken():
    sm = CSMatchStateMachine(account_id='123', now=1000.0)
    sm.self_full_id = 0x1000
    from cs_state import _uleb
    # item 250 > WEAPON_ITEM_MAX: logged as pickup, weapon stays unset
    sm.on_frame(CMD_PICKUP, _uleb(0x1000) + _uleb(9) + _uleb(250), now=1001.0)
    assert sm.weapon_unique is None
    assert sm.own_pickups == 1
    # weapon item now accepted
    sm.on_frame(CMD_PICKUP, _uleb(0x1000) + _uleb(0x51) + _uleb(101), now=1002.0)
    assert sm.weapon_unique == 0x51
    # first weapon wins (ref ActiveSession.weapon semantics)
    sm.on_frame(CMD_PICKUP, _uleb(0x1000) + _uleb(0x77) + _uleb(102), now=1003.0)
    assert sm.weapon_unique == 0x51
    assert sm.own_pickups == 3


def test_pickup_before_join_identity_is_ignored():
    sm = CSMatchStateMachine(account_id='123', now=1000.0)
    assert sm.self_full_id is None
    from cs_state import _uleb
    sm.on_frame(CMD_PICKUP, _uleb(0x1000) + _uleb(0x51) + _uleb(101), now=1001.0)
    assert sm.weapon_unique is None
    assert sm.own_pickups == 0


def test_observe_phase_stores_raw_gri_phase():
    sm = CSMatchStateMachine(account_id='123', now=1000.0)
    assert sm.gri_phase is None
    sm.observe_phase(PHASE_PREPARE, 1, now=1001.0)
    assert sm.gri_phase == PHASE_PREPARE == 1
    assert sm.state == 'SPAWN_PHASE'
    sm.observe_phase(PHASE_FIGHT, 1, now=1002.0)
    assert sm.gri_phase == PHASE_FIGHT == 3
    assert sm.state == 'ACTIVE'
    sm.observe_phase(5, 1, now=1003.0)
    assert sm.gri_phase == 5
    # fire counters ride the summary for CS-DIAG evidence
    sm.on_fire_sent()
    assert sm.summary()['fire_bursts'] == 1
    assert sm.summary()['weapon_unique'] is None
    assert sm.summary()['gri_phase'] == 5


# --------------------------------------------------------------------- #
# nearest_enemy / chase (fire reach shares the selection)

def _world():
    me = (1000.0, 50.0, 2000.0)
    others = {
        's1': {'pos': (1100.0, 50.0, 2000.0)},   # squad mate (uid 11)
        's2': {'pos': (1400.0, 50.0, 2000.0)},   # enemy (uid 22), dist 400
        's3': {'pos': (5000.0, 50.0, 5000.0)},   # enemy (uid 33), far
        's4': {'pos': (900.0, 50.0, 1900.0)},    # unknown roster -> skipped
    }
    roster = {'s1': '11', 's2': '22', 's3': '33'}
    squad = ('11',)
    return me, others, roster, squad


def test_nearest_enemy_picks_closest_known_outsider():
    me, others, roster, squad = _world()
    got = nearest_enemy(me, others, roster, squad, '10')
    assert got is not None
    pos, dist = got
    assert pos == (1400.0, 50.0, 2000.0)
    assert abs(dist - 400.0) < 1e-6


def test_nearest_enemy_none_cases():
    me, others, roster, squad = _world()
    assert nearest_enemy(me, others, roster, (), '10') is None      # no squad
    assert nearest_enemy(None, others, roster, squad, '10') is None  # no pos
    assert nearest_enemy(me, {}, roster, squad, '10') is None        # nobody
    # only squad + unknowns -> None
    only = {'s1': others['s1'], 's4': others['s4']}
    assert nearest_enemy(me, only, roster, squad, '10') is None


def test_enemy_chase_target_behavior_unchanged():
    me, others, roster, squad = _world()
    # far enemy (dist 400 < orbit start?) — use a far-only world for chase
    far = {'s3': others['s3']}
    got = enemy_chase_target(me, far, roster, squad, '10', 0.5, 0.1)
    assert got is not None
    tgt, ang, orbiting = got
    assert orbiting is False
    assert tgt == (5000.0, 50.0, 5000.0)   # straight chase point
    assert ang == 0.5
    # close enemy -> orbit point at CS_ORBIT_RADIUS around it
    close = {'s2': others['s2']}
    got2 = enemy_chase_target(me, close, roster, squad, '10', 0.0, 0.0)
    assert got2 is not None
    tgt2, ang2, orbiting2 = got2
    assert orbiting2 is True
    assert ang2 == 0.0
    import math as _math
    from br_engine import CS_ORBIT_RADIUS
    d = _math.hypot(tgt2[0] - 1400.0, tgt2[2] - 2000.0)
    assert abs(d - CS_ORBIT_RADIUS) < 1e-6
    # no enemies -> None (same as before the refactor)
    assert enemy_chase_target(me, {}, roster, squad, '10', 0.0, 0.0) is None


if __name__ == '__main__':
    import pytest
    raise SystemExit(pytest.main([__file__, '-q']))
