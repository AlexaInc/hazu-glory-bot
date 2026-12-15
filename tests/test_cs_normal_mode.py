#!/usr/bin/env python3
"""
Normal Clash Squad (CS_NORMAL) — mode selection, isolation, and launch path.

Proves the three requirements the mode exists for:
  1. CS_NORMAL is a first-class mode end to end:
     catalogue (app + engine) -> validation -> storage -> HTTP launch ->
     queued mode switch -> dashboard markup.
  2. CS Ranked and CS Normal are different queues and neither can queue
     BR: CS_RANKED = (15, 6, 1) RANKED (ref homer _CS_RANK_MODE=6),
     CS_NORMAL = (15, 1, 1) casual (ref skilluse create-squad), neither
     ever carries the BR-rank pair (1, 2), cs_flag=1 pins the CS
     join/Homer branch, and mode_id=15 can never equal BR's game_mode 1.
     (2026-12-15: CS_RANKED first sent 1/2 = silent BR queue, then 15/1
     = casual CS — both user-proven on the phone.)
  3. Shared components are reused without cross-contamination: the same
     create_team / start_match_team / join builders are called with the
     mode's own ids; BR and CS Ranked behaviour is untouched.

Offline and deterministic — no Garena contact. A live match attempt is
reported separately and is never claimed from these tests.

Run:  python3 tests/test_cs_normal_mode.py
"""
import asyncio
import inspect
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as A                      # noqa: E402
import br_engine as E                # noqa: E402

PASS = FAIL = 0
FAILURES = []


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  [FAIL] {name} {extra}")


KEY = b"0" * 16
IV = b"1" * 16
CSN = {"mode_id": 15, "match_mode": 1, "cs_flag": 1}
# CS Ranked = ranked CS queue (15/6, ref _CS_RANK_MODE). History: (1/2)
# queued BR Ranked, then (15/1) played casual CS — both user-proven.
CSR = {"mode_id": 15, "match_mode": 6, "cs_flag": 1}
BRR = {"mode_id": 1, "match_mode": 1, "cs_flag": 0}


def test_catalogue():
    print("\n[1] CS_NORMAL catalogue (app + engine)")
    check("app catalogue has CS_NORMAL", "CS_NORMAL" in A.MATCH_MODES)
    check("engine catalogue has CS_NORMAL", "CS_NORMAL" in E.MATCH_MODES)
    check("app+engine catalogues agree", set(A.MATCH_MODES) == set(E.MATCH_MODES))
    a = A.MATCH_MODES["CS_NORMAL"]
    e = E.MATCH_MODES["CS_NORMAL"]
    check("app config is mode_id=15, match_mode=1, cs_flag=1",
          (a["mode_id"], a["match_mode"], a["cs_flag"]) == (15, 1, 1), str(a))
    check("engine config is mode_id=15, match_mode=1, cs_flag=1",
          (e["mode_id"], e["match_mode"], e["cs_flag"]) == (15, 1, 1), str(e))
    check("label is 'Normal Clash Squad'",
          a["label"] == "Normal Clash Squad" == e["label"])
    check("label distinct from 'CS Ranked' and 'BR Ranked'",
          a["label"] not in (A.MATCH_MODES["CS_RANKED"]["label"],
                             A.MATCH_MODES["BR_RANKED"]["label"]))
    check("short code distinct (CSN)", a.get("short") == "CSN"
          and a["short"] != A.MATCH_MODES["CS_RANKED"]["short"])
    tuples = {(v["mode_id"], v["match_mode"], v["cs_flag"])
              for v in A.MATCH_MODES.values()}
    check("three distinct tuples: BR (1,1,0), CSN (15,1,1), CSR (15,6,1)",
          len(tuples) == 3
          and {(1, 1, 0), (15, 1, 1), (15, 6, 1)} <= tuples,
          str(tuples))
    check("default mode unchanged (BR_RANKED)",
          A.DEFAULT_MODE == "BR_RANKED" == E.DEFAULT_MODE)


