#!/usr/bin/env python3
"""
HAZU BOT — match mode + player environment test suite (offline).

Verifies the new launch controls end to end without touching Garena:
  1. catalogues        - MATCH_MODES / PLAYER_ENVS in app.py + br_engine.py agree
  2. validation        - unknown mode/env falls back instead of crashing
  3. packet layer      - BR_RANKED and CS_RANKED produce *different* packets
  4. device layer      - emulator/tablet profiles replace the mobile fingerprint
  5. HTTP              - /api/launch_options shape
  6. storage           - mode/env survive save_team_file -> /api/teams
  7. markup            - the dashboard actually contains the two controls

Run:  python3 tests/test_mode_env.py
"""
import asyncio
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


def test_catalogues():
    print("\n[1] mode / environment catalogues")
    check("app has BR_RANKED + CS_RANKED + CS_NORMAL",
          set(A.MATCH_MODES) == {"BR_RANKED", "CS_RANKED", "CS_NORMAL"})
    check("engine catalogue matches app", set(E.MATCH_MODES) == set(A.MATCH_MODES))
    check("BR ids are (1,1,0)", A.MATCH_MODES["BR_RANKED"]["mode_id"] == 1
          and A.MATCH_MODES["BR_RANKED"]["match_mode"] == 1
          and A.MATCH_MODES["BR_RANKED"]["cs_flag"] == 0)
    check("CS_RANKED ids are (15,6,1) — ranked CS (ref _CS_RANK_MODE=6)",
          A.MATCH_MODES["CS_RANKED"]["mode_id"] == 15
          and A.MATCH_MODES["CS_RANKED"]["match_mode"] == 6
          and A.MATCH_MODES["CS_RANKED"]["cs_flag"] == 1)
    check("CS_NORMAL ids are (15,1,1)", A.MATCH_MODES["CS_NORMAL"]["mode_id"] == 15
          and A.MATCH_MODES["CS_NORMAL"]["match_mode"] == 1
          and A.MATCH_MODES["CS_NORMAL"]["cs_flag"] == 1)
    check("CS_NORMAL label distinct from CS Ranked",
          A.MATCH_MODES["CS_NORMAL"]["label"] != A.MATCH_MODES["CS_RANKED"]["label"]
          and A.MATCH_MODES["CS_NORMAL"]["label"] == "Normal Clash Squad")
    tuples = {(v["mode_id"], v["match_mode"], v["cs_flag"])
              for v in A.MATCH_MODES.values()}
    check("three distinct tuples: BR (1,1,0), CSN (15,1,1), CSR (15,6,1)",
          len(tuples) == 3
          and {(1, 1, 0), (15, 1, 1), (15, 6, 1)} <= tuples,
          str(tuples))
    check("default mode is BR_RANKED", A.DEFAULT_MODE == "BR_RANKED" == E.DEFAULT_MODE)
    check("environments are mobile/tablet/emulator",
          set(A.PLAYER_ENVS) == {"mobile", "tablet", "emulator"} == set(E.PLAYER_ENVS))
    check("default env is mobile", A.DEFAULT_ENV == "mobile" == E.DEFAULT_ENV)


def test_validation():
    print("\n[2] input validation")
    check("_clean_mode('cs_ranked') -> CS_RANKED", A._clean_mode("cs_ranked") == "CS_RANKED")
    check("_clean_mode('cs_normal') -> CS_NORMAL (no silent coercion)",
          A._clean_mode("cs_normal") == "CS_NORMAL")
    check("_clean_mode never maps CS_NORMAL onto CS_RANKED",
          A._clean_mode("CS_NORMAL") != "CS_RANKED")
    check("is_supported_mode accepts CS_NORMAL", A.is_supported_mode("CS_NORMAL"))
    check("_clean_mode('HACK') falls back", A._clean_mode("HACK") == "BR_RANKED")
    check("_clean_mode(None) falls back", A._clean_mode(None) == "BR_RANKED")
    check("_clean_env('EMULATOR') -> emulator", A._clean_env("EMULATOR") == "emulator")
    check("_clean_env('toaster') falls back", A._clean_env("toaster") == "mobile")
    check("_clean_env(None) falls back", A._clean_env(None) == "mobile")
    check("is_supported_mode rejects junk", not A.is_supported_mode("nope"))
    check("is_supported_env accepts tablet", A.is_supported_env("tablet"))


