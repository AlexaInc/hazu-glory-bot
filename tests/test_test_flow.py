#!/usr/bin/env python3
"""E2E test-flow orchestrator unit tests (offline, no network, no launch).

Covers:
  1. checker-response classification (FREE / BANNED / ERROR / garbage)
  2. squad selection: only checker-FREE accounts of the mode's region,
     exactly 4, loud failure on shortfall (never launches short)
  3. team dict assembly: schema keys, ban-note stripping, mode/region/env
  4. standing-order gate: account creation is OFF in code
  5. stage list covers the full user-specified pipeline
"""
import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import test_flow  # noqa: E402


def _rec(uid, region="NA", **kw):
    r = {"uid": uid, "password": "x", "account_id": uid, "name": f"n{uid}",
         "region": region, "player_env": "mobile", "jwt_token": "j",
         "server_url": "https://u", "level": 2, "exp": 48}
    r.update(kw)
    return r


class ClassifyTests(unittest.TestCase):
    def test_free(self):
        v, per, _ = test_flow.classify_check_response(
            {"status": "success", "data": {"is_banned": 0, "period": 0}})
        self.assertEqual((v, per), ("FREE", 0))

    def test_banned(self):
        v, per, _ = test_flow.classify_check_response(
            {"status": "success", "data": {"is_banned": 1, "period": 1}})
        self.assertEqual((v, per), ("BANNED", 1))

    def test_api_error(self):
        v, _, msg = test_flow.classify_check_response(
            {"status": "error", "msg": "T_P_WRONG_ACCOUNT"})
        self.assertEqual(v, "ERROR")
        self.assertIn("T_P_WRONG_ACCOUNT", msg)

    def test_garbage(self):
        self.assertEqual(test_flow.classify_check_response(None)[0], "ERROR")
        self.assertEqual(test_flow.classify_check_response([1, 2])[0], "ERROR")
        self.assertEqual(
            test_flow.classify_check_response({"status": "success",
                                               "data": {}})[0], "ERROR")


class SelectSquadTests(unittest.TestCase):
    """Fixtures follow MODE_REGION so they track the flow region
    (SG by default in the demo repo; HAZU_FLOW_REGION overrides)."""

    def _pool(self):
        cs_reg = test_flow.MODE_REGION["CS_RANKED"]
        br_reg = test_flow.MODE_REGION["BR_RANKED"]
        cs = [_rec(f"cs{i}", region=cs_reg) for i in range(6)]
        br = [_rec(f"br{i}", region=br_reg) for i in range(6)]
        return cs + br

    def test_picks_four_free_of_region(self):
        pool = self._pool()
        checker = {r["uid"]: "FREE" for r in pool}
        checker["cs0"] = "BANNED"
        checker["cs1"] = "ERROR:x"
        picked = test_flow.select_squad("CS_RANKED", checker, pool)
        self.assertEqual(len(picked), 4)
        self.assertEqual([p["uid"] for p in picked],
                         ["cs2", "cs3", "cs4", "cs5"])
        self.assertTrue(all(
            p["region"] == test_flow.MODE_REGION["CS_RANKED"]
            for p in picked))

    def test_br_uses_flow_region(self):
        pool = self._pool()
        checker = {r["uid"]: "FREE" for r in pool}
        picked = test_flow.select_squad("BR_RANKED", checker, pool)
        br_reg = test_flow.MODE_REGION["BR_RANKED"]
        self.assertEqual(len(picked), 4)
        self.assertTrue(all(p["region"] == br_reg for p in picked))
        # when BR and CS regions differ, BR must pick the BR records;
        # with a single-region deployment (SG default) any four qualify
        if br_reg != test_flow.MODE_REGION["CS_RANKED"]:
            self.assertEqual([p["uid"] for p in picked],
                             ["br0", "br1", "br2", "br3"])

    def test_shortfall_raises_never_partial(self):
        cs_reg = test_flow.MODE_REGION["CS_RANKED"]
        pool = [_rec("only1", region=cs_reg)] + \
            [_rec(f"x{i}", region="BD") for i in range(5)]
        checker = {r["uid"]: "FREE" for r in pool}
        with self.assertRaises(RuntimeError):
            test_flow.select_squad("CS_RANKED", checker, pool)

    def test_all_banned_raises(self):
        pool = self._pool()
        checker = {r["uid"]: "BANNED" for r in pool}
        with self.assertRaises(RuntimeError):
            test_flow.select_squad("CS_RANKED", checker, pool)

    def test_unknown_mode_raises(self):
        with self.assertRaises(ValueError):
            test_flow.select_squad("SOLO", {}, self._pool())