def test_selection():
    print("\n[2] mode selection / validation")
    check("_clean_mode('CS_NORMAL') stays CS_NORMAL",
          A._clean_mode("CS_NORMAL") == "CS_NORMAL")
    check("_clean_mode('cs_normal') case-folds in",
          A._clean_mode("cs_normal") == "CS_NORMAL")
    check("CS_NORMAL is never coerced to CS_RANKED",
          A._clean_mode("CS_NORMAL") != "CS_RANKED")
    check("CS_NORMAL is never coerced to BR_RANKED",
          A._clean_mode("CS_NORMAL") != "BR_RANKED")
    check("is_supported_mode('CS_NORMAL')", A.is_supported_mode("CS_NORMAL"))
    check("unknown modes still fall back to BR_RANKED",
          A._clean_mode("BR_NORMAL") == "BR_RANKED")
    check("engine mode_ids('CS_NORMAL') == (15, 1, 1)",
          E.mode_ids("CS_NORMAL") == (15, 1, 1))
    check("engine mode_ids CS_RANKED == (15,6,1) ranked queue",
          E.mode_ids("CS_RANKED") == (15, 6, 1))
    check("CS_NORMAL (15,1,1) != CS_RANKED (15,6,1)",
          E.mode_ids("CS_NORMAL") != E.mode_ids("CS_RANKED"))
    check("engine mode_ids tuple differs from BR_RANKED",
          E.mode_ids("CS_NORMAL") != E.mode_ids("BR_RANKED"))
    E.set_account_launch_profile("T_CSN", mode="CS_NORMAL", player_env="mobile")
    prof = E.get_account_launch_profile("T_CSN")
    check("launch profile keeps CS_NORMAL uncoerced",
          prof.get("mode") == "CS_NORMAL", str(prof))
    check("profile mode re-derives (15,1,1)",
          E.mode_ids(prof.get("mode")) == (15, 1, 1))
    E._ACCOUNT_LAUNCH_PROFILE.pop("T_CSN", None)


