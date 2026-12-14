#!/usr/bin/env python3
"""Manual account import (uid + guest password, mobile/emulator login).

Covers:
1. builder screen authority — imported mobile accounts pin THEIR phone's
   real screen (screen_authoritative), everything else keeps 1666x750;
2. _save_device_entry persists the flag + screen for imported devices;
3. manual_account_prepare validation (env/region/uid/mobile requirements);
4. record + device roundtrip shape used by the endpoint.
Offline only — no network, no live login.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import guest_generator  # noqa: E402
import app as app_mod    # noqa: E402  (import is side-effect safe)

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name} {detail}")


def _build(device_profile):
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
    ml, _ld = guest_generator.build_login_and_data_payloads(
        "AT", "OID", "4", "1.132.21", "en", "SG",
        client_ip="103.6.196.18", device_id="Google|tid",
        device_profile=device_profile)
    cipher = AES.new(guest_generator.Config.AES_KEY,
                     AES.MODE_CBC, guest_generator.Config.AES_IV)
    return guest_generator.decode_protobuf_dict(
        unpad(cipher.decrypt(ml), 16))


def _fget(d, k):
    if k in d:
        v = d[k]
    elif str(k) in d:
        v = d[str(k)]
    elif isinstance(k, str) and k.isdigit() and int(k) in d:
        v = d[int(k)]
    else:
        return None
    if isinstance(v, dict) and "data" in v:
        return v["data"]
    return v


def t_screen_authority():
    phone = {"screen_authoritative": True, "screen_width": 1080,
             "screen_height": 2400, "model": "Samsung SM-A155F"}
    f = _build(phone)
    check("authoritative screen used (1080x2400)",
          _fget(f, "12") == 1080 and _fget(f, "13") == 2400,
          (_fget(f, "12"), _fget(f, "13")))
    f2 = _build({"model": "Xiaomi", "screen_width": 2400,
                 "screen_height": 1080})
    check("default pin stays 1666x750 without the flag",
          _fget(f2, "12") == 1666 and _fget(f2, "13") == 750,
          (_fget(f2, "12"), _fget(f2, "13")))
    f3 = _build(None)
    check("None device_profile keeps the pin",
          _fget(f3, "12") == 1666 and _fget(f3, "13") == 750,
          (_fget(f3, "12"), _fget(f3, "13")))


def t_device_entry_flag():
    old = guest_generator.DEVICES_FILE
    tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    tmp.close()
    guest_generator.DEVICES_FILE = tmp.name
    try:
        prof = {"screen_authoritative": True, "screen_width": 1080,
                "screen_height": 2400, "model": "Samsung SM-A155F",
                "brand": "Samsung", "gpu_renderer": "Mali-G52",
                "gpu_version": "", "system_software": "Android OS 14"}
        guest_generator._save_device_entry(
            "8557910196", "Google|abc", "103.6.196.18",
            env="mobile", profile=prof)
        with open(tmp.name, "r", encoding="utf-8") as f:
            devs = json.load(f)
        e = devs.get("8557910196")
        check("device entry written", isinstance(e, dict))
        check("screen_authoritative persisted",
              e.get("screen_authoritative") is True, repr(e.get("screen_authoritative")))
        check("real screen persisted",
              e.get("screen_width") == 1080 and e.get("screen_height") == 2400,
              (e.get("screen_width"), e.get("screen_height")))
        check("env recorded", e.get("env") == "mobile", repr(e.get("env")))
    finally:
        guest_generator.DEVICES_FILE = old
        try:
            os.unlink(tmp.name)
        except Exception:
            pass


def t_prepare_validation():
    base = {"uid": "8557910196", "password": "5959F529F0D012928D25E8B611B9F238",
            "region": "SG", "env": "mobile",
            "device": {"screen_width": 1080, "screen_height": 2400,
                       "model": "Samsung SM-A155F", "brand": "Samsung"}}
    p = app_mod.manual_account_prepare(dict(base))
    check("valid mobile import passes", p["env"] == "mobile" and p["region"] == "SG")
    check("mobile profile marked authoritative",
          p["profile"].get("screen_authoritative") is True)
    check("mobile profile carries real screen",
          p["profile"]["screen_width"] == 1080 and p["profile"]["screen_height"] == 2400)

    bad = dict(base); bad["env"] = "desktop"
    try:
        app_mod.manual_account_prepare(bad); check("bad env rejected", False)
    except ValueError:
        check("bad env rejected", True)

    bad = dict(base); bad["uid"] = "abc123"
    try:
        app_mod.manual_account_prepare(bad); check("non-numeric uid rejected", False)
    except ValueError:
        check("non-numeric uid rejected", True)

    bad = dict(base); bad["region"] = "XX"
    try:
        app_mod.manual_account_prepare(bad); check("unknown region rejected", False)
    except ValueError:
        check("unknown region rejected", True)

    bad = dict(base); bad["device"] = {"model": "X"}  # no screen
    try:
        app_mod.manual_account_prepare(bad); check("mobile without screen rejected", False)
    except ValueError:
        check("mobile without screen rejected", True)

    emu = dict(base); emu["env"] = "emulator"; emu.pop("device", None)
    p2 = app_mod.manual_account_prepare(emu)
    check("emulator import uses standard emulator profile",
          p2["profile"].get("model", "").startswith("Google sdk_gphone")
          and p2["profile"].get("screen_authoritative") is False,
          p2["profile"].get("model"))


def t_record_shape():
    rec = {"uid": "8557910196", "password": "x" * 16,
           "password_source": "manual_import", "region": "SG",
           "player_env": "mobile", "status": "ACTIVE",
           "activated": True, "activation": True, "banned": False,
           "level": 2, "name": "Player_8557910196",
           "date_created": "2026-12-12 08:00:00"}
    tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    tmp.close()
    try:
        guest_generator._save_account_record(rec, output_filename=tmp.name)
        with open(tmp.name, "r", encoding="utf-8") as f:
            data = json.load(f)
        check("record persisted with pool keys",
              isinstance(data, list) and data and data[0]["status"] == "ACTIVE"
              and data[0]["password_source"] == "manual_import")
        guest_generator._save_account_record(dict(rec, uid="other"),
                                             output_filename=tmp.name)
        with open(tmp.name, "r", encoding="utf-8") as f:
            data2 = json.load(f)
        check("second record appended", len(data2) == 2, len(data2))
        guest_generator._save_account_record(rec, output_filename=tmp.name)
        with open(tmp.name, "r", encoding="utf-8") as f:
            data3 = json.load(f)
        check("duplicate uid deduplicated", len(data3) == 2, len(data3))
    finally:
        try:
            os.unlink(tmp.name)
        except Exception:
            pass


if __name__ == "__main__":
    t_screen_authority()
    t_device_entry_flag()
    t_prepare_validation()
    t_record_shape()
    print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
          + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
    sys.exit(1 if FAIL else 0)
