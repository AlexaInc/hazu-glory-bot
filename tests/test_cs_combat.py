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
    build_homer_cast_body, _crc16_ccitt,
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
    pos, dist, sid = got
    assert pos == (1400.0, 50.0, 2000.0)
    assert abs(dist - 400.0) < 1e-6
    assert sid == 's2'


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


# --------------------------------------------------------------------- #
# Homer cast body (deep-dive 2026-12-15): enemy-aimed + target fid + crc16

def _pv(v):
    """Independent plain uleb (ref put_varint) for cross-checking."""
    out = bytearray()
    v = int(v)
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v & 0x7F)
    return bytes(out)


def test_crc16_ccitt_standard_vector():
    # CRC-16/AUG-CCITT (CCITT-FALSE): "123456789" -> 0x29B1
    assert _crc16_ccitt(b'123456789') == 0x29B1


def test_cast_body_matches_independent_builder():
    pid, skill, ax, ay, az, tid = 0x1234567, 5506, 1400, 50, 2000, 0x01000022
    pre = (_pv(pid) + _pv(skill) + _pv(ax) + _pv(ay) + _pv(az)
           + b'\x00' * 6 + _pv(tid))
    expected = pre + _crc16_ccitt(pre).to_bytes(2, 'big')
    got = build_homer_cast_body(pid, skill, ax, ay, az, tid)
    assert got == expected
    # layout landmarks: pid head, skill 5506 = 822b, 6 zero bytes, 2-byte crc
    assert got[:4] == bytes.fromhex('e78a8d09')   # pid
    assert got[4:6] == bytes.fromhex('822b')      # skill 5506
    # aim ulebs: x=2B, y=1, z=2 bytes -> 6-byte zero pad starts at 11
    assert got[11:17] == bytes(6)
    assert _crc16_ccitt(got[:-2]) == int.from_bytes(got[-2:], 'big')


def test_cast_body_is_not_the_dropped_css3_body():
    # the old self-cast body (skill-first + zigzag) must differ — that is
    # exactly the layout the server silently drops.
    from cs_state import build_homer_content
    old = build_homer_content(5506, 123456, 1400, 50, 2000)
    new = build_homer_cast_body(0x1234567, 5506, 1400, 50, 2000, 0)
    assert old != new
    # css3 body starts with the skill uleb; the cast body starts with pid
    assert old[:2] == bytes.fromhex('822b')
    assert new[:4] == bytes.fromhex('e78a8d09')
    # cast body always ends with its 2-byte crc trailer
    assert _crc16_ccitt(new[:-2]) == int.from_bytes(new[-2:], 'big')


def test_join_broadcast_stores_enemy_fid_map():
    from cs_state import _join_identity
    sm = CSMatchStateMachine(account_id='123', now=1000.0)
    # craft a cmd101 body the join parser accepts:
    # uid, samo_id (skipped), full entity, zigzag name len, name
    from cs_state import _uleb, _zigzag
    body = (_uleb(456) + _uleb(7) + _uleb(0x01000022)
            + _zigzag(5) + b'ENEMY')
    assert _join_identity(body) == (456, 0x01000022)
    sm.on_frame(101, body, now=1001.0)
    assert sm.player_full_by_uid.get('456') == 0x01000022
    assert sm.summary()['known_fids'] == 1
    # our own join also sets self_full_id
    body2 = (_uleb(123) + _uleb(7) + _uleb(0x01000005)
             + _zigzag(4) + b'SELF')
    sm.on_frame(101, body2, now=1002.0)
    assert sm.self_full_id == 0x01000005
    assert sm.player_full_by_uid.get('123') == 0x01000005


if __name__ == '__main__':
    import pytest
    raise SystemExit(pytest.main([__file__, '-q']))
