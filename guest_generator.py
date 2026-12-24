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

    AES_KEY = bytes([52, 62, 33, 63, 68, 77, 70, 42, 52, 85, 43, 58, 84, 36, 46, 52])
    AES_IV = bytes([116, 114, 117, 49, 42, 101, 78, 33, 116, 73, 67, 46, 98, 125, 106, 126])

    CLIENT_SECRET = "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3"
    APP_ID = 100067
    RELEASE_VER = "OB56"
    GAME_VERSION = "1.135.2"
    GAME_VERSION_CODE = "2019121492"
    GA_SV = "1794926872"
    UNITY_VERSION = "2022.3.47f1"

    URL_GUEST_REGISTER = "https://100067.connect.garena.com/api/v2/oauth/guest:register"
    URL_TOKEN_GRANT = "https://100067.connect.garena.com/api/v2/oauth/guest/token:grant"
    URL_MAJOR_LOGIN = "https://loginbp.ppmainecoonghj.com/MajorLogin"
    URL_MAJOR_REGISTER = "https://loginbp.ppmainecoonghj.com/MajorRegister"
    URL_NEWBIE_CHOICE = "https://loginbp.ppmainecoonghj.com/ChooseNewbieChoice"

    REGION_LANG = {"SG": "en"}  # SG-only policy

    BRAND = "STR"
    PASSWORD_PREFIX = "STR"
    # Game-account name prefix (visible nickname). Product default HZU;
    # override with HAZU_NICK_PREFIX (e.g. arenaai for test runs).
    NICK_PREFIX = os.environ.get("HAZU_NICK_PREFIX") or "HZU"


# Regional IP pools for authentic MajorLogin registration
REGIONAL_IPS = {
    # Carrier-only SG pool (ip-api re-verified 2026-12-21): every entry is a
    # Singapore MOBILE-CARRIER/BROADBAND range — M1 (AS17547/AS4773) and
    # SingNet/Singtel (AS3758). The old pool leaked3 DATAcenter ASNs (Alibaba
    # AS45102, DigitalOcean AS14061, Tencent AS132203) — a hosting-ASN f20 is
    # a bot-registration tell. Cross-checked against the reference engine's
    # region_data.REGION_IP_PREFIXES['SG'] =103.252/16,118.189/16,165.225/16,
    #116.12/16,203.126/16 (all carrier prefixes); this pool draws from the
    # same prefixes. SG-only policy (user order 2026-12-19): Singapore is the
    # bot's ONLY region — all other pools removed.
    "SG": ["118.189.15.22", "118.189.67.193", "118.189.119.2", "118.189.36.166",
           "118.189.160.206", "118.189.151.38", "118.189.208.247",
           "203.126.111.159", "203.126.222.6", "203.126.75.137",
           "203.126.18.81", "203.126.158.224",
           "116.12.140.49", "116.12.224.217"],
}

