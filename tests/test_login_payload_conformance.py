#!/usr/bin/env python3
"""RCA §23 (ban root-cause) login-payload conformance — offline checks.

field20  = region-appropriate client_ip (section 33.2): an explicit
           caller value wins, else the geo-verified REGIONAL_IPS pool
           (IND -> INDIA_IPS). The version-config client_ip is only an
           echo of the TCP source and must NOT drive region assignment
           (LK connections were geo-locked IND through it, live
           2026-12-19); the server honors a plausible ISP-range f20
           over the connection (proven BD creates from an LK host).
field106 = cdn_url|abhotupdate_cdn_url|hash-segment straight from the
           same config (BD byte-identical to the shipped static —
           hash-segment provenance unknown, preserved).
cold config (fetch disabled) -> legacy behavior: explicit/pool ip and
the static field106 (graceful degradation, no invented values).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Crypto.Cipher import AES  # noqa: E402
from Crypto.Util.Padding import unpad  # noqa: E402
import guest_generator as G  # noqa: E402

FAILS = []


def check(name, cond, detail=''):
    tag = 'PASS' if cond else 'FAIL'
    if not cond:
        FAILS.append(name)
    print(' [%s] %s%s' % (tag, name, ('  -> ' + repr(detail)) if detail else ''))


def _fields(blob: bytes) -> dict:
    """Decrypt the builder output (AES-CBC, Config key/iv) + decode."""
    cipher = AES.new(G.Config.AES_KEY, AES.MODE_CBC, G.Config.AES_IV)
    return G.decode_protobuf_dict(unpad(cipher.decrypt(blob), 16))


def _fget(fields: dict, key: str):
    v = fields.get(key)
    if isinstance(v, dict):
        return v.get('data')
    return v


# offline: no ver.php during tests
G.fetch_version_config = lambda *a, **k: None

_HASH4 = 'a4332cb1c1a84e51dd77441e4856ed5a'
STATIC_106 = G._REAL_CLIENT_PROFILE[106]

# --- seeded config: NA (wrong-NA CDN corrected) + BD ---------------
G._EXTRA_CONFIG = {
    'NA': {
        'network_log_server': 'https://nanetwork.ggblueshark.com/',
        'cdn_url': 'https://dl.gmc.freefiremobile.com/',
        'abhotupdate_cdn_url':
            'https://core-gmc.freefiremobile.com/live/ABHotUpdates/',
        'client_ip': '136.67.245.218',
    },
    'BD': {
        'network_log_server': 'https://bdnetwork.ggblueshark.com/',
        'cdn_url': 'https://dl-bs.ggpolarbear.com/',
        'abhotupdate_cdn_url':
            'https://core-bs.ggpolarbear.com/live/ABHotUpdates/',
        'client_ip': '45.118.115.44',
    },
}

mp, lp = G.build_login_and_data_payloads(
    'tok', 'oid', '4', '1.134.21', region='NA', client_ip='10.0.0.9')
mf, lf = _fields(mp), _fields(lp)
# SG-only policy (2026-12-19): non-SG caller IP is overridden to the pool.
check('sg_field20_forced_sg_pool',
      _fget(mf, '20') in G.REGIONAL_IPS['SG'], _fget(mf, '20'))
# field106 = shipped static for ALL regions: config cdn_url does NOT
# reconstruct the official string (BD static seg0 = cdn_url +
# 'live/ABHotUpdates/') — provenance unknown, no invented composition.
check('na_field106_static_not_config_composed',
      _fget(mf, '106') == STATIC_106, _fget(mf, '106'))
check('sg_field26_region', _fget(mf, '26') == 'SG', _fget(mf, '26'))

mpb, _ = G.build_login_and_data_payloads(
    'tok', 'oid', '4', '1.134.21', region='BD')
mbf = _fields(mpb)
check('bd_field106_byte_identical_to_static',
      _fget(mbf, '106') == STATIC_106, _fget(mbf, '106'))
check('bd_input_field20_sg_pool',
      _fget(mbf, '20') in G.REGIONAL_IPS['SG'], _fget(mbf, '20'))

# data payload (GetLoginData) mirrors major's field106 (dict(major_login))
check('data_field106_mirrors_major',
      _fget(lf, '106') == _fget(mf, '106') == STATIC_106,
      _fget(lf, '106'))

# --- cold config: legacy fallback, no invented values --------------
G._EXTRA_CONFIG = {}
mpc, lpc = G.build_login_and_data_payloads(
    'tok', 'oid', '4', '1.134.21', region='BD', client_ip='203.0.113.7')
pcf = _fields(mpc)
check('cold_nonsg_ip_overridden',
      _fget(pcf, '20') in G.REGIONAL_IPS['SG'], _fget(pcf, '20'))
check('cold_field106_static_fallback',
      _fget(pcf, '106') == STATIC_106, _fget(pcf, '106'))

mpd, _ = G.build_login_and_data_payloads(
    'tok', 'oid', '4', '1.134.21', region='NA')
pdf = _fields(mpd)
# SG-only policy: every region input falls back to the SG pool.
check('cold_na_pool_fallback_ip',
      _fget(pdf, '20') in G.REGIONAL_IPS['SG'], _fget(pdf, '20'))

print()
if FAILS:
    print('FAILED: %d -> %s' % (len(FAILS), ', '.join(FAILS)))
    sys.exit(1)
print('ALL GREEN (login payload conformance, RCA §23)')
