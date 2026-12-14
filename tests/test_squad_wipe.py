#!/usr/bin/env python3
"""Squad-wipe early-end logic (directive 2026-12-14).

A user watching a live SG match: the squad's players died and the engine
idled until the REAL room closed minutes later — "after all teammates
death mark as match end". br_engine.squad_wipe_complete decides when the
squad is fully out so play_game can close honestly.

Guards pinned here (no false completion is acceptable):
  * >= 2 squad members in the snapshot
  * at least one OBSERVED death (an all-stuck squad — nobody spawned,
    nobody died — must fall back to the idle close, never claim a wipe)
  * any spawned member still alive blocks the close
  * within the spawn grace an unspawned member may still load
  * past grace an unspawned member (stuck-loading case) counts as out
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from br_engine import (squad_wipe_complete, squad_close_allowed,  # noqa: E402
                       cs_apply_round_event)
import br_engine as E  # noqa: E402  (cs reducer tests use the module)

T0 = 1_000.0


class SquadWipeTests(unittest.TestCase):
    def test_all_observed_dead_fires(self):
        squad = ["1", "2", "3", "4"]
        dead = {"1", "2", "3", "4"}
        spawned = {"1", "2", "3", "4"}
        self.assertTrue(squad_wipe_complete(squad, dead, spawned, T0 + 300, T0))

    def test_alive_spawned_teammate_blocks(self):
        squad = ["1", "2", "3", "4"]
        dead = {"1", "2", "3"}          # 4 spawned and alive
        spawned = {"1", "2", "3", "4"}
        self.assertFalse(squad_wipe_complete(squad, dead, spawned, T0 + 300, T0))

    def test_self_alive_blocks(self):
        # client '1' is alive -> even if everyone else is dead, no close
        squad = ["1", "2", "3", "4"]
        dead = {"2", "3", "4"}
        spawned = {"1", "2", "3", "4"}
        self.assertFalse(squad_wipe_complete(squad, dead, spawned, T0 + 300, T0))

    def test_unspawned_within_grace_blocks(self):
        # stuck-loading member may still spawn inside the grace window
        squad = ["1", "2", "3", "4"]
        dead = {"1", "2"}               # 3 dead, 4 never spawned (yet)
        spawned = {"1", "2", "3"}
        self.assertFalse(squad_wipe_complete(squad, dead, spawned, T0 + 30, T0))

    def test_never_spawned_past_grace_counts_out_live_sg_case(self):
        # Live SG case (2026-12-14): two spawned members died, two were
        # stuck at loading forever (never in spawned set) -> after grace
        # the squad IS out and the match must end instead of idling.
        squad = ["19432272446", "19432272674", "19432272927", "19432273209"]
        dead = {"19432272927", "19432273209"}
        spawned = {"19432272927", "19432273209"}   # the other two never spawned
        self.assertTrue(squad_wipe_complete(squad, dead, spawned, T0 + 120, T0))

    def test_no_observed_death_never_fires(self):
        # all-stuck squad: nobody spawned, nobody died -> no wipe claim
        squad = ["1", "2", "3", "4"]
        dead = set()
        spawned = set()
        self.assertFalse(squad_wipe_complete(squad, dead, spawned, T0 + 600, T0))

    def test_no_observed_death_never_fires_partial_stuck(self):
        # nobody dead yet, two stuck past grace -> still no fire
        squad = ["1", "2", "3", "4"]
        dead = set()
        spawned = {"1", "2"}
        self.assertFalse(squad_wipe_complete(squad, dead, spawned, T0 + 600, T0))

    def test_solo_snapshot_never_fires(self):
        self.assertFalse(squad_wipe_complete(["1"], {"1"}, {"1"}, T0 + 300, T0))

    def test_empty_and_none_inputs_safe(self):
        self.assertFalse(squad_wipe_complete([], [], [], T0 + 300, T0))
        self.assertFalse(squad_wipe_complete(None, None, None, T0 + 300, T0))

    def test_grace_boundary_exact(self):
        squad = ["1", "2", "3", "4"]
        dead = {"1", "2", "3"}          # three died; 4 never spawned
        spawned = {"1", "2", "3"}
        # exactly at grace -> still waiting (<= blocks): 4 may still load
        self.assertFalse(squad_wipe_complete(squad, dead, spawned, T0 + 60, T0, grace_s=60))
        # just past grace -> fires (4 never spawned -> counted out)
        self.assertTrue(squad_wipe_complete(squad, dead, spawned, T0 + 61, T0, grace_s=60))


class SquadCloseAllowedTests(unittest.TestCase):
    """Per-mode gate: BR closes immediately, CS waits out the round quiet."""

    SQUAD = ["1", "2", "3", "4"]
    DEAD = {"1", "2", "3", "4"}
    SPAWNED = {"1", "2", "3", "4"}

    def test_br_closes_immediately(self):
        out = squad_wipe_complete(self.SQUAD, self.DEAD, self.SPAWNED, T0 + 300, T0)
        self.assertTrue(out)
        self.assertTrue(squad_close_allowed(False, out, T0 + 299, T0 + 300))

    def test_cs_blocked_within_quiet(self):
        # lost round 1: all out, but the next round may still start
        out = squad_wipe_complete(self.SQUAD, self.DEAD, self.SPAWNED, T0 + 300, T0)
        self.assertTrue(out)
        self.assertFalse(squad_close_allowed(True, out, T0 + 295, T0 + 300))

    def test_cs_allowed_after_quiet(self):
        # series decided: no phase/result/revive/death for quiet_s
        out = squad_wipe_complete(self.SQUAD, self.DEAD, self.SPAWNED, T0 + 300, T0)
        self.assertTrue(out)
        self.assertTrue(squad_close_allowed(True, out, T0 + 280, T0 + 300))

    def test_not_out_never_allowed(self):
        alive = squad_wipe_complete(self.SQUAD, {"1"}, self.SPAWNED, T0 + 300, T0)
        self.assertFalse(alive)
        self.assertFalse(squad_close_allowed(False, alive, T0, T0 + 999))
        self.assertFalse(squad_close_allowed(True, alive, T0, T0 + 999))

    def test_cs_new_round_clears_dead_blocks_close(self):
        # round 1 wipe -> engine clears dead on the round-2 phase change ->
        # squad reads as out=False again, so no close can fire mid-series.
        dead = set(self.DEAD)
        out1 = squad_wipe_complete(self.SQUAD, dead, self.SPAWNED, T0 + 300, T0)
        self.assertTrue(out1)  # (would fire in BR)
        dead.clear()           # new round (engine does this on phase change)
        out2 = squad_wipe_complete(self.SQUAD, dead, self.SPAWNED, T0 + 310, T0)
        self.assertFalse(out2)
        self.assertFalse(squad_close_allowed(True, out2, T0 + 310, T0 + 330))


if __name__ == "__main__":
    unittest.main()


class CSReducerTests(unittest.TestCase):
    """CS round-aware squad-dead lifecycle (2026-12-14 task 3 reducer)."""

    def _ev(self, dead, ev, **kw):
        return E.cs_apply_round_event(dead, ev, **kw)

    def test_phase_clears_on_new_round(self):
        dead = {"a", "b", "c"}          # round 1 lost
        cur = self._ev(dead, "phase", round_no=2, cur_round=1)
        self.assertEqual(cur, 2)
        self.assertEqual(dead, set())    # squad respawns — not a wipe

    def test_phase_same_round_keeps_dead(self):
        dead = {"a"}
        cur = self._ev(dead, "phase", round_no=1, cur_round=1)
        self.assertEqual(cur, 1)
        self.assertEqual(dead, {"a"})    # mid-round repeat does not clear

    def test_phase_without_round_no_is_noop(self):
        dead = {"a"}
        self.assertEqual(self._ev(dead, "phase", cur_round=1), 1)
        self.assertEqual(dead, {"a"})

    def test_revive_discards_only_that_uid(self):
        dead = {"a", "b"}
        self._ev(dead, "revive", uid="a", cur_round=1)
        self.assertEqual(dead, {"b"})

    def test_death_adds_uid(self):
        dead = set()
        self._ev(dead, "death", uid="x", cur_round=1)
        self.assertEqual(dead, {"x"})

    def test_result_and_unknown_events_noop(self):
        dead = {"a"}
        self.assertEqual(self._ev(dead, "result", cur_round=3), 3)
        self.assertEqual(self._ev(dead, "mystery", cur_round=3), 3)
        self.assertEqual(dead, {"a"})

    def test_one_lost_round_never_ends_match(self):
        """Round-1 wipe + round-2 phase -> dead cleared -> squad not out ->
        close gate stays False (the historical bug this guards)."""
        squad = {"1", "2", "3", "4"}
        dead = set()
        for u in squad:
            self._ev(dead, "death", uid=u, cur_round=1)      # round 1 lost
        self.assertTrue(E.squad_wipe_complete(squad, dead, set(), 0.0, 0.0))
        cur = self._ev(dead, "phase", round_no=2, cur_round=1)  # round 2 starts
        self.assertEqual(cur, 2)
        self.assertFalse(E.squad_wipe_complete(squad, dead, set(), 0.0, 0.0))
        self.assertFalse(E.squad_close_allowed("cs", False, 0.0, 100.0))

    def test_final_round_wipe_passes_gate(self):
        """Final-round wipe with quiet series still closes (CS gate kept)."""
        squad = {"1", "2", "3", "4"}
        dead = set()
        for u in squad:
            self._ev(dead, "death", uid=u, cur_round=3)
        out = E.squad_wipe_complete(squad, dead, set(), 0.0, 0.0)
        self.assertTrue(out)
        self.assertTrue(E.squad_close_allowed("cs", out, 0.0, 100.0,
                                              quiet_s=20.0))
        self.assertFalse(E.squad_close_allowed("cs", out, 95.0, 100.0,
                                               quiet_s=20.0))