REGIONAL_AREAS = {
    "BD": [("Dhaka", "A"), ("Chittagong", "B"), ("Rajshahi", "C"), ("Sylhet", "E"), ("Khulna", "D")],
    "IND": [("Mumbai", "A"), ("Delhi", "B"), ("Bangalore", "C"), ("Kolkata", "D")],
    "ME": [("Riyadh", "A"), ("Dubai", "B"), ("Jeddah", "C"), ("Cairo", "D")],
    # Aligned to the reference engine's region_data SG area table (checked
    # 2026-12-21): correct area codes are Tampines=E, Jurong West=W — the old
    # Jurong East/B + Tampines/C rows were invented and never server-proven.
    "SG": [("Singapore", "A"), ("Tampines", "E"), ("Jurong West", "W"),
           ("Woodlands", "N"), ("Bedok", "E"), ("Punggol", "NE"),
           ("Yishun", "N"), ("Clementi", "W"), ("Ang Mo Kio", "N"),
           ("Hougang", "NE")],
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
# version_code=2019121492 — OB56 Winterlands). The MSDK UA's fifth slot is ALWAYS
# "app <versionName> <versionCode>" of the INSTALLED package (decompiled
# com.beetalk.sdk.networking.t.c() -> helper.t.A()/z()); the old hardcoded
# "app 1.134.21" was the hot-update remote_version, a versionName no real
# client can ever send. Refresh both values when the XAPK is updated.
# LIVE 2026-12-19: loginbp min-gates older pairs — (1.135.1,2019121492)
# answers BR_USING_VERSION_NOT_ALLOW; the JXE-stack pair below is the
# accepted live identity (same-proxy MajorLogin accepted12:01 today, and
# it is the pair these SG accounts were registered with).
OFFICIAL_VERSION_NAME = "1.135.3"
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
    "GarenaMSDK/4.0.44(Redmi Note 12 Pro;Android 13;bn;BD;app 1.135.3 2019121489;)",
    "GarenaMSDK/4.0.44(Samsung SM-M135F;Android 13;bn;BD;app 1.135.3 2019121489;)",
    "GarenaMSDK/4.0.44(Realme RMX3630;Android 12;bn;BD;app 1.135.3 2019121489;)",
    "GarenaMSDK/4.0.44(Vivo V2149;Android 13;en;BD;app 1.135.3 2019121489;)",
    "GarenaMSDK/4.0.44(OnePlus CPH2411;Android 13;en;BD;app 1.135.3 2019121489;)",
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
    # Screen carries the proven FIELD_22 pair 1672x750 (section 33); kept
    # coherent here for readability.
    'screen_width': 1672, 'screen_height': 750, 'screen_dpi': '400', 'memory': 8192,
}
TABLET_PROFILE = {
    'brand': 'Samsung', 'model': 'Samsung SM-X700',
    'gpu_renderer': 'Adreno (TM) 730', 'gpu_version': 'OpenGL ES 3.2',
    'system_software': 'Android OS 14 / API-34 (UP1A.231005.007)',
    'processor_details': 'ARM64 FP ASIMD AES | 2800 | 8',
    'screen_width': 1672, 'screen_height': 750, 'screen_dpi': '320', 'memory': 8192,
}
PLAYER_ENVS = {'emulator': EMULATOR_PROFILE, 'tablet': TABLET_PROFILE, 'mobile': None}
DEFAULT_ENV = 'mobile'

FIELD_22 = bytes.fromhex(
    "4747524501010100790200000d06c15740cedbcaf4093f3de6f36bc422fcaac1edfaf5ee123f3623021f22d460b38d1a6039c4eb07e8db1f12500de4977b89"
    "1ea3d538bf93ace5a079c8ac24a1b1da910fc6efb817a92055506d6227a97463010bfd9545008ad0253a48e2a2ddb2e22177573c7ae57be14989d27017019a4"
    "35e2a31f3aaad3f26f520550e07e57e1be3c3bd20a127a363c2e5e7d64ae6885338d47250e82911b7c0d60ebfe2bf6a88d9dfced8632b4bee3255c0a82ab09f8"
    "b067de17d50750f5f9e81cb70e3ff36f97691a0932d469c3ba1c3cee98e770b61a3c9676837dc03ddf44e8eda525101f28a670e93a890eacb6d047651649954a"
    "6951860205cfcf29e1ebd2dc70a64aba96ffadff018e6a5c538e9f8b8e0e9646d7e044e871f7ffd04a7bd458afa65b5f8029451b27cd2d40bc139743462ab982"
    "d2c0ebaf3e0d4885b7d7191332d45920871eb12f6127b95a5830438eb0f9a9a9620362507506ca43fa46eb3acac0ec8cd89895f172a16b7313656411e38e0b53"
    "6413c340836f649c9517c6f494b59e39c9db444573b870afc7aeb80c9caa37df649894c731b266beaaed578fefb6be1b1a6ffe5d3509829bcd1863682199fe0a"
    "d844bf718775d93c979693901d36755b266f0d56f395889bceaa6cce406c15b963b15e3832ce26d0c5873211dca4d6c7037084d1c18797c3fa82294ca20223da"
    "7d7d93aad92e8f19695c4a82cb24691dad3aa86f567618c4977cfdea0c88d100d488b60f2df6b36f879f2d17744268ae2eebf92fa5f1b7641d7f51750c3b7605"
    "798827df5863d5caf7827d27e82f544827d25f9f9496e1ed0ff97f306aa30dbfc4d44432f1660918c1bbe8bcb885d3b4e7a640609e2872894611f6bad92c9b9f"
    "3891573199234059725b776a2eb8e445b3f3cc9c59017a865f8fe1f1e7505ae62c4b26b5b099aaae2fdfff8d93a01"
)

