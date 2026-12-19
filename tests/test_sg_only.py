"""SG-only policy contract (user order 2026-12-19).

Singapore is the bot's ONLY region, permanently: selection surfaces,
login payload field26, field20 pool, JWT-lock handling, gateway wire
line bytes, flow mode regions and creator defaults must all be SG.
"""
import asyncio
import base64
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine as br  # noqa: E402
import guest_generator as G  # noqa: E402
import test_flow  # noqa: E402
import app  # noqa: E402
import home_create  # noqa: E402


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class TestSGOnlySelection(unittest.TestCase):
    def test_supported_regions_sg_only(self):
        self.assertEqual(app.SUPPORTED_REGIONS, ["SG"])

    def test_rotation_sg_only(self):
        self.assertEqual(br.REGION_ROTATION_LIST, ["SG"])

    def test_lang_maps_sg_only(self):
        self.assertEqual(br.REGION_LANG, {"SG": "en"})
        self.assertEqual(app.REGION_LANG, {"SG": "en"})
        self.assertEqual(G.Config.REGION_LANG, {"SG": "en"})

    def test_no_ffi_india_profile(self):
        self.assertNotIn("IND", br.REGION_PROFILES)
        prof = br._get_region_profile("IND")
        self.assertEqual(prof.get("pkg_name"), "com.dts.freefireth")

    def test_flow_modes_sg_only(self):
        self.assertEqual(
            set(test_flow.MODE_REGION.values()), {"SG"})
        self.assertEqual(
            set(test_flow.MODE_REGION.keys()),
            {"CS_RANKED", "BR_RANKED", "CS_NORMAL"})

    def test_home_create_sg_only(self):
        self.assertEqual(home_create.REGION, "SG")

    def test_app_default_region_sg(self):
        self.assertEqual(app.DEFAULT_REGION, "SG")


class TestSGOnlyPayloads(unittest.TestCase):
    def test_field26_always_sg(self):
        for reg in ("BD", "NA", "IND", "ID", None, ""):
            f = br._build_real_login_fields(
                "tok", "oid", "4", "1.135.4", region=reg)
            self.assertEqual(f.get(26), "SG", f"input={reg!r}")

    def test_generator_field26_static_never_ind(self):
        self.assertEqual(G._REAL_CLIENT_PROFILE.get(26), "SG")
        self.assertEqual(G._GET_LOGIN_DATA_PROFILE.get(26), "SG")

    def test_jwt_lock_non_sg_is_no_binding(self):
        tok = "x." + _b64url(json.dumps({"lock_region": "NA"}).encode()) + ".y"
        self.assertEqual(br._jwt_lock_region(tok), "")
        tok_ind = "x." + _b64url(json.dumps({"lock_region": "IND"}).encode()) + ".y"
        self.assertEqual(br._jwt_lock_region(tok_ind), "")
        tok_sg = "x." + _b64url(json.dumps({"lock_region": "SG"}).encode()) + ".y"
        self.assertEqual(br._jwt_lock_region(tok_sg), "SG")

    def test_ip_pool_sg_only(self):
        self.assertEqual(set(G.REGIONAL_IPS.keys()), {"SG"})
        self.assertFalse(hasattr(G, "INDIA_IPS"))

    def test_login_payloads_force_sg(self):
        for reg in ("BD", "NA", "IND"):
            mp, _ = G.build_login_and_data_payloads(
                "tok", "oid", "4", "1.135.4", region=reg)
            # decrypt-free field peek via the same helper conformance uses
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from test_login_payload_conformance import _fields, _fget  # noqa
            f = _fields(mp)
            self.assertEqual(str(_fget(f, "26")), "SG", f"input={reg}")
            self.assertIn(str(_fget(f, "20")), G.REGIONAL_IPS["SG"])

    def test_login_payload_non_sg_caller_ip_overridden(self):
        mp, _ = G.build_login_and_data_payloads(
            "tok", "oid", "4", "1.135.4", region="SG",
            client_ip="10.0.0.9")
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_login_payload_conformance import _fields, _fget  # noqa
        f = _fields(mp)
        self.assertIn(str(_fget(f, "20")), G.REGIONAL_IPS["SG"])
        self.assertNotEqual(str(_fget(f, "20")), "10.0.0.9")


class TestSGOnlyWire(unittest.TestCase):
    def test_startup_packet_sg_line_and_ts2(self):
        async def run():
            pkt = await br.build_tcp_startup_packet(
                123456, "tok", int(time.time()),
                br.AES_KEY, br.AES_IV, region="BD", typ="OnLine")
            head = bytes.fromhex(pkt[:4])
            self.assertTrue(101 <= head[0] <= 149, pkt[:4])
            self.assertEqual(head[1], 0x07, pkt[:4])  # official SG line (dump)
            self.assertEqual(pkt[28:36], "00000000")  # pad
            ts2 = int(pkt[36:44], 16)
            self.assertLess(abs(time.time() - ts2), 120)  # send-time field
            chat = await br.build_tcp_startup_packet(
                123456, "tok", int(time.time()),
                br.AES_KEY, br.AES_IV, region="IND", typ="ChaT")
            self.assertEqual(bytes.fromhex(chat[:4])[1], 0x07)
        asyncio.run(run())

    def test_keepalive_sg(self):
        self.assertEqual(asyncio.run(br.send_keep_alive("BD")), b"\x02\x07")
        self.assertEqual(asyncio.run(br.send_keep_alive("IND")), b"\x02\x07")

    def test_prefixes_sg_line(self):
        self.assertEqual(br._sq_prefix("05", "BD"), "0507")
        self.assertEqual(br._sq_prefix("05", "IND"), "0507")
        self.assertEqual(br._jxe_br_prefix("NA"), "0507")

    def test_match_auth_region_byte_sg(self):
        pkt = br.build_match_auth_datagram("jwt", 123, "IND", int(time.time()))
        self.assertEqual(pkt[1], 0x15)

    def test_app_startup_packet_sg_line_and_ts2(self):
        async def run():
            pkt = await app.build_tcp_startup_packet(
                123456, "tok", int(time.time()),
                app.AES_KEY, app.AES_IV, region="IND", typ="OnLine")
            head = bytes.fromhex(pkt[:4])
            self.assertTrue(101 <= head[0] <= 149, pkt[:4])
            self.assertEqual(head[1], 0x07, pkt[:4])
            self.assertEqual(int(pkt[36:44], 16) != 0, True)  # ts2 present
            ka = await app.send_keep_alive("BD")
            self.assertEqual(ka, b"\x02\x07")
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
