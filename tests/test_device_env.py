#!/usr/bin/env python3
"""
HAZU BOT — device-environment regression suite (offline).

Bug B regression: an "Emulator" squad launch produced accounts the server saw
as MOBILE phones, because the launch env was only applied by br_engine's
re-login path while account *registration* (guest_generator) always picked a
random phone from the mobile pool — and the JWT from that registration login
is the one pre-seeded into the token cache, so br_engine never re-logged in.

What this suite pins:
  1. catalogues      - guest_generator / br_engine / app agree on env profiles
  2. payload         - registration payloads carry the FULL env fingerprint
  3. arch coherence  - CPU/lib-path fields follow the profile's processor
  4. plumbing        - create_four_accounts -> generate_batch -> create_one
  4b. screen pin     - each login payload family pins its server-accepted
                       screen (guest/app 1666x750, engine 1672x750; verified
                       against production 2026-12-11)
  5. devices.json    - the stored device matches the env that was launched
  6. restart paths   - autoload / restart workers keep mode+env

Run:  python3 tests/test_device_env.py
"""
import asyncio
import inspect
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import guest_generator as G      # noqa: E402
import br_engine as E             # noqa: E402
import app as A                   # noqa: E402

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


def _decrypt(blob: bytes) -> dict:
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
    c = AES.new(G.Config.AES_KEY, AES.MODE_CBC, G.Config.AES_IV)
    return G.decode_protobuf_dict(unpad(c.decrypt(blob), 16))


def _f(p: dict, n: int):
    return p[str(n)]["data"]


def test_catalogues():
    print("\n[1] env profile catalogues agree across the three modules")
    for env in ("emulator", "tablet"):
        g = G.PLAYER_ENVS[env]
        e = E.EMULATOR_PROFILE if env == "emulator" else E.TABLET_PROFILE
        a = A.PLAYER_ENVS[env]
        # Screen is excluded: each payload family pins its own server-accepted
        # value at login-build time (guest/app = 1666x750, engine = 1672x750).
        same = all(g.get(k) == e.get(k) == a.get(k)
                   for k in ("brand", "model", "gpu_renderer", "gpu_version",
                             "system_software", "processor_details",
                             "screen_dpi", "memory"))
        check(f"{env}: guest_generator == br_engine == app (minus screen)", same,
              f"g={g} e={e} a={a}")
        check(f"{env}: family screens pinned (guest/app 1666x750, engine 1672x750)",
              (g.get("screen_width"), g.get("screen_height")) == (1666, 750)
              and (a.get("screen_width"), a.get("screen_height")) == (1666, 750)
              and (e.get("screen_width"), e.get("screen_height")) == (1672, 750),
              f"g={g.get('screen_width')}x{g.get('screen_height')} "
              f"e={e.get('screen_width')}x{e.get('screen_height')} "
              f"a={a.get('screen_width')}x{a.get('screen_height')}")
    check("mobile maps to None (random phone pool) in generator+engine",
          G.PLAYER_ENVS["mobile"] is None and E.PLAYER_ENVS["mobile"] is None)
    check("app mobile catalogue screen is the guest-family value",
          (A.PLAYER_ENVS["mobile"].get("screen_width"),
           A.PLAYER_ENVS["mobile"].get("screen_height")) == (1666, 750),
          str(A.PLAYER_ENVS["mobile"].get("screen_width")))
    check("default env is mobile everywhere",
          G.DEFAULT_ENV == E.DEFAULT_ENV == A.DEFAULT_ENV == "mobile")
    check("app keeps label/short for the UI",
          A.PLAYER_ENVS["emulator"].get("label") == "Emulator"
          and A.PLAYER_ENVS["emulator"].get("short") == "EMU")