GGRE_LOGIN_108 = bytes.fromhex(
    "474752450101010079020000a70aacf2dbebe337ad505e8590f1d46b5d890268e5ed587efaf0690d8f20cc718187f7ea28f49a711764e31c3fb6b5d9f8e89299"
    "d033eee98d811b1f685eb31c33df30d6fa71177e4d9804526dca583af660018e3bd7704dcd2fdcc96edbecbfca3c742d02c9de1711cbc4c67f0402e33aac05f"
    "4ce8fb22b2ea338e80460044e9562e17d7f0eb3861bfc4b761922cb0d11601c8f42b03bb9c969a19f91e53a7b94236bb515c9dee1d02fe976feddc7d96acf63b"
    "c9e3d11d2e54c35f168bacba2fab8881d76b54cedc2fc6c684fa6577b537a596f04be84d27d8a135514dc30dc60fcccaa102a18603421cfde205e60dd6c8c42e"
    "248167f78fa69e9d2d5ceea61efc885953804cce6d8de8c7449715a44c7c7d0c770a2ccbb71283d65e6e0495f1744b7fb76d10a157cde6d580a0ecec3cd5a8a0"
    "6ded509bf8c165028cc5e2c97344498bf6826056ee2ee6269259dc1104c5207322fe780aabaf02f47afa8c22fa0e24afb1a9da162458d366df5df6a8f2b3f7e"
    "9cd7ce9e6b7c8ecff26589c21156e7f87791cb1da113d824a761034690794ee445678c65b3ff07888ad493b694b4fc3d1f30565c5dc5cf70034ed3fda4afdcb5"
    "bd7af19a526b0f00defe78e34cccee3a20e1b88017448c3535cd30d854d9fe7b1e572c989f1cde40921e48376ee60efcebe5992c45f104ecdd6d574c6cdd8e1"
    "066db626e150d57d22592d298ca4643e3d934eee8afb2eb558fe1b76fcfcec12a7617bcefc22bca64f4f418eff9eb4d76048c1ab11f320905afa7a350277c97"
    "99c46584b908bada632d2868ea001f2541f67c87dd84b84bff716e94fc950c61fc86df1e4e66c167946214b827bccaccd9719ca61c9b245b8971659d5429329d"
    "379e31a04d0e8b500f2bd263977684aee2697c45fafbc7bc80e481bcc3ece4ed5bd668b4be64c1bdf1f96f0c63dbc9"
)

GGRE_DATA_108 = bytes.fromhex(
    "474752450101010079020000bc37e4ae1ce0bb4820ee50ed50d25079e7a36f0befb181efc8e1475331f2f48382e3defe7424fd52935cc4220125009476e11d93"
    "14418b28274028363746c1af7294564db13e7617d7c2920a179a11371e0de2b76f1ce012c37047236ecae7dfdaa58f8fecc012248414e2835b9b57f5cd5f23e1"
    "93d7b388c83aa7e0359df22575c2978abcfff34d1f936d7d3e664d05dbe6e60b97414b0d4e2983cf9b389b5b89a3233ec2825cc9ec8cc1600cf13a439c88e89b"
    "1385a10c2fc6a8517ae0d4e8c2ea65787e684385ed80f7830a6e20d68d4f7a5ff7efd3d9efe2ed3bee41a77ee6648bfcdb4602f9d2450cf53c82c5625c9b37b"
    "460c73db61620c56ae3254c2c21fbafd8d04119e33d1b32989a426c7303ec8891a99603c9931bc8cc3d776a93bc494702cf1d13ce3a9ed03d5ebd2997a125657"
    "3727af4a9e04b22e246afe02c2982d93fa1a8c78380ab6713d569af984b3ceab396255dcd61b1176dd955e2dddf681e148cabf6a9617acde3fe45bc7c3605ce"
    "0e9fee6c5eec4829c28ef5d4f45e5787ebdd0176642fb4fce2dbef6289cbaf1327edec36a7271451351acb9497604ff7846ef2a650b54ee8dcf9701777f3fd2"
    "d01fd34fd6f8b0be4c853f2fb1abb1dda0d678202ca0f71e840fcf4a07b8c5df4588ac7422634eb11e78f41cd85e266cde7074ca3519e6d11e28c7e848192a7"
    "e3557fa78875a03041a2c7775a6a1929071e8610282f29d61bf0ee58bf9599030c3ef179a019b9f2c57706782120c7f78a3e16a1951f92f5793c8d392dbe701a"
    "f3281976ddf9bf92dc2f6cf217affa96371d5454cd0579dd150b34be9a0edd91e907646514379c893b9b8385b61fdf2ea8ceceeacced91ddcb27e0444bd397e"
    "a870d219ce8757f136274c3be9d0463ee8c846d033f8a3be038b8f376e326ad53049462b5726adeea1610e7366824ef"
)
KEYSTREAM = bytes([0x30,0x30,0x30,0x32,0x30,0x31,0x37,0x30,0x30,0x30,0x30,0x30,0x32,0x30,0x31,0x37,0x30,0x30,0x30,0x30,0x30,0x32,0x30,0x31,0x37,0x30,0x30,0x30,0x30,0x30,0x32,0x30])

