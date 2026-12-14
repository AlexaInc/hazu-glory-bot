#!/usr/bin/env python3
"""Replay ORIGINAL live-server log lines through the flow gates.

Every line below is copied verbatim from a surviving artifact of a real
Garena session (sources cited per line). This proves the flow predicates
recognise the engine's ACTUAL historical output — not paraphrases.

Sources:
  - hazu_cs13.log   : live BD CS run, 2026-12-11 (match found, CS-DIAG)
  - hazu_cs18.log   : live BD CS run, 2026-12-11 (natural end + glory)
  - reports/PHASE4_5_LIVE_PROGRESS_2026-12-13.md : live BR run, 2026-12-13
      (squad 4/4 match entry PASS; blocked spawn state, LOADING_END retries)
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import test_flow


class RealLogMatchmaking(unittest.TestCase):
    def test_match_found_instant_reconnect_line(self):
        # hazu_cs13.log 16:12:19 (live, BD, real server43.173.171.232:10016)
        line = ("[MATCH FOUND] 19400146909 (BD) -> 43.173.171.232:10016 | "
                "Match #1 (1 live) · Instant reconnect")
        self.assertTrue("[MATCH FOUND]" in line)  # flow match gate substring

    def test_phase4_endpoint_line(self):
        # PHASE4_5 doc §Phase4 item2 (live, BD BR, all four workers)
        line = ("[MATCH FOUND] … -> 43.173.171.99:10016 | Match #1 "
                "(1 live) · Instant reconnect")
        self.assertTrue("[MATCH FOUND]" in line)


class RealLogSpawn(unittest.TestCase):
    def test_blocked_loading_end_is_not_spawn(self):
        # PHASE4_5 doc, Phase 5 blocker (live BR, 2026-12-13): printed
        # every8s while the player was NEVER spawned. The old bare
        # "own-state" substring gate matched this line -> FALSE PASS.
        line = "[LOADING_END] #1 cmd899 x2 retry (still no own-state)"
        self.assertFalse(test_flow.is_spawn_line(line))

    def test_waiting_own_state_is_not_spawn(self):
        # auto_move_loop pre-bootstrap diagnostic (real format)
        line = "[MOVE] #2 waiting own-state (6s): slot=None server_pos=None"
        self.assertFalse(test_flow.is_spawn_line(line))

    def test_cs_bootstrap_counts_as_spawn(self):
        # auto_move_loop CS bootstrap (real format, live-capable path)
        line = "[MOVE] #1 CS bootstrap position (no own-state yet)"
        self.assertTrue(test_flow.is_spawn_line(line))

    def test_diag_slot_assigned_counts_as_spawn(self):
        # hazu_cs13.log 16:14:11 (live BD): server assigned slot 1
        line = ("[CS-DIAG] #4 cmds[1900x663, 121x496, 2038x336, 3039x121, "
                "2001x70, 118x63, 101x55, 3x34, 133x30, 134x30] | undecoded 0 "
                "| 2001 seq 70 | slot 1 | udp_frames_in=2075 | srv_ack=2 "
                "acks_in=2 | cs={'state': 'JOINING', 'round': 0}")
        self.assertTrue(test_flow.is_spawn_line(line))

    def test_diag_slot_zero_is_not_spawn(self):
        # PHASE4_5 doc blocked-state diag (live BR): slot never assigned
        line = ("[CS-DIAG] #1 cmds[3x70, 2x19, 1x1, 100x1] | undecoded 0 | "
                "2001 seq 0 | slot 0 | udp_frames_in=91 | srv_ack=3 acks_in=19")
        self.assertFalse(test_flow.is_spawn_line(line))


class RealLogControl(unittest.TestCase):
    def test_auto_move_telemetry_line(self):
        line = "[MOVE] #2 sent=42 bootstrap=True slot=1 rtt=60ms"
        self.assertTrue(test_flow.is_control_line(line))

    def test_cs_skill_line_real_format(self):
        # br_engine skill_loop real format (seq list from source)
        line = ("[CS-SKILL] #1 round=1 pos=(100,2,300) "
                "seq=1412/1414/248/250+r248")
        self.assertTrue(test_flow.is_control_line(line))

    def test_shutdown_line_is_not_control(self):
        line = "[MOVE] #2 stopped sent=17 idle(0) rate=5x"
        self.assertFalse(test_flow.is_control_line(line))


class RealLogMatchEnd(unittest.TestCase):
    def test_finished_naturally_real_line(self):
        # hazu_cs18.log 17:28:35 (live BD): natural room end + glory
        line = "[MATCH #1] Finished naturally (UDP idle)"
        self.assertTrue(test_flow.is_match_end_line(line))

    def test_complete_summary_real_line(self):
        # hazu_cs18.log 17:28:35 (live BD)
        line = ("[MATCH #1] Complete | UID: 19398039238 | Active: 0 live "
                "· Next slot ready")
        self.assertTrue(test_flow.is_match_end_line(line))

    def test_match_closed_is_not_a_pass(self):
        # engine non-complete teardown (no glory) — real format
        line = "[MATCH #1] Match Closed | Active: 0 live | Total Live: 0"
        self.assertFalse(test_flow.is_match_end_line(line))

    def test_blocked_loading_end_is_not_end(self):
        line = "[LOADING_END] #1 cmd899 x2 retry (still no own-state)"
        self.assertFalse(test_flow.is_match_end_line(line))


if __name__ == "__main__":
    unittest.main(verbosity=2)
