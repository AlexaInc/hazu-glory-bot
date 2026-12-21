#!/usr/bin/env python3
"""OB56 registration/login compatibility — offline regression suite.

Root causes this suite locks down (OB56_REVERSAL_NOTES.md §30/§31):

1. Wire ReleaseVersion: loginbp/clientbp ROUTE by the ReleaseVersion
   header. Section 33 (2026-12-18) overturned §30/§31: the "OB56 answers
   500" era was a stale request-key artifact (request key rotated with
   client 1.135.2/3), and OB55 has since been permanently removed
   (route-level 503). With the current key OB56 answers the app layer
   directly. Every login-family caller must send
   WIRE_RELEASE_VERSION ("OB56").
2. Version configuration: offline fallbacks must claim the verified
   current official values (remote_version 1.135.4, latest_release
   OB56) — never retired lines (1.132.21 / 1.134.21).
3. Serialization: the proven-2026-12-18 MajorRegister field contract
   (no 4/17/19, 15=LANGUAGE, 16=using_version 3, 20=client_version,
   10/18 unset) and the MajorLogin payload contract (field7=game_version,
   field20=config client_ip, field107=static vercfg, FIELD_22 paired
   with screen 1672x750).
4. Endpoint selection: NLE uploads go to the live ggpolarbear host
   (ver.php still serves the dead ggblueshark name), MajorLogin on
   loginbp, ChooseRegion tries the clientbp sibling first.
5. Error handling: grant_token coerces integer uids and fails fast on
   garbage; the loginbp 500/65B pre-content gate is classified in
   last_error instead of a bare HTTP line.

Everything is offline: all HTTP transports are faked, no sockets, no
registration, no login, no probe-budget consumption.
"""
import asyncio
import os
import sys
import time
import unittest

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import guest_generator as G  # noqa: E402
import br_engine as E  # noqa: E402
from Crypto.Cipher import AES  # noqa: E402
from Crypto.Util.Padding import unpad  # noqa: E402


# ---------------------------------------------------------------- fakes

class _FakeResp:
    def __init__(self, status=200, content=b"", json_body=None):
        self.status_code = status
        self.content = content
        self.text = content.decode("latin1", "ignore")
        self._json = json_body

    def json(self):
        if self._json is None:
            raise ValueError("no json body")
        return self._json


class _RecordingSession:
    """requests.Session stand-in: records posts, serves canned responses,
    refuses any GET (offline guard)."""

    def __init__(self, post_resp=None, get_router=None):
        self.calls = []
        self.post_resp = post_resp or _FakeResp()
        self.get_router = get_router

    def post(self, url, headers=None, data=None, json=None, **kw):
        self.calls.append({"url": url, "headers": dict(headers or {}),
                           "data": data, "json": json})
        return self.post_resp

    def get(self, url, **kw):
        if self.get_router is not None:
            resp = self.get_router(url)
            if resp is not None:
                return resp
        raise AssertionError("unexpected offline GET: %s" % url)


class _RecordingRequestsSession:
    """Sync requests.Session stand-in for join_clan's transport."""

    def __init__(self, post_resp=None):
        self.calls = []
        self.post_resp = post_resp

    def post(self, url, headers=None, data=None, **kw):
        self.calls.append({"url": url, "headers": dict(headers or {}),
                           "data": data})
        if self.post_resp is None:
            raise AssertionError("unexpected offline POST: %s" % url)
        return self.post_resp


class _FakeAsyncResp:
    def __init__(self, status=200, content=b"", text=""):
        self.status_code = status
        self.content = content
        self.text = text or content.decode("latin1", "ignore")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("HTTP %d" % self.status_code)

    def json(self):
        import json as _json
        return _json.loads(self.content.decode("utf-8"))


class _RecordingAsyncClient:
    def __init__(self, post_resp=None, get_resp=None):
        self.calls = []
        self.post_resp = post_resp
        self.get_resp = get_resp

    async def post(self, url, headers=None, data=None, content=None, **kw):
        self.calls.append({"url": url, "headers": dict(headers or {}),
                           "data": data, "content": content})
        if self.post_resp is None:
            raise AssertionError("unexpected offline POST: %s" % url)
        return self.post_resp

    async def get(self, url, **kw):
        self.calls.append({"url": url, "headers": None})
        if self.get_resp is None:
            raise AssertionError("unexpected offline GET: %s" % url)
        return self.get_resp