_VERSION_CONFIG_CACHE: Dict[str, Tuple[str, str, str, str, str]] = {}
_VERCFG_SIGN_CACHE: Dict[str, str] = {"IND": "1.763c4ba554933976", "BD": "1.ca0297f5195a4bdf"}
DEFAULT_VERCFG_SIGN = "1.ca0297f5195a4bdf"

# Wire ReleaseVersion pin for loginbp/clientbp HTTP endpoints.
# The version config's latest_release_version (OB56) remains the CLAIM
# ReleaseVersion on the wire: OB56. The OB55 route was permanently
# removed 2026-12-18 (user-confirmed: official OB55 client dead too),
# and the old "OB56 answers 500" observation was a stale request-key
# artifact (see OB56_REVERSAL_NOTES.md section 33): with the current
# key the OB56 route answers the app layer directly.
WIRE_RELEASE_VERSION = "OB56"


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
    res = ("OB56", "1.135.7", "https://loginbp.ppmainecoonghj.com/", "https://ffmconnect.ppmainecoonghj.com", app_version)  # live remote_version 2026-12-24
    try:
        r = s.get(url, timeout=5, verify=False)
        if r.status_code == 200:
            j = r.json()
            server_url = j.get("server_url") or "https://loginbp.ppmainecoonghj.com/"
            remote_version = j.get("remote_version") or "1.135.7"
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
    4:  "free fire",
    5:  1,
    7:  "1.135.2",                                  # client version
    8:  "Android OS 14 / API-34 (UP1A.231005.007/V816.0.8.0.ULUINXM)",
    9:  "Handheld",
    10: "Singtel",
    11: "WIFI",
    12: 1672,
    13: 750,
    14: "440",
    15: "ARM64 FP ASIMD AES | 2200 | 8",
    16: 5661,
    17: "Mali-G57 MC2",
    18: "OpenGL ES 3.2 v1.r32p1-01eac0.9850964fe16242c585c8d423010c8595",
    19: None,                                        # device_id — runtime
    20: None,                                        # client_ip — runtime
    21: "en",
    22: None,                                        # open_id — runtime
    23: "4",                                         # platform
    24: "Handheld",
    25: "Xiaomi 22071219AI",
    26: "SG",
    29: None,                                        # access_token — runtime
    30: 1,
    41: "Singtel",
    42: "WIFI",
    57: "7428b253defc164018c604a1ebbfebdf",
    60: 109589,
    61: 87550,
    62: 1319,
    64: 88074,
    65: 109589,
    66: 88074,
    67: 109589,
    73: 1,
    74: "/data/app/~~yACsV8QOk9OexgajWQP30A==/com.dts.freefireth-Bi_wPVrrhYM2nYncc29q7Q==/lib/arm",
    76: 3,
    77: "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/~~yACsV8QOk9OexgajWQP30A==/com.dts.freefireth-Bi_wPVrrhYM2nYncc29q7Q==/base.apk",
    78: 3,
    79: 1,
    81: "32",
    83: "2019121492",
    85: 3,
    86: "OpenGLES2",
    87: 4095,
    88: 4,
    92: 5390,
    93: "android",
    94: "KqsHT8OPfL51MOd9Lj5CJmQX5qPHIcmd+6idFt9tOM4ioXePPEif9YkCUYLMJmyGrg+u0CqYZNKmGr/3lShURRRqi9A=",
    95: 21111207,
    96: '{"cur_rate":[60,50,30,90],"support_etc2":false}',
    97: 1,
    98: 1,
    99: "4",
    100: "4",
    102: b"",
    104: 22280,
    105: 1,
    106: "https://dl.gmc.freefiremobile.com/live/ABHotUpdates/|https://core-gmc.freefiremobile.com/live/ABHotUpdates/|6a424c8e961f5b2ca2bb70259b5a2685",
    107: "1.caeafc5795425ebd",
    108: GGRE_LOGIN_108,
}