def test_packets():
    print("\n[3] packet builders honour the mode")
    br = A.MATCH_MODES["BR_RANKED"]
    cs = A.MATCH_MODES["CS_RANKED"]
    br_pkt = E.jxe_br_create_team(KEY, IV, region="SG", **{k: br[k] for k in ("mode_id", "match_mode", "cs_flag")})
    cs_pkt = E.jxe_br_create_team(KEY, IV, region="SG", **{k: cs[k] for k in ("mode_id", "match_mode", "cs_flag")})
    check("create_team packets differ BR vs CS", br_pkt != cs_pkt)
    br_join = E.jxe_br_join_match(1, "9", KEY, IV, region="SG", **{k: br[k] for k in ("mode_id", "match_mode", "cs_flag")})
    cs_join = E.jxe_br_join_match(1, "9", KEY, IV, region="SG", **{k: cs[k] for k in ("mode_id", "match_mode", "cs_flag")})
    check("join_match packets differ BR vs CS", br_join != cs_join)
    check("engine mode_ids agrees with app", E.mode_ids("CS_RANKED") == (cs["mode_id"], cs["match_mode"], cs["cs_flag"]))
    csn = A.MATCH_MODES["CS_NORMAL"]
    csn_pkt = E.jxe_br_create_team(KEY, IV, region="SG", **{k: csn[k] for k in ("mode_id", "match_mode", "cs_flag")})
    csn_join = E.jxe_br_join_match(1, "9", KEY, IV, region="SG", **{k: csn[k] for k in ("mode_id", "match_mode", "cs_flag")})
    check("create_team CS_NORMAL differs from BR", csn_pkt != br_pkt)
    check("create_team CS_RANKED differs from BR (BR-lie regression)",
          cs_pkt != br_pkt)
    check("create_team CS_NORMAL differs from CS_RANKED (casual vs ranked)",
          csn_pkt != cs_pkt)
    check("join_match CS_NORMAL/CS_RANKED differ from BR",
          csn_join != br_join and cs_join != br_join)
    check("join_match CS_NORMAL differs from CS_RANKED",
          csn_join != cs_join)
    check("engine mode_ids CS_NORMAL == (15,1,1)", E.mode_ids("CS_NORMAL") == (15, 1, 1))
    check("CS_NORMAL mode_id is never BR_MODE_ID",
          E.MATCH_MODES["CS_NORMAL"]["mode_id"] != E.BR_MODE_ID)


def test_devices():
    print("\n[4] device fingerprint profiles")
    E.set_account_launch_profile("T_MOBILE", mode="BR_RANKED", player_env="mobile")
    E.set_account_launch_profile("T_EMU", mode="CS_RANKED", player_env="emulator")
    E.set_account_launch_profile("T_TAB", mode="BR_RANKED", player_env="tablet")
    mob = E.get_device_for_account("T_MOBILE")
    emu = E.get_device_for_account("T_EMU")
    tab = E.get_device_for_account("T_TAB")
    check("emulator model is the Android emulator image", emu["model"] == E.EMULATOR_PROFILE["model"])
    check("emulator flagged emu=True", emu.get("emu") is True)
    check("tablet model is a tablet", tab["model"] == E.TABLET_PROFILE["model"])
    check("mobile fingerprint unchanged", mob["model"] != emu["model"])
    check("emulator GPU renderer set", "Emulator" in emu["gpu_renderer"])
    check("profile registry round-trips",
          E.get_account_launch_profile("T_EMU") == {"mode": "CS_RANKED", "env": "emulator"})
    E._ACCOUNT_LAUNCH_PROFILE.pop("T_MOBILE", None)
    E._ACCOUNT_LAUNCH_PROFILE.pop("T_EMU", None)
    E._ACCOUNT_LAUNCH_PROFILE.pop("T_TAB", None)


async def _launch_through_http():
    import aiohttp
    from aiohttp import web

    seen = {}

    async def fake_cfa(region, clan_id, count=4, password_prefix="STR", owner_username=None,
                       mode=A.DEFAULT_MODE, player_env=A.DEFAULT_ENV):
        seen.update(region=region, mode=mode, env=player_env)

    A.create_four_accounts = fake_cfa
    runner = web.AppRunner(A.create_web_app())
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 20993).start()
    await asyncio.sleep(0.8)
    base = "http://127.0.0.1:20993"
    jar = aiohttp.CookieJar(unsafe=True)
    out = {}
    async with aiohttp.ClientSession(cookie_jar=jar) as s:
        async with s.get(base + "/api/launch_options") as r:
            out["options"] = await r.json()
        async with s.post(base + "/api/auth/login", json={"username": "admin", "password": "STR"}) as r:
            out["login"] = await r.json()
        async with s.post(base + "/api/user/start_guild",
                          json={"guild_id": "555000111", "count": 1, "region": "SG",
                                "mode": "CS_RANKED", "env": "emulator"}) as r:
            out["launch"] = await r.json()
        await asyncio.sleep(0.4)
        out["seen"] = dict(seen)
        async with s.post(base + "/api/user/start_guild",
                          json={"guild_id": "555000112", "count": 1, "region": "SG",
                                "mode": "NOPE", "env": "toaster"}) as r:
            out["bad"] = await r.json()
        await asyncio.sleep(0.4)
        out["seen_fallback"] = dict(seen)
        async with s.post(base + "/api/user/start_guild",
                          json={"guild_id": "555000113", "count": 1, "region": "SG",
                                "mode": "CS_NORMAL", "env": "mobile"}) as r:
            out["launch_csn"] = await r.json()
        await asyncio.sleep(0.4)
        out["seen_csn"] = dict(seen)
    await runner.cleanup()
    return out