def test_registration_payload():
    print("\n[2] registration payload carries the full env fingerprint")
    base = dict(system_software="IGNORED", gpu_renderer="IGNORED", gpu_version="IGNORED",
                model="IGNORED")
    # emulator
    enc_ml, enc_ld = G.build_login_and_data_payloads(
        "AT", "OID", "4", "1.134.21", "en", "BD", "1.2.3.4", "Google|t1",
        device_profile=dict(G.EMULATOR_PROFILE))
    p = _decrypt(enc_ml)
    check("emu OS field 8", _f(p, 8) == G.EMULATOR_PROFILE["system_software"], _f(p, 8))
    check("emu screen 12/13/14 pinned to server-accepted 1666x750 (dpi free)",
          (_f(p, 12), _f(p, 13), _f(p, 14)) == (1666, 750, "400"),
          f"{_f(p,12)}/{_f(p,13)}/{_f(p,14)}")
    check("emu CPU field 15 (was mobile ARM before the fix)",
          _f(p, 15) == G.EMULATOR_PROFILE["processor_details"], _f(p, 15))
    check("emu memory field 16", _f(p, 16) == 8192, _f(p, 16))
    check("emu GPU field 17", "Emulator" in str(_f(p, 17)), _f(p, 17))
    check("emu model field 25", _f(p, 25) == G.EMULATOR_PROFILE["model"], _f(p, 25))
    check("GetLoginData payload carries the same device",
          _decrypt(enc_ld)[str(25)]["data"] == G.EMULATOR_PROFILE["model"])

    # tablet
    enc3, _ = G.build_login_and_data_payloads(
        "AT", "OID", "4", "1.134.21", "en", "BD", "1.2.3.4", "Google|t3",
        device_profile=dict(G.TABLET_PROFILE))
    t = _decrypt(enc3)
    check("tablet CPU is ARM64 string", "ARM64" in str(_f(t, 15)), _f(t, 15))
    check("tablet model applied", _f(t, 25) == "Samsung SM-X700", _f(t, 25))

    # mobile default must stay byte-identical to the legacy behaviour
    enc2, _ = G.build_login_and_data_payloads(
        "AT", "OID", "4", "1.134.21", "en", "BD", "1.2.3.4", "Google|t2")
    m = _decrypt(enc2)
    check("mobile keeps legacy CPU", _f(m, 15) == "ARM64 FP ASIMD AES | 2304 | 8", _f(m, 15))
    check("mobile keeps legacy lib field 73=2", _f(m, 73) == 2, _f(m, 73))
    check("mobile keeps legacy model", _f(m, 25) == "Xiaomi POCO X3", _f(m, 25))
    check("mobile keeps legacy OS string", _f(m, 8).startswith("Android OS 10"), _f(m, 8))


def test_arch_coherence():
    print("\n[3] CPU-architecture fields follow the profile processor")
    enc_e, _ = G.build_login_and_data_payloads(
        "AT", "OID", "4", "1.134.21", "en", "BD", "1.2.3.4", "Google|t1",
        device_profile=dict(G.EMULATOR_PROFILE))
    e = _decrypt(enc_e)
    check("emulator (AMD CPU) -> not arm64 lib flag",
          _f(e, 73) == 2 and _f(e, 79) == 1 and _f(e, 81) == "32",
          f"73={_f(e,73)} 79={_f(e,79)} 81={_f(e,81)}")
    check("emulator lib path matches its arch flag",
          str(_f(e, 74)).endswith("/lib/arm"), _f(e, 74))
    enc_t, _ = G.build_login_and_data_payloads(
        "AT", "OID", "4", "1.134.21", "en", "BD", "1.2.3.4", "Google|t3",
        device_profile=dict(G.TABLET_PROFILE))
    t = _decrypt(enc_t)
    check("tablet (ARM64 CPU) -> arm64 lib flag",
          _f(t, 73) == 3 and _f(t, 79) == 2 and _f(t, 81) == "64"
          and str(_f(t, 74)).endswith("/lib/arm64"),
          f"73={_f(t,73)} 74={_f(t,74)}")
    # engine-side rule must agree with the generator-side rule
    check("br_engine agrees: AMD profile -> same arch flags",
          (lambda f: (f[73], f[79], f[81]))(
              E._build_real_login_fields("AT", "OID", "4", "1.134.21",
                                         dev=dict(G.EMULATOR_PROFILE)))
          == (2, 1, "32"))


def test_engine_login_path():
    print("\n[4] br_engine login path uses the launch env")
    E.set_account_launch_profile("TDEV_EMU", mode="BR_RANKED", player_env="emulator")
    dev = E.get_device_for_account("TDEV_EMU")
    check("engine device is the emulator profile",
          dev["model"] == E.EMULATOR_PROFILE["model"], dev.get("model"))
    check("engine device flagged emu", dev.get("emu") is True)
    f = E._build_real_login_fields("AT", "OID", "4", "1.134.21", dev=dev, region="BD")
    check("engine payload CPU = AMD", "AMD Ryzen" in str(f[15]), f[15])
    check("engine payload GPU = emulator translator", "Emulator" in str(f[17]), f[17])
    check("engine payload model = AVD model", f[25] == E.EMULATOR_PROFILE["model"], f[25])
    check("engine payload screen pinned to engine-family 1672x750",
          f[12] == 1672 and f[13] == 750, f"{f[12]}/{f[13]}")
    E._ACCOUNT_LAUNCH_PROFILE.pop("TDEV_EMU", None)