_GET_LOGIN_DATA_PROFILE = {
    4:  "free fire",
    5:  1,
    8:  "Android OS 14 / API-34 (UP1A.231005.007/V816.0.8.0.ULUINXM)",
    9:  "Handheld",
    10: "Singtel",
    11: "WIFI",
    12: 1672,
    13: 750,
    14: "440",
    15: "ARM64 FP ASIMD AES | 2200 | 8",
    16: 5661,
    17: "Mali-G57 MC2",
    18: "OpenGL ES 3.2 v1.r32p1-01eac0.9850964fe16242c585c8d423010c8595",
    19: None,                                        # device_id — runtime
    20: None,                                        # client_ip — runtime
    21: "en",
    22: None,                                        # open_id — runtime
    23: "4",
    24: "Handheld",
    25: "Xiaomi 22071219AI",
    26: "SG",
    29: None,                                        # JWT / access_token — runtime
    30: 1,
    41: "Singtel",
    42: "WIFI",
    57: "7428b253defc164018c604a1ebbfebdf",
    60: 109589,
    61: 87550,
    62: 1319,
    64: 88074,
    65: 109589,
    66: 88074,
    67: 109589,
    73: 1,
    74: "/data/app/~~yACsV8QOk9OexgajWQP30A==/com.dts.freefireth-Bi_wPVrrhYM2nYncc29q7Q==/lib/arm",
    76: 3,
    77: "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/~~yACsV8QOk9OexgajWQP30A==/com.dts.freefireth-Bi_wPVrrhYM2nYncc29q7Q==/base.apk",
    78: 3,
    79: 1,
    81: "32",
    83: "2019121492",
    85: 3,
    86: "OpenGLES2",
    87: 4095,
    88: 4,
    90: "Singapore",
    91: "A",
    92: 5390,
    93: "android",
    94: "KqsHT8OPfL51MOd9Lj5CJmQX5qPHIcmd+6idFt9tOM4ioXePPEif9YkCUYLMJmyGrg+u0CqYZNKmGr/3lShURRRqi9A=",
    95: 21111207,
    96: '{"cur_rate":[60,50,30,90],"support_etc2":false}',
    97: 1,
    98: 1,
    99: "0",                                         # "0" — same as RishuXMaJor
    100: "4",
    102: b"",
    104: 22280,
    105: 1,
    106: "https://dl.gmc.freefiremobile.com/live/ABHotUpdates/|https://core-gmc.freefiremobile.com/live/ABHotUpdates/|6a424c8e961f5b2ca2bb70259b5a2685",
    107: "1.caeafc5795425ebd",
    108: GGRE_DATA_108,
}

