import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ff_intel


class ValidUidTests(unittest.TestCase):
    def test_game_id_ok(self):
        self.assertTrue(ff_intel.valid_uid("19427812668"))

    def test_short_or_non_numeric_rejected(self):
        self.assertFalse(ff_intel.valid_uid("12345"))
        self.assertFalse(ff_intel.valid_uid("abc"))
        self.assertFalse(ff_intel.valid_uid(""))
        self.assertFalse(ff_intel.valid_uid(None))


class RegionMapTests(unittest.TestCase):
    def test_na_maps_to_us(self):
        self.assertEqual(ff_intel.hl_region("NA"), "us")

    def test_bd_and_case_insensitive(self):
        self.assertEqual(ff_intel.hl_region("bd"), "bd")
        self.assertEqual(ff_intel.hl_region("IND"), "ind")

    def test_unknown_region_none(self):
        self.assertIsNone(ff_intel.hl_region("XX"))


class ParseProfileTests(unittest.TestCase):
    def test_full_payload_flattens(self):
        doc = {"result": {
            "AccountInfo": {"AccountName": "Tester", "AccountLevel": 42,
                            "AccountLikes": 7, "AccountRegion": "us",
                            "AccountEXP": 1000, "BrRankPoint": 3200,
                            "CsRankPoint": 100, "AccountCreateTime": 1,
                            "AccountLastLogin": 2},
            "GuildInfo": {"Guildid": "3101807266", "GuildName": "HZU",
                          "GuildLevel": 5, "GuildMember": 40},
        }}
        out = ff_intel.parse_profile_response(doc)
        self.assertTrue(out["ok"])
        self.assertEqual(out["name"], "Tester")
        self.assertEqual(out["level"], 42)
        self.assertEqual(out["guild"]["name"], "HZU")

    def test_error_passthrough(self):
        out = ff_intel.parse_profile_response({"error": "Auth Failed"})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "Auth Failed")

    def test_empty_payload(self):
        out = ff_intel.parse_profile_response({"result": {}})
        self.assertFalse(out["ok"])


class ParseLikeTests(unittest.TestCase):
    def test_success_shape(self):
        doc = {"status": 1, "player": "Tester", "likes_added": 10,
               "likes_before": 5, "likes_after": 15}
        out = ff_intel.parse_like_response(doc)
        self.assertTrue(out["ok"])
        self.assertEqual(out["added"], 10)
        self.assertEqual(out["after"], 15)

    def test_max_reached(self):
        out = ff_intel.parse_like_response({"status": 0})
        self.assertFalse(out["ok"])
        self.assertTrue(out["max_reached"])


class BanClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_banned_via_fetcher(self):
        async def fetch(url, headers, timeout):
            return {"status": "success",
                    "data": {"is_banned": 1, "period": 1}}
        out = await ff_intel.check_ban("19427812668", fetcher=fetch)
        self.assertTrue(out["ok"])
        self.assertEqual(out["verdict"], "BANNED")
        self.assertEqual(out["id_type"], "in-game")

    async def test_free_via_fetcher(self):
        async def fetch(url, headers, timeout):
            return {"status": "success",
                    "data": {"is_banned": 0, "period": 0}}
        out = await ff_intel.check_ban("19428327331", fetcher=fetch)
        self.assertEqual(out["verdict"], "FREE")

    async def test_network_error_reported(self):
        async def fetch(url, headers, timeout):
            raise RuntimeError("boom")
        out = await ff_intel.check_ban("19427812668", fetcher=fetch)
        self.assertFalse(out["ok"])
        self.assertIn("boom", out["error"])


class NotConfiguredTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._saved = {k: os.environ.pop(k, None)
                       for k in ("HL_USERUID", "HL_API_KEY", "RAPIDAPI_KEY")}

    def tearDown(self):
        for k, v in self._saved.items():
            if v is not None:
                os.environ[k] = v

    async def test_profile_without_keys(self):
        out = await ff_intel.get_profile("123456", "NA")
        self.assertFalse(out["ok"])
        self.assertFalse(out["configured"])

    async def test_likes_without_key(self):
        out = await ff_intel.send_likes("123456")
        self.assertFalse(out["ok"])
        self.assertFalse(out["configured"])


class SourceHealthTests(unittest.TestCase):
    def test_snapshot_shape(self):
        snap = ff_intel.health_snapshot()
        self.assertTrue(snap["ok"])
        self.assertTrue(any(s["name"] == "garena-support-checker"
                            for s in snap["sources"]))
        self.assertIn("hl_profile", snap["configured"])
        self.assertIn("likes", snap["configured"])


if __name__ == "__main__":
    unittest.main()