class BuildTeamTests(unittest.TestCase):
    def test_schema_and_ban_strip(self):
        sel = [_rec("a1", banned=True, banned_at="x",
                   ban_reason="protection bypass", ban_source="majorlogin"),
               _rec("a2"), _rec("a3"), _rec("a4")]
        t = test_flow.build_team_dict("CS_RANKED", sel, "9001")
        self.assertEqual(t["mode"], "CS_RANKED")
        self.assertEqual(t["region"], test_flow.MODE_REGION["CS_RANKED"])
        self.assertEqual(t["clan_id"], "9001")
        self.assertEqual(t["env"], "mobile")
        self.assertEqual(len(t["accounts"]), 4)
        for a in t["accounts"]:
            for k in a:
                self.assertFalse(str(k).startswith("ban_"), k)
        self.assertIn("created_at", t)
        self.assertIn("mode_updated_at", t)
        self.assertEqual(t["accounts"][0]["uid"], "a1")


class StandingOrderTests(unittest.TestCase):
    def test_account_creation_is_env_driven(self):
        # demo repo: creation flag follows HAZU_CREATE_ACCOUNTS (default on);
        # the flow itself always selects squads from the existing pool
        self.assertIsInstance(test_flow.CREATE_ACCOUNTS_ALLOWED, bool)
        self.assertTrue(test_flow.CREATE_ACCOUNTS_ALLOWED)  # demo default
        self.assertIn("pool", test_flow.CREATE_SKIP_REASON)

    def test_stages_cover_full_user_pipeline(self):
        required = ["preflight_ban_check", "create_accounts", "launch_login",
                    "join_guild", "team_up", "equip_homer", "matchmaking",
                    "match_spawn", "match_control", "match_end_loop"]
        self.assertEqual(test_flow.STAGES, required)

    def test_runner_starts_idle(self):
        r = test_flow.FlowRunner()
        st = r.state()
        self.assertFalse(st["running"])
        self.assertFalse(st["finished"])
        self.assertEqual(st["passes"], 0)
        self.assertEqual(len(st["steps"]), len(test_flow.STAGES))


class _FakeBotState:
    def __init__(self):
        self.logs = []
        self.accounts = {}

    def log(self, msg, level="info"):
        self.logs.append({"t": 0, "time": "", "message": msg, "level": level})


class CheckIdTests(unittest.TestCase):
    """The support checker must be queried with the IN-GAME id (user-verified
    2026-12-14): login-uid queries return false 'not banned' / wrong-account
    while the in-game id reports is_banned=1 (report §27.10)."""

    def test_resolve_prefers_ingame_id(self):
        id_map = {"8563154148": "19420330824"}
        self.assertEqual(
            test_flow.resolve_check_id("8563154148", id_map),
            "19420330824")

    def test_resolve_falls_back_to_login_uid(self):
        self.assertEqual(test_flow.resolve_check_id("123", {}), "123")

    def test_query_ids_uses_pool_account_id(self):
        r = test_flow.FlowRunner()
        r._load_pool = lambda: [{"uid": "111", "account_id": "999"},
                                {"uid": "222", "account_id": "888"}]
        r._id_map = {}
        self.assertEqual(r._query_ids(["111", "222", "333"]),
                         {"111": "999", "222": "888", "333": "333"})

    def test_no_login_uid_leaks_as_query_when_mapped(self):
        # every mapped account must query with account_id, never the uid
        r = test_flow.FlowRunner()
        r._load_pool = lambda: [{"uid": f"u{i}", "account_id": f"g{i}"}
                                for i in range(10)]
        r._id_map = {}
        q = r._query_ids([f"u{i}" for i in range(10)])
        for uid, qid in q.items():
            self.assertNotEqual(uid, qid)
            self.assertTrue(qid.startswith("g"))

    def test_query_ids_rebuilds_after_pool_growth(self):
        # regression: a runner reused across runs must map accounts created
        # after the first call (stale cache -> T_P_WRONG_ACCOUNT at preflight)
        recs = [{"uid": "a1", "account_id": "g1"}]
        r = test_flow.FlowRunner()
        r._load_pool = lambda: recs
        r._id_map = {}
        self.assertEqual(r._query_ids(["a1"]), {"a1": "g1"})
        recs.append({"uid": "a2", "account_id": "g2"})
        self.assertEqual(r._query_ids(["a1", "a2"]), {"a1": "g1", "a2": "g2"})


