#!/usr/bin/env python3
"""Creation-identity tests — root-cause fix for the 2026-12-14/15 instant ban
wave (payload-side identity cluster: tiny device pool, register-UA mismatch,
HZU_ prefix, sha256-hex passwords).

Run: python3 tests/test_creation_identity.py   (also picked up by unittest discover)
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import guest_generator as G


class TestDevicePool(unittest.TestCase):
    def test_pool_is_large_and_unique(self):
        self.assertGreaterEqual(len(G.DEVICES), 30,
                                "pool must give ~1 day's accounts distinct hardware")
        models = [d[0] for d in G.DEVICES]
        self.assertEqual(len(models), len(set(models)), "model names must be unique")

    def test_entries_are_coherent_tuples(self):
        for d in G.DEVICES:
            self.assertEqual(len(d), 4)
            model, os_str, gpu_r, gpu_v = d
            for s in (model, os_str, gpu_r, gpu_v):
                self.assertTrue(s and s.strip())
            self.assertIn("Android OS", os_str)
            self.assertTrue(os_str.split(" /")[0].replace("Android OS ", "").strip(),
                            "Android version must be derivable for the UA")

    def test_os_builds_stay_in_proven_set(self):
        # Only these three build strings have passed production logins.
        allowed = ("SP1A.", "TP1A.", "UP1A.")
        for d in G.DEVICES:
            build = d[1].split("(", 1)[-1].rstrip(")")
            self.assertTrue(build.startswith(allowed),
                            f"{d[0]}: unproven build {build}")


class TestRegisterUa(unittest.TestCase):
    def test_ua_follows_device_and_region(self):
        for dev in (G.DEVICES[0], G.DEVICES[10], G.DEVICES[-1]):
            for lang, region in (("bn", "BD"), ("pt", "BR")):
                ua = G.build_register_ua(dev, lang, region)
                self.assertTrue(ua.startswith("GarenaMSDK/4.0.44("))
                # official phone slot1 = Build.MODEL + trailing space
                self.assertIn(f"({dev[0]} ;", ua)
                android = dev[1].split(" /")[0].replace("Android OS ", "").strip()
                self.assertIn(f"Android {android};", ua)
                self.assertIn(f";{lang};{region};", ua)
                # slot5 = installed versionName/versionCode (XAPK-verified)
                self.assertIn(
                    f"app {G.OFFICIAL_VERSION_NAME} {G.OFFICIAL_VERSION_CODE};)", ua)
                self.assertNotIn("1.134.21", ua,
                                 "UA must carry the APK versionName, not the hot-update version")


class TestNamesAndPasswords(unittest.TestCase):
    def test_empty_prefix_gives_natural_names(self):
        names = [G.generate_random_name("") for _ in range(30)]
        for n in names:
            self.assertRegex(n, r"^[a-z]{4,8}\d{2}$")
            self.assertFalse(n.startswith("HZU"))
        self.assertGreater(len(set(names)), 10)

    def test_hzu_prefix_still_works(self):
        for _ in range(10):
            self.assertRegex(G.generate_random_name("HZU"), r"^HZU_[A-Z0-9]{5}$")

    def test_password_is_plausible_not_machine_hex(self):
        for _ in range(10):
            pw = G.generate_password()
            self.assertEqual(len(pw), 12)
            self.assertTrue(pw.isalnum() and not pw.isupper(),
                            "password must not look like machine hex")


class TestCreateOneOrdering(unittest.TestCase):
    def test_device_chosen_before_register(self):
        """The device tuple must be selected BEFORE the register call so the
        register UA and every payload claim the same hardware."""
        src = open(G.__file__, encoding="utf-8").read()
        # isolate create_one
        start = src.index("def create_one(")
        nxt = src.find("\ndef ", start + 10)
        body = src[start:nxt]
        i_dev = body.index("random.choice(DEVICES)")
        i_reg = body.index("api.register_account(")
        i_grant = body.index("api.grant_token(")
        self.assertLess(i_dev, i_reg, "device must precede register_account")
        self.assertLess(i_reg, i_grant)
        # register + grant must both receive the device
        self.assertIn("ua_device=dev_tuple", body)
        self.assertIn("device_id=device_id", body)

    def test_grant_body_carries_device_id(self):
        """Official token:grant includes device_id (decompiled service.j.c);
        our grant must too, and create_one must compute device_id first."""
        src = open(G.__file__, encoding="utf-8").read()
        gstart = src.index("def grant_token(")
        gbody = src[gstart:src.index("\n    def ", gstart + 10)]
        self.assertIn('body["device_id"] = device_id', gbody)
        cstart = src.index("def create_one(")
        cend = src.find("\ndef ", cstart + 10)
        cbody = src[cstart:cend]
        self.assertLess(cbody.index("device_id = f\"Google|"),
                        cbody.index("api.grant_token("),
                        "device_id must exist before the grant call")


if __name__ == "__main__":
    unittest.main(verbosity=2)