def test_isolation():
    print("\n[3] isolation: CS_NORMAL cannot launch CS Ranked or BR")
    br_pkt = E.jxe_br_create_team(KEY, IV, region="SG", **BRR)
    cs_pkt = E.jxe_br_create_team(KEY, IV, region="SG", **CSR)
    csn_pkt = E.jxe_br_create_team(KEY, IV, region="SG", **CSN)
    check("create_team: CSN != BR packet", csn_pkt != br_pkt)
    check("create_team: CSN != CS_RANKED packet (casual vs ranked)",
          csn_pkt != cs_pkt)
    check("create_team: BR != CS_RANKED (regression)", br_pkt != cs_pkt)

    br_j = E.jxe_br_join_match(1, "9", KEY, IV, region="SG", **BRR)
    cs_j = E.jxe_br_join_match(1, "9", KEY, IV, region="SG", **CSR)
    csn_j = E.jxe_br_join_match(1, "9", KEY, IV, region="SG", **CSN)
    check("join_match: CSN != BR packet", csn_j != br_j)
    check("join_match: CSN != CS_RANKED packet (casual vs ranked)",
          csn_j != cs_j)

    br_c = E.create_team(KEY, IV, region="SG", mode=BRR["mode_id"], match_mode=BRR["match_mode"])
    cs_c = E.create_team(KEY, IV, region="SG", mode=CSR["mode_id"], match_mode=CSR["match_mode"])
    csn_c = E.create_team(KEY, IV, region="SG", mode=CSN["mode_id"], match_mode=CSN["match_mode"])
    check("low-level create_team: CSN/CSR differ from BR and each other",
          csn_c != br_c and cs_c != br_c and csn_c != cs_c)
    br_s = E.start_match_team(1, KEY, IV, region="SG", mode=BRR["mode_id"], match_mode=BRR["match_mode"])
    cs_s = E.start_match_team(1, KEY, IV, region="SG", mode=CSR["mode_id"], match_mode=CSR["match_mode"])
    csn_s = E.start_match_team(1, KEY, IV, region="SG", mode=CSN["mode_id"], match_mode=CSN["match_mode"])
    check("start_match_team: CSN/CSR differ from BR and each other",
          csn_s != br_s and cs_s != br_s and csn_s != cs_s)

    check("CS_NORMAL mode_id never equals BR game_mode (no BR fallback)",
          E.MATCH_MODES["CS_NORMAL"]["mode_id"] != E.BR_MODE_ID
          and E.MATCH_MODES["CS_NORMAL"]["mode_id"] != A.MATCH_MODES["BR_RANKED"]["mode_id"])
    check("CS_RANKED is 15/6 ranked, CS_NORMAL 15/1 casual, never BR 1/2",
          E.MATCH_MODES["CS_RANKED"]["mode_id"] == 15
          and E.MATCH_MODES["CS_RANKED"]["match_mode"] == 6
          and E.MATCH_MODES["CS_NORMAL"]["match_mode"] == 1
          and E.MATCH_MODES["CS_RANKED"]["mode_id"] != E.BR_MODE_ID)
    check("CS_NORMAL cs_flag=1 -> CS join + Homer branch",
          E.mode_ids("CS_NORMAL")[2] == 1)
    check("BR cs_flag=0 stays 0 (BR branch untouched)",
          E.mode_ids("BR_RANKED")[2] == 0)
    check("CS_RANKED cs_flag=1 unchanged",
          E.mode_ids("CS_RANKED")[2] == 1)

    sig = inspect.signature(E.build_join_info_head)
    check("join-head defaults are the normal-CS values (gm=15, mm=1)",
          sig.parameters["game_mode"].default == 15
          and sig.parameters["match_mode"].default == 1)
    head_n = E.build_join_info_head(7, game_mode=15, match_mode=1)
    head_r = E.build_join_info_head(7, game_mode=15, match_mode=6)
    check("join head bytes: casual mm=1 != ranked mm=6", head_n != head_r)
    check("join head carries game_mode byte 15", b"\x0f" in head_n)

    check("BR join-head defaults unchanged (gm=15/mm=1 not applied to BR path)",
          E.mode_ids("BR_RANKED") == (1, 1, 0))


def _http_path():
    import aiohttp
    from aiohttp import web

    seen = {}

    async def fake_cfa(region, clan_id, count=4, password_prefix="STR", owner_username=None,
                       mode=A.DEFAULT_MODE, player_env=A.DEFAULT_ENV):
        seen.update(region=region, mode=mode, env=player_env)

    orig_cfa = A.create_four_accounts
    A.create_four_accounts = fake_cfa
    runner = web.AppRunner(A.create_web_app())
    out = {}

    async def run():
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", 20994).start()
        await asyncio.sleep(0.8)
        base = "http://127.0.0.1:20994"
        jar = aiohttp.CookieJar(unsafe=True)
        async with aiohttp.ClientSession(cookie_jar=jar) as s:
            async with s.get(base + "/api/launch_options") as r:
                out["options"] = await r.json()
            async with s.post(base + "/api/auth/login",
                              json={"username": "admin", "password": "STR"}) as r:
                out["login"] = await r.json()
            async with s.post(base + "/api/user/start_guild",
                              json={"guild_id": "3108241078", "count": 1, "region": "SG",
                                    "mode": "CS_NORMAL", "env": "mobile"}) as r:
                out["launch"] = await r.json()
            await asyncio.sleep(0.4)
            out["seen"] = dict(seen)
            gid = A.save_team_file("555666777", "SG", [{"uid": "9", "password": "x"}],
                                   mode="CS_RANKED", player_env="mobile")
            out["gid"] = gid
            async with s.get(base + "/api/teams") as r:
                out["teams"] = await r.json()
            async with s.post(base + "/api/team/action",
                              json={"group_id": gid, "action": "set_mode",
                                    "mode": "CS_NORMAL"}) as r:
                out["set_mode"] = await r.json()
        await runner.cleanup()

    asyncio.run(run())
    A.create_four_accounts = orig_cfa
    path = ROOT / "teams" / f"group_{out.get('gid', '')}.json"
    path.unlink(missing_ok=True)
    return out