def build_login_and_data_payloads(
    access_token: str, open_id: str, platform: Any, game_version: str,
    lang_code: str = "en", region: str = "SG", client_ip: Optional[str] = None,
    device_id: Optional[str] = None, device_profile: Optional[Dict[str, Any]] = None,
    jwt_token: Optional[str] = None,
) -> Tuple[bytes, bytes]:
    device_id = device_id or f"Google|{uuid.uuid4()}"
    plat_str = str(platform)
    plat_int = int(platform) if str(platform).isdigit() else 4
    now_str_val = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    region = "SG"  # SG-only policy (user order 2026-12-19)
    reg_upper = region.upper()
    # client_ip (field 20) = REGION-APPROPRIATE pool IP (section 33.2,
    # 2026-12-19): the version-config's client_ip is NOT trustworthy for
    # region assignment — it is a fixed US datacenter address (probed
    # 136.67.3.206, Google Oregon) or an echo of the connection; either
    # way the server then geo-locks by it/connection and LK connections
    # came back IND-locked (live home runs). The proven generator and
    # the PANKAJ tool both send regional pool IPs, and the server honors
    # a plausible ISP-range f20 over the TCP source (his BD creates from
    # an LK connection stayed BD). Explicit caller value wins; otherwise
    # geo-verified REGIONAL_IPS (SG list verified 2026-12-12); IND uses
    # the INDIA_IPS pool.
    if not client_ip or client_ip == "direct" or client_ip not in REGIONAL_IPS["SG"]:
        # SG-only policy: field20 is always a geo-verified Singapore pool
        # IP; any other value (echo, datacenter, other region) is ignored.
        client_ip = random.choice(REGIONAL_IPS["SG"])

    major_login = dict(_REAL_CLIENT_PROFILE)
    # section 33 (2026-12-18): field57/74/77/90/91/107 follow the third-party
    # stack that completed a full BD chain live today: static field57,
    # Garena-package install dirs, no area fields, static vercfg f107.
    # The old per-device md5/dir derivations and live-ver.php f107 are
    # retained in git history; re-diversify only after live re-verification.
    major_login[107] = "1.caeafc5795425ebd"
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
    # Server-side screen consistency: screen and FIELD_22 must be a
    # MATCHED PAIR (section 33, 2026-12-18). The 1666x750 + old-blob and
    # the proven 1672x750 + current-blob pairs are the accepted
    # combinations; mixing (e.g. 1672 with the old blob) is rejected with
    # BR_AUTH_ABNORMAL_GAME_CLIENT. This module pins the proven
    # 1672x750 + current FIELD_22 pair and overrides env profiles.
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
    # section 33: default screen is the profile's 1672x750 — the pair proven
    # with FIELD_22 in the 2026-12-18 full-chain run (the old 1666x750 pin
    # was verified against the OLD FIELD_22 and died with the key rotation).
    major_login.update({
        3:   now_str_val,
        7:   str(game_version),
        19:  device_id,
        20:  client_ip,
        21:  lang_code,
        22:  str(open_id),
        23:  plat_str,
        26:  reg_upper,
        29:  str(access_token),
        83:  "2019121492",
        99:  plat_str,
        100: plat_str,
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

    # GetLoginData payload: dedicated profile (proven 2026-12-18); field 29
    # carries the JWT when known (RishuXMaJor convention), else access_token.
    auth_field_29 = str(jwt_token) if jwt_token else str(access_token)
    get_login_data = dict(_GET_LOGIN_DATA_PROFILE)
    get_login_data.update({
        3:   now_str_val,
        7:   str(game_version),
        19:  device_id,
        20:  client_ip,
        21:  lang_code,
        22:  str(open_id),
        23:  plat_str,
        26:  reg_upper,
        29:  auth_field_29,
        83:  "2019121492",
        99: "0",
        100: plat_str,
    })
    # field7 must be the INSTALLED package versionName — the OFFICIAL pair
    # with field83 (OFFICIAL_VERSION_CODE) and the MSDK UA slot5 — NOT the
    # vercfg remote_version. Live2026-12-1913:01: remote_version flipped to
    #1.135.6 and MajorLogin answered BR_USING_VERSION_NOT_ALLOW for the
    # combination field7=1.135.6 + field83=2019121492 + UA "app1.135.1
    #2019121492": no real client can send that mix (hot-update rv is not a
    # versionName; see OFFICIAL_VERSION_* above).
    major_login[7] = OFFICIAL_VERSION_NAME
    major_login[83] = OFFICIAL_VERSION_CODE
    get_login_data[7] = OFFICIAL_VERSION_NAME
    get_login_data[83] = OFFICIAL_VERSION_CODE
    if isinstance(device_profile, dict):
        if device_profile.get("system_software"):
            get_login_data[8] = str(device_profile["system_software"])
        if device_profile.get("gpu_renderer"):
            get_login_data[17] = str(device_profile["gpu_renderer"])
        if device_profile.get("gpu_version"):
            get_login_data[18] = str(device_profile["gpu_version"])
        if device_profile.get("model"):
            get_login_data[25] = str(device_profile["model"])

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
            # Field contract: see proven-2026-12-18 note below.
            # Contract as proven live 2026-12-18 (third-party BD full-chain
            # run): no region(4)/editor(10)/is_newbie(17)/register_time(19);
            # using_version(16)=3; f14 = KEYSTREAM-xor(open_id) (KEYSTREAM
            # identical to ours); f20 = client version; f22 = FIELD_22 (the
            # 1672-screen pair).
            fields = {
                1: cand,
                2: access_token,
                3: open_id,
                5: 102000007,
                6: 4,
                7: 1,
                13: 1,
                14: field14,
                15: str(lang),
                16: 3,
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
            # ReleaseVersion follows WIRE_RELEASE_VERSION (OB56, section 33):
            # the old OB55 pin died with the route removal on 2026-12-18.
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
            # loginbp routes by ReleaseVersion; wire = OB56 (section 33).
            # Under the old request key OB56 answered gate500/SignError1;
            # with the current key the route answers the app layer
            # (LoginRes: jwt@8, server_url@10, account_id@1).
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
            # ReleaseVersion follows WIRE_RELEASE_VERSION (OB56, section 33).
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

    def choose_newbie_choice(self, access_token: str, jwt_token: str, login_url: str, release_version: str,
                             account_id: Optional[int] = None) -> bool:
        auth_token = jwt_token or access_token
        # Payload as proven live 2026-12-18: {1: account_id, 2: 3, 3: choice}.
        proto = create_proto({1: int(account_id or 1), 2: 3, 3: 3})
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
            # ReleaseVersion follows WIRE_RELEASE_VERSION (OB56, section 33).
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
            # clientbp edge accepts OB56 with the current request key
            # (the pre-rotation 401s were stale-key artifacts).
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
            # clientbp routes by ReleaseVersion like MajorLogin:
            # wire = OB56 (section 33).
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
        region: str = "SG",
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
        region = "SG"  # SG-only policy (user order 2026-12-19)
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
                # SG-only policy: field20 always a Singapore pool IP.
                client_ip = random.choice(REGIONAL_IPS["SG"])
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
                #2026-12-21: STOP overwriting the cluster hint. The JWT
                # is host-bound — forcing ppmainecoonghj on an IND-hinted
                # account made every clientbp call answer401 "signature
                # is invalid". Keep the server-returned host as-is.
                if "ppmainecoonghj.com" not in str(server_url_raw):
                    if callback:
                        callback(f"[INFO] cluster hint from server: {server_url_raw}")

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
                        _bind = str(_claims.get("lock_region")
                                    or _claims.get("note_region") or "").upper()
                        if not _bind:
                            # no binding at all = broken registration
                            # (gateway 0b-rejects it forever) -> retry
                            if callback:
                                callback("[WARN] no region binding -> retrying account")
                            continue
                        # ChooseRegion refused the move (geo-lock: guests
                        # from an LK IP come back IND-locked; cross-region
                        # moves answer 400/401). The server binding is
                        # authoritative — keep the account in ITS locked
                        # region instead of discarding the attempt.
                        if _bind == "SG":
                            region = _bind
                            if callback:
                                callback(f"[WARN] region move refused -> "
                                         f"accepting server region {region}")
                        elif callback:
                            callback(f"[WARN] server region {_bind} ignored "
                                     f"(SG-only policy)")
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
                func_addrs = "202.81.106.94:39699"   # Garena SG (SG-only)
                info_addrs = "202.81.106.13:39801"

                if active_mode:
                    # In-Game Activation Handshake (GetLoginData)
                    try:
                        # section 33: rebuild the data payload now that the JWT
                        # is known — field 29 carries the JWT (proven 2026-12-18).
                        _, login_payload = build_login_and_data_payloads(
                            access_token, open_id, platform, game_version, lang, region,
                            client_ip, device_id=device_id, device_profile=dev_prof,
                            jwt_token=jwt_token,
                        )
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
                        api.choose_newbie_choice(access_token, jwt_token, login_url, release_v,
                                                 account_id=account_id)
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
                        "server_url": ("https://clientbp.ppmainecoonghj.com"
                                       if "ppmainecoonghj.com" not in str(server_url_raw)
                                       else server_url_raw),  # SG-only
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
                        "server_url": ("https://clientbp.ppmainecoonghj.com"
                                       if "ppmainecoonghj.com" not in str(server_url_raw)
                                       else server_url_raw),  # SG-only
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
        region: str = "SG",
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
    res = AccountGenerator.generate_batch(count=4, region="SG", prefix="HZU", callback=_print_cb)
    print(f"\nCompleted! Generated {len(res)} accounts.")
    for r in res:
        print(f"UID: {r['uid']} | Password: {r['password']} | Name: {r['name']}")
