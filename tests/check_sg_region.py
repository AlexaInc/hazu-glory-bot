#!/usr/bin/env python3
"""
HAZU BOT — Singapore region integration test.

Runs the REAL code paths (region validation, SG packet prefixes, SG login
payload fields, and the full create_four_accounts() launch pipeline) with
only the outbound Garena network calls stubbed out.

NO accounts are registered, no HTTP request ever leaves the process.
"""
import asyncio, importlib.util, json, os, sys, tempfile, time, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

PASS, FAIL = "\033[92mPASS\033[0m", "\033[91mFAIL\033[0m"
results = []

def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"  [{PASS if cond else FAIL}] {name}" + (f"  ->  {detail}" if detail else ""))
    return cond

def load_app():
    spec = importlib.util.spec_from_file_location("hazu_app", ROOT / "app.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["hazu_app"] = m
    spec.loader.exec_module(m)
    return m

print("=" * 74)
print(" HAZU BOT — SINGAPORE REGION TEST (network stubbed)")
print("=" * 74)

app = load_app()
import br_engine
import guest_generator

# ---------------------------------------------------------------- 1
print("\n[1] Region catalogue")
check("SG-only: exactly one region declared", len(app.SUPPORTED_REGIONS) == 1, app.SUPPORTED_REGIONS)
check("SG present", "SG" in app.SUPPORTED_REGIONS)
check("default region is SG", app.DEFAULT_REGION == "SG")

# ---------------------------------------------------------------- 2
print("\n[2] Validation guard (_clean_region / is_supported_region)")
for raw, want in [("SG", "SG"), ("sg", "SG"), (" SG ", "SG"), ("SG\n", "SG")]:
    got = app._clean_region(raw)
    check(f"{raw!r:8} accepted as {want}", got == want and app.is_supported_region(raw), f"-> {got!r}")
for raw in ["XX", "", None, "SGP", "singapore"]:
    got = app._clean_region(raw)
    check(f"{raw!r:8} rejected -> fallback {app.DEFAULT_REGION}", got == app.DEFAULT_REGION and not app.is_supported_region(raw), f"-> {got!r}")

# ---------------------------------------------------------------- 3
print("\n[3] SG startup-packet prefix resolution")
async def prefixes():
    out = {}
    for reg in ("BD", "IND", "SG", "TH"):
        pkt = await app.build_tcp_startup_packet(123456, "tok", int(time.time()), app.AES_KEY, app.AES_IV, region=reg, typ="OnLine")
        out[reg] = pkt[:4].upper()
    out["team_SG"] = app._JXE_br_prefix("SG")
    return out
pfx = asyncio.run(prefixes())
check("SG-only: BD input -> 07-line", pfx["BD"].endswith("07"), pfx["BD"])
check("SG-only: IND input -> 07-line", pfx["IND"].endswith("07"), pfx["IND"])
check("SG uses 07-line (official dump)", pfx["SG"].endswith("07"), pfx["SG"])
check("SG-only: TH input -> 07-line", pfx["TH"].endswith("07"), pfx["TH"])
check("SG-only: every input shares the SG line",
      {pfx[r][2:] for r in ("BD", "IND", "SG", "TH")} == {"07"}, pfx)
check("team-create prefix for SG = 0507", pfx["team_SG"] == "0507", pfx["team_SG"])

# ---------------------------------------------------------------- 4
print("\n[4] SG login payload fields (proto field 26 = region, 21 = language)")
f_sg = br_engine._build_real_login_fields("tok", "openid", "4", "1.132.21", dev={"model": "SM-A155F"}, lang_code="en", region="SG")
f_bd = br_engine._build_real_login_fields("tok", "openid", "4", "1.132.21", dev={"model": "SM-A155F"}, lang_code="bn", region="BD")
check("field 26 == 'SG'", f_sg.get(26) == "SG", repr(f_sg.get(26)))
check("SG language code == 'en'", br_engine.REGION_LANG.get("SG") == "en", br_engine.REGION_LANG.get("SG"))
check("SG-only: BD input normalizes field26 to SG", f_bd.get(26) == "SG", repr(f_bd.get(26)))

# ---------------------------------------------------------------- 5
print("\n[5] SG guest-generator geography (what would be sent for SG)")
gg = guest_generator
check("SG IP pool exists", "SG" in gg.REGIONAL_IPS, gg.REGIONAL_IPS.get("SG"))
check("SG IP pool size >= 5", len(gg.REGIONAL_IPS.get("SG", [])) >= 5, len(gg.REGIONAL_IPS.get("SG", [])))
check("SG areas = Singapore/Jurong East/Tampines", [a[0] for a in gg.REGIONAL_AREAS.get("SG", [])] == ["Singapore", "Jurong East", "Tampines"], gg.REGIONAL_AREAS.get("SG"))
check("SG language 'en' in generator", gg.Config.REGION_LANG.get("SG") == "en")

# ---------------------------------------------------------------- 6
print("\n[6] FULL LAUNCH PIPELINE — create_four_accounts(region='SG')")
print("     (generator + worker spawn stubbed; team-file write / state / UI data are REAL)")

tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="hazu-sg-teams-"))
app.TEAMS_DIR = str(tmpdir)                      # keep the repo clean
captured = {"gen_kwargs": None, "workers": [], "team_file": None}