def test_screen_pin():
    print("\n[4b] server-verified screen pin (two payload families)")
    # Guest family (registration + app re-login): profile screens are
    # overridden to the only pair production accepts for this family.
    enc, _ = G.build_login_and_data_payloads(
        "AT", "OID", "4", "1.134.21", "en", "BD", "1.2.3.4", "Google|t9",
        device_profile=dict(G.EMULATOR_PROFILE,
                            screen_width=1080, screen_height=2400))
    p = _decrypt(enc)
    check("guest family overrides profile screen -> 1666x750",
          (_f(p, 12), _f(p, 13)) == (1666, 750), f"{_f(p,12)}/{_f(p,13)}")
    enc2, _ = G.build_login_and_data_payloads(
        "AT", "OID", "4", "1.134.21", "en", "BD", "1.2.3.4", "Google|t10",
        device_profile=None)
    p2 = _decrypt(enc2)
    check("guest family without profile still 1666x750 (base)",
          (_f(p2, 12), _f(p2, 13)) == (1666, 750), f"{_f(p2,12)}/{_f(p2,13)}")
    # Engine family (re-login): random device entries carry screens like
    # 2400x1080 — those were rejected by production, the pin overrides them.
    f = E._build_real_login_fields(
        "AT", "OID", "4", "1.132.21",
        dev={"screen_width": 2400, "screen_height": 1080, "screen_dpi": "400",
             "model": "samsung SM-G998B"}, region="BD")
    check("engine family overrides dev screen -> 1672x750",
          (f[12], f[13]) == (1672, 750), f"{f[12]}/{f[13]}")
    f2 = E._build_real_login_fields("AT", "OID", "4", "1.132.21",
                                    dev=None, region="BD")
    check("engine family without dev still 1672x750 (base)",
          (f2[12], f2[13]) == (1672, 750), f"{f2[12]}/{f2[13]}")


def test_generator_plumbing():
    print("\n[5] generator accepts and forwards player_env")
    sig_i = inspect.signature(G.AccountGenerator.create_one)
    sig_b = inspect.signature(G.AccountGenerator.generate_batch)
    check("create_one has player_env", "player_env" in sig_i.parameters)
    check("generate_batch has player_env", "player_env" in sig_b.parameters)

    captured = {}

    def fake_create_one(**kw):
        captured.update(kw)
        return {"uid": "1", "password": "p", "name": "n", "status": "ACTIVE",
                "player_env": kw.get("player_env")}

    orig = G.AccountGenerator.create_one
    G.AccountGenerator.create_one = staticmethod(fake_create_one)
    try:
        G.AccountGenerator.generate_batch(count=1, region="BD", player_env="emulator")
        check("generate_batch forwards player_env to create_one",
              captured.get("player_env") == "emulator", str(captured))
        G.AccountGenerator.generate_batch(count=1, region="BD")
        check("default player_env is mobile",
              captured.get("player_env") == "mobile", str(captured))
    finally:
        G.AccountGenerator.create_one = orig


def test_devices_json():
    print("\n[6] devices.json records the env that was launched")
    tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    tmp.close()
    # leave the empty pre-existing file in place: a 0-byte devices.json must not
    # wedge saving (previously json.load raised and every write was skipped)
    orig_file = G.DEVICES_FILE
    G.DEVICES_FILE = tmp.name
    try:
        G._save_device_entry("EMU1", "Google|x", "1.2.3.4",
                             env="emulator", profile=dict(G.EMULATOR_PROFILE))
        G._save_device_entry("MOB1", "Google|y", "1.2.3.4",
                             dev_tuple=("Redmi Note 12 Pro", "Android OS 13",
                                        "Adreno 618", "OpenGL ES 3.2"))
        d = json.loads(pathlib.Path(tmp.name).read_text())
        check("emulator entry env=emulator", d["EMU1"]["env"] == "emulator")
        check("emulator entry flagged emu", d["EMU1"].get("emu") is True)
        check("emulator entry stores the AMD CPU",
              "AMD Ryzen" in d["EMU1"].get("processor_details", ""))
        check("emulator entry model is the AVD model",
              d["EMU1"]["model"] == G.EMULATOR_PROFILE["model"])
        check("mobile entry env=mobile", d["MOB1"]["env"] == "mobile")
        check("mobile entry unchanged model", d["MOB1"]["model"] == "Redmi Note 12 Pro")
    finally:
        G.DEVICES_FILE = orig_file
        pathlib.Path(tmp.name).unlink(missing_ok=True)