def _fget(d, k):
    """Field lookup tolerant of str/int keys; unwraps {'type','data'}."""
    v = None
    if k in d:
        v = d[k]
    elif str(k) in d:
        v = d[str(k)]
    elif isinstance(k, str) and k.isdigit() and int(k) in d:
        v = d[int(k)]
    if isinstance(v, dict) and "data" in v:
        return v["data"]
    return v


def _decrypt_fields(blob: bytes) -> dict:
    cipher = AES.new(G.Config.AES_KEY, AES.MODE_CBC, G.Config.AES_IV)
    return G.decode_protobuf_dict(unpad(cipher.decrypt(blob), 16))


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            break
    return bytes(out)


def _pb_str(tag: int, s: str) -> bytes:
    raw = s.encode()
    return bytes([tag << 3 | 2]) + _varint(len(raw)) + raw


# ------------------------------------------------- 1. wire ReleaseVersion

class TestWireReleaseVersionPins(unittest.TestCase):
    """Every loginbp/clientbp endpoint must send OB56 on the wire (the
    caller's claim value stays a claim; section 33 killed the OB55 pin)."""

    def setUp(self):
        self._saved = []

    def tearDown(self):
        for obj, name, val in self._saved:
            setattr(obj, name, val)

    def _save(self, obj, name):
        self._saved.append((obj, name, getattr(obj, name)))

    def test_constants_are_ob56(self):
        self.assertEqual(G.WIRE_RELEASE_VERSION, "OB56")
        self.assertEqual(E.WIRE_RELEASE_VERSION, "OB56")

    def test_major_register_header_pinned(self):
        fake = _RecordingSession(post_resp=_FakeResp(200))
        api = G.GarenaClient(session=fake)
        out = api.major_register("OB56", "at-1", "oid-1", "HZUTEST",
                                 "1.135.4", "https://loginbp.ppmainecoonghj.com/",
                                 region="BD", lang="bn")
        self.assertIsNotNone(out)
        self.assertEqual(len(fake.calls), 1)
        h = fake.calls[0]["headers"]
        self.assertEqual(h.get("ReleaseVersion"), "OB56")

    def test_major_login_header_pinned(self):
        jwt = "eyJhbGciOiJIUzI1NiJ9." + "x" * 60 + ".sigpart"
        pb = _pb_str(8, jwt) + _pb_str(10, "https://clientbp.ppmainecoonghj.com")
        fake = _RecordingSession(post_resp=_FakeResp(200, content=pb))
        api = G.GarenaClient(session=fake)
        out = api.major_login(b"payload", "https://loginbp.ppmainecoonghj.com/",
                              "OB56")
        self.assertTrue(out and (("8" in out) or (8 in out)))
        h = fake.calls[0]["headers"]
        self.assertEqual(h.get("ReleaseVersion"), "OB56")

    def test_choose_region_header_pinned_and_host_order(self):
        fake = _RecordingSession(post_resp=_FakeResp(400, b"BR_ACCOUNT_UPDATE_REGION_FAILED\n"))
        api = G.GarenaClient(session=fake)
        ok = api.choose_region("BD", "jwt-token",
                               "https://loginbp.ppmainecoonghj.com/", "OB56")
        self.assertFalse(ok)
        urls = [c["url"] for c in fake.calls]
        self.assertGreaterEqual(len(urls), 2)
        self.assertIn("clientbp.ppmainecoonghj.com", urls[0])
        self.assertIn("loginbp.ppmainecoonghj.com", urls[1])
        for c in fake.calls:
            self.assertEqual(c["headers"].get("ReleaseVersion"), "OB56")

    def test_choose_newbie_choice_header_pinned(self):
        fake = _RecordingSession(post_resp=_FakeResp(200))
        api = G.GarenaClient(session=fake)
        ok = api.choose_newbie_choice("at-1", "jwt-token",
                                      "https://loginbp.ppmainecoonghj.com/", "OB56")
        self.assertTrue(ok)
        self.assertEqual(fake.calls[0]["headers"].get("ReleaseVersion"), "OB56")

    def test_get_login_data_header_pinned(self):
        fake = _RecordingSession(post_resp=_FakeResp(404, b"nope"))
        api = G.GarenaClient(session=fake)
        api.get_login_data(b"p", "jwt-token",
                           "https://clientbp.ppmainecoonghj.com", "OB56")
        self.assertEqual(fake.calls[0]["headers"].get("ReleaseVersion"), "OB56")

    def test_post_clientbp_header_pinned(self):
        fake = _RecordingSession(post_resp=_FakeResp(200))
        api = G.GarenaClient(session=fake)
        ok = api.give_account_newbie_roles("jwt-token",
                                           "https://clientbp.ppmainecoonghj.com",
                                           "OB56")
        self.assertTrue(ok)
        self.assertEqual(fake.calls[0]["headers"].get("ReleaseVersion"), "OB56")

    def test_engine_send_majorlogin_pinned(self):
        fake = _RecordingAsyncClient(post_resp=_FakeAsyncResp(500, b"x" * 64 + b"\n"))
        self._save(E, "client")
        E.client = fake
        out = asyncio.run(E.send_majorlogin(b"data", "OB56",
                                            "https://loginbp.ppmainecoonghj.com/"))
        self.assertIsNone(out)
        h = fake.calls[0]["headers"]
        self.assertEqual(h.get("ReleaseVersion"), "OB56")
        self.assertIn("HTTP 500", E.LAST_LOGIN_ERROR)

    def test_engine_send_getlogin_pinned(self):
        import thunderFF_pb2 as T
        m = T.GetLoginDataRes()
        m.functional_addrs = "202.181.78.200:39698"

        class _FakeSyncResp:
            def __init__(self, status, content):
                self.status_code = status
                self.content = content

        class _FakeSession:
            def __init__(self):
                self.calls = []

            def post(self, url, headers=None, data=None, **kw):
                self.calls.append({"url": url, "headers": dict(headers or {})})
                return _FakeSyncResp(200, m.SerializeToString())

        fake_sess = _FakeSession()
        self._save(E, "_get_getlogin_session")
        E._get_getlogin_session = lambda: fake_sess
        out = asyncio.run(E.send_getlogin(b"data",
                                          "https://clientbp.ppmainecoonghj.com",
                                          "jwt", "OB56"))
        self.assertIsNotNone(out)
        h = fake_sess.calls[0]["headers"]
        self.assertEqual(h.get("ReleaseVersion"), "OB56")

    def test_engine_send_ping_pinned(self):
        fake = _RecordingAsyncClient(post_resp=_FakeAsyncResp(200, b"ok"))
        self._save(E, "client")
        E.client = fake
        ok = asyncio.run(E.send_ping("19464705053", "jwt", "OB56"))
        self.assertTrue(ok)
        h = fake.calls[0]["headers"]
        self.assertEqual(h.get("releaseversion"), "OB56")

    def test_engine_join_clan_pinned(self):
        fake = _RecordingRequestsSession(post_resp=_FakeAsyncResp(200, b"ok"))
        self._save(E, "_GETLOGIN_SESSION")
        E._GETLOGIN_SESSION = fake
        ok, err = asyncio.run(E.join_clan("jwt-token", "12345", region_hint="BD",
                                          server_url="https://clientbp.ppmainecoonghj.com"))
        self.assertTrue(ok, err)
        h = fake.calls[0]["headers"]
        self.assertEqual(h.get("ReleaseVersion"), "OB56")
        # mint-SV session coherence: the signature header must be present
        # (401 "signature is invalid" without the MajorLogin-issued SV).
        self.assertIn("X-GA-SV", h)
        self.assertTrue(str(h.get("Authorization", "")).startswith("Bearer "))

    def test_engine_gen_majreg_pinned_and_fields(self):
        saved_post = E.requests.post
        captured = {}

        def _fake_post(url, headers=None, data=None, **kw):
            captured["url"] = url
            captured["headers"] = dict(headers or {})
            captured["data"] = data
            return _FakeResp(200)

        E.requests.post = _fake_post
        try:
            E._gen_majreg("HZUabc1", "at-1", "oid-1", "pwd",
                          "loginbp.ppmainecoonghj.com", "9.9.9-test")
        finally:
            E.requests.post = saved_post
        self.assertIn("/MajorRegister", captured["url"])
        self.assertEqual(captured["headers"].get("ReleaseVersion"), "OB56")
        fields = _decrypt_fields(captured["data"])
        # proven-2026-12-18 contract (§33): no 4/17/19, 16=3,
        # 15=language (BD -> bn), 20=fetched ob
        self.assertIsNone(_fget(fields, 4))
        self.assertEqual(str(_fget(fields, 15)), "bn")
        self.assertEqual(_fget(fields, 16), 3)
        self.assertIsNone(_fget(fields, 17))
        self.assertIsNone(_fget(fields, 19))
        self.assertEqual(str(_fget(fields, 20)), "9.9.9-test")

    def test_app_source_has_no_unpinned_ob56_wire(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))), "app.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('WIRE_RELEASE_VERSION = "OB56"', src)
        self.assertNotIn('"ReleaseVersion": "OB56"', src)
        self.assertNotIn('"ReleaseVersion": release_version', src)

    def test_engine_source_login_family_pinned(self):
        with open(E.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("'ReleaseVersion': 'OB56'", src)
        self.assertNotIn("'releaseversion': release_version", src)
        self.assertNotIn("'ReleaseVersion': GEN_ReleaseVer", src)
        self.assertIn("WIRE_RELEASE_VERSION = 'OB56'", src)

    def test_generator_source_pinned_and_no_retired_versions(self):
        with open(G.__file__, encoding="utf-8") as fh:
            lines = fh.readlines()
        # executable lines only — historical comments may name old versions
        code = "".join(l for l in lines
                       if not l.lstrip().startswith("#"))
        self.assertIn('WIRE_RELEASE_VERSION = "OB56"', "".join(lines))
        self.assertNotIn("1.132.21", code)
        self.assertNotIn("1.134.21", code)


def _fresh_gg():
    """Load a pristine copy of guest_generator.

    Sibling test modules (test_login_payload_conformance, test_network_log)
    replace guest_generator.fetch_version_config with a no-op lambda at
    import time and never restore it; a fresh module load gives these
    tests the real implementation regardless of discovery order.
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location("_gg_ob56_fresh", G.__file__)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------- 2. version configuration

class TestVersionConfiguration(unittest.TestCase):
    def setUp(self):
        self._vcache = dict(G._VERSION_CONFIG_CACHE)
        self._extra = {k: dict(v) for k, v in G._EXTRA_CONFIG.items()}
        self._signs = dict(G._VERCFG_SIGN_CACHE)
        self._everc = dict(E._VER_CACHE)

    def tearDown(self):
        G._VERSION_CONFIG_CACHE.clear()
        G._VERSION_CONFIG_CACHE.update(self._vcache)
        G._EXTRA_CONFIG.clear()
        G._EXTRA_CONFIG.update(self._extra)
        G._VERCFG_SIGN_CACHE.clear()
        G._VERCFG_SIGN_CACHE.update(self._signs)
        E._VER_CACHE.clear()
        E._VER_CACHE.update(self._everc)

    def test_generator_fallback_claims_current_official(self):
        gg = _fresh_gg()
        gg._VERSION_CONFIG_CACHE.clear()

        class _DeadSession:
            def get(self, *a, **k):
                raise RuntimeError("offline")

        rel, rv, server_url, gop, app_ver = gg.fetch_version_config(
            "BD", _DeadSession())
        self.assertEqual(rel, "OB56")
        self.assertEqual(rv, "1.135.4")          # not retired 1.134.21
        self.assertEqual(server_url, "https://loginbp.ppmainecoonghj.com/")

    def test_generator_success_parses_official_config(self):
        gg = _fresh_gg()
        body = {
            "server_url": "https://loginbp.ppmainecoonghj.com/",
            "latest_release_version": "OB56",
            "vercfg_sign": "1.deadbeefdeadbeef",
            "gop_url": "",
            "client_ip": "203.0.113.9",
            "network_log_server": "https://bdnetwork.ggblueshark.com/",
        }

        def router(url):
            if "ver.php" in url:
                return _FakeResp(200, json_body=body)
            if "play.google.com" in url:
                return _FakeResp(404)   # no Play Store bump offline
            return None

        rel, rv, server_url, gop, app_ver = gg.fetch_version_config(
            "BD", _RecordingSession(get_router=router))
        # remote_version absent from body -> must fall back to current
        self.assertEqual(rv, "1.135.4")
        self.assertEqual(rel, "OB56")
        self.assertEqual(gg._VERCFG_SIGN_CACHE.get("BD"), "1.deadbeefdeadbeef")
        self.assertEqual(gg._EXTRA_CONFIG.get("BD", {}).get("client_ip"),
                         "203.0.113.9")

    def test_engine_version_config_fallback_claims_current(self):
        E._VER_CACHE.pop("BD", None)
        saved_appver = E._get_app_version_async

        async def _appver(reg):
            return "1.135.4"

        E._get_app_version_async = _appver
        saved_client = E.client

        class _DeadClient:
            async def get(self, *a, **k):
                raise RuntimeError("offline")

        E.client = _DeadClient()
        try:
            rel, rv, server_url, gop, app_ver = asyncio.run(
                E.version_config("BD"))
        finally:
            E.client = saved_client
            E._get_app_version_async = saved_appver
            E._VER_CACHE.pop("BD", None)
        self.assertEqual(rel, "OB56")
        self.assertEqual(rv, "1.135.4")          # not retired 1.132.21
        self.assertEqual(server_url, "https://loginbp.ppmainecoonghj.com/")

    def test_engine_version_config_parses_remote_version(self):
        E._VER_CACHE.pop("BD", None)
        saved_appver = E._get_app_version_async

        async def _appver(reg):
            return "1.135.4"

        E._get_app_version_async = _appver
        saved_client = E.client
        body = (b'{"server_url":"https://loginbp.ppmainecoonghj.com/",'
                b'"remote_version":"1.135.4","latest_release_version":"OB56",'
                b'"vercfg_sign":"1.cafebabecafebabe","gop_url":""}')
        E.client = _RecordingAsyncClient(get_resp=_FakeAsyncResp(200, body))
        try:
            rel, rv, server_url, gop, app_ver = asyncio.run(
                E.version_config("BD"))
        finally:
            E.client = saved_client
            E._get_app_version_async = saved_appver
            E._VER_CACHE.pop("BD", None)
        self.assertEqual(rv, "1.135.4")
        self.assertEqual(rel, "OB56")
        self.assertEqual(E._VERCFG_SIGN_CACHE.get("BD"), "1.cafebabecafebabe")


# ------------------------------------------------- 3. serialization

class TestRegisterSchema(unittest.TestCase):
    def test_major_register_field_contract(self):
        fake = _RecordingSession(post_resp=_FakeResp(200))
        api = G.GarenaClient(session=fake)
        out = api.major_register("OB56", "at-1", "oid-1", "HZUSCHEMA",
                                 "1.135.4", "https://loginbp.ppmainecoonghj.com/",
                                 region="BD", lang="bn")
        self.assertIsNotNone(out)
        fields = _decrypt_fields(fake.calls[0]["data"])
        self.assertEqual(_fget(fields, 1), "HZUSCHEMA")
        self.assertIsNone(_fget(fields, 4))                      # region dropped (§33)
        self.assertEqual(str(_fget(fields, 15)), "bn")           # LANGUAGE
        self.assertEqual(_fget(fields, 16), 3)                   # using_version=3 (§33)
        self.assertIsNone(_fget(fields, 17))                     # is_newbie dropped (§33)
        self.assertIsNone(_fget(fields, 19))                     # register_time dropped (§33)
        self.assertEqual(str(_fget(fields, 20)), "1.135.4")      # client_version
        self.assertEqual(_fget(fields, 21), 1)
        self.assertIsNone(_fget(fields, 10))                     # editor key unset
        self.assertIsNone(_fget(fields, 18))                     # signature unset

    def test_login_payload_contract(self):
        saved_extra = {k: dict(v) for k, v in G._EXTRA_CONFIG.items()}
        saved_signs = dict(G._VERCFG_SIGN_CACHE)
        try:
            G._EXTRA_CONFIG["BD"] = {"client_ip": "198.51.100.7"}
            G._VERCFG_SIGN_CACHE["BD"] = "1.0123456789abcdef"
            ml, ld = G.build_login_and_data_payloads(
                "at-1", "oid-1", "4", "1.135.4", "bn", "BD",
                device_id="Google|schema-test")
            fields = _decrypt_fields(ml)
            self.assertEqual(str(_fget(fields, 7)), "1.135.4")   # game_version
            # SG-only policy: pool IP + field26 always Singapore
            self.assertIn(str(_fget(fields, 20)), G.REGIONAL_IPS["SG"])
            self.assertEqual(str(_fget(fields, 26)), "SG")
            self.assertEqual(_fget(fields, 12), 1672)            # §33 FIELD_22 pair screen
            self.assertEqual(_fget(fields, 13), 750)
            self.assertEqual(str(_fget(fields, 107)), "1.caeafc5795425ebd")  # static §33
            self.assertEqual(str(_fget(fields, 57)),
                             "7428b253defc164018c604a1ebbfebdf")  # static §33
        finally:
            G._EXTRA_CONFIG.clear()
            G._EXTRA_CONFIG.update(saved_extra)
            G._VERCFG_SIGN_CACHE.clear()
            G._VERCFG_SIGN_CACHE.update(saved_signs)


# ------------------------------------------------- 4. endpoint selection

class TestEndpointSelection(unittest.TestCase):
    def setUp(self):
        self._extra = {k: dict(v) for k, v in G._EXTRA_CONFIG.items()}
        self._saved_fetch = G.fetch_version_config

    def tearDown(self):
        G._EXTRA_CONFIG.clear()
        G._EXTRA_CONFIG.update(self._extra)
        G.fetch_version_config = self._saved_fetch

    def test_login_endpoints_point_at_loginbp(self):
        self.assertIn("loginbp.ppmainecoonghj.com", G.Config.URL_MAJOR_LOGIN)
        self.assertIn("loginbp.ppmainecoonghj.com", G.Config.URL_MAJOR_REGISTER)
        self.assertIn("loginbp.ppmainecoonghj.com", G.Config.URL_NEWBIE_CHOICE)

    def test_nle_host_rewrites_dead_ggblueshark(self):
        G._EXTRA_CONFIG["BD"] = {
            "network_log_server": "https://bdnetwork.ggblueshark.com/"}
        hosts = E._network_log_hosts("BD", "https://clientbp.ppmainecoonghj.com")
        self.assertTrue(any("bdnetwork.ggpolarbear.com" in h for h in hosts),
                        hosts)
        # both candidates returned: migrated sibling first, official
        # config value as fallback (live for NA; NXDOMAIN elsewhere)
        self.assertTrue(hosts and "ggpolarbear.com" in hosts[0], hosts)
        self.assertTrue(any("ggblueshark.com" in h for h in hosts), hosts)

    def test_nle_fallback_host_rewrites_too(self):
        G._EXTRA_CONFIG.pop("BD", None)
        G.fetch_version_config = lambda *a, **k: None   # offline
        hosts = E._network_log_hosts("BD", "https://clientbp.ppmainecoonghj.com")
        self.assertTrue(any("bdnetwork.ggpolarbear.com" in h for h in hosts),
                        hosts)
        # both candidates returned: migrated sibling first, official
        # config value as fallback (live for NA; NXDOMAIN elsewhere)
        self.assertTrue(hosts and "ggpolarbear.com" in hosts[0], hosts)
        self.assertTrue(any("ggblueshark.com" in h for h in hosts), hosts)


# ------------------------------------------------- 5. error handling

class TestErrorHandling(unittest.TestCase):
    def test_grant_token_coerces_numeric_string_uid(self):
        fake = _RecordingSession(post_resp=_FakeResp(
            200, json_body={"data": {"open_id": "oid", "access_token": "at"}}))
        api = G.GarenaClient(session=fake)
        out = api.grant_token("8582119126", "pw", "https://gop", "1.135.4",
                              retries=1)
        self.assertIsNotNone(out)
        body = fake.calls[0]["json"]
        self.assertIsInstance(body["uid"], int)
        self.assertEqual(body["uid"], 8582119126)

    def test_grant_token_rejects_non_numeric_uid(self):
        fake = _RecordingSession()
        api = G.GarenaClient(session=fake)
        with self.assertRaises(ValueError):
            api.grant_token("not-a-uid", "pw", "https://gop", "1.135.4",
                            retries=1)
        self.assertEqual(fake.calls, [])   # failed fast, no request

    def test_major_login_classifies_ob56_gate(self):
        gate = b"\xa5\x8d" + b"\x00" * 62 + b"\x0a"   # 65B pre-content reject
        fake = _RecordingSession(post_resp=_FakeResp(500, gate))
        api = G.GarenaClient(session=fake)
        out = api.major_login(b"p", "https://loginbp.ppmainecoonghj.com/",
                              "OB56", retries=1)
        self.assertIsNone(out)
        self.assertIn("route gate", api.last_error)
        self.assertIn("OB56", api.last_error)

    def test_engine_majorlogin_gate_sets_last_error(self):
        gate = b"\xa5\x8d" + b"\x00" * 62 + b"\x0a"
        fake = _RecordingAsyncClient(post_resp=_FakeAsyncResp(500, gate))
        saved_client = E.client
        E.client = fake
        try:
            out = asyncio.run(E.send_majorlogin(
                b"p", "OB56", "https://loginbp.ppmainecoonghj.com/"))
        finally:
            E.client = saved_client
        self.assertIsNone(out)
        self.assertIn("HTTP 500", E.LAST_LOGIN_ERROR)


# ------------------------------------- 6. auth-origin outage classification

class TestOriginDownClassification(unittest.TestCase):
    """loginbp/clientbp front one origin pool; when it has no healthy
    backend both answer 503 with an Apache 'No server is available' page
    (observed 2026-12-18 on direct AND WARP egress). Failures must be
    tagged as the Garena-side outage they are — never left silent or
    mistaken for a payload/route defect."""

    ORIGIN_DOWN = (b"<html><body><h1>503 Service Unavailable</h1>\n"
                   b"No server is available to handle this request.\n"
                   b"</body></html>")

    def test_helper_tags_only_origin_down_page(self):
        self.assertIn("origin down",
                      G._origin_down_hint(_FakeResp(503, self.ORIGIN_DOWN)))
        # other 503s / other codes / success -> no tag
        self.assertEqual(G._origin_down_hint(_FakeResp(503, b"busy")), "")
        self.assertEqual(
            G._origin_down_hint(_FakeResp(404, self.ORIGIN_DOWN)), "")
        self.assertEqual(G._origin_down_hint(_FakeResp(200, b"ok")), "")

    def test_register_error_classified(self):
        fake = _RecordingSession(post_resp=_FakeResp(503, self.ORIGIN_DOWN))
        api = G.GarenaClient(session=fake)
        uid = api.register_account("pw123456", "https://gop", "1.135.4",
                                   retries=1)
        self.assertIsNone(uid)
        self.assertIn("origin down", api.last_error)

    def test_grant_error_classified(self):
        fake = _RecordingSession(post_resp=_FakeResp(503, self.ORIGIN_DOWN))
        api = G.GarenaClient(session=fake)
        out = api.grant_token("8582119126", "pw", "https://gop", "1.135.4",
                              retries=1)
        self.assertIsNone(out)
        self.assertIn("origin down", api.last_error)

    def test_major_register_error_classified(self):
        fake = _RecordingSession(post_resp=_FakeResp(503, self.ORIGIN_DOWN))
        api = G.GarenaClient(session=fake)
        out = api.major_register("OB56", "at", "oid", "HZUFAIL",
                                 "1.135.4",
                                 "https://loginbp.ppmainecoonghj.com/",
                                 region="BD", lang="bn")
        self.assertIsNone(out)
        self.assertIn("origin down", api.last_error)

    def test_major_login_error_classified(self):
        fake = _RecordingSession(post_resp=_FakeResp(503, self.ORIGIN_DOWN))
        api = G.GarenaClient(session=fake)
        out = api.major_login(b"p", "https://loginbp.ppmainecoonghj.com/",
                              "OB56", retries=1)
        self.assertIsNone(out)
        self.assertIn("origin down", api.last_error)

    def test_create_one_never_fails_silently(self):
        """Both no-callback exit paths of create_one must print the
        failure (2026-12-18: a bare create_one() swallowed the outage)."""
        with open(G.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertGreaterEqual(src.count("[FAIL] create_one:"), 2)


# ------------------------------ 7. route map + official config contract

class TestOB56RouteClassification(unittest.TestCase):
    """2026-12-18 route map (§32): the OB56 route is alive behind the
    gateway — digit-only X-GA-SV is gate-rejected (500/64B), non-digit
    reaches the app which answers SignError1 for every public value.
    Failures must be classified as the server-side restriction they are."""

    GATE = bytes(64) + b"\x0a"          # 65B gate envelope (shape only)
    SIGN_ERR = b"SignError1\n"
    NO_BACKEND = (b"<html><body><h1>503 Service Unavailable</h1>\n"
                  b"No server is available to handle this request.\n"
                  b"</body></html>")

    def test_sign_error_classified(self):
        hint = G._ob56_route_hint(_FakeResp(400, self.SIGN_ERR))
        self.assertIn("sign validation", hint)

    def test_gate_500_classified(self):
        hint = G._ob56_route_hint(_FakeResp(500, self.GATE))
        self.assertIn("gate", hint)

    def test_no_false_positives(self):
        self.assertEqual(G._ob56_route_hint(_FakeResp(503, self.NO_BACKEND)), "")
        self.assertEqual(G._ob56_route_hint(_FakeResp(404, b"nope")), "")
        self.assertEqual(G._ob56_route_hint(_FakeResp(200, b"ok")), "")

    def test_major_login_classifies_sign_error(self):
        fake = _RecordingSession(post_resp=_FakeResp(400, self.SIGN_ERR))
        api = G.GarenaClient(session=fake)
        out = api.major_login(b"p", "https://loginbp.ppmainecoonghj.com/",
                              "OB56", retries=1)
        self.assertIsNone(out)
        self.assertIn("sign validation", api.last_error)

    def test_origin_down_still_classified(self):
        fake = _RecordingSession(post_resp=_FakeResp(503, self.NO_BACKEND))
        api = G.GarenaClient(session=fake)
        out = api.major_login(b"p", "https://loginbp.ppmainecoonghj.com/",
                              "OB56", retries=1)
        self.assertIsNone(out)
        self.assertIn("origin down", api.last_error)


class TestOfficialConfigContract(unittest.TestCase):
    """Lock the values verified against the official config source
    (ver.php, official-channel params return identical config): any
    regression to stale endpoints/versions/signs fails here."""

    def test_generator_selected_endpoints_and_versions(self):
        self.assertEqual(G.Config.URL_MAJOR_LOGIN,
                         "https://loginbp.ppmainecoonghj.com/MajorLogin")
        self.assertEqual(G.Config.URL_MAJOR_REGISTER,
                         "https://loginbp.ppmainecoonghj.com/MajorRegister")
        self.assertEqual(G.Config.RELEASE_VER, "OB56")          # claim value
        self.assertEqual(G.WIRE_RELEASE_VERSION, "OB56")        # wire (§33)
        self.assertEqual(G.DEFAULT_VERCFG_SIGN, "1.ca0297f5195a4bdf")

    def test_engine_selected_endpoints_and_versions(self):
        self.assertEqual(E.DEFAULT_VERCFG_SIGN, "1.ca0297f5195a4bdf")
        self.assertEqual(E.GEN_GameVer, "1.135.4")
        self.assertIn("loginbp.ppmainecoonghj.com", E.PING_URL)
        self.assertEqual(E.WIRE_RELEASE_VERSION, "OB56")

    def test_nle_config_host_is_rewritten(self):
        # config still serves the dead ggblueshark name; the rewrite is
        # the fix — lock the mapping so a revert fails here
        saved = {k: dict(v) for k, v in G._EXTRA_CONFIG.items()}
        saved_fetch = G.fetch_version_config
        try:
            G._EXTRA_CONFIG["BD"] = {
                "network_log_server": "https://bdnetwork.ggblueshark.com/"}
            G.fetch_version_config = lambda *a, **k: None
            hosts = E._network_log_hosts(
                "BD", "https://clientbp.ppmainecoonghj.com")
            self.assertTrue(any("ggpolarbear.com" in h for h in hosts), hosts)
            # both candidates returned: migrated sibling first, official
            # config value as fallback (live for NA; NXDOMAIN elsewhere)
            self.assertTrue(hosts and "ggpolarbear.com" in hosts[0], hosts)
            self.assertTrue(any("ggblueshark.com" in h for h in hosts), hosts)
        finally:
            G._EXTRA_CONFIG.clear()
            G._EXTRA_CONFIG.update(saved)
            G.fetch_version_config = saved_fetch


if __name__ == "__main__":
    unittest.main(verbosity=2)