def test_http():
    print("\n[5] HTTP surface")
    o = asyncio.run(_launch_through_http())
    opts = o["options"]
    check("/api/launch_options ok", opts.get("ok") is True)
    check("modes list has 3 entries incl CS_NORMAL",
          [m["id"] for m in opts["modes"]] == ["BR_RANKED", "CS_RANKED", "CS_NORMAL"])
    check("environments list has 3 entries",
          [e["id"] for e in opts["environments"]] == ["emulator", "tablet", "mobile"])
    check("regions list still has 10 incl SG", len(opts["regions"]) == 10 and "SG" in opts["regions"])
    check("login ok", o["login"].get("ok") is True)
    check("start_guild accepted CS + emulator", o["launch"].get("ok") is True, str(o["launch"]))
    check("start_guild echoes mode", o["launch"].get("mode") == "CS_RANKED")
    check("start_guild echoes env", o["launch"].get("env") == "emulator")
    check("worker received CS_RANKED", o["seen"].get("mode") == "CS_RANKED", str(o["seen"]))
    check("worker received emulator", o["seen"].get("env") == "emulator", str(o["seen"]))
    check("unknown mode/env sanitised", o["seen_fallback"].get("mode") == "BR_RANKED"
          and o["seen_fallback"].get("env") == "mobile", str(o["seen_fallback"]))
    check("start_guild accepted CS_NORMAL", o["launch_csn"].get("ok") is True, str(o["launch_csn"]))
    check("start_guild echoes CS_NORMAL", o["launch_csn"].get("mode") == "CS_NORMAL")
    check("worker received CS_NORMAL uncoerced",
          o["seen_csn"].get("mode") == "CS_NORMAL", str(o["seen_csn"]))


def test_storage_and_markup():
    print("\n[6] storage + dashboard markup")
    gid = A.save_team_file("999888777", "SG", [{"uid": "1", "password": "x"}],
                           mode="CS_RANKED", player_env="emulator")
    path = ROOT / "teams" / f"group_{gid}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    check("team file stores mode", data.get("mode") == "CS_RANKED")
    check("team file stores env", data.get("env") == "emulator")
    path.unlink(missing_ok=True)

    gid2 = A.save_team_file("999888776", "SG", [{"uid": "2", "password": "y"}],
                            mode="CS_NORMAL", player_env="mobile")
    path2 = ROOT / "teams" / f"group_{gid2}.json"
    data2 = json.loads(path2.read_text(encoding="utf-8"))
    check("team file stores CS_NORMAL uncoerced", data2.get("mode") == "CS_NORMAL")
    path2.unlink(missing_ok=True)

    dash = (ROOT / "templates" / "dashboard.html").read_text(encoding="utf-8")
    check("dashboard has #g-mode select", 'id="g-mode"' in dash)
    check("dashboard offers CS Ranked option", 'value="CS_RANKED"' in dash)
    check("dashboard offers Normal Clash Squad option", 'value="CS_NORMAL"' in dash)
    check("dashboard labels CS_NORMAL distinctly",
          '"CS_NORMAL": "Normal Clash Squad"' in dash)
    check("dashboard squad badge distinguishes CS NORMAL",
          '"CS NORMAL"' in dash)
    check("dashboard has environment toggle", 'id="g-env-toggle"' in dash)
    check("toggle exposes all 3 envs",
          all(f'data-env="{e}"' in dash for e in ("mobile", "tablet", "emulator")))
    check("launch request sends mode + env",
          "mode: _hzGetMode(), env: _hzGetEnv()" in dash)
    check("squad card renders mode chip", "ch-pill mode" in dash)
    check("details modal shows mode/env row", "Match Mode / Env" in dash)
    check("Font Awesome served locally", "/assets/fontawesome/css/all.min.css" in dash)
    check("font files exist",
          (ROOT / "assets/fontawesome/webfonts/fa-solid-900.woff2").exists())


def main():
    print("=" * 70)
    print(" HAZU BOT — MATCH MODE + PLAYER ENV TESTS")
    print("=" * 70)
    test_catalogues()
    test_validation()
    test_packets()
    test_devices()
    test_http()
    test_storage_and_markup()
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