def fake_generate_batch(count=4, region="BD", prefix="STR", active_mode=True, player_env="mobile", callback=None):
    captured["gen_kwargs"] = {"count": count, "region": region, "prefix": prefix,
                              "active_mode": active_mode, "player_env": player_env}
    out = []
    for i in range(1, count + 1):
        if callback:
            callback(f"[STUB] generated {i}/{count}")
        out.append({
            "uid": f"90000{i}", "password": "STUBPASS", "account_id": f"777000{i}",
            "name": f"HAZU_SG_{['Alpha','Bravo','Charlie','Delta'][i-1]}",
            "jwt_token": f"stub.jwt.{i}", "token": f"stub.jwt.{i}",
            "server_url": "https://clientbp.ggpolarbear.com",
            "functional_addrs": "202.181.78.200:39698",
            "informational_addrs": "202.81.106.13:39801",
            "server_time": int(time.time()), "aes_ak": app.AES_KEY.hex(), "iv_i": app.AES_IV.hex(),
            "level": 2, "exp": 48, "access_token": "stub.access", "region": "SG",
        })
    return out

async def fake_worker(uid, password, **kw):
    captured["workers"].append({"uid": uid, "region": kw.get("region_override"), "clan": kw.get("clan_override"), "group": kw.get("group_id")})
    await asyncio.sleep(3600)

guest_generator.AccountGenerator.generate_batch = staticmethod(fake_generate_batch)
br_engine.account_loop_guest = fake_worker
br_engine.cache_set = lambda *a, **k: None
br_engine.cache_get = lambda *a, **k: None
app.cache_set = lambda *a, **k: None
app.cache_get = lambda *a, **k: None

CLAN = "3101807266"
accs = asyncio.run(app.create_four_accounts("SG", CLAN, 4, "STR", allow_pool=False))

check("generator called with region='SG'", captured["gen_kwargs"]["region"] == "SG", captured["gen_kwargs"])
check("4 accounts returned", len(accs) == 4, len(accs))
check("4 workers spawned", len(captured["workers"]) == 4, captured["workers"][0])

files = list(tmpdir.glob("group_*.json"))
check("team file written", len(files) == 1, [f.name for f in files])
team = json.loads(files[0].read_text())
captured["team_file"] = team
check("team.region == 'SG'", team["region"] == "SG", team["region"])
check("team.clan_id == %s" % CLAN, team["clan_id"] == CLAN, team["clan_id"])
check("team has 4 accounts", len(team["accounts"]) == 4, [a["nickname"] for a in team["accounts"]])
check("workers got region_override=SG + clan", all(w["region"] == "SG" and w["clan"] == CLAN for w in captured["workers"]), captured["workers"][0])
check("bot_state registered 4 bots", len([u for u, a in app.bot_state.accounts.items() if a.get("clan_id") == CLAN]) == 4,
      {u: a["status"] for u, a in app.bot_state.accounts.items()})
check("progress meta completed", app.bot_state.create_meta["done"] == 4 and app.bot_state.creating is False,
      app.bot_state.create_meta["stage_text"])
check("progress log captured", len(app.bot_state.create_progress) >= 4, len(app.bot_state.create_progress))

# ---------------------------------------------------------------- 7
print("\n[7] What the dashboard API would render for that SG squad")
check("region surfaces to UI as SG", team["region"] == "SG")
banner = f"Squad #{team['group_id']}  {team['region']}  ·  4 bots"
print(f"     header would read:  {banner}")

# ---------------------------------------------------------------- 8
print("\n[8] Invalid region cannot reach the engine")
try:
    bad = app._clean_region("NARNIA")
    check(f"unknown region coerced to {app.DEFAULT_REGION}", bad == app.DEFAULT_REGION, bad)
except Exception as e:
    check("unknown region rejected", False, str(e))

# ---------------------------------------------------------------- cleanup
import shutil; shutil.rmtree(tmpdir, ignore_errors=True)

total, passed = len(results), sum(1 for _, ok in results if ok)
print("\n" + "=" * 74)
print(f" RESULT: {passed}/{total} checks passed" + ("  ✅ ALL GREEN" if passed == total else "  ❌ FAILURES"))
print("=" * 74)
sys.exit(0 if passed == total else 1)