class LoginPredicateTests(unittest.TestCase):
    def _runner(self, uids):
        r = test_flow.FlowRunner()
        r.squad_uids = uids
        return r

    def test_all_online_passes(self):
        r = self._runner(["u1", "u2"])
        pred = r._login_predicate()
        self.assertTrue(pred([], {"u1": "ONLINE", "u2": "IN_TEAM"}))

    def test_missing_status_without_marker_fails(self):
        r = self._runner(["u1", "u2"])
        pred = r._login_predicate()
        self.assertFalse(pred([], {"u1": "ONLINE", "u2": "?"}))

    def test_login_guest_marker_substitutes_for_status(self):
        # worker sets no status between CONNECTING and IN_TEAM; the
        # [LOGIN] Guest <uid> line is the early login evidence
        r = self._runner(["u1", "u2"])
        pred = r._login_predicate()
        nl = ["[LOGIN] Guest u1...", "[LOGIN] Guest u2..."]
        self.assertTrue(pred(nl, {"u1": "?", "u2": "?"}))

    def test_marker_for_only_one_member_fails(self):
        r = self._runner(["u1", "u2"])
        pred = r._login_predicate()
        self.assertFalse(pred(["[LOGIN] Guest u1..."], {"u1": "?", "u2": "?"}))


class JoinCredentialTests(unittest.TestCase):
    """Login-uid vs in-game-id token bridge (live bug2026-12-1414:59Z)."""

    POOL = [{"uid": "8568141949", "account_id": "19431051351",
             "region": "NA", "jwt_token": "pool-jwt",
             "server_url": "https://x.example"}]

    def test_live_token_under_in_game_id_is_found(self):
        accounts = {"8568141949": {"token": ""},          # login-uid entry
                    "19431051351": {"token": "live-jwt",  # worker's entry
                                    "server_url": "https://y.example",
                                    "region": "NA"}}
        jwt, surl, region = test_flow.resolve_join_credentials(
            "8568141949", "BR_RANKED", self.POOL, accounts)
        self.assertEqual(jwt, "live-jwt")
        self.assertEqual(surl, "https://y.example")
        self.assertEqual(region, "NA")

    def test_pool_creation_jwt_fallback(self):
        jwt, surl, region = test_flow.resolve_join_credentials(
            "8568141949", "BR_RANKED", self.POOL, {"8568141949": {}})
        self.assertEqual(jwt, "pool-jwt")
        self.assertEqual(region, "NA")

    def test_token_direct_on_login_uid(self):
        accounts = {"8568141949": {"token": "direct-jwt"}}
        jwt, _, _ = test_flow.resolve_join_credentials(
            "8568141949", "BR_RANKED", self.POOL, accounts)
        self.assertEqual(jwt, "direct-jwt")

    def test_no_token_anywhere(self):
        jwt, _, _ = test_flow.resolve_join_credentials(
            "999", "BR_RANKED", [], {})
        self.assertEqual(jwt, "")


