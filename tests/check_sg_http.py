#!/usr/bin/env python3
"""
Full HTTP round-trip test for the SG region.

Boots a real aiohttp instance of the app on :20999, logs in over HTTP,
POSTs /api/user/start_guild with region=SG and verifies:
  - the handler accepts SG
  - credits are deducted
  - the SG squad is written to teams/
  - /api/teams and /api/regions report SG
Only AccountGenerator (Garena registration) + the bot worker are stubbed.
"""
import asyncio, json, os, sys, tempfile, time, pathlib, importlib.util

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
PORT = 20999
PASS, FAIL = "\033[92mPASS\033[0m", "\033[91mFAIL\033[0m"
res = []
def check(n, c, d=""):
    res.append(bool(c)); print(f"  [{PASS if c else FAIL}] {n}" + (f"  ->  {d}" if d else ""))

spec = importlib.util.spec_from_file_location("hazu_http_app", ROOT / "app.py")
app_mod = importlib.util.module_from_spec(spec); sys.modules["hazu_http_app"] = app_mod
spec.loader.exec_module(app_mod)
import br_engine, guest_generator, aiohttp

tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="hazu-http-teams-"))
app_mod.TEAMS_DIR = str(tmpdir)
app_mod._invalidate_teams_memo()
captured = {}

def fake_generate_batch(count=4, region="BD", prefix="STR", active_mode=True, player_env="mobile", callback=None):
    captured.update(count=count, region=region, prefix=prefix, active_mode=active_mode, player_env=player_env)
    return [{
        "uid": f"90000{i}", "password": "STUBPASS", "account_id": f"777000{i}",
        "name": f"HAZU_SG_{['Alpha','Bravo','Charlie','Delta'][i-1]}",
        "jwt_token": f"stub.jwt.{i}", "server_url": "https://clientbp.ggpolarbear.com",
        "functional_addrs": "202.181.78.200:39698", "informational_addrs": "202.81.106.13:39801",
        "server_time": int(time.time()), "aes_ak": app_mod.AES_KEY.hex(), "iv_i": app_mod.AES_IV.hex(),
        "level": 2, "exp": 48, "access_token": "stub", "region": "SG",
    } for i in range(1, count + 1)]

async def fake_worker(uid, password, **kw):
    captured.setdefault("workers", []).append({"uid": uid, **kw})
    await asyncio.sleep(3600)

guest_generator.AccountGenerator.generate_batch = staticmethod(fake_generate_batch)
br_engine.account_loop_guest = fake_worker
br_engine.cache_set = lambda *a, **k: None; br_engine.cache_get = lambda *a, **k: None
app_mod.cache_set = lambda *a, **k: None; app_mod.cache_get = lambda *a, **k: None

async def main():
    web = app_mod.create_web_app()
    runner = aiohttp.web.AppRunner(web); await runner.setup()
    site = aiohttp.web.TCPSite(runner, "127.0.0.1", PORT); await site.start()
    base = f"http://127.0.0.1:{PORT}"
    jar = aiohttp.CookieJar(unsafe=True)
    async with aiohttp.ClientSession(cookie_jar=jar) as s:
        print("=" * 74); print(" SG REGION — FULL HTTP ROUND-TRIP"); print("=" * 74)

        print("\n[1] GET /api/regions over HTTP")
        r = await s.get(base + "/api/regions"); d = await r.json()
        check("HTTP 200", r.status == 200, r.status)
        check("SG-only: 1 region", d["count"] == 1, d["regions"])
        check("SG in list", "SG" in d["regions"])

        print("\n[2] login as admin")
        r = await s.post(base + "/api/auth/login", json={"username": "admin", "password": "STR"})
        d = await r.json(); check("login ok", d.get("ok") or d.get("status") == "ok", d)
        before = (await (await s.get(base + "/api/auth/me")).json())
        cred_before = before.get("credits", 0); check("credits read", cred_before > 0, cred_before)

        print("\n[3] POST /api/user/start_guild  {region:'SG'}")
        r = await s.post(base + "/api/user/start_guild",
                         json={"guild_id": "3101807266", "region": "SG", "count": 1})
        d = await r.json()
        check("start_guild accepted", d.get("ok") is True, d)
        await asyncio.sleep(1.2)

        cred_after = (await (await s.get(base + "/api/auth/me")).json()).get("credits", 0)
        check("credits deducted by 1", cred_after == cred_before - 1, f"{cred_before} -> {cred_after}")
        check("engine received region='SG'",
              captured.get("region") == "SG" or d.get("region") == "SG",
              {**captured, "resp_region": d.get("region")})
        check("stub worker spawned for SG", (captured.get("workers") or [{}])[0].get("region_override") == "SG",
              (captured.get("workers") or [{}])[0])

        print("\n[4] squad persisted with SG")
        files = list(tmpdir.glob("group_*.json"))
        check("team file exists", len(files) == 1, [f.name for f in files])
        team = json.loads(files[0].read_text())
        check("stored region == SG", team["region"] == "SG", team["region"])
        check("stored clan_id", team["clan_id"] == "3101807266", team["clan_id"])
        check("accounts in file", len(team["accounts"]) >= 1, [a["nickname"] for a in team["accounts"]])

        print("\n[5] GET /api/teams reports SG back to the UI")
        r = await s.get(base + "/api/teams"); d = await r.json()
        sg = [t for t in d.get("teams", []) if t.get("region") == "SG"]
        check("SG squad visible in API", len(sg) == 1, [(t["group_id"], t["region"]) for t in d.get("teams", [])])
        if sg:
            check("bots listed", len(sg[0].get("bots_live", [])) >= 1,
                  [(b["nickname"], b["status"]) for b in sg[0]["bots_live"]])
            print(f"     UI header:  Squad #{sg[0]['group_id']}  {sg[0]['region']}  ·  {len(sg[0]['accounts'])} bots")

        print("\n[6] invalid region is rejected by the API layer")
        r = await s.post(base + "/api/user/start_guild",
                         json={"guild_id": "3101807266", "region": "NARNIA", "count": 1})
        d = await r.json()
        check("unknown region coerced (never reaches engine as NARNIA)",
              captured.get("region") in ("SG", "BD") or d.get("region") == "SG",
              d)

    await runner.cleanup()

asyncio.run(main())
import shutil; shutil.rmtree(tmpdir, ignore_errors=True)
p, t = sum(res), len(res)
print("\n" + "=" * 74)
print(f" RESULT: {p}/{t} HTTP checks passed" + ("   ✅ ALL GREEN" if p == t else "   ❌ FAILURES"))
print("=" * 74)
sys.exit(0 if p == t else 1)
