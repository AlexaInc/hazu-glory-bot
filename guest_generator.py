# -*- coding: utf-8 -*-
"""
JXE BR RANK GLORY — Non-Active & Fast Guest Account Generator
Integrated from Guest Generator reference for JXE Web System.
Default: 4 accounts, JXE prefix, Non-Active mode.
"""

import base64
import hmac
import hashlib
import re
import requests
import string
import random
import json
import time
import os
import sys
import uuid
import threading
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Optional, List, Any, Tuple
from urllib.parse import quote

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
import urllib3
import socket

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
try:
    import urllib3.util.connection as _u3_conn
    _u3_conn.allowed_gai_family = lambda: socket.AF_INET
except Exception:
    pass

# ==================== CONFIG ====================
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_FILE = os.path.join(CURRENT_DIR, "accounts.json")


class Config:
    ACCOUNTS_FILE = ACCOUNTS_FILE
    API_HEX_KEY = "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3"
    API_SECRET_KEY = "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3"

    AES_KEY = bytes([89, 103, 38, 116, 99, 37, 68, 69, 117, 104, 54, 37, 90, 99, 94, 56])
    AES_IV = bytes([54, 111, 121, 90, 68, 114, 50, 50, 69, 51, 121, 99, 104, 106, 77, 37])

    CLIENT_SECRET = "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3"
    APP_ID = 100067
    RELEASE_VER = "OB56"
    GAME_VERSION = "1.135.1"
    GAME_VERSION_CODE = "2019121489"
    GA_SV = "1794926872"
    UNITY_VERSION = "2018.4.12f1"

    URL_GUEST_REGISTER = "https://100067.connect.garena.com/api/v2/oauth/guest:register"
    URL_TOKEN_GRANT = "https://100067.connect.garena.com/api/v2/oauth/guest/token:grant"
    URL_MAJOR_LOGIN = "https://loginbp.ppmainecoonghj.com/MajorLogin"
    URL_MAJOR_REGISTER = "https://loginbp.ppmainecoonghj.com/MajorRegister"
    URL_NEWBIE_CHOICE = "https://loginbp.ppmainecoonghj.com/ChooseNewbieChoice"
    URL_GETLOGIN_IND = "https://clientbp.freefireind.in/GetLoginData"

    REGION_LANG = {
        "BD": "bn", "IND": "hi", "PK": "ur", "SG": "en", "ID": "id",
        "ME": "ar", "CIS": "ru", "TH": "th", "EU": "en", "US": "en",
        "SAC": "es", "LK": "en", "VN": "vi", "BR": "pt", "NA": "en"
    }

    BRAND = "STR"
    PASSWORD_PREFIX = "STR"
    # Game-account name prefix (visible nickname). Product default HZU;
    # override with HAZU_NICK_PREFIX (e.g. arenaai for test runs).
    NICK_PREFIX = os.environ.get("HAZU_NICK_PREFIX") or "HZU"


# Regional IP pools for authentic MajorLogin registration
REGIONAL_IPS = {
    "BD": ["103.145.210.140", "103.191.178.178", "103.191.179.228", "103.205.180.12", "103.108.144.50"],
    "IND": ["103.212.144.10", "49.36.128.45", "106.51.72.18", "117.211.89.20"],
    "ME": ["178.130.120.15", "82.167.12.33", "212.100.220.14"],
    # Geo-verified SG exits (ip-api 2026-12-12): M1, Singtel, Alibaba SG,
    # DigitalOcean SG, Tencent SG. Old list mixed in AU/MY/VPN entries and
    # every SG create attempt fell back to the connection-IP region (NA).
    "SG": ["118.189.15.22", "128.106.221.10", "8.219.97.248", "128.199.202.122", "43.156.236.238"],
    "ID": ["103.10.66.12", "180.252.88.19", "114.124.200.55"],
    "PK": ["110.37.224.15", "182.185.120.25"],
}

REGIONAL_AREAS = {
    "BD": [("Dhaka", "A"), ("Chittagong", "B"), ("Rajshahi", "C"), ("Sylhet", "E"), ("Khulna", "D")],
    "IND": [("Mumbai", "A"), ("Delhi", "B"), ("Bangalore", "C"), ("Kolkata", "D")],
    "ME": [("Riyadh", "A"), ("Dubai", "B"), ("Jeddah", "C"), ("Cairo", "D")],
    "SG": [("Singapore", "A"), ("Jurong East", "B"), ("Tampines", "C")],
    "ID": [("Jakarta", "A"), ("Surabaya", "B"), ("Bandung", "C")],
    "PK": [("Karachi", "A"), ("Lahore", "B"), ("Islamabad", "C")],
}