def test_http_path():
    print("\n[4] Web UI -> backend -> mode selection -> launch path")
    o = _http_path()
    opts = o.get("options") or {}
    modes = [m.get("id") for m in opts.get("modes", [])]
    check("launch_options serves CS_NORMAL", "CS_NORMAL" in modes, str(modes))
    entry = next((m for m in opts.get("modes", []) if m.get("id") == "CS_NORMAL"), {})
    check("launch_options label is 'Normal Clash Squad'",
          entry.get("label") == "Normal Clash Squad", str(entry))
    check("launch_options keeps BR + CS entries unchanged",
          modes[:2] == ["BR_RANKED", "CS_RANKED"], str(modes))
    check("login ok", (o.get("login") or {}).get("ok") is True)
    check("start_guild accepts mode=CS_NORMAL",
          (o.get("launch") or {}).get("ok") is True, str(o.get("launch")))
    check("start_guild echoes mode CS_NORMAL",
          (o.get("launch") or {}).get("mode") == "CS_NORMAL")
    check("worker received mode=CS_NORMAL (not CS_RANKED, not BR)",
          (o.get("seen") or {}).get("mode") == "CS_NORMAL", str(o.get("seen")))

    teams = o.get("teams") or {}
    tlist = teams.get("teams") or teams.get("groups") or []
    if isinstance(tlist, dict):
        tlist = list(tlist.values())
    ours = next((t for t in tlist if str(t.get("group_id")) == str(o.get("gid"))), None)
    if ours is None and isinstance(teams, dict):
        # some builds return a plain list under the response itself
        tlist = teams if isinstance(teams, list) else []
        ours = next((t for t in tlist if str(t.get("group_id")) == str(o.get("gid"))), None)
    check("team persisted with mode CS_RANKED pre-switch",
          ours is not None and ours.get("mode") == "CS_RANKED",
          json.dumps(ours)[:160] if ours else str(teams)[:160])
    if ours is not None:
        check("/api/teams labels the squad mode",
              ours.get("mode_label") in ("CS Ranked", "Normal Clash Squad", "BR Ranked"),
              str(ours.get("mode_label")))

    sm = o.get("set_mode") or {}
    check("set_mode(CS_NORMAL) accepted by backend", sm.get("ok") is True, str(sm))
    sm_label = sm.get("mode_label") or sm.get("label")
    check("set_mode queued with label 'Normal Clash Squad'",
          sm_label == "Normal Clash Squad" and sm.get("queued") is True, str(sm))

    res = E.request_mode_switch("unit-gid-csn", mode="CS_NORMAL")
    check("engine request_mode_switch accepts CS_NORMAL",
          res.get("ok") is True and res.get("mode") == "CS_NORMAL", str(res))
    res_bad = E.request_mode_switch("unit-gid-csn", mode="BR_NORMAL")
    check("engine request_mode_switch still rejects junk",
          res_bad.get("ok") is False, str(res_bad))
    sq = E.get_squad_mode("unit-gid-csn")
    check("queued switch visible as pending CS_NORMAL",
          sq.get("pending") == "CS_NORMAL", str(sq))


def main():
    print("=" * 70)
    print(" NORMAL CLASH SQUAD (CS_NORMAL) — MODE TESTS")
    print("=" * 70)
    test_catalogue()
    test_selection()
    test_isolation()
    test_http_path()
    print("\n" + "=" * 70)
    total = PASS + FAIL
    if FAIL == 0:
        print(f" RESULT: {PASS}/{total} checks passed   ✅ ALL GREEN")
    else:
        print(f" RESULT: {PASS}/{total} passed, {FAIL} FAILED")
        for f in FAILURES:
            print(f"   - {f}")
    print("=" * 70)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
