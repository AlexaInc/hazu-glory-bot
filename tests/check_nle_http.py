"""NLE HTTP contract — OFFICIAL-CLIENT-ALIGNED, OFFLINE (mock only).

Evidence base (report §21, IL2CPP re-trace of libil2cpp.so):
  * Request builder = GCommon.UnityHttpRequest.Start(token,
    releaseVersion) @ 0x82c2b74 (328 insns): UnityWebRequest..ctor(url,
    method) with method = "POST" (static string, lit 19224),
    UploadHandlerRaw(body) with NO contentType argument,
    String.Concat -> SetRequestHeader x3:
        Authorization  = "Bearer " + token
        X-GA           = "v1 1"
        ReleaseVersion = <releaseVersion param>
    then a customHeaders dict loop (UNKNOWN contents for this path).
  * URL = Uri.EscapeUriString(configUrl + enumName) — Concat with NO
    inserted slash; config bases carry the trailing slash.
  * Body (NLE) = protobuf {1: event_type varint, 2: event_payload
    string} per HTTP_EventLogReq (global-metadata, report §19/§21).
  * Response: state machine 0..4, errors -> InvokeOnFinished ->
    OnEventLogSent; failed sends -> bounded CacheFailedLogs retry.

These tests pin OUR implementation to that contract.  Mock-only:
no network, no logins, no live experiments.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine as E  # noqa: E402
from Crypto.Cipher import AES  # noqa: E402
import guest_generator as _gg  # noqa: E402
# RCA §23: cold-config path does a bounded ver.php fetch — never in tests
_gg.fetch_version_config = lambda *a, **k: None

passed = failed = 0


def check(name, cond, detail=''):
    global passed, failed
    if cond:
        passed += 1
        print('PASS ', name)
    else:
        failed += 1
        print('FAIL ', name, detail)


class FakeResp:
    def __init__(self, code, text=''):
        self.status_code = code
        self.text = text


class FakeClient:
    """Records every POST: url, headers, body; replays a scripted code."""

    def __init__(self, code=200, text=''):
        self.code = code
        self.text = text
        self.calls = []

    async def post(self, url, headers=None, data=None, **kw):
        self.calls.append({'url': url, 'headers': dict(headers or {}),
                           'data': data})
        return FakeResp(self.code, self.text)


def _run(client, **kw):
    kw.setdefault('force', True)
    return asyncio.run(E.network_log_event(
        'uid-t', 'https://cluster.example.invalid/', 'jwt-abc',
        region='NA', _client=client, **kw))


# ------------------------------------------------------------------
# 1. exact URL construction (Concat semantics: base.rstrip + '/' + path)
# ------------------------------------------------------------------
E._NLE_FAILED.clear()
E._NLE_LOGGED.clear()
c = FakeClient(200)
ok = _run(c)
urls = [x['url'] for x in c.calls]
check('url_two_paths', urls == [
    'https://nanetwork.ggpolarbear.com/NetworkLogEvent',
    'https://nanetwork.ggpolarbear.com/LogEvent',
    'https://nanetwork.ggblueshark.com/NetworkLogEvent',
    'https://nanetwork.ggblueshark.com/LogEvent'], str(urls))
check('server_url_never_used',
      all('cluster.example.invalid' not in u for u in urls), str(urls))
check('no_double_slash', all('//' not in u.replace('https://', '')
                             for u in urls), str(urls))
check('returns_true_on_200', ok is True)

# verified-region dedicated host from config (trailing slash input)
saved_extra = dict(getattr(E, '_EXTRA_CONFIG', {}) or {})
import guest_generator as _gg  # noqa: E402
saved_gg = dict(getattr(_gg, '_EXTRA_CONFIG', {}) or {})
try:
    _gg._EXTRA_CONFIG = {'SG': {'network_log_server':
                                'https://sgnetwork.ggblueshark.com/'}}
    E._EXTRA_CONFIG = _gg._EXTRA_CONFIG
    c2 = FakeClient(200)
    asyncio.run(E.network_log_event('uid-s', 'https://cluster.x.invalid',
                                    'jwt', region='SG', force=True,
                                    _client=c2))
    urls2 = [x['url'] for x in c2.calls]
    check('config_host_exact',
          urls2[0] == 'https://sgnetwork.ggpolarbear.com/NetworkLogEvent',
          str(urls2))
finally:
    _gg._EXTRA_CONFIG = saved_gg
    if hasattr(E, '_EXTRA_CONFIG'):
        E._EXTRA_CONFIG = saved_extra

# ------------------------------------------------------------------
# 2. HTTP method = POST (official UnityWebRequest ctor arg "POST")
# ------------------------------------------------------------------
check('method_post_via_client_post', len(c.calls) == 4)  # post() only: 2 paths x 2 hosts

# ------------------------------------------------------------------
# 3. header construction — official default set, exact membership
# ------------------------------------------------------------------
h = c.calls[0]['headers']
check('hdr_auth_bearer', h.get('Authorization') == 'Bearer jwt-abc',
      repr(h.get('Authorization')))
check('hdr_xga', h.get('X-GA') == 'v1 1', repr(h.get('X-GA')))
check('hdr_releaseversion_present', 'ReleaseVersion' in h, str(list(h)))
check('hdr_contenttype_octet',
      h.get('Content-Type') == 'application/octet-stream',
      repr(h.get('Content-Type')))
check('hdr_ua_format',
      h.get('User-Agent', '').startswith('UnityPlayer/2022.3.47f1 '
                                         '(UnityWebRequest/1.0, '
                                         'libcurl/8.5.0-DEV)'),
      repr(h.get('User-Agent')))
# exact set: the5 official default members, nothing else
check('hdr_exact_set',
      set(h) == {'User-Agent', 'Authorization', 'X-GA', 'ReleaseVersion',
                 'Content-Type'}, str(sorted(h)))
check('hdr_no_x_unity_version', 'X-Unity-Version' not in h)
check('hdr_no_x_ga_sv', 'X-GA-SV' not in h)
check('hdr_no_accept', 'Accept' not in h and 'Accept-Encoding' not in h)


# ------------------------------------------------------------------
# 4. body serialization: edge-accepted JSON schema (live §21.7)
# ------------------------------------------------------------------
import json as _json

body = c.calls[0]['data']
check('body_is_bytes', isinstance(body, (bytes, bytearray)))
check('body_default_exact',
      bytes(body) ==
      b'{"event_type":"EventType_NONE","event_payload":"{}"}',
      repr(bytes(body)))
_d = _json.loads(bytes(body))
check('body_field_types',
      isinstance(_d.get('event_type'), str)
      and isinstance(_d.get('event_payload'), str), repr(_d))
check('body_not_aes_block', len(body) % 16 != 0, len(body))
c3 = FakeClient(200)
asyncio.run(E.network_log_event('uid-b', 'https://x.invalid', 'j',
                                region='NA', force=True, _client=c3,
                                event_type=E.EVENT_TYPE_ENUM['WEAPON'],
                                payload=b'{"k":1}'))
d3 = _json.loads(c3.calls[0]['data'])
check('body_weapon_name',
      d3 == {'event_type': 'EventType_WEAPON',
             'event_payload': '{"k":1}'}, repr(d3))
check('event_type_in_enum', E.EVENT_TYPE_ENUM['WEAPON'] == 2)

# ------------------------------------------------------------------
# 5. version consistency: header == _nle_release(config cache)
# ------------------------------------------------------------------
saved_vc = dict(E._VER_CACHE)
try:
    E._VER_CACHE['NA'] = (('OB55', 'cv', 'https://s', 'gv', '1.134.21'),
                          9e12)
    c4 = FakeClient(200)
    asyncio.run(E.network_log_event('uid-v', 'https://x.invalid', 'j',
                                    region='NA', force=True, _client=c4))
    rel_hdr = c4.calls[0]['headers'].get('ReleaseVersion')
    check('version_header_matches_release_helper',
          rel_hdr == E._nle_release('NA') == 'OB55', repr(rel_hdr))
finally:
    E._VER_CACHE.clear()
    E._VER_CACHE.update(saved_vc)

# ReleaseVersion must never be empty (edge503s empty/garbage values)
saved_rel_cache = dict(E._VER_CACHE)
saved_nle_rel = dict(E._NLE_REL_CACHE)
try:
    E._VER_CACHE.clear()
    E._NLE_REL_CACHE.clear()
    rel_cold = E._nle_release('ZZ')
    check('release_never_empty_cold',
          bool(rel_cold) and rel_cold.startswith('OB'),
          repr(rel_cold))
finally:
    E._VER_CACHE.clear()
    E._VER_CACHE.update(saved_rel_cache)
    E._NLE_REL_CACHE.clear()
    E._NLE_REL_CACHE.update(saved_nle_rel)

# ------------------------------------------------------------------
# 6. error handling: 200 / 4xx / 503 / exception -> cache + False
# ------------------------------------------------------------------
E._NLE_FAILED.clear()
E._NLE_LOGGED.clear()
c503 = FakeClient(503, 'upstream unavailable')
ok503 = _run(c503)
check('503_returns_false', ok503 is False)
check('503_cached_for_retry', len(E._NLE_FAILED) == 4,  # both paths x both hosts
      str(len(E._NLE_FAILED)))

E._NLE_FAILED.clear()
E._NLE_LOGGED.clear()
c404 = FakeClient(404, 'not found')
ok404 = _run(c404)
check('404_returns_false', ok404 is False)
check('404_cached', len(E._NLE_FAILED) >= 1)

E._NLE_FAILED.clear()
E._NLE_LOGGED.clear()


class BoomClient:
    async def post(self, url, headers=None, data=None, **kw):
        raise RuntimeError('conn refused')


okerr = _run(BoomClient())
check('exception_returns_false', okerr is False)
check('exception_cached', len(E._NLE_FAILED) >= 1)

# success must CLEAR nothing it doesn't own + not poison guard state
E._NLE_FAILED.clear()
E._NLE_LOGGED.clear()

# ------------------------------------------------------------------
# 7. guard: a REAL failed NLE (503) must withhold MajorLogin
#    (end-to-end through process_account_uid_pass, mocked login APIs)
# ------------------------------------------------------------------
calls = {'majorlogin': 0}
saved = {k: getattr(E, k) for k in (
    'version_config', 'get_access_token', 'get_payload',
    'send_majorlogin', 'get_device_for_account', 'client')}
old_env = os.environ.get('HAZU_FORCE_LOGIN')


async def _vc(region):
    return ('rel-1', 'cv-1', 'https://client.us.freefiremobile.com',
            'gv', '1.132.21')


async def _tok(uid, password):
    return ('oid-1', 'at-1', 'pf-1')


async def _payload(at, oid, pf, cv, lang_code=None, region=None,
                   uid_hint=None):
    return ({'x': 1}, {'y': 1})


async def _major(p, rel, su, uid=None):
    calls['majorlogin'] += 1
    return None


E.version_config = _vc
E.get_access_token = _tok
E.get_payload = _payload
E.send_majorlogin = _major
E.get_device_for_account = lambda uid: {}
E.client = FakeClient(503, 'outage')   # real NLE code path, 503 reply
os.environ.pop('HAZU_FORCE_LOGIN', None)
try:
    res = asyncio.run(E.process_account_uid_pass(
        'guardnle503', 'pw', region_hint='NA', force_fresh=True))
finally:
    for k, v in saved.items():
        setattr(E, k, v)
    if old_env is None:
        os.environ.pop('HAZU_FORCE_LOGIN', None)
    else:
        os.environ['HAZU_FORCE_LOGIN'] = old_env

check('nle_503_withholds_majorlogin',
      calls['majorlogin'] == 0 and res is None,
      f"ml={calls['majorlogin']} res={res!r}")
check('nle_503_sets_login_error', 'NLE' in (E.LAST_LOGIN_ERROR or ''),
      repr(E.LAST_LOGIN_ERROR))

# source-level: the centralized guard markers survive on every path
src = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'br_engine.py')).read()
check('guard_marker_uid_path', 'MajorLogin withheld' in src)
check('guard_marker_token_path', '[LOGIN-GUARD] token-path' in src)
check('nle_header_contract_in_source',
      "'Content-Type': 'application/octet-stream'" in src and
      "'X-Unity-Version': unity_v" not in src.split(
          'async def network_log_event')[1].split(
          'async def network_log_event_sync')[0])

E._NLE_FAILED.clear()
E._NLE_LOGGED.clear()
print('\n%d passed, %d failed' % (passed, failed))
sys.exit(1 if failed else 0)
