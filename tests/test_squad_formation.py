#!/usr/bin/env python3
"""Squad formation unit tests (offline, 2026-12-14 task 1).

Covers the pure pieces ported from the reference:
  * decode_players_v2 — other-player snapshots from cmd2012/2014
    (REF skilluse.decode_players_v2)
  * formation_leader_pos — nearest-teammate selection (REF update_positions
    leader_pos) that feeds the leader-slot follow in auto_move_loop

The end-to-end effect (4 bots steering as one squad) is validated offline
by tests/check_spawn_retransmission.py (marker-based) and live in both
modes during real-server validation.
"""
import os
import sys
import math
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine as E  # noqa: E402


def _vi(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _zz(n: int) -> bytes:
    """Zigzag encode (int32 semantics) as varint — matches zigzag_decode."""
    return _vi(((n << 1) ^ (n >> 31)) & 0xFFFFFFFF)


def _state_seg(sid: int, x: int, y: int, z: int) -> bytes:
    """One player's fields (no packet header — consecutive players are
    back-to-back after the single 2-byte packet header)."""
    body = bytearray()
    body.append(sid & 0xFF)
    body += _zz(x) + _zz(y) + _zz(z)         # pos
    body += _zz(0) + _zz(0) + _zz(0)         # vel
    body += bytes(5)                          # yr, ay, axz, ps, pp
    body += _vi(0)                            # physx pose varint
    body.append(0)                            # trailing counter
    return bytes(body)


def _other_state_body(sid: int, x: int, y: int, z: int) -> bytes:
    return b"\x00\x00" + _state_seg(sid, x, y, z)   # header (decode starts p=2)


class DecodePlayersTests(unittest.TestCase):
    def test_single_player_roundtrip(self):
        pl = E.decode_players_v2(_other_state_body(5, 100, 5, -200))
        self.assertEqual(set(pl.keys()), {5})
        self.assertEqual(pl[5]["pos"], (100, 5, -200))

    def test_multiple_players(self):
        body = (b"\x00\x00"
                + _state_seg(3, 10, 0, 20)
                + _state_seg(7, -40, 0, 60))
        pl = E.decode_players_v2(body)
        self.assertEqual(set(pl.keys()), {3, 7})
        self.assertEqual(pl[7]["pos"], (-40, 0, 60))

    def test_sid_out_of_range_stops(self):
        body = _other_state_body(0, 1, 2, 3)   # sid 0 invalid
        self.assertEqual(E.decode_players_v2(body), {})

    def test_truncated_body_is_safe(self):
        self.assertEqual(E.decode_players_v2(b""), {})
        self.assertEqual(E.decode_players_v2(None), {})
        good = _other_state_body(5, 100, 5, -200)
        # cut mid-varint — must not raise, must not invent players
        self.assertEqual(E.decode_players_v2(good[:6]), {})

    def test_absurd_position_rejected(self):
        body = bytearray(_other_state_body(5, 0, 0, 0))
        self.assertEqual(E.decode_players_v2(bytes(body))[5]["pos"], (0, 0, 0))
        # 5,000,000 zigzag-encodes > 4,000,000 sanity bound -> parse stops
        bad = bytearray(b"\x00\x00")
        bad.append(5)
        bad += _zz(5000000) + _zz(0) + _zz(0)
        bad += _zz(0) + _zz(0) + _zz(0)
        bad += bytes(5) + _vi(0) + bytes(1)
        self.assertEqual(E.decode_players_v2(bytes(bad)), {})


class FormationLeaderTests(unittest.TestCase):
    SQUAD = ["111", "222", "333", "444"]

    def _state(self, entries):
        other = {}
        roster = {}
        for sid, uid, pos in entries:
            other[sid] = {"pos": pos}
            roster[sid] = uid
        return other, roster

    def test_nearest_teammate_selected(self):
        other, roster = self._state([
            (1, "222", (500.0, 0.0, 500.0)),
            (2, "333", (150.0, 0.0, 150.0)),   # nearer to (0,0,0)
            (3, "999", (10.0, 0.0, 10.0)),     # not in squad -> ignored
        ])
        lead = E.formation_leader_pos((0.0, 0.0, 0.0), other, roster,
                                      self.SQUAD, "111")
        self.assertEqual(lead, (150.0, 0.0, 150.0))

    def test_self_excluded(self):
        other, roster = self._state([
            (1, "111", (5.0, 0.0, 5.0)),       # self — must not lead self
            (2, "222", (300.0, 0.0, 300.0)),
        ])
        lead = E.formation_leader_pos((0.0, 0.0, 0.0), other, roster,
                                      self.SQUAD, "111")
        self.assertEqual(lead, (300.0, 0.0, 300.0))

    def test_none_without_roster_or_squad(self):
        other, _ = self._state([(1, "222", (1.0, 0.0, 1.0))])
        self.assertIsNone(E.formation_leader_pos((0.0, 0.0, 0.0), other, {},
                                                 self.SQUAD, "111"))
        self.assertIsNone(E.formation_leader_pos((0.0, 0.0, 0.0), other,
                                                 {1: "222"}, [], "111"))
        self.assertIsNone(E.formation_leader_pos((0.0, 0.0, 0.0), {}, {1: "222"},
                                                 self.SQUAD, "111"))

    def test_missing_pos_entries_skipped(self):
        other = {1: {"pos": None}, 2: {}}
        roster = {1: "222", 2: "333"}
        self.assertIsNone(E.formation_leader_pos((0.0, 0.0, 0.0), other,
                                                 roster, self.SQUAD, "111"))


class EnemyChaseTargetTests(unittest.TestCase):
    """enemy_chase_target — REF gtp skilluse.py chase/orbit priority."""

    SQUAD = {"111", "222"}
    MY = (0.0, 40.0, 0.0)

    def test_no_enemy_returns_none(self):
        # Only known teammates -> no enemy engagement, formation fallback.
        other = {1: {"pos": (100.0, 40.0, 100.0)}}
        roster = {1: "222"}
        self.assertIsNone(E.enemy_chase_target(self.MY, other, roster,
                                               self.SQUAD, "111", 0.0, 0.16))

    def test_empty_inputs_return_none(self):
        self.assertIsNone(E.enemy_chase_target(self.MY, {}, {}, self.SQUAD,
                                               "111", 0.0, 0.16))
        self.assertIsNone(E.enemy_chase_target(self.MY, {1: {"pos": (9.0, 0.0, 9.0)}},
                                               {1: "999"}, set(), "111", 0.0, 0.16))
        self.assertIsNone(E.enemy_chase_target(None, {1: {"pos": (9.0, 0.0, 9.0)}},
                                               {1: "999"}, self.SQUAD, "111", 0.0, 0.16))

    def test_far_enemy_chases_position(self):
        # Beyond CS_ORBIT_START_DIST: aim straight at the enemy, keep angle.
        other = {3: {"pos": (1000.0, 40.0, 0.0)}, 4: {"pos": (3000.0, 40.0, 0.0)}}
        roster = {3: "777", 4: "888"}
        tgt, ang, orbiting = E.enemy_chase_target(self.MY, other, roster,
                                                  self.SQUAD, "111", 1.25, 0.16)
        self.assertFalse(orbiting)
        self.assertEqual(ang, 1.25)
        # Nearest enemy (sid 3) is the target, y stays on our ground plane.
        self.assertEqual(tgt, (1000.0, 40.0, 0.0))

    def test_close_enemy_orbits_on_ring(self):
        # Inside CS_ORBIT_START_DIST: point on the CS_ORBIT_RADIUS ring,
        # angle advanced by CS_ORBIT_SPEED * dt.
        ex, ez = 200.0, 0.0
        other = {3: {"pos": (ex, 40.0, ez)}}
        roster = {3: "777"}
        dt = 0.5
        start_ang = 0.5
        tgt, ang, orbiting = E.enemy_chase_target(self.MY, other, roster,
                                                  self.SQUAD, "111", start_ang, dt)
        self.assertTrue(orbiting)
        self.assertAlmostEqual(ang, start_ang + E.CS_ORBIT_SPEED * dt, places=9)
        radius = math.hypot(tgt[0] - ex, tgt[2] - ez)
        self.assertAlmostEqual(radius, E.CS_ORBIT_RADIUS, places=6)
        self.assertEqual(tgt[1], 40.0)

    def test_nearest_enemy_wins(self):
        other = {3: {"pos": (700.0, 0.0, 0.0)},    # known enemy, nearer
                 4: {"pos": (-900.0, 0.0, 0.0)},   # known enemy, farther
                 5: {"pos": (50.0, 0.0, 50.0)}}    # teammate (in squad)
        roster = {3: "777", 4: "888", 5: "222"}
        tgt, _ang, orb = E.enemy_chase_target(self.MY, other, roster,
                                              self.SQUAD, "111", 0.0, 0.16)
        self.assertFalse(orb)  # 700 > CS_ORBIT_START_DIST -> chase mode
        self.assertEqual(tgt[0], 700.0)  # nearest non-squad known player

    def test_unknown_roster_and_self_skipped(self):
        # Unknown roster sid (possible teammate) and self are never targets.
        other = {1: {"pos": (60.0, 0.0, 60.0)},     # roster missing -> skip
                 2: {"pos": (70.0, 0.0, 70.0)}}     # roster says self -> skip
        roster = {2: "111"}
        self.assertIsNone(E.enemy_chase_target(self.MY, other, roster,
                                               self.SQUAD, "111", 0.0, 0.16))


if __name__ == "__main__":
    unittest.main(verbosity=2)