def _launch_through_app(env):
    """Drive the real create_four_accounts with stubbed generator + workers."""
    captured = {"gen": None, "workers": []}

    def fake_generate_batch(count=4, region="BD", prefix="STR", active_mode=True,
                            player_env="mobile", callback=None):
        captured["gen"] = {"count": count, "region": region, "player_env": player_env}
        return [{
            "uid": f"77000{i}", "password": "STUBPASS", "account_id": f"88000{i}",
            "name": f"HAZU_ENV_{i}", "jwt_token": f"stub.jwt.{i}",
            "server_url": "https://clientbp.ggpolarbear.com",
            "functional_addrs": "202.181.78.200:39698",
            "informational_addrs": "202.81.106.13:39801",
            "server_time": 1234567890,
            "aes_ak": A.AES_KEY.hex(), "iv_i": A.AES_IV.hex(),
            "level": 2, "exp": 48, "access_token": "stub", "region": "SG",
        } for i in range(1, count + 1)]

    async def fake_worker(uid, password, **kw):
        captured["workers"].append({"uid": uid, **kw})
        await asyncio.sleep(3600)

    origs = (G.AccountGenerator.generate_batch, E.account_loop_guest,
             E.cache_set, E.cache_get, A.cache_set, A.cache_get)
    G.AccountGenerator.generate_batch = staticmethod(fake_generate_batch)
    E.account_loop_guest = fake_worker
    E.cache_set = lambda *a, **k: None
    E.cache_get = lambda *a, **k: None
    A.cache_set = lambda *a, **k: None
    A.cache_get = lambda *a, **k: None
    try:
        accounts = asyncio.run(A.create_four_accounts(
            "SG", "444555666", 2, "STR", mode="CS_RANKED", player_env=env))
    finally:
        (G.AccountGenerator.generate_batch, E.account_loop_guest,
         E.cache_set, E.cache_get, A.cache_set, A.cache_get) = origs
    return captured, accounts


def test_launch_plumbing():
    print("\n[7] create_four_accounts forwards env to generator + workers")
    captured, accounts = _launch_through_app("emulator")
    check("generator received player_env=emulator",
          (captured.get("gen") or {}).get("player_env") == "emulator", str(captured.get("gen")))
    check("accounts created", len(accounts) == 2)
    check("workers received player_env=emulator",
          all(w.get("player_env") == "emulator" for w in captured["workers"]),
          str(captured["workers"]))
    check("workers received mode=CS_RANKED",
          all(w.get("mode") == "CS_RANKED" for w in captured["workers"]),
          str(captured["workers"]))
    check("launch profiles registered for every uid",
          all(E.get_account_launch_profile(w["uid"]) == {"mode": "CS_RANKED", "env": "emulator"}
              for w in captured["workers"]), str(captured["workers"]))
    # team file must persist env so restarts can restore it
    team_files = list((ROOT / "teams").glob("group_*.json"))
    env_files = [json.loads(p.read_text()) for p in team_files
                 if json.loads(p.read_text()).get("clan_id") == "444555666"]
    check("team file stores env=emulator",
          bool(env_files) and env_files[0].get("env") == "emulator",
          str(env_files[:1]))
    check("team file stores mode=CS_RANKED",
          bool(env_files) and env_files[0].get("mode") == "CS_RANKED")
    for p, d in zip([p for p in team_files
                     if json.loads(p.read_text()).get("clan_id") == "444555666"], env_files):
        p.unlink(missing_ok=True)
    for w in captured["workers"]:
        E._ACCOUNT_LAUNCH_PROFILE.pop(w["uid"], None)


def test_restart_paths():
    print("\n[8] restart/autoload paths keep mode + env (source-level)")
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    check("autoload restores launch profile from team file",
          "br_engine.set_account_launch_profile(uid, mode=team_mode, player_env=team_env)" in src)
    check("autoload passes mode+env to the worker",
          "mode=team_mode, player_env=team_env" in src)
    check("account restart passes squad mode+env",
          "mode=rmode, player_env=renv" in src)
    check("squad restart passes squad mode+env",
          "mode=t_mode, player_env=t_env" in src)
    check("registration record stores player_env", '"player_env": env,' in
          (ROOT / "guest_generator.py").read_text(encoding="utf-8"))


def main():
    print("=" * 70)
    print(" HAZU BOT — DEVICE ENVIRONMENT (Bug B) REGRESSION TESTS")
    print("=" * 70)
    test_catalogues()
    test_registration_payload()
    test_arch_coherence()
    test_engine_login_path()
    test_screen_pin()
    test_generator_plumbing()
    test_devices_json()
    test_launch_plumbing()
    test_restart_paths()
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
