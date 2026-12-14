"""Telemetry / data-upload structures — OFFLINE verification (no network).

Everything here is pinned from the APK's global-metadata RE
(IL2CPP_CLIENT_BEHAVIOR.md, resolved 2026-12-12):
  * HTTP_EventLogReq fields = {1: event_type, 2: event_payload}
    (CONFIRMED contractless — no ProtoMember attributes exist in the
    build, so protobuf-net uses declaration order).
  * event_type enum = typedef6595 'EventType', byte enum:
    NONE=0 WEAPON=2 MAP=4 SUP=6 MOV=8 EVE=10.
The previous wire value (1) was not a valid member.

HTTP behavior (dual paths, failed-send cache) is verified against a
FAKE client — labeled mock/offline, never live traffic.
"""
import sys
import os
import asyncio

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import br_engine as E  # noqa: E402
import guest_generator as _gg  # noqa: E402
# RCA §23: cold-config path does a bounded ver.php fetch — never in tests
_gg.fetch_version_config = lambda *a, **k: None
from Crypto.Cipher import AES  # noqa: E402

passed = failed = 0


def check(name, cond, detail=''):
    global passed, failed
    if cond:
        passed += 1
        print('PASS ', name)
    else:
        failed += 1
        print('FAIL ', name, detail)


# --- 1. metadata-confirmed constants -------------------------------
check('enum_table',
      E.EVENT_TYPE_ENUM == {'NONE': 0, 'WEAPON': 2, 'MAP': 4,
                            'SUP': 6, 'MOV': 8, 'EVE': 10},
      str(E.EVENT_TYPE_ENUM))

# --- 2. protobuf wire bytes (explicit serialization, incl. zero) ---
raw_none = E.create_proto({1: 0, 2: b'{}'})
check('wire_none', raw_none == b'\x08\x00\x12\x02{}', raw_none.hex())
raw_w = E.create_proto({1: 2, 2: b'{}'})
check('wire_weapon', raw_w == b'\x08\x02\x12\x02{}', raw_w.hex())

# --- 3. _nle_body: edge-accepted JSON schema (live-probed §21.7) --
# The Garena edge rejects protobuf/AES envelopes and numeric
# event_type with HTTP400; only this JSON shape returns HTTP200.
import json as _json

b0 = E._nle_body()
check('body_default_exact',
      b0 == b'{"event_type":"EventType_NONE","event_payload":"{}"}',
      repr(b0))
_d0 = _json.loads(b0)
check('body_field_types',
      isinstance(_d0.get('event_type'), str)
      and isinstance(_d0.get('event_payload'), str), repr(_d0))
b2 = E._nle_body(E.EVENT_TYPE_ENUM['WEAPON'], b'{"a":1}')
check('body_weapon_payload',
      b2 == b'{"event_type":"EventType_WEAPON",'
            b'"event_payload":"{\\"a\\":1}"}',
      repr(b2))
check('body_is_json_not_aes',
      len(b0) % 16 != 0 and b0.startswith(b'{'), len(b0))

# --- 4. HTTP behavior: dual paths + failed-cache (MOCK client) ----
class FakeResp:
    def __init__(self, code, text=''):
        self.status_code = code
        self.text = text


class FakeClient:
    def __init__(self):
        self.urls = []

    async def post(self, url, headers=None, data=None):
        self.urls.append(url)
        return FakeResp(503, 'nope')


E._NLE_FAILED.clear()
E._NLE_LOGGED.clear()
fake = FakeClient()
orig_client = E.client
E.client = fake
try:
    ok = asyncio.run(E.network_log_event(
        '777', 'https://example.invalid', 'jwt-token', region='NA',
        force=True))
finally:
    E.client = orig_client

check('returns_false_on_503', ok is False)
check('path_networklog',
      any(u.endswith('/NetworkLogEvent') for u in fake.urls), str(fake.urls))
check('path_logevent',
      any(u.endswith('/LogEvent') for u in fake.urls), str(fake.urls))
check('one_host_two_paths', len(fake.urls) == 2, str(fake.urls))
check('failure_cached', len(E._NLE_FAILED) >= 1,
      str(len(E._NLE_FAILED)))
item = E._NLE_FAILED[0]
check('cache_tuple_shape', len(item) == 6 and item[0] == '777',
      repr(item))

# retry drain: worker pops the batch and re-invokes (mock again)
fake2 = FakeClient()
E.client = fake2
try:
    batch = list(E._NLE_FAILED)
    E._NLE_FAILED.clear()
    for t in batch:
        asyncio.run(E.network_log_event(t[0], t[1], t[2], region=t[3],
                                        force=True, event_type=t[4],
                                        payload=t[5]))
finally:
    E.client = orig_client
check('retry_reposts', len(fake2.urls) >= 1, str(fake2.urls))
check('retry_recaches_on_fail', len(E._NLE_FAILED) >= 1)

# cache bound
E._NLE_FAILED.clear()
for i in range(E._NLE_FAILED_MAX + 50):
    E._nle_cache_failure(str(i), 'u', 'j', 'NA', None, b'{}')
check('cache_bounded', len(E._NLE_FAILED) == E._NLE_FAILED_MAX,
      len(E._NLE_FAILED))

# --- 5. wiring presence (source-level, offline) -------------------
src = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'br_engine.py')).read()
check('prelogin_hook_uid_pass',
      'SendBeforeLoginEventLog' in src and 'MajorLogin withheld' in src)
check('prelogin_hook_token_path',
      '[LOGIN-GUARD] token-path' in src and 'MajorLogin withheld' in src)
check('protocol_stats_hook',
      "'evt': 'protocol_stats'" in src)
check('worker_drains_cache',
      'SendCachedLogs' in src and '_retry_batch' in src)

E._NLE_FAILED.clear()
E._NLE_LOGGED.clear()
print('\n%d passed, %d failed' % (passed, failed))
sys.exit(1 if failed else 0)