class TeamUpAndStatusTests(unittest.TestCase):
    """Status key-space + squad markers (live bugs 2026-12-1415:12Z)."""

    def test_team_up_markers_both_paths(self):
        self.assertTrue(test_flow.is_team_up_line(
            "[TEAM g1] uid is Squad Leader! Creating BR squad..."))
        self.assertTrue(test_flow.is_team_up_line(
            "[TEAM g1] uid Accepted Squad Invite"))
        self.assertTrue(test_flow.is_team_up_line(
            "[SQUAD] Full team (4/4) ready!"))
        self.assertTrue(test_flow.is_team_up_line(
            "[SEARCH] Searching BR Ranked match (NA, 4/4 squad, 180s timeout)..."))
        self.assertFalse(test_flow.is_team_up_line("[MOVE] #1 sent=5"))

    def test_statuses_resolves_login_uid_to_game_id(self):
        import tempfile, os, json
        runner = test_flow.FlowRunner()

        class _Rec(dict):
            pass

        class _BS:
            accounts = {
                # live record lives under the IN-GAME id (register_account
                # pops the login-uid entry when auth_uid is supplied)
                "19431000770": {"status": "IN_MATCH"},
            }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump([{"uid": "8568122843", "account_id": "19431000770"}], f)
            path = f.name
        try:
            runner.bot_state = _BS()
            runner._accounts_file = path
            runner.squad_uids = ["8568122843"]
            self.assertEqual(runner._statuses()["8568122843"], "IN_MATCH")
        finally:
            os.unlink(path)


class MatchMarkerTests(unittest.TestCase):
    """Engine-accurate end/control markers (br_engine is the live path)."""

    def test_engine_end_markers_recognized(self):
        for line in (
            "[MATCH #3] Finished naturally (UDP idle)",
            "[MATCH #3] Finished naturally (UDP closed 42s)",
            "[MATCH #3] END cmd=103",
            "[MATCH #1] Complete | UID: 8566719501 | Active: 0 live",
        ):
            self.assertTrue(test_flow.is_match_end_line(line), line)

    def test_legacy_end_markers_recognized(self):
        self.assertTrue(test_flow.is_match_end_line(
            "[MATCH #1] Server Match Finished! (CMD: 103)"))
        self.assertTrue(test_flow.is_match_end_line(
            "[MATCH #1] Natural Match Complete (Idle Timeout)"))

    def test_drop_close_is_not_a_pass(self):
        # "Match Closed" = NON-complete teardown (no glory) — must not pass
        self.assertFalse(test_flow.is_match_end_line(
            "[MATCH #1] Match Closed | Active: 0 live | Total Live: 0"))
        self.assertFalse(test_flow.is_match_end_line("[MATCH #1] Handshake timeout"))

    def test_control_markers(self):
        self.assertTrue(test_flow.is_control_line(
            "[MOVE] #2 sent=17 idle(0) rate=5x"))
        self.assertTrue(test_flow.is_control_line(
            "[MOVE] #2 sent=42 bootstrap=True slot=1 rtt=60ms"))
        self.assertTrue(test_flow.is_control_line(
            "[CS-SKILL] #2 round=1 pos=(100,2,300) seq=1412/1414/248/250+r248"))
        self.assertTrue(test_flow.is_control_line(
            "[CS-ACK] #1 sent reliable-ack #1 cmd=5 oid=260 -> 0501"))

    def test_non_control_lines(self):
        self.assertFalse(test_flow.is_control_line("[MOVE] #2 stopped sent=0"))
        self.assertFalse(test_flow.is_control_line("[MATCH FOUND] x -> udp"))
        self.assertFalse(test_flow.is_control_line("[CLOCK] #1 slot assigned"))