DEVICES = [
    ("Asus ASUS_AI2501_B", "Android OS 12 / API-31 (SP1A.210812.016.C2)", "Adreno (TM) 640", "OpenGL ES 3.2"),
    ("Redmi Note 12 Pro", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 618", "OpenGL ES 3.2"),
    ("Samsung SM-M135F", "Android OS 13 / API-33 (TP1A.220624.014)", "Mali-G68", "OpenGL ES 3.2"),
    ("Realme RMX3630", "Android OS 12 / API-31 (SP1A.210812.016)", "Adreno (TM) 610", "OpenGL ES 3.2"),
    ("Vivo V2149", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 642L", "OpenGL ES 3.2"),
    ("OnePlus CPH2411", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 730", "OpenGL ES 3.2"),
    ("Poco M4 Pro 5G", "Android OS 12 / API-31 (SP1A.210812.016)", "Mali-G57 MC2", "OpenGL ES 3.2"),
    # Root-cause expansion (2026-12-15): every account used to draw from only
    # the7 tuples above — 37 accounts in a day meant each hardware fingerprint
    # repeated ~5x, a mass-creation cluster that travels in the PAYLOAD (which
    # is why IP/region/VPN/commit changes could not escape the ban fuse).
    # Entries stay internally coherent (model <-> SoC GPU), using only the OS
    # build strings already accepted by production logins.
    ("Samsung SM-A546E", "Android OS 14 / API-34 (UP1A.231005.007)", "Mali-G68 MC4", "OpenGL ES 3.2"),
    ("Samsung SM-S918B", "Android OS 14 / API-34 (UP1A.231005.007)", "Adreno (TM) 740", "OpenGL ES 3.2"),
    ("Samsung SM-G998B", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 660", "OpenGL ES 3.2"),
    ("Samsung SM-A155F", "Android OS 14 / API-34 (UP1A.231005.007)", "Mali-G57", "OpenGL ES 3.2"),
    ("Samsung SM-E135F", "Android OS 13 / API-33 (TP1A.220624.014)", "Mali-G52", "OpenGL ES 3.2"),
    ("Xiaomi 2201122G", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 730", "OpenGL ES 3.2"),
    ("Redmi Note 11", "Android OS 12 / API-31 (SP1A.210812.016)", "Adreno (TM) 619", "OpenGL ES 3.2"),
    ("Redmi Note 10 Pro", "Android OS 12 / API-31 (SP1A.210812.016)", "Adreno (TM) 642", "OpenGL ES 3.2"),
    ("Poco X4 Pro 5G", "Android OS 12 / API-31 (SP1A.210812.016)", "Adreno (TM) 642L", "OpenGL ES 3.2"),
    ("Poco M2102J20SG", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 660", "OpenGL ES 3.2"),
    ("OnePlus LE2123", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 660", "OpenGL ES 3.2"),
    ("Realme RMX3700", "Android OS 13 / API-33 (TP1A.220624.014)", "Mali-G710 MC10", "OpenGL ES 3.2"),
    ("Realme RMX3560", "Android OS 12 / API-31 (SP1A.210812.016)", "Mali-G76 MC4", "OpenGL ES 3.2"),
    ("Oppo CPH2381", "Android OS 12 / API-31 (SP1A.210812.016)", "Adreno (TM) 619", "OpenGL ES 3.2"),
    ("Oppo CPH2451", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 740", "OpenGL ES 3.2"),
    ("Vivo V2203", "Android OS 12 / API-31 (SP1A.210812.016)", "Mali-G710 MC10", "OpenGL ES 3.2"),
    ("Vivo V2027", "Android OS 12 / API-31 (SP1A.210812.016)", "Adreno (TM) 612", "OpenGL ES 3.2"),
    ("Infinix X670", "Android OS 12 / API-31 (SP1A.210812.016)", "Mali-G52 MC2", "OpenGL ES 3.2"),
    ("Tecno LG7n", "Android OS 12 / API-31 (SP1A.210812.016)", "Mali-G52 MC2", "OpenGL ES 3.2"),
    ("Samsung SM-A346E", "Android OS 14 / API-34 (UP1A.231005.007)", "Mali-G610 MC1", "OpenGL ES 3.2"),
    ("Redmi Note 12", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 619", "OpenGL ES 3.2"),
    ("Poco X5 Pro 5G", "Android OS 13 / API-33 (TP1A.220624.014)", "Adreno (TM) 642L", "OpenGL ES 3.2"),
    ("Realme RMX3363", "Android OS 12 / API-31 (SP1A.210812.016)", "Mali-G52 MC2", "OpenGL ES 3.2"),
    ("OnePlus CPH2415", "Android OS 14 / API-34 (UP1A.231005.007)", "Adreno (TM) 730", "OpenGL ES 3.2"),
    ("Vivo V2309", "Android OS 14 / API-34 (UP1A.231005.007)", "Adreno (TM) 730", "OpenGL ES 3.2"),
    ("Samsung SM-A225F", "Android OS 13 / API-33 (TP1A.220624.014)", "Mali-G52 MC2", "OpenGL ES 3.2"),
    ("Redmi12C", "Android OS 13 / API-33 (TP1A.220624.014)", "Mali-G52 MC2", "OpenGL ES 3.2"),
    ("Oppo CPH2367", "Android OS 13 / API-33 (TP1A.220624.014)", "Mali-G57 MC2", "OpenGL ES 3.2"),
]


# Current official APK identity (fresh XAPK 2026-12-16: version_name=1.135.1,
# version_code=2019121489 — OB56 Winterlands). The MSDK UA's fifth slot is ALWAYS
# "app <versionName> <versionCode>" of the INSTALLED package (decompiled
# com.beetalk.sdk.networking.t.c() -> helper.t.A()/z()); the old hardcoded
# "app 1.134.21" was the hot-update remote_version, a versionName no real
# client can ever send. Refresh both values when the XAPK is updated.
OFFICIAL_VERSION_NAME = "1.135.1"
OFFICIAL_VERSION_CODE = "2019121489"


def build_register_ua(dev_tuple, lang: str = "bn", region: str = "BD") -> str:
    """GarenaMSDK User-Agent for the guest-register/token-grant calls, shaped
    exactly like the official client's builder (decompiled from the Dec-15
    XAPK, com.beetalk.sdk.networking.t.c()):

        GarenaMSDK/4.0.44(<MODEL> ;Android <RELEASE>;<dev-lang>;<DEV-COUNTRY>;
                          app <versionName> <versionCode>;<extraUserAgent>;)

    - slot1: Build.MODEL — the official phone path appends a trailing space
      (suffix is "" for phones, "tablet" when no radio);
    - slot3/4: DEVICE locale language/country — for a BD-claiming device that
      is bn;BD (what a real BD phone reports);
    - slot5: package versionName/versionCode (see OFFICIAL_VERSION_* above);
    - slot6: extraUserAgent list, empty by default on official clients.
    Built from the SAME device tuple the account's payloads claim so the
    register UA and login payload can never disagree about the hardware."""
    model, os_str = dev_tuple[0], dev_tuple[1]
    android_ver = os_str.split(" /")[0].replace("Android OS ", "").strip()
    return (f"GarenaMSDK/4.0.44({model} ;Android {android_ver};{lang};{region};"
            f"app {OFFICIAL_VERSION_NAME} {OFFICIAL_VERSION_CODE};)")

USER_AGENTS = [
    "GarenaMSDK/4.0.44(Redmi Note 12 Pro;Android 13;bn;BD;app 1.135.1 2019121489;)",
    "GarenaMSDK/4.0.44(Samsung SM-M135F;Android 13;bn;BD;app 1.135.1 2019121489;)",
    "GarenaMSDK/4.0.44(Realme RMX3630;Android 12;bn;BD;app 1.135.1 2019121489;)",
    "GarenaMSDK/4.0.44(Vivo V2149;Android 13;en;BD;app 1.135.1 2019121489;)",
    "GarenaMSDK/4.0.44(OnePlus CPH2411;Android 13;en;BD;app 1.135.1 2019121489;)",
]

# ============ PLAYER ENVIRONMENT PROFILES (mirrors br_engine.PLAYER_ENVS) ============
# The launch env (mobile / tablet / emulator) has to be applied at *registration*
# time, not only at br_engine re-login: the JWT issued by MajorLogin during account
# generation is the one the server remembers, and create_four_accounts pre-seeds the
# token cache with it. If the profile is only applied later, the account stays
# classified as whatever device was used to register it (this was Bug B).
EMULATOR_PROFILE = {
    'brand': 'Google',
    'model': 'Google sdk_gphone64_x86_64',
    'gpu_renderer': 'Android Emulator OpenGL ES Translator (Google SwiftShader)',
    'gpu_version': 'OpenGL ES 3.0 (4.5.0)',
    'system_software': 'Android OS 12 / API-31 (SP1A.210812.016)',
    'processor_details': 'AMD Ryzen 5 5600X 6-Core Processor | 3700 | 12',
    # Screen is re-pinned to 1666x750 at login-build time (server check, see
    # build_login_and_data_payloads); kept coherent here for readability.
    'screen_width': 1666, 'screen_height': 750, 'screen_dpi': '400', 'memory': 8192,
}
TABLET_PROFILE = {
    'brand': 'Samsung', 'model': 'Samsung SM-X700',
    'gpu_renderer': 'Adreno (TM) 730', 'gpu_version': 'OpenGL ES 3.2',
    'system_software': 'Android OS 14 / API-34 (UP1A.231005.007)',
    'processor_details': 'ARM64 FP ASIMD AES | 2800 | 8',
    'screen_width': 1666, 'screen_height': 750, 'screen_dpi': '320', 'memory': 8192,
}
PLAYER_ENVS = {'emulator': EMULATOR_PROFILE, 'tablet': TABLET_PROFILE, 'mobile': None}
DEFAULT_ENV = 'mobile'

FIELD_22 = bytes.fromhex(
    "47475245010101006d020000b260ee08e1f86b4c57f9c70f86bba26ed5d1436bcf52e142db3249d905eded757764991ca31a8373cdd26eab"
    "91b80f3f1f6f262f4f10b895d7b6937ddba30a27197453890e9da49373f736c679b8254e2f8e1623e91084a5fdd5374fe478ff99e010834553fddeb"
    "0bec4018d142e49df9bb236675b67e852f92a43586f7a7d4d0d7a197a1d4da32714dab4d069ad53214e2c33b3877420a12459738c4c619cbd815fa8"
    "78bbd104776bb3e1ac7818d5397b04a666ac57f682763ff2df31bc2f846ddc7904f3dce1bda0c4b01f9698e9166f98c84f92640abe3f6317834a42e"
    "5c12573b46842c1a6ea8fe6ca9c006dca48a2087e1f983dfb5692771e4a0b15b337ad669b1d08b40862b176bace5331b49a767375b1a8469012aa70"
    "a67b55fe71b72478201d0b3ac7269c064c960361e92ee7ba8a42cc6b582bf9b965fb388fa9172ad44c4b073ac23c02080a6bcd106b691ffdf4c7cf7"
    "1e42f2063fcf196e9bddc5e85be1fe5048eb1b31b460efbb46d76195eef9904c4cba326f2e17ff51fec17dd965aa06dadd4ab07d6966e4a7c38e8af"
    "d66dfde56c872bb87516a8f7313c797e4d80e5ad4a5f7afad95c1e0449254adae052e71a3fb98399f93ab30848e0d23252dd45e6fd41bc5fa7303df"
    "b846a8fd713a0032a0b0ae96dfba1bbe41d20abd8099e2cb7fccc329d25bd153029139ef05d090a5093ea557693c0a8d491395b8a23ca844b3887dd"
    "5dfc29ac06f4b9be87883a793211b973465e2644c4f5de02b8ab01571401203fc2740423826858cc6da0194c195d27aac4ec4b9d23d506c1501d064"
    "40aca3fc180926d75d4a004d3dff21eb4ea1e8c86e6c9627248eff953e1d192d5c8efc006a7e512388ef2ebdb72ee3ad42d719f28e8f994e12ebf4c"
    "79f2ffe3abd7408ccd2236a7b89b2606247a732c10c4"
)
KEYSTREAM = bytes([0x30,0x30,0x30,0x32,0x30,0x31,0x37,0x30,0x30,0x30,0x30,0x30,0x32,0x30,0x31,0x37,0x30,0x30,0x30,0x30,0x30,0x32,0x30,0x31,0x37,0x30,0x30,0x30,0x30,0x30,0x32,0x30])

_VERSION_CONFIG_CACHE: Dict[str, Tuple[str, str, str, str, str]] = {}
_VERCFG_SIGN_CACHE: Dict[str, str] = {"IND": "1.763c4ba554933976", "BD": "1.ca0297f5195a4bdf"}
DEFAULT_VERCFG_SIGN = "1.ca0297f5195a4bdf"

# Wire ReleaseVersion pin for loginbp/clientbp HTTP endpoints.
# The version config's latest_release_version (OB56) remains the CLAIM
# value for payloads/jwt, but the ReleaseVersion REQUEST HEADER must
# stay on the proven-live OB55 route: the OB56 route answers 500
# pre-content on loginbp and 401 'signature is invalid' on clientbp
# for every request we send (verified 2026-12-16/17 — OB56_REVERSAL_
# NOTES.md §30). Every login-family caller pins this constant.
WIRE_RELEASE_VERSION = "OB55"


def _origin_down_hint(resp) -> str:
    """Classify the auth-cluster outage page.

    loginbp/clientbp front the same origin pool: when it has no healthy
    backend both hostnames answer 503 with an Apache
    'No server is available to handle this request' page (observed
    2026-12-18, both direct and WARP egress — Garena-side, not
    client-fixable). Tag it so failures are never mistaken for a
    payload/route problem.
    """
    try:
        if (getattr(resp, "status_code", 0) == 503
                and b"No server is available"
                in (getattr(resp, "content", b"") or b"")):
            return (" [Garena auth origin down: no backend — "
                    "retry after recovery]")
    except Exception:
        pass
    return ""


def _ob56_route_hint(resp) -> str:
    """Classify OB56-route gate/app responses (mapped 2026-12-18, §32).

    The OB56 route is alive behind the gateway: a digit-only X-GA-SV
    (unix timestamp) is rejected pre-content by the gate (500 + 64B MAC
    envelope); any non-digit X-GA-SV reaches the app, which answers
    `400 SignError1` for every public config value — the valid sign is
    derived/protected official-client material, not a config constant.
    """
    try:
        code = getattr(resp, "status_code", 0)
        content = getattr(resp, "content", b"") or b""
        if code == 400 and b"SignError1" in content:
            return (" [OB56 sign validation: X-GA-SV rejected — "
                    "official-client sign required; not derivable "
                    "from public config]")
        if code == 500 and len(content) == 65:
            return (" [OB56 gate: numeric X-GA-SV rejected — "
                    "non-digit sign required]")
    except Exception:
        pass
    return ""


_REG_LOCK = threading.Lock()
_LAST_REG_AT = 0.0
_REG_MIN_GAP = 1.6
_REG_COOLDOWN_UNTIL = 0.0


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def encode_varint(n: int) -> bytes:
    if n < 0:
        return b""
    res = bytearray()
    while True:
        towrite = n & 0x7F
        n >>= 7
        if n:
            res.append(towrite | 0x80)
        else:
            res.append(towrite)
            break
    return bytes(res)


def decode_varint(data: bytes, offset: int) -> Tuple[Optional[int], int]:
    result = 0
    shift = 0
    while offset < len(data):
        b = data[offset]
        offset += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, offset
        shift += 7
        if shift > 64:
            return None, offset
    return None, offset


def decode_protobuf_dict(data: bytes) -> dict:
    result: Dict[str, Any] = {}
    offset = 0
    while offset < len(data):
        tag, offset = decode_varint(data, offset)
        if tag is None:
            break
        wire_type = tag & 0x07
        field_num = str(tag >> 3)
        if wire_type == 0:
            val, offset = decode_varint(data, offset)
            result[field_num] = {"type": "int", "data": val}
        elif wire_type == 2:
            length, offset = decode_varint(data, offset)
            if length is None or offset + length > len(data):
                break
            val_bytes = data[offset:offset + length]
            offset += length
            try:
                result[field_num] = {"type": "str", "data": val_bytes.decode("utf-8")}
            except Exception:
                result[field_num] = {"type": "bytes", "data": val_bytes}
        elif wire_type == 1:
            if offset + 8 > len(data):
                break
            offset += 8
        elif wire_type == 5:
            if offset + 4 > len(data):
                break
            offset += 4
        else:
            break
    return result


def _decode_jwt_claims(jwt_token: str) -> dict:
    """Decode the payload of a Free Fire login JWT (no signature check).

    The claims carry the authoritative game ``account_id`` and the region the
    server noted the account into (``note_region`` / ``lock_region``).
    """
    try:
        part = str(jwt_token).split(".")[1]
        part += "=" * (-len(part) % 4)
        import base64
        return json.loads(base64.urlsafe_b64decode(part))
    except Exception:
        return {}


def create_proto(fields: Dict[Any, Any]) -> bytes:
    buf = bytearray()
    for fn in sorted(int(k) for k in fields.keys()):
        value = fields[fn] if fn in fields else fields.get(str(fn))
        if value is None:
            continue
        if isinstance(value, bool):
            buf.extend(encode_varint((fn << 3) | 0))
            buf.extend(encode_varint(int(value)))
        elif isinstance(value, int):
            buf.extend(encode_varint((fn << 3) | 0))
            buf.extend(encode_varint(value))
        elif isinstance(value, str):
            enc = value.encode("utf-8")
            buf.extend(encode_varint((fn << 3) | 2))
            buf.extend(encode_varint(len(enc)))
            buf.extend(enc)
        elif isinstance(value, (bytes, bytearray)):
            buf.extend(encode_varint((fn << 3) | 2))
            buf.extend(encode_varint(len(value)))
            buf.extend(value)
        elif isinstance(value, dict):
            sub = create_proto(value)
            buf.extend(encode_varint((fn << 3) | 2))
            buf.extend(encode_varint(len(sub)))
            buf.extend(sub)
    return bytes(buf)

_FIELD_102_BYTES = create_proto({8: 3602980918476556118})
DEVICES_FILE = os.path.join(CURRENT_DIR, "devices.json")
_FILE_LOCK = threading.Lock()

def _save_device_entry(uid_key: str, device_id: str, client_ip: str,
                       dev_tuple: Optional[Tuple[str, str, str, str]] = None,
                       env: str = DEFAULT_ENV,
                       profile: Optional[Dict[str, Any]] = None) -> None:
    """Persist the device fingerprint an account was registered with.

    `profile` (emulator/tablet launch env) wins over `dev_tuple` so devices.json
    records the SAME device the login payloads claimed — before this, an
    "emulator" squad still wrote a random phone from DEVICES into devices.json.
    """
    env = str(env or DEFAULT_ENV).lower()
    if isinstance(profile, dict) and profile.get("model"):
        model = str(profile["model"])
        sys_sw = str(profile.get("system_software") or "")
        gpu_r = str(profile.get("gpu_renderer") or "")
        gpu_v = str(profile.get("gpu_version") or "")
        brand = str(profile.get("brand") or "").split()[0] if profile.get("brand") else model.split()[0]
    else:
        model, sys_sw, gpu_r, gpu_v = dev_tuple or random.choice(DEVICES)
        brand = model.split()[0] if model else "Xiaomi"
        env = "mobile"   # no full profile -> the entry is a plain phone fingerprint
    entry = {
        "unique_device_id": device_id,
        "client_ip": client_ip,
        "brand": brand,
        "model": model,
        "gpu_renderer": gpu_r,
        "gpu_version": gpu_v,
        "system_software": sys_sw,
        "env": env,
    }
    if isinstance(profile, dict):
        for k in ("processor_details", "screen_width", "screen_height", "screen_dpi", "memory",
                  "screen_authoritative"):
            if profile.get(k) is not None:
                entry[k] = profile[k]
        entry["emu"] = env == "emulator"
    with _FILE_LOCK:
        try:
            devs = {}
            if os.path.exists(DEVICES_FILE):
                try:
                    with open(DEVICES_FILE, "r", encoding="utf-8") as f:
                        d = json.load(f)
                        if isinstance(d, dict):
                            devs = d
                except Exception:
                    # empty/corrupt devices.json must not wedge saving forever
                    devs = {}
            devs[str(uid_key)] = entry
            tmp = DEVICES_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(devs, f, indent=2)
            os.replace(tmp, DEVICES_FILE)
        except Exception:
            pass


def generate_random_name(prefix: str = "HZU") -> str:
    clean_pfx = (prefix or "").strip().rstrip("_")
    chars = string.ascii_uppercase + string.digits
    if not clean_pfx:
        # Empty prefix = natural-looking name. A fixed prefix repeated across
        # a day's accounts (37x HZU_* on2026-12-14) is a mass-creation marker
        # that travels in the payload regardless of source IP/region.
        words = ("shadow", "blaze", "frost", "titan", "nova", "raven",
                 "storm", "viper", "ember", "falcon", "onyx", "zephyr",
                 "comet", "drift", "onyx", "pixel")
        return f"{random.choice(words)}{random.randint(10, 99)}"
    suffix = "".join(random.choices(chars, k=5))
    return f"{clean_pfx}_{suffix}"


def generate_password() -> str:
    # Human-plausible password. The previous format (sha256 hex,64 uppercase
    # chars) was a uniform machine marker shared by every account created.
    return "".join(random.choices(string.ascii_letters + string.digits, k=12))


# Side-channel for config fields the5-tuple return doesn't carry —
# network_log_server (the per-region data-upload host) is read from
# here by br_engine.network_log_event.
_EXTRA_CONFIG: Dict[str, Dict[str, Any]] = {}


def fetch_version_config(region: str = "BD", session: Optional[requests.Session] = None) -> Tuple[str, str, str, str, str]:
    reg = region.upper()
    if reg in _VERSION_CONFIG_CACHE:
        return _VERSION_CONFIG_CACHE[reg]

    # The `version=` we ask as determines the remote_version the server
    # echoes back, and that value becomes client_version in MajorLogin/
    # MajorRegister payloads. Asking as the retired 1.134.1 line after the
    # server rolled back to 1.132.x yields clients the server no longer
    # accepts (MajorLogin -> account_not_found since 2026-12-15 ~07:52).
    # Always claim the real current APK version (OFFICIAL_VERSION_NAME).
    app_version = "2.133.1" if reg == "IND" else OFFICIAL_VERSION_NAME
    s = session or requests.Session()
    _ps_pkg = "com.dts.freefiremax" if reg == "IND" else "com.dts.freefireth"
    try:
        ps = s.get(f"https://play.google.com/store/apps/details?id={_ps_pkg}&hl=en&gl=US",
                   headers={"User-Agent": "Mozilla/5.0"}, timeout=3, verify=False)
        if ps.status_code == 200:
            matches = re.findall(r'\[\[\["(\d+\.\d+\.\d+)"\]\]', ps.text)
            if matches:
                best = max(matches, key=lambda v: tuple(int(x) for x in v.split(".")))
                if tuple(int(x) for x in best.split(".")) >= (1, 132, 1):
                    app_version = best
    except Exception:
        pass
    lang = Config.REGION_LANG.get(reg, "en")
    url = (
        f"https://version.ggwhitehawk.com/live/ver.php?version={app_version}"
        f"&lang={lang}&device=android&channel=android&appstore=googleplay"
        f"&region={reg}&whitelist_version=1.3.0&whitelist_sp_version=1.0.0"
    )
    res = ("OB56", "1.135.4", "https://loginbp.ppmainecoonghj.com/", "https://ffmconnect.ppmainecoonghj.com", app_version)
    try:
        r = s.get(url, timeout=5, verify=False)
        if r.status_code == 200:
            j = r.json()
            server_url = j.get("server_url") or "https://loginbp.ppmainecoonghj.com/"
            remote_version = j.get("remote_version") or "1.135.4"
            latest_release = j.get("latest_release_version") or "OB56"
            gops = [u.strip() for u in j.get("gop_url", "").split(";") if u.strip()]
            gop_1 = gops[0] if gops else "https://ffmconnect.ppmainecoonghj.com"
            if j.get("vercfg_sign"):
                _VERCFG_SIGN_CACHE[reg] = str(j["vercfg_sign"])
            try:
                # cdn/client_ip captured for MajorLogin field-106/field-20:
                # the official client configures its CDN triple from this
                # same version config, and reports the client_ip the config
                # edge observed (ban-RCA §23 — static BD CDN + fabricated
                # pool IP for every region was a confirmed deviation).
                _EXTRA_CONFIG[reg] = {
                    "network_log_server": str(j.get("network_log_server") or ""),
                    "web_log_server": str(j.get("web_log_server") or ""),
                    "cdn_url": str(j.get("cdn_url") or ""),
                    "abhotupdate_cdn_url": str(j.get("abhotupdate_cdn_url") or ""),
                    "client_ip": str(j.get("client_ip") or ""),
                }
            except Exception:
                pass
            res = (latest_release, remote_version, server_url, gop_1, app_version)
    except Exception:
        pass

    _VERSION_CONFIG_CACHE[reg] = res
    return res


_REAL_CLIENT_PROFILE = {
    8:  "Android OS 10 / API-29 (QQ3A.200805.001/135998ea76)",
    9:  "Handheld",
    12: 1666,
    13: 750,
    14: "400",
    15: "ARM64 FP ASIMD AES | 2304 | 8",
    16: 5602,
    17: "Adreno (TM) 618",
    18: "OpenGL ES 3.2 V@415.0 (GIT@29668c6, I386ada412e, 1599643163) (Date:09/09/20)",
    24: "Handheld",
    25: "Xiaomi POCO X3",
    57: "7428b253defc164018c604a1ebbfebdf",
    60: 107339,
    61: 98183,
    62: 2477,
    63: 673,
    64: 98311,
    65: 107339,
    66: 98311,
    67: 107339,
    74: "/data/app/com.dts.freefireth-cXks8_q21Wm61sLpm1Mwkw==/lib/arm64",
    77: "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/com.dts.freefireth-cXks8_q21Wm61sLpm1Mwkw==/base.apk",
    90: "Mymensingh",
    91: "H",
    94: "KqsHTwUcsotzm7T5wpHoa7zprR/0nb96MPMDflVhet3xaqMVtM9nR8cyff0bn0DL/AqN+M57YFwW+60+kUocBgoAwICMqslgRX9NHghmHqoVcF9O",
    96: '{"cur_rate":[50,30,60,90,120],"support_etc2":false}',
    104: 25589,
    105: 1,
    106: "https://dl-bs.ggpolarbear.com/live/ABHotUpdates/|https://core-bs.ggpolarbear.com/live/ABHotUpdates/|a4332cb1c1a84e51dd77441e4856ed5a",
    107: DEFAULT_VERCFG_SIGN,
}

def build_login_and_data_payloads(
    access_token: str, open_id: str, platform: Any, game_version: str,
    lang_code: str = "en", region: str = "BD", client_ip: Optional[str] = None,
    device_id: Optional[str] = None, device_profile: Optional[Dict[str, Any]] = None
) -> Tuple[bytes, bytes]:
    device_id = device_id or f"Google|{uuid.uuid4()}"
    plat_str = str(platform)
    plat_int = int(platform) if str(platform).isdigit() else 4
    now_str_val = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    reg_upper = region.upper()
    # Official-conformant source first: the client_ip the version-config
    # edge observed for this connection (what the real client reports —
    # ver.php returns it per request). This WINS over any caller-supplied
    # value: callers historically passed fabricated regional/device pool
    # IPs (RCA §23 deviation — claimed IP ≠ TCP source). Pool remains
    # only as legacy fallback when config is cold.
    cfg_ip = str((_EXTRA_CONFIG.get(reg_upper) or {}).get("client_ip") or "")
    if not cfg_ip:
        # cold config: one bounded benign GET (same endpoint the login
        # flow already uses) so the official source is attempted first
        try:
            fetch_version_config(reg_upper)
        except Exception:
            pass
        cfg_ip = str((_EXTRA_CONFIG.get(reg_upper) or {}).get("client_ip") or "")
    if cfg_ip:
        client_ip = cfg_ip
    elif not client_ip or client_ip == "direct":
        ip_pool = REGIONAL_IPS.get(reg_upper, REGIONAL_IPS["BD"])
        client_ip = random.choice(ip_pool)

    major_login = dict(_REAL_CLIENT_PROFILE)
    # field57 = device-identifier hash. It shipped as ONE static value shared
    # by every account ever created from this codebase (380+ accounts) — a
    # fleet-level fingerprint the risk engine can key on. Derive it per
    # account from the account's own device_id (stable across logins of the
    # same account, unique across accounts — what a real device looks like).
    major_login[57] = hashlib.md5(str(device_id).encode()).hexdigest()
    # Install-directory token (fields 74/77): Android gives every install a
    # random dir suffix; the shipped capture's suffix was shared by every
    # account. Derive a per-account dir token (pkg/base.apk shape kept).
    _dir_tok = base64.urlsafe_b64encode(
        hashlib.md5((str(device_id) + ":dir").encode()).digest()
    ).decode().rstrip("=")[:22]
    for _k in (74, 77):
        major_login[_k] = str(major_login[_k]).replace(
            "-cXks8_q21Wm61sLpm1Mwkw==", f"-{_dir_tok}==")
    area_city, area_state = random.choice(REGIONAL_AREAS.get(reg_upper, REGIONAL_AREAS["BD"]))
    major_login[90] = area_city
    major_login[91] = area_state
    major_login[107] = _VERCFG_SIGN_CACHE.get(reg_upper, DEFAULT_VERCFG_SIGN)
    # field106 stays the shipped static for ALL regions (RCA §23): the
    # official string is NOT reconstructible from ver.php — the observed
    # BD static seg0 = cdn_url + "live/ABHotUpdates/" (cdn_url alone
    # mismatches), so any config-composed value would be invented.
    # Live-proven accepted for BD/NA/SG registrations. Report-only
    # unknown: the true NA/SG field106 (BD-fallback, same as ref).
    if isinstance(device_profile, dict):
        # Apply EVERY hardware field the profile provides. Previously only
        # OS/GPU/model were copied, so an "emulator" registration still claimed
        # the base profile's ARM CPU, screen and RAM — an internally
        # inconsistent fingerprint the server classifies as mobile.
        if device_profile.get("system_software"): major_login[8] = str(device_profile["system_software"])
        if device_profile.get("screen_width"):
            try: major_login[12] = int(device_profile["screen_width"])
            except Exception: pass
        if device_profile.get("screen_height"):
            try: major_login[13] = int(device_profile["screen_height"])
            except Exception: pass
        if device_profile.get("screen_dpi"): major_login[14] = str(device_profile["screen_dpi"])
        if device_profile.get("processor_details"): major_login[15] = str(device_profile["processor_details"])
        if device_profile.get("memory"):
            try: major_login[16] = int(device_profile["memory"])
            except Exception: pass
        if device_profile.get("gpu_renderer"): major_login[17] = str(device_profile["gpu_renderer"])
        if device_profile.get("gpu_version"): major_login[18] = str(device_profile["gpu_version"])
        if device_profile.get("model"):
            br = str(device_profile.get("brand") or "").strip()
            md = str(device_profile["model"]).strip()
            major_login[25] = md if not br or md.lower().startswith(br.lower()) else f"{br} {md}"
    # Server-side screen consistency check (verified live 2026-12-11, ~25
    # production probes): this payload family (guest registration + app
    # re-login) is accepted ONLY with the exact screen 1666x750 — every other
    # pair tested (1667/1668/1672x750, 1920x1080, 1080x2400, ...) was
    # rejected with BR_AUTH_ABNORMAL_GAME_CLIENT. The value appears to be
    # cross-checked against the static MajorRegister device blob (FIELD_22),
    # so the pin overrides whatever screen an env profile carries.
    # Accounts imported from the real client (added by uid+password)
    # carry the device blob their own MajorRegister sent — their screen
    # must be the phone's real resolution (screen_authoritative), not
    # our API-era pin. Everything else keeps the verified pin.
    if (isinstance(device_profile, dict)
            and device_profile.get("screen_authoritative")
            and device_profile.get("screen_width")
            and device_profile.get("screen_height")):
        major_login[12] = int(device_profile["screen_width"])
        major_login[13] = int(device_profile["screen_height"])
    else:
        major_login[12] = 1666
        major_login[13] = 750
    major_login.update({
        3:   now_str_val,
        4:   "free fire",
        5:   1 if plat_str in ("1", "4") else plat_int,
        7:   str(game_version),
        11:  "WIFI",
        19:  device_id,
        20:  client_ip,
        21:  lang_code,
        22:  str(open_id),
        23:  plat_str,
        26:  reg_upper,
        29:  str(access_token),
        30:  1,
        42:  "WIFI",
        73:  2,
        76:  1,
        78:  3,
        79:  2,
        81:  "64",
        83:  "2019121489",
        85:  3,
        86:  "OpenGLES2",
        87:  4095,
        88:  plat_int,
        92:  random.randint(5000, 9000),
        93:  "android",
        95:  111207,
        97:  1,
        98:  0,
        99:  plat_str,
        100: plat_str,
        102: _FIELD_102_BYTES,
    })

    # CPU-architecture coherence, same rule br_engine._build_real_login_fields uses:
    # when a full device profile supplies the processor string, the lib-path/arch
    # fields must follow it (an AMD/Intel profile must not claim an ARM64 library).
    # Mobile-only dev tuples carry no processor_details -> behaviour unchanged.
    if isinstance(device_profile, dict) and device_profile.get("processor_details"):
        is_arm64 = "ARM64" in str(major_login.get(15, "")).upper()
        major_login[73] = 3 if is_arm64 else 2
        major_login[79] = 2 if is_arm64 else 1
        major_login[81] = "64" if is_arm64 else "32"
        major_login[74] = "/data/app/com.dts.freefireth-cXks8_q21Wm61sLpm1Mwkw==/lib/" + ("arm64" if is_arm64 else "arm")

    get_login_data = dict(major_login)
    get_login_data[99] = "0"
    get_login_data[103] = 1

    cipher1 = AES.new(Config.AES_KEY, AES.MODE_CBC, Config.AES_IV)
    enc_ml = cipher1.encrypt(pad(create_proto(major_login), AES.block_size))

    cipher2 = AES.new(Config.AES_KEY, AES.MODE_CBC, Config.AES_IV)
    enc_ld = cipher2.encrypt(pad(create_proto(get_login_data), AES.block_size))

    return enc_ml, enc_ld


class GarenaClient:
    def __init__(self, session: Optional[requests.Session] = None):
        self.session = session or requests.Session()
        self.last_error = ""

    def register_account(self, password: str, gop_url: str, app_version: str, retries: int = 3, status_cb=None,
                         ua_device=None, lang: str = "bn", region: str = "BD") -> Optional[int]:
        global _LAST_REG_AT, _REG_COOLDOWN_UNTIL
        url = Config.URL_GUEST_REGISTER
        # UA follows the account's chosen device (see build_register_ua) so the
        # register call and every later payload claim the same hardware.
        register_ua = (build_register_ua(ua_device, lang, region)
                       if ua_device else random.choice(USER_AGENTS))
        body = {
            "app_id": Config.APP_ID,
            "client_type": 2,
            "password": password,
            "source": 2,
        }
        data_str = json.dumps(body, separators=(",", ":"))
        sig = hmac.new(Config.API_SECRET_KEY.encode(), data_str.encode(), hashlib.sha256).hexdigest()

        for att in range(retries):
            with _REG_LOCK:
                now = time.time()
                wait_until = max(_LAST_REG_AT + _REG_MIN_GAP + random.uniform(0.1, 0.5), _REG_COOLDOWN_UNTIL)
                if wait_until > now:
                    gap = wait_until - now
                    if gap > 2.0 and status_cb:
                        status_cb(f"[RATE LIMIT] Waiting {gap:.1f}s before next guest registration...")
                    time.sleep(gap)
                _LAST_REG_AT = time.time()

            headers = {
                "Host": "100067.connect.garena.com",
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
                "Connection": "Keep-Alive",
                "Content-Type": "application/json; charset=utf-8",
                "User-Agent": register_ua,
                "Authorization": f"Signature {sig}",
            }
            try:
                resp = self.session.post(url, headers=headers, data=data_str, verify=False, timeout=10)
                if resp.status_code == 200:
                    rj = resp.json()
                    uid = rj.get("data", {}).get("uid") or rj.get("uid")
                    if uid:
                        self.last_error = ""
                        return int(uid)
                    self.last_error = f"guest:register missing uid: {rj}"
                elif resp.status_code == 429 or "too_many_requests" in resp.text:
                    ra = resp.headers.get("Retry-After")
                    try:
                        wait_s = max(6.0, min(60.0, float(ra))) if ra else min(22.0, 6.0 * (att + 1))
                    except Exception:
                        wait_s = 8.0 * (att + 1)
                    with _REG_LOCK:
                        _REG_COOLDOWN_UNTIL = max(_REG_COOLDOWN_UNTIL, time.time() + wait_s)
                    self.last_error = f"429 error_too_many_requests (cooldown {wait_s:.0f}s)"
                    if status_cb:
                        status_cb(f"[429 RATE LIMIT] Garena temporary limit, backing off {wait_s:.0f}s...")
                    time.sleep(wait_s)
                    continue
                else:
                    self.last_error = f"guest:register HTTP {resp.status_code}: {resp.text[:120]}{_origin_down_hint(resp)}"
            except Exception as e:
                self.last_error = f"guest:register err: {e}"
            time.sleep(0.5 * (att + 1))
        return None

    def grant_token(self, uid: int, password: str, gop_url: str, app_version: str, retries: int = 3,
                    ua_device=None, lang: str = "bn", region: str = "BD",
                    device_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        # token:grant requires an INTEGER uid — a string uid is answered
        # HTTP 400 error_params (verified live). Coerce numeric strings
        # and fail fast on anything else instead of burning retries.
        try:
            uid = int(uid)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"grant_token: uid must be an integer, got {uid!r}") from exc
        url = Config.URL_TOKEN_GRANT
        token_ua = (build_register_ua(ua_device, lang, region)
                    if ua_device else random.choice(USER_AGENTS))
        body = {
            "uid": uid,
            "password": password,
            "client_id": Config.APP_ID,
            "client_secret": Config.CLIENT_SECRET,
            "client_type": 2,
            "response_type": "token",
        }
        # Official client sends device_id in token:grant (decompiled
        # com.beetalk.sdk.networking.service.j.c()); it was missing here.
        if device_id:
            body["device_id"] = device_id
        for att in range(retries):
            headers = {
                "Host": "100067.connect.garena.com",
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
                "Connection": "Keep-Alive",
                "Content-Type": "application/json; charset=utf-8",
                "User-Agent": token_ua,
            }
            try:
                resp = self.session.post(url, headers=headers, json=body, verify=False, timeout=10)
                if resp.status_code == 200:
                    rj = resp.json()
                    data = rj.get("data", {})
                    if "open_id" in data and "access_token" in data:
                        return data
                    self.last_error = f"token:grant bad body: {rj}"
                elif resp.status_code == 429:
                    time.sleep(3.0 * (att + 1))
                    continue
                else:
                    self.last_error = f"token:grant HTTP {resp.status_code}: {resp.text[:120]}{_origin_down_hint(resp)}"
            except Exception as e:
                self.last_error = f"token:grant err: {e}"
            time.sleep(0.3 * (att + 1))
        return None

    def major_register(self, release_v: str, access_token: str, open_id: str, name: str, game_version: str, login_url: str, region: str = "BD", device_id: Optional[str] = None, lang: str = "en", prefix: str = "HZU") -> Optional[str]:
        base = login_url.rstrip("/")
        url = f"{base}/MajorRegister"
        host_hdr = base.replace("https://", "").replace("http://", "").split("/")[0] or "loginbp.ppmainecoonghj.com"
        field14 = bytes(ord(c) ^ KEYSTREAM[i % 32] for i, c in enumerate(open_id))
        # Empty prefix (anti-clustering) -> no tag-style candidate.
        tag = (prefix if prefix is not None else "HZU").strip().rstrip("_")
        candidates = [name]
        if tag:
            candidates.append(f"{tag}{''.join(random.choices(string.ascii_uppercase + string.digits, k=5))}")
        candidates.append(f"FF_{''.join(random.choices(string.ascii_uppercase + string.digits, k=5))}")
        for cand in candidates:
            # Field contract per TODAY's OB56 client binary (ob56_v7a XAPK,
            # decoded from global-metadata ProtoMember attributes 2026-12-16)
            # and cross-checked against a real official-client capture:
            #   1 nickname, 2 access_token, 3 open_id, 4 region,
            #   5 avatar_id, 6 platform_type, 7 platform_sdk_id,
            #   8 source, 10 editor_register_key (unset = omitted),
            #   13 newbie_choice, 14 platform_register_info, 15 LANGUAGE
            #   (capture shows "en"; the pre-OB56 "15=REGION" layout is
            #   obsolete), 16 using_version, 17 is_newbie_choice,
            #   18 register_signature (unset), 19 register_time (varint),
            #   20 client_version, 21 plat_id, 22 gin_report_data.
            fields = {
                1: cand,
                2: access_token,
                3: open_id,
                4: str(region).upper(),
                5: 102000007,
                6: 4,
                7: 1,
                13: 1,
                14: field14,
                15: str(lang),
                16: 1,
                17: 1,
                19: int(time.time()),
                20: game_version,
                21: 1,
                22: FIELD_22,
            }
            proto = create_proto(fields)
            cipher = AES.new(Config.AES_KEY, AES.MODE_CBC, Config.AES_IV)
            payload = cipher.encrypt(pad(proto, AES.block_size))
            hdrs = {
                "Host": host_hdr,
                "Accept": "*/*",
                "Accept-Encoding": "deflate, gzip",
                "Authorization": "Bearer ",
            "Content-Type": "application/x-www-form-urlencoded",
            # loginbp routes by ReleaseVersion: the OB56 route answers 500
            # ('\\n') to EVERY request we send (cipher/plaintext, any schema
            # variant, any auth header) and 400 'invalid request body' for
            # octet-stream cipher — while the OB55 route runs the working
            # pipeline: verified 2026-12-16 with full MajorRegisterRes
            # (account_id + flags) and MajorLogin JWT + server_url.
            # release_v stays in the signature for callers; the wire value
            # is pinned until an OB56-valid body exists.
            "ReleaseVersion": WIRE_RELEASE_VERSION,
            "User-Agent": f"UnityPlayer/{Config.UNITY_VERSION} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
                "X-GA": "v1 1",
                "X-GA-SV": str(int(time.time())),
                "X-Unity-Version": Config.UNITY_VERSION,
            }
            for _ in range(2):
                try:
                    resp = self.session.post(url, headers=hdrs, data=payload, verify=False, timeout=10)
                    if resp.status_code == 200:
                        return cand
                    body_low = resp.text.lower()
                    self.last_error = f"MajorRegister HTTP {resp.status_code}: {resp.text[:100]}{_origin_down_hint(resp)}"
                    if "dirty" in body_low or "exist" in body_low or "invalid" in body_low:
                        break
                except Exception as e:
                    self.last_error = f"MajorRegister err: {e}"
                time.sleep(0.2)
        return None

    def major_login(self, payload: bytes, login_url: str, release_version: str, retries: int = 3) -> Optional[Dict[str, Any]]:
        base = login_url.rstrip("/")
        url = f"{base}/MajorLogin"
        host_hdr = base.replace("https://", "").replace("http://", "").split("/")[0] or "loginbp.ppmainecoonghj.com"
        hdrs = {
            "Host": host_hdr,
            "Accept": "*/*",
            "Accept-Encoding": "deflate, gzip",
            "Authorization": "Bearer ",
            "Content-Type": "application/x-www-form-urlencoded",
            # Same loginbp ReleaseVersion routing as major_register: the
            # OB56 route answers 500 + 64B garbage; the OB55 route returns
            # the full LoginRes (jwt@8, server_url@10, account_id@1) —
            # verified 2026-12-16. release_version stays for callers.
            "ReleaseVersion": WIRE_RELEASE_VERSION,
            "User-Agent": f"UnityPlayer/{Config.UNITY_VERSION} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "X-GA": "v1 1",
            "X-GA-SV": str(int(time.time())),
            "X-Unity-Version": Config.UNITY_VERSION,
        }
        # Region-assignment lever: the lock_region served with this jwt is
        # derived from the connection IP of THIS request (SG egress -> SG,
        # US egress -> NA fallback; evidence reports/cs_cohort_sg_20261213).
        # NOTE (RCA §24): no proxy/connection-routing knob exists here —
        # Garena rejects proxy egress (HTTP403) and per order no
        # connection-routing mechanisms are used. Logins are always direct.
        for _ in range(retries):
            try:
                resp = self.session.post(url, headers=hdrs, data=payload,
                                         verify=False, timeout=8)
                if resp.status_code != 200 or len(resp.content) < 40:
                    hint = ""
                    if resp.status_code == 500 and len(resp.content) <= 65:
                        hint = (" (loginbp pre-content reject — ReleaseVersion "
                                "route gate; wire must stay "
                                f"{WIRE_RELEASE_VERSION})")
                    if not hint:
                        hint = _ob56_route_hint(resp)
                    if not hint:
                        hint = _origin_down_hint(resp)
                    self.last_error = (
                        f"MajorLogin HTTP {resp.status_code}: "
                        f"{resp.text[:100]}{hint}")
                    continue
                if b"Protection Bypass" in resp.content or b"account banned" in resp.content.lower():
                    return None
                best = None
                best_score = -1
                best_off = 0
                for offset in [0, 64, 48, 32, 80, 16, 128, 8, 96, 60, 56, 40, 24, 20, 12, 4]:
                    if offset >= len(resp.content):
                        continue
                    cb = resp.content[offset:]
                    cand = decode_protobuf_dict(cb)
                    if not cand:
                        continue
                    keys = set(cand.keys())
                    has_jwt = ("8" in keys) or (8 in keys)
                    has_url = ("10" in keys) or (10 in keys)
                    score = len(cand) + (100 if has_jwt else 0) + (50 if has_url else 0)
                    if score > best_score:
                        best = cand
                        best_score = score
                        best_off = offset
                    if has_jwt and has_url:
                        break
                if best and (("8" in best) or (8 in best)):
                    best["__RAW_HEX__"] = resp.content.hex()
                    best["__OFFSET__"] = best_off
                    return best
            except Exception:
                time.sleep(0.05)
        return None

    def choose_region(self, region: str, jwt_token: str, login_url: str,
                      release_version: str, server_url: Optional[str] = None) -> bool:
        region_code = region.upper()
        proto = create_proto({1: region_code})
        cipher = AES.new(Config.AES_KEY, AES.MODE_CBC, Config.AES_IV)
        payload = cipher.encrypt(pad(proto, AES.block_size))
        hdrs = {
            "Accept-Encoding": "gzip",
            "Authorization": f"Bearer {jwt_token}",
            "Connection": "Keep-Alive",
            "Content-Type": "application/x-www-form-urlencoded",
            # loginbp/clientbp route by ReleaseVersion like MajorLogin:
            # OB56 answers 401 here, OB55 is the working pipeline (2026-12-16).
            "ReleaseVersion": WIRE_RELEASE_VERSION,
            "User-Agent": f"UnityPlayer/{Config.UNITY_VERSION} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "X-GA": "v1 1",
            "X-GA-SV": str(int(time.time())),
            "X-Unity-Version": Config.UNITY_VERSION,
        }
        # HAMII's catalog puts ChooseRegion on the CLIENT cluster host
        # (client.* family), not the login host — the loginbp-only call
        # never got a200 and the region correction silently failed
        # ("still locked into NA"). The account's OWN cluster host (MajorLogin
        # field-10 server_url, e.g. client.us.freefiremobile.com for an
        # NA-locked guest) is the authoritative target and must be tried
        # FIRST: the 2026-12-13 SG cohort posted ChooseRegion only to the
        # ppmainecoonghj siblings (401/400) while the account actually
        # lived on client.us.freefiremobile.com — never queried.
        base = login_url.rstrip("/")
        hosts = []
        if server_url:
            _su = str(server_url).strip().rstrip("/")
            if _su.startswith("http"):
                hosts.append(_su)
        if "loginbp." in base:
            hosts.append(base.replace("loginbp.", "clientbp.", 1))
        hosts.append(base)
        # de-dup, keep order
        _seen_h = set()
        _hosts2 = []
        for _h in hosts:
            if _h not in _seen_h:
                _seen_h.add(_h)
                _hosts2.append(_h)
        hosts = _hosts2
        statuses = []
        for u in hosts:
            try:
                r = self.session.post(f"{u}/ChooseRegion", data=payload, headers=hdrs, verify=False, timeout=6)
                statuses.append(f"{u.split('//')[-1][:24]}={r.status_code}")
                if r.status_code == 200:
                    self._last_choose_status = ";".join(statuses)
                    return True
            except Exception as e:
                statuses.append(f"{u.split('//')[-1][:24]}={type(e).__name__}")
        self._last_choose_status = ";".join(statuses)
        return False

    def choose_newbie_choice(self, access_token: str, jwt_token: str, login_url: str, release_version: str) -> bool:
        auth_token = jwt_token or access_token
        proto = create_proto({1: 1, 2: 1, 3: 1})
        cipher = AES.new(Config.AES_KEY, AES.MODE_CBC, Config.AES_IV)
        payload = cipher.encrypt(pad(proto, AES.block_size))
        url = f"{login_url.rstrip('/')}/ChooseNewbieChoice"
        hdrs = {
            "User-Agent": f"UnityPlayer/{Config.UNITY_VERSION} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "Accept": "*/*",
            "Accept-Encoding": "deflate, gzip",
            "Authorization": f"Bearer {auth_token}",
            "X-GA": "v1 1",
            "X-GA-SV": str(int(time.time())),
            # loginbp routes by ReleaseVersion like MajorLogin: OB56 is
            # gated server-side; pin the live OB55 route (the caller's
            # release_version stays the config claim value).
            "ReleaseVersion": WIRE_RELEASE_VERSION,
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Unity-Version": Config.UNITY_VERSION,
        }
        try:
            r = self.session.post(url, headers=hdrs, data=payload, verify=False, timeout=6)
            return r.status_code == 200
        except Exception:
            return False

    # ------------------------------------------------------------------ #
    # Homer auto-equip (character + active skill in Preset 1).
    # Flow and payloads byte-for-byte from the public reference
    # (projectgtp/FFGuildGloryBot homer_auto_equip.py / homer_source.py):
    #   1) GiveAccountNewbieRoles  pb{1:1}          — grants newbie roles
    #      (Homer unlock for fresh accounts)
    #   2) SelectPresetLoadout     Homer character 102000037 with active
    #      skill slot {3: 5506} (Senses Shockwave) in PRESET 1
    # Both post to the clientbp host with the standard Bearer/ReleaseVersion
    # headers; payload AES-CBC like every other client call.
    # ------------------------------------------------------------------ #
    HOMER_CHARACTER = 102000037
    SKILL_HOMOR = 5506

    def _post_clientbp(self, jwt_token: str, server_url: str,
                       release_version: str, endpoint: str,
                       payload: bytes) -> bool:
        base = (server_url or "https://clientbp.ppmainecoonghj.com").rstrip("/")
        url = f"{base}/{endpoint}"
        hdrs = {
            "User-Agent": f"UnityPlayer/{Config.UNITY_VERSION} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "Accept": "*/*",
            "Accept-Encoding": "deflate, gzip",
            "Authorization": f"Bearer {jwt_token}",
            "X-GA": "v1 1",
            "X-GA-SV": str(int(time.time())),
            # OB56 edge rejects these calls with 401 'signature is invalid';
            # OB55 is the working pipeline (SelectPresetLoadout 200 verified
            # 2026-12-16). release_version stays for callers.
            "ReleaseVersion": WIRE_RELEASE_VERSION,
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Unity-Version": Config.UNITY_VERSION,
        }
        try:
            r = self.session.post(url, headers=hdrs, data=payload, verify=False, timeout=8)
            self.last_status = int(r.status_code)
            self.last_body = r.content
            return r.status_code == 200
        except Exception:
            self.last_status = 0
            self.last_body = b""
            return False

    def give_account_newbie_roles(self, jwt_token: str, server_url: str,
                                  release_version: str) -> bool:
        cipher = AES.new(Config.AES_KEY, AES.MODE_CBC, Config.AES_IV)
        payload = cipher.encrypt(pad(create_proto({1: 1}), AES.block_size))
        return self._post_clientbp(jwt_token, server_url, release_version,
                                   "GiveAccountNewbieRoles", payload)

    def homer_preset_fields(self) -> Dict[Any, Any]:
        """Exact SelectPresetLoadout fields (reference homer_preset_fields)."""
        return {
            "1": {"1": self.HOMER_CHARACTER},
            "2": {"1": self.HOMER_CHARACTER, "2": 50462976,
                  "3": 414929892933512066, "4": 0},
            "6": {"1": {"1": 1, "2": self.HOMER_CHARACTER,
                        "3": {"1": 3, "2": self.SKILL_HOMOR},
                        "6": "PRESET 1", "7": 1}},
            "11": 1,
        }

    def select_preset_homer(self, jwt_token: str, server_url: str,
                            release_version: str) -> bool:
        cipher = AES.new(Config.AES_KEY, AES.MODE_CBC, Config.AES_IV)
        payload = cipher.encrypt(pad(create_proto(self.homer_preset_fields()),
                                     AES.block_size))
        return self._post_clientbp(jwt_token, server_url, release_version,
                                   "SelectPresetLoadout", payload)

    def equip_homer(self, jwt_token: str, server_url: str,
                    release_version: str) -> bool:
        """GiveAccountNewbieRoles + SelectPresetLoadout. True only if both OK.

        OB56-era exception (verified 2026-12-16): fresh accounts arrive with
        the newbie roles ALREADY granted — the explicit give answers
        400 BR_INVENTORY_PURCHASE_FAIL (duplicate purchase) for every
        preset id, while SelectPresetLoadout still returns 200. Treat that
        duplicate-fail as satisfied; the preset select is the operative call."""
        if not jwt_token:
            return False
        ok1 = self.give_account_newbie_roles(jwt_token, server_url, release_version)
        if (not ok1 and int(getattr(self, "last_status", 0) or 0) == 400
                and b"BR_INVENTORY_PURCHASE_FAIL" in (getattr(self, "last_body", b"") or b"")):
            ok1 = True
        time.sleep(0.4)
        ok2 = self.select_preset_homer(jwt_token, server_url, release_version)
        return bool(ok1 and ok2)

    def get_login_data(self, payload: bytes, jwt_token: str, server_url: str, release_version: str) -> Optional[Dict[str, Any]]:
        base = server_url.rstrip("/")
        url = f"{base}/GetLoginData"
        hdrs = {
            "Accept": "*/*",
            "Accept-Encoding": "deflate, gzip",
            "Authorization": f"Bearer {jwt_token}",
            "Content-Type": "application/x-www-form-urlencoded",
            "Host": base.replace("https://", "").replace("http://", "").split("/")[0],
            # clientbp routes by ReleaseVersion like MajorLogin: OB56 is
            # gated server-side (401/500); pin the live OB55 route.
            "ReleaseVersion": WIRE_RELEASE_VERSION,
            "User-Agent": f"UnityPlayer/{Config.UNITY_VERSION} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
            "X-GA": "v1 1",
            "X-GA-SV": str(int(time.time())),
            "X-Unity-Version": Config.UNITY_VERSION,
            "X-EP-Counter": "1",
        }
        try:
            resp = self.session.post(url, headers=hdrs, data=payload, verify=False, timeout=10)
            if resp.status_code != 200 or len(resp.content) < 20:
                return None
            for off in [0, 64, 48, 32, 16, 8, 4]:
                if off >= len(resp.content):
                    continue
                cand = decode_protobuf_dict(resp.content[off:])
                if cand and any((k in cand or int(k) in cand) for k in ("6", "7", "14", "4", "1")):
                    return cand
            return None
        except Exception:
            return None


def _save_account_record(data: Dict[str, Any], output_filename: Optional[str] = None) -> None:
    filename = output_filename or Config.ACCOUNTS_FILE
    with _FILE_LOCK:
        existing = []
        if os.path.exists(filename):
            try:
                with open(filename, "r", encoding="utf-8") as f:
                    content = json.load(f)
                    if isinstance(content, list):
                        existing = content
            except Exception:
                existing = []
        # Deduplicate by uid
        for acc in existing:
            if str(acc.get("uid")) == str(data.get("uid")):
                return
        existing.append(data)
        try:
            tmp = filename + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(existing, f, indent=2)
            os.replace(tmp, filename)
        except Exception:
            pass


class AccountGenerator:
    @classmethod
    def create_one(
        cls,
        region: str = "BD",
        prefix: str = "HZU",
        session: Optional[requests.Session] = None,
        custom_password: Optional[str] = None,
        output_filename: Optional[str] = None,
        active_mode: bool = True,
        player_env: str = DEFAULT_ENV,
        callback=None,
    ) -> Optional[Dict[str, Any]]:
        """
        Creates one Free Fire Guest account.
        Defaults to Active mode (active_mode=True) for full OB56 in-game initialization.
        `player_env` selects the device fingerprint the account is REGISTERED with
        (mobile/tablet/emulator) — it must match what br_engine later logs in with,
        otherwise the server keeps the registration-time classification (Bug B).
        """
        api = GarenaClient(session)
        env = str(player_env or DEFAULT_ENV).strip().lower()
        if env not in PLAYER_ENVS:
            env = DEFAULT_ENV
        env_profile = PLAYER_ENVS.get(env)

        def _gd(rj, k):
            if not rj:
                return None
            v = rj.get(str(k))
            if isinstance(v, dict) and "data" in v:
                return v["data"]
            if k in rj and not isinstance(rj[k], dict):
                return rj[k]
            if isinstance(v, dict):
                return v.get("data")
            return None

        release_v, game_version, login_url, gop_url, app_version = fetch_version_config(region, api.session)
        lang = Config.REGION_LANG.get(region.upper(), "en")

        for _attempt in range(2):
            try:
                password = custom_password or generate_password()

                # 0. Device chosen FIRST so the register/token-grant
                # User-Agent and every later payload claim the same hardware
                # (they used to be picked independently: register UA came
                # from a5-string list, login device from a7-tuple pool —
                # most accounts mismatched by construction).
                if env_profile:
                    # launch env is emulator/tablet -> register with THAT device,
                    # not with a random phone from the mobile pool (Bug B)
                    dev_tuple = (env_profile["model"], env_profile["system_software"],
                                 env_profile["gpu_renderer"], env_profile["gpu_version"])
                    dev_prof = dict(env_profile)
                else:
                    dev_tuple = random.choice(DEVICES)
                    dev_prof = {
                        "model": dev_tuple[0],
                        "system_software": dev_tuple[1],
                        "gpu_renderer": dev_tuple[2],
                        "gpu_version": dev_tuple[3],
                    }

                # 1. Guest Registration
                uid = api.register_account(password, gop_url, app_version, status_cb=callback,
                                            ua_device=dev_tuple, lang=lang, region=region)
                if not uid:
                    if callback and api.last_error:
                        callback(f"[WARN] {api.last_error}")
                    if "429" in api.last_error:
                        break
                    continue

                # device_id/client_ip are needed by the token-grant body
                # (the official client sends device_id there) and by every
                # later payload — compute them before step 2.
                client_ip = random.choice(REGIONAL_IPS.get(region.upper(), REGIONAL_IPS["BD"]))
                device_id = f"Google|{uuid.uuid4()}"

                # 2. Token Grant
                tok = api.grant_token(uid, password, gop_url, app_version,
                                      ua_device=dev_tuple, lang=lang, region=region,
                                      device_id=device_id)
                if not tok:
                    if callback and api.last_error:
                        callback(f"[WARN] {api.last_error}")
                    continue

                open_id = tok["open_id"]
                access_token = tok["access_token"]
                platform = tok.get("platform", 4)
                _save_device_entry(uid, device_id, client_ip, dev_tuple=dev_tuple,
                                   env=env, profile=dev_prof if env_profile else None)
                _save_device_entry(open_id, device_id, client_ip, dev_tuple=dev_tuple,
                                   env=env, profile=dev_prof if env_profile else None)

                # 3. Payloads & MajorRegister
                major_payload, login_payload = build_login_and_data_payloads(
                    access_token, open_id, platform, game_version, lang, region, client_ip, device_id=device_id, device_profile=dev_prof
                )

                nick = generate_random_name(prefix)
                mreg_nick = api.major_register(release_v, access_token, open_id, nick, game_version, login_url, region, device_id, lang, prefix=prefix)
                if not mreg_nick:
                    if callback and api.last_error:
                        callback(f"[WARN] {api.last_error}")
                    continue
                nick = mreg_nick

                # SAFEGUARD (ban RCA, report §9): a fresh MajorLogin must
                # not fire while the pre-login EventLogger upload (NLE)
                # fails — the exact pattern of all observed "protection
                # bypass" bans. Same gate as br_engine
                # process_account_uid_pass; break-glass HAZU_FORCE_LOGIN=1.
                if os.environ.get("HAZU_FORCE_LOGIN") != "1":
                    nle_ok = False
                    try:
                        import br_engine as _be
                        nle_ok = bool(_be.network_log_event_sync(
                            str(open_id), login_url, access_token,
                            region=region, force=True, timeout=15.0))
                    except Exception as _e:
                        nle_ok = False
                        api.last_error = f"NLE pre-login upload error: {_e}"
                    if not nle_ok:
                        api.last_error = (
                            "pre-login telemetry (NLE) failed - MajorLogin "
                            "withheld to avoid a protection-bypass ban "
                            "(set HAZU_FORCE_LOGIN=1 to override)")
                        if callback:
                            callback(f"[LOGIN-GUARD] {api.last_error}")
                        else:
                            # silent runs made the 2026-12-18 auth-cluster
                            # outage undiagnosable — always surface it
                            print(f"[FAIL] create_one: {api.last_error}",
                                  file=sys.stderr)
                        return None

                # 4. MajorLogin
                res_json = None
                for _login_att in range(12):
                    mp, lp = build_login_and_data_payloads(
                        access_token, open_id, platform, game_version, lang, region, client_ip, device_id=device_id, device_profile=dev_prof
                    )
                    res_json = api.major_login(mp, login_url, release_v)
                    if res_json and (("8" in res_json) or (8 in res_json)):
                        major_payload = mp
                        login_payload = lp
                        break
                    # loginbp can answer 404 account_not_found for a short
                    # window after the SSO grant succeeded (game-side
                    # materialization lag — observed repeatedly 2026-12-15).
                    # Back off and re-ask instead of discarding the account.
                    time.sleep(3.0)

                if not res_json:
                    if callback and api.last_error:
                        callback(f"[WARN] {api.last_error}")
                    continue

                jwt_token = _gd(res_json, 8)
                server_url_raw = _gd(res_json, 10)
                account_id = _gd(res_json, 1)

                if not jwt_token:
                    continue

                # Region selection if server_url not yet returned
                if not server_url_raw:
                    api.choose_region(region, jwt_token, login_url, release_v)
                    # Region assignment is async server-side: fresh accounts
                    # omit field-10 until the lock settles. Give ChooseRegion
                    # + the lock time to land (was 3x0.01s — always lost the
                    # race on first-login responses).
                    for _login_att2 in range(5):
                        mp2, lp2 = build_login_and_data_payloads(
                            access_token, open_id, platform, game_version, lang, region, client_ip, device_id=device_id, device_profile=dev_prof
                        )
                        res_json2 = api.major_login(mp2, login_url, release_v)
                        if res_json2 and (("10" in res_json2) or (10 in res_json2)):
                            res_json = res_json2
                            login_payload = lp2
                            break
                        time.sleep(2.0)

                    jwt_token = _gd(res_json, 8) or jwt_token
                    server_url_raw = _gd(res_json, 10)
                    account_id = _gd(res_json, 1) or account_id

                if not server_url_raw:
                    continue
                if region.upper() == "IND" and ("client.ind.freefiremobile.com" in str(server_url_raw) or "ppmainecoonghj.com" in str(server_url_raw)):
                    server_url_raw = "https://clientbp.freefireind.in"

                # The login JWT is authoritative: it carries the game account
                # id and the region the server noted the account into.
                # Production occasionally returns an empty field-1 account_id
                # (observed 2026-12-11): without the fallback the record kept
                # account_id="" and the worker opened the gateway with the
                # guest uid -> server kicked it (0b frame) and the squad was
                # stuck at 3/4 forever.
                _claims = _decode_jwt_claims(jwt_token)
                if not account_id and _claims.get("account_id"):
                    account_id = _claims["account_id"]

                def _wrong_region(cl):
                    # lock_region is the binding claim when present (good
                    # accounts carry lock=BD); note_region is the fallback
                    # (the broken account had lock="" + note=SG).
                    _lock = str(cl.get("lock_region") or "").upper()
                    _note = str(cl.get("note_region") or "").upper()
                    if _lock:
                        return _lock != region.upper()
                    if _note:
                        return _note != region.upper()
                    # No region binding at all (lock="" and time=0): the
                    # gateway rejects such sessions with the 0b frame forever
                    # — treat the registration as broken and retry.
                    return True

                if _wrong_region(_claims):
                    # Server locked the account into a different region than
                    # requested (observed: SG when BD was requested). Ask for
                    # the right region and re-login once; discard the attempt
                    # if the server still disagrees.
                    _seen = str(_claims.get("lock_region") or _claims.get("note_region") or "?").upper()
                    if callback:
                        callback(f"[WARN] login locked into {_seen} (wanted {region.upper()}) -> correcting")
                    _cr_ok = False
                    try:
                        _cr_ok = api.choose_region(region, jwt_token, login_url,
                                                  release_v, server_url=server_url_raw)
                    except Exception:
                        _cr_ok = False
                    if callback and not _cr_ok:
                        callback(f"[WARN] ChooseRegion({region.upper()}) no200: {getattr(api, '_last_choose_status', '?')}")
                    for _lr_att in range(2):
                        mp_r, lp_r = build_login_and_data_payloads(
                            access_token, open_id, platform, game_version, lang, region, client_ip, device_id=device_id, device_profile=dev_prof
                        )
                        res_r = api.major_login(mp_r, login_url, release_v)
                        if res_r and (("8" in res_r) or (8 in res_r)):
                            res_json = res_r
                            login_payload = lp_r
                            jwt_token = _gd(res_r, 8) or jwt_token
                            server_url_raw = _gd(res_r, 10) or server_url_raw
                            account_id = _gd(res_r, 1) or account_id
                            break
                        time.sleep(0.01)
                    _claims = _decode_jwt_claims(jwt_token)
                    if _wrong_region(_claims):
                        _seen = str(_claims.get("lock_region") or _claims.get("note_region") or "?").upper()
                        if callback:
                            callback(f"[WARN] still locked into {_seen} -> retrying account")
                        continue
                    if not account_id and _claims.get("account_id"):
                        account_id = _claims["account_id"]

                server_time = _gd(res_json, 21)
                aes_ak = _gd(res_json, 22)
                iv_i = _gd(res_json, 23)
                if "__RAW_HEX__" in res_json and "__OFFSET__" in res_json:
                    try:
                        _raw = bytes.fromhex(res_json["__RAW_HEX__"])[int(res_json["__OFFSET__"]):]
                        _off = 0
                        _rf = {}
                        while _off < len(_raw):
                            _tag, _off = decode_varint(_raw, _off)
                            if _tag is None: break
                            _fn, _wt = _tag >> 3, _tag & 7
                            if _wt == 0: _, _off = decode_varint(_raw, _off)
                            elif _wt == 2:
                                _ln, _off = decode_varint(_raw, _off)
                                if _ln is None or _off + _ln > len(_raw): break
                                _rf[_fn] = _raw[_off:_off + _ln]; _off += _ln
                            elif _wt == 1: _off += 8
                            elif _wt == 5: _off += 4
                            else: break
                        if isinstance(_rf.get(22), (bytes, bytearray)) and len(_rf[22]) == 16:
                            aes_ak = _rf[22]
                        if isinstance(_rf.get(23), (bytes, bytearray)) and len(_rf[23]) == 16:
                            iv_i = _rf[23]
                    except Exception:
                        pass
                ak_hex = (aes_ak.hex() if isinstance(aes_ak, (bytes, bytearray)) else (str(aes_ak).encode("latin1").hex() if isinstance(aes_ak, str) and len(aes_ak) == 16 else (str(aes_ak) if aes_ak else "")))
                iv_hex = (iv_i.hex() if isinstance(iv_i, (bytes, bytearray)) else (str(iv_i).encode("latin1").hex() if isinstance(iv_i, str) and len(iv_i) == 16 else (str(iv_i) if iv_i else "")))
                st_val = int(server_time) if (server_time and str(server_time).isdigit()) else int(time.time())

                level = 1
                exp = 0
                func_addrs = "" if region.upper() == "IND" else "202.81.106.94:39699"
                info_addrs = "" if region.upper() == "IND" else "202.81.106.13:39801"

                if active_mode:
                    # In-Game Activation Handshake (GetLoginData)
                    try:
                        ld_data = api.get_login_data(login_payload, jwt_token, server_url_raw, release_v)
                        if ld_data:
                            def _gf(f, d=None):
                                v = ld_data.get(str(f), {}).get("data")
                                return v if v is not None else d
                            level = int(_gf(6, 2) or 2)
                            exp = int(_gf(7, 48) or 48)
                            nick = _gf(4, nick) or nick
                            func_addrs = _gf(14, func_addrs) or func_addrs
                            info_addrs = _gf(32, info_addrs) or info_addrs
                            acc_id_ld = _gf(1)
                            if acc_id_ld:
                                account_id = acc_id_ld
                        else:
                            level = 2
                            exp = 48
                    except Exception:
                        level = 2
                        exp = 48

                    # Newbie Choice Handshake
                    try:
                        api.choose_newbie_choice(access_token, jwt_token, login_url, release_v)
                    except Exception:
                        pass

                    # Homer auto-equip: character 102000037 + active skill
                    # 5506 in Preset 1 (reference flow; non-fatal on failure —
                    # the account still works, just without the skill).
                    try:
                        _eq = api.equip_homer(jwt_token, server_url_raw, release_v)
                        print(f"[EQUIP] {uid} Homer equip {'OK' if _eq else 'FAILED'}")
                    except Exception as _e:
                        print(f"[EQUIP] {uid} Homer equip error: {_e}")

                    record = {
                        "uid": str(uid),
                        "password": password,
                        "account_id": str(account_id or ""),
                        "name": nick,
                        "region": region.upper(),
                        "player_env": env,
                        "date_created": now_str(),
                        "jwt_token": jwt_token,
                        "server_url": server_url_raw,
                        "functional_addrs": func_addrs,
                        "informational_addrs": info_addrs,
                        "access_token": access_token,
                        "server_time": st_val,
                        "aes_ak": ak_hex,
                        "iv_i": iv_hex,
                        "activation": True,
                        "activated": True,
                        "status": "ACTIVE",
                        "password_source": "custom" if custom_password else "generated",
                        "level": level,
                        "exp": exp,
                        "bio": None,
                        "bio_status": False,
                    }
                else:
                    record = {
                        "uid": str(uid),
                        "password": password,
                        "account_id": str(account_id or ""),
                        "name": nick,
                        "region": region.upper(),
                        "player_env": env,
                        "date_created": now_str(),
                        "jwt_token": jwt_token,
                        "server_url": server_url_raw,
                        "functional_addrs": "202.81.106.94:39699",
                        "informational_addrs": "202.81.106.13:39801",
                        "access_token": access_token,
                        "server_time": st_val,
                        "aes_ak": ak_hex,
                        "iv_i": iv_hex,
                        "activation": False,
                        "activated": False,
                        "status": "NON-ACTIVE",
                        "password_source": "custom" if custom_password else "generated",
                        "level": 1,
                        "exp": 0,
                        "bio": None,
                        "bio_status": False,
                    }

                _save_account_record(record, output_filename)
                return record

            except Exception:
                time.sleep(0.1)

        # Every failure path above leaves api.last_error set on the
        # (persistent) client — surface it when no callback exists so a
        # bare create_one() call can never fail silently again.
        if not callback and getattr(api, "last_error", ""):
            print(f"[FAIL] create_one: {api.last_error}", file=sys.stderr)
        return None

    @classmethod
    def generate_batch(
        cls,
        count: int = 4,
        region: str = "BD",
        prefix: str = "HZU",
        active_mode: bool = True,
        player_env: str = DEFAULT_ENV,
        callback=None,
    ) -> List[Dict[str, Any]]:
        """
        Generate multiple accounts concurrently (Default: 4 accounts, JXE prefix, Active mode).
        `player_env` (mobile/tablet/emulator) is applied to every account's
        registration fingerprint and stored in devices.json / the account record.
        """
        results: List[Dict[str, Any]] = []
        cb_lock = threading.Lock()

        def _emit(msg: str):
            if callback:
                with cb_lock:
                    callback(msg)

        env_label = str(player_env or DEFAULT_ENV).lower()
        if env_label not in PLAYER_ENVS:
            env_label = DEFAULT_ENV
        mode_label = "Active" if active_mode else "Non-Active"
        _emit(f"Initializing JXE {mode_label} Guest Generation ({count} accounts, Region: {region}, Env: {env_label})...")

        def _worker(idx: int) -> Optional[Dict[str, Any]]:
            _emit(f"[Account {idx}/{count}] Generating guest credentials ({prefix}_)...")
            acc = cls.create_one(region=region, prefix=prefix, active_mode=active_mode,
                                 player_env=env_label, callback=_emit)
            if acc:
                _emit(f"[OK] [Account {idx}/{count}] Created: {acc.get('name')} | UID: {acc.get('uid')} | Status: {acc.get('status')}")
                return acc
            _emit(f"[WARN] [Account {idx}/{count}] Generation failed, retrying...")
            retry_acc = cls.create_one(region=region, prefix=prefix, active_mode=active_mode,
                                       player_env=env_label, callback=_emit)
            if retry_acc:
                _emit(f"[OK] [Account {idx}/{count}] Created: {retry_acc.get('name')} | UID: {retry_acc.get('uid')}")
                return retry_acc
            return None

        max_workers = min(max(1, count), 4)
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [pool.submit(_worker, idx) for idx in range(1, count + 1)]
            for fut in as_completed(futures):
                try:
                    acc = fut.result()
                    if acc:
                        results.append(acc)
                except Exception:
                    pass

        _emit(f"Generated {len(results)}/{count} JXE accounts successfully.")
        return results


if __name__ == "__main__":
    print("=" * 60)
    print("  JXE BR RANK GLORY — GUEST ACCOUNT GENERATOR")
    print("=" * 60)
    def _print_cb(msg):
        print(f"[*] {msg}")
    res = AccountGenerator.generate_batch(count=4, region="BD", prefix="HZU", callback=_print_cb)
    print(f"\nCompleted! Generated {len(res)} accounts.")
    for r in res:
        print(f"UID: {r['uid']} | Password: {r['password']} | Name: {r['name']}")