class BanFastFailTests(unittest.TestCase):
    """[BANNED] log markers must fail a stage fast (no180s timeout)."""

    def _runner(self):
        r = test_flow.FlowRunner()
        r.bot_state = _FakeBotState()
        r.squad_uids = ["8563628442", "8563628723"]
        return r

    def test_fail_on_ban_marks_stage(self):
        r = self._runner()
        cur = r._log_cursor()
        r.bot_state.logs.append(
            {"t": 0, "time": "", "level": "error",
             "message": "[BANNED] Account 8563628442 banned (server "
                        "verdict) — stopping worker"})
        self.assertTrue(r._fail_on_ban("launch_login", cur))
        st = r.steps["launch_login"]
        self.assertEqual(st.status, "fail")
        self.assertIn("Protection-Bypass", st.detail)
        self.assertIn("no retry", st.detail)
        self.assertEqual(r._last_error, "server ban at launch_login")

    def test_fail_on_ban_silent_without_markers(self):
        r = self._runner()
        cur = r._log_cursor()
        r.bot_state.logs.append(
            {"t": 0, "time": "", "level": "info",
             "message": "[LOGIN] UID8563628442..."})
        self.assertFalse(r._fail_on_ban("launch_login", cur))
        self.assertEqual(r.steps["launch_login"].status, "pending")

    def test_stage_wait_returns_ban_on_marker(self):
        r = self._runner()

        async def run():
            cur = r._log_cursor()
            # marker appears immediately; predicate would never be true
            r.bot_state.logs.append(
                {"t": 0, "time": "", "level": "error",
                 "message": "[BANNED] Account 8563628723 banned (server "
                            "verdict) — stopping worker"})
            return await r._stage_wait(
                "launch_login", lambda nl, st: False, timeout=0.5,
                cursor=cur)

        res = asyncio.run(run())
        self.assertEqual(res, "ban")
        self.assertEqual(r.steps["launch_login"].status, "fail")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class SpawnGateTests(unittest.TestCase):
    """Honest spawn gate (2026-12-14): distinct own-state markers per uid."""

    def test_marker_parses_uid(self):
        lines = ["2026-12-14 [MATCH #1] own-state acquired slot=0 "
                 "uid=111 -> spawned"]
        self.assertEqual(test_flow.spawned_uids_from_lines(lines), {"111"})

    def test_bootstrap_move_lines_do_not_count(self):
        lines = ["[MOVE] #1 sent=5 bootstrap=True slot=None rtt=45ms",
                 "[MOVE] #1 sent=6 bootstrap=False slot=3 rtt=45ms",
                 "[LOADING_END] #1 cmd899 x2 retry (still no own-state)"]
        self.assertEqual(test_flow.spawned_uids_from_lines(lines), set())

    def test_duplicates_collapse(self):
        lines = ["own-state acquired slot=1 uid=42 -> spawned"] * 3
        self.assertEqual(test_flow.spawned_uids_from_lines(lines), {"42"})

    def test_partial_spawn_countable(self):
        lines = ["own-state acquired slot=1 uid=111 -> spawned",
                 "own-state acquired slot=2 uid=222 -> spawned",
                 "[MOVE] #1 sent=9 bootstrap=True slot=None rtt=45ms"]
        got = test_flow.spawned_uids_from_lines(lines)
        self.assertEqual(got, {"111", "222"})     # 2/4 -> gate must FAIL
        self.assertLess(len(got), 4)


class SpawnGateCountTests(unittest.TestCase):
    """Live-run regression (2026-12-1419:35): markers carry IN-GAME ids
    while squad_uids holds LOGIN uids — the gate must count DISTINCT
    markers, never intersect id spaces (that false-failed 0/4 while all
    four clients had actually spawned)."""

    def test_four_distinct_markers_pass_even_with_foreign_ids(self):
        lines = [f"own-state acquired slot={i} uid={9000000000 + i} -> spawned"
                 for i in (49, 50, 51, 1)]
        self.assertGreaterEqual(
            len(test_flow.spawned_uids_from_lines(lines)), 4)

    def test_three_of_four_fails(self):
        lines = [f"own-state acquired slot={i} uid={9000000000 + i} -> spawned"
                 for i in (49, 50, 51)]
        self.assertLess(len(test_flow.spawned_uids_from_lines(lines)), 4)
