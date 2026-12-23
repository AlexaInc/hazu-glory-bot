import sys, asyncio, httpx, random, json, socket, struct, time, os, uuid, threading
import itertools, secrets, traceback, base64, collections, math
import requests, hmac, string, hashlib
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any
if sys.platform == 'win32':
    try:
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
else:
    try:
        import resource
        _soft_fd, _hard_fd = resource.getrlimit(resource.RLIMIT_NOFILE)
        _target_fd = min(65535, _hard_fd) if _hard_fd and _hard_fd > 0 else 65535
        if _soft_fd < _target_fd:
            resource.setrlimit(resource.RLIMIT_NOFILE, (_target_fd, _hard_fd))
    except Exception:
        pass
    try:
        import uvloop
        uvloop.install()
    except Exception:
        pass
import warnings
warnings.filterwarnings('ignore')
try:
    import urllib3
    urllib3.disable_warnings()
except Exception:
    pass
from google_play_scraper import app as play_scraper
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from protobuf_decoder.protobuf_decoder import Parser
from message_ids import MESSAGE_ID_TO_NAME
from cs_state import (CSMatchStateMachine, build_homer_content,
                      build_homer_cast_body,
                      parse_gri_phase, SKILL_HOMER, _join_identity,
                      _subject_entity,
                      # gun play (ref toolsudp ActiveSession): bodies + gates
                      build_purchase, build_switch_weapon, build_start_fire,
                      build_stop_fire, CMD_PURCHASE, CMD_CHANGE_INVENTORY,
                      CMD_START_FIRE, CMD_STOP_FIRE, CS_BUY_ITEMS, CLIP_SIZE,
                      FIRE_REACH_DISTANCE, FIRE_INTERVAL_S, FIRE_BURST_TICKS,
                      PHASE_PREPARE, PHASE_FIGHT, SPAWN_PHASE, ACTIVE,
                      MAX_POSITION_AGE_S)
try:
    import JXETeam_pb2 as JXE_XT
    import JXEFF_pb2 as JXE_X
except ImportError:
    import JXE_XT
    import JXE_X
import thunderFF_pb2
import match_pb
try:
    import reqClan_pb2
    _CLAN_PB_AVAILABLE = True
except Exception:
    _CLAN_PB_AVAILABLE = False

class _StubState:

    def __init__(self):
        self.accounts = {}
        self.account_workers = {}
        self.account_credentials = {}
        self.refresh_callbacks = {}
        self.auth_to_game_id = {}
        self.game_to_auth_id = {}
        self.logs = []

    def log(self, *a, **k):
        pass

    def register_account(self, **k):
        pass

    def update_status(self, *a, **k):
        pass

    def update_exp(self, *a, **k):
        pass

    def increment_match(self, *a, **k):
        pass

    def increment_match_started(self, *a, **k):
        pass

    def is_paused(self, *a):
        return False

    def toggle_pause(self, *a):
        return False

    def register_writer(self, *a, **k):
        pass

    def unregister_writer(self, *a, **k):
        pass

    def close_writers_for_account(self, *a, **k):
        pass
bot_state = _StubState()

def set_bot_state(state):
    global bot_state
    bot_state = state

async def start_web_dashboard(*a, **k):
    return None
HEX_KEY = '2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3'
API_KEY = HEX_KEY.encode()
REGION_LANG = {'SG': 'en'}  # SG-only policy (user order 2026-12-19)
WEB_HOST = '0.0.0.0'
WEB_PORT = 20333
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_FILE = os.path.join(CURRENT_DIR, 'accounts.json')
TOKEN_CACHE_FILE = os.path.join(CURRENT_DIR, 'token_cache.json')
DEVICES_FILE = os.path.join(CURRENT_DIR, 'devices.json')
CLAN_STATE_FILE = os.path.join(CURRENT_DIR, 'clan_state.json')
GLORY_FILE = os.path.join(CURRENT_DIR, 'glory.json')
TEAMS_DIR = os.path.join(CURRENT_DIR, 'teams')
TOKEN_CACHE_TTL = 21600
START_MATCH_INTERVAL = 0.15
NEW_MATCH_DELAY = 0.005
MAX_CONCURRENT_MATCHES = 0
MAX_MATCH_DURATION = 1500
MATCH_IDLE_TIMEOUT = 22.0
# CS: a lost round respawns the whole squad next round — 'all out' only
# means the SERIES is over once round events go quiet this long.
CS_SERIES_QUIET_S = 20.0
EXP_REFRESH_INTERVAL = 30.0
EXP_REFRESH_AFTER_MATCH_DELAY = 4.0
MAX_CONSECUTIVE_PARSE_FAILURES = 5
NON_MATCH_RECONNECT_DELAY = 0.1
BR_MODE_ID = 1
BR_MAP_ID = 1

# ---------------------------------------------------------------
# HAZU MATCH MODE / PLAYER ENV (mirrors app.py MATCH_MODES / PLAYER_ENVS)
# ---------------------------------------------------------------
MATCH_MODES = {
    'BR_RANKED': {'mode_id': 1, 'match_mode': 1, 'cs_flag': 0, 'label': 'BR Ranked'},
    # CS_RANKED queue — two-stage root cause, both user-proven on phone
    # (2026-12-15): (1) it first sent (game_mode=1, match_mode=2), the BR
    # RANKED assignment (ref br_rank_startup: "BR RANK requested:
    # game_mode=1 match_mode=2") — squads silently queued BR, profile BR
    # rank climbed, CS rounds never ran. Fixed to game_mode 15. (2) 15/1
    # then played CASUAL Clash Squad (user: "played clash squad casual,
    # friend list shows online, not in-match") — match_mode 1 is the
    # casual CS queue (ref skilluse.br_create_squad_pkt f3=15 f9=1
    # f13=1). CS RANK = game_mode 15 + match_mode 6 (ref homer_player
    # _CS_RANK_MODE = 6 "ranked match mode (CS RANK)"; CS-RANK join body
    # "GameMode 15 + ranked MatchMode6"). The server echoes the request
    # into the found-frame assignment ((1,2)->mm2, (15,1)->mm1), so the
    # queue request must carry 15/6; the UDP join is frame-driven and
    # sends the assigned match_mode (6) automatically.
    'CS_RANKED': {'mode_id': 15, 'match_mode': 6, 'cs_flag': 1, 'label': 'CS Ranked'},
    # Casual Clash Squad queue (15/1 — ref skilluse.br_create_squad_pkt).
    # cs_flag=1 -> CS join + Homer paths only; mode_id 15 is never BR's
    # game_mode 1, so no BR fallback is possible.
    'CS_NORMAL': {'mode_id': 15, 'match_mode': 1, 'cs_flag': 1, 'label': 'Normal Clash Squad'},
}
DEFAULT_MODE = 'BR_RANKED'

EMULATOR_PROFILE = {
    'brand': 'Google',
    'model': 'Google sdk_gphone64_x86_64',
    'gpu_renderer': 'Android Emulator OpenGL ES Translator (Google SwiftShader)',
    'gpu_version': 'OpenGL ES 3.0 (4.5.0)',
    'system_software': 'Android OS 12 / API-31 (SP1A.210812.016)',
    'processor_details': 'AMD Ryzen 5 5600X 6-Core Processor | 3700 | 12',
    # Screen re-pinned to 1672x750 at login-build time (engine-family server
    # check, see _build_real_login_fields); kept coherent here.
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

# uid -> {'mode': 'BR_RANKED', 'env': 'emulator'}   (set at launch, autoloaded from team file)
_ACCOUNT_LAUNCH_PROFILE: Dict[str, Dict[str, str]] = {}


def set_account_launch_profile(uid, mode: str = DEFAULT_MODE, player_env: str = DEFAULT_ENV):
    key = str(uid)
    m = str(mode or DEFAULT_MODE).upper()
    if m not in MATCH_MODES:
        m = DEFAULT_MODE
    e = str(player_env or DEFAULT_ENV).lower()
    if e not in PLAYER_ENVS:
        e = DEFAULT_ENV
    _ACCOUNT_LAUNCH_PROFILE[key] = {'mode': m, 'env': e}
    return _ACCOUNT_LAUNCH_PROFILE[key]


def get_account_launch_profile(uid) -> Dict[str, str]:
    return _ACCOUNT_LAUNCH_PROFILE.get(str(uid), {'mode': DEFAULT_MODE, 'env': DEFAULT_ENV})


def mode_ids(mode: str = DEFAULT_MODE):
    """-> (mode_id, match_mode, cs_flag)"""
    prof = MATCH_MODES.get(str(mode or DEFAULT_MODE).upper(), MATCH_MODES[DEFAULT_MODE])
    return prof['mode_id'], prof['match_mode'], prof['cs_flag']
LAST_LOGIN_ERROR = ''
ANTI_AFK_MIN_INTERVAL = 1.8
ANTI_AFK_MAX_INTERVAL = 3.5
# Bug A: the emulator-only ranked pool (Garena platform split) pops on a
# ~2-minute tick; the old 45s/12x10s caps cancelled the queue just before
# every pop ("often never finds a match"). Mobile pools pop in seconds, so
# the longer hold is harmless there. Measured: emulator squads matched at
# ~78-123s after queueing once these caps exceeded the pool tick.
MATCH_SEARCH_TIMEOUT = 180.0
MATCH_WATCHDOG_CHECK = 10.0
REGION_ROTATION_LIST = ['SG']  # SG-only policy: Singapore is the only region
REGION_ROTATE_EVERY_N = 2
MAX_SEARCH_ATTEMPTS = 24
SAFE_PLAY_MODE = True
BYPASS_TIMING_JITTER = True
BYPASS_PACKET_JITTER = True
BYPASS_HELLO_DELAY = True
BYPASS_KA_JITTER = True
ENABLE_SPEED_MOVEMENT = False
MOVEMENT_SPEED_MIN = 1.0
MOVEMENT_SPEED_MAX = 1.4
MOVEMENT_PATTERN = 'circle'
MOVEMENT_TICK_MS = 240
MOVEMENT_RADIUS = 180
MOVEMENT_UPDATE_SPEED_EVERY = 4.0
MOVEMENT_STATE_IDLE_CHANCE = 0.1
MOVEMENT_STATE_WALK_CHANCE = 0.28
MOVEMENT_STATE_RUN_CHANCE = 0.32
MOVEMENT_STATE_SPRINT_CHANCE = 0.1
MOVEMENT_STATE_JUMP_CHANCE = 0.08
MOVEMENT_STATE_CROUCH_CHANCE = 0.06
MOVEMENT_STATE_PRONE_CHANCE = 0.06
ENABLE_HTTP_PING = True
PING_INTERVAL = 20.0
PING_TIMEOUT = 8.0
PING_URL = 'https://loginbp.ppmainecoonghj.com/Ping'
PING_REAL_IP = '103.109.214.211'
FALLBACK_UID = ''
FALLBACK_PASSWORD = ''
TEAM_MODE = True
TEAM_SIZE = 4
TEAM_BOTS = 4

# --- GS gateway handshake (RE from global-metadata: t6305 Proto enum, CONFIRMED) ---
# The official client announces join/start readiness to the room/gateway on the
# functional connection. Without these the game server never issues the
# inbound JOIN_MATCH(100) join request, so the round never starts
# (live symptom: 2001 seq 0 while only cmd1/2/3 pings arrive).
GS_JOIN_READY = 20            # Proto_GS_JOIN_READY         (t6305 value CONFIRMED)
GS_START_GAME_READY = 18      # Proto_GS_START_GAME_READY   (t6305 value CONFIRMED)
# Default OFF: the first live test (17:27 match) sent these empty-payload
# envelopes with no observable server effect (no JOIN_MATCH elicited, 2001
# keepalives vanished) — kept only as an env-gated A/B experiment.
GS_HANDSHAKE_ENABLED = os.environ.get('HAZU_GS_HANDSHAKE', '0') == '1'
_FUNC_WRITERS: Dict[str, Any] = {}   # bot_uid -> functional gateway StreamWriter


async def gs_send_frame(bot_uid, msg_id, key, iv, region):
    """Send a GS gateway envelope {1: msg_id} on the functional connection.

    Payload is intentionally empty: metadata exposes no per-message body class
    for these Proto ids, so no fields are invented. Disable: HAZU_GS_HANDSHAKE=0.
    """
    w = _FUNC_WRITERS.get(str(bot_uid))
    if (w is None) or (not GS_HANDSHAKE_ENABLED):
        return False
    try:
        pkt = create_packet(create_proto({1: int(msg_id)}).hex(),
                            _sq_prefix('05', str(region or 'BD').upper()), key, iv)
        w.write(pkt)
        try:
            await w.drain()
        except Exception:
            pass
        return True
    except Exception as _e:
        print_info(f'[GS] send id={msg_id} failed uid={bot_uid}: {_e}')
        return False
USER_GAME_UID = ''
CLAN_ID = ''
AUTO_JOIN_CLAN = False
# Response markers that mean "already in / already requested" (parity
# with the reference engine's _CLAN_ALREADY_MARKERS).
_CLAN_ALREADY_MARKERS = ('SAME_CLAN_REQUEST', 'ALREADY_IN', 'ALREADY_JOINED',
                         'ALREADY_IN_CLAN', 'CLAN_ALREADY_JOINED')
TEAM_PEER_WAIT_TIMEOUT = 10.0
TEAM_CREATE_WAIT = 0.2
TEAM_INVITE_CYCLE_WAIT = 0.2
TEAM_INVITE_MAX_TIME = 30.0
# Anti-storm (field log 2026-12-13 16:52-17:52): once the invite path is
# dead the old loop fired ~96 invite packets + a full squad relogin every
# ~31s for an hour — the server then drops ALL invite ops from the gateway
# silently (no len-15 ack, no push to the target), which also poisoned the
# next fresh squad. Cap the invite packets per form attempt and space the
# auto-rebuilds exponentially instead.
TEAM_INVITE_OPS_BUDGET = 12
SQUAD_RESTART_BACKOFF_BASE = 60.0
SQUAD_RESTART_BACKOFF_MAX = 600.0
TEAM_HEARTBEAT_INTERVAL = 0.8
TEAM_IDLE_ITERS_TEAM = 340
TEAM_MEMBER_START_DELAY = 0.15
TEAM_FINAL_WAIT = 0.1
# Squad room consensus: every bot has its own gateway connection, so Garena can hand out
# a different room per connection. Joining different rooms is exactly what makes "only one
# player appear in the match" while the others stay in the team lobby.
SQUAD_ROOM_CONSENSUS = True
# If a member never receives its own match-found, reuse the leader's room parameters
# (match code / udp key / server). The match token from match-found is room-scoped, so
# this is best-effort — it is logged loudly when used.
SQUAD_SHARE_LEADER_ROOM = True
SQUAD_LEADER_ROOM_WAIT = 3.0
# A leader room publish older than this belongs to the PREVIOUS match (the
# requeue cycle is ~5s). Following a stale publish splits the squad: members
# are forced into the leader's OLD room with the OLD token while the leader
# itself moves to the NEW room -> the server disbands within seconds and the
# squad requeues forever (the churn that also draws ban attention).
_LEADER_ROOM_FRESH_S = 4.0
# run#21 SG found-push fallback latch — MUST be module scope: the ADOPTS
# branches live in functional_battle_royale (NOT _member_match_trigger,
# which ends at line ~6766), so a function-local name there resolves as a
# global and raises NameError (45x at run#23 login). Per-uid + epoch-keyed: each
# account adopts at most once per team epoch (a single shared key would
# let the first adopter lock out the other squad mates — run#23 1/3); item assignment never
# rebinds the name, so no nonlocal is needed anywhere.
_ADOPTED_ROOM = {}
# OB56 §30: server reply `0b00000004100b200b` = INITFAIL {2:11,4:11}
# "cannot identify account" (bad st / bad aes keys / unparseable init).
# Reconnecting with the SAME broken init never works — the rapid cycles
# get the account banned (flow#17 live:3 accounts dead in4s). Record the
# hit; the session-end handler STOPS the worker instead of cycling.
_INITFAIL_TS: dict = {}


def _leader_room_fresh(lroom, now=None, window=None) -> bool:
    """True only for a leader room publish from the CURRENT match."""
    if not lroom or not isinstance(lroom, dict):
        return False
    try:
        at = float(lroom.get('at') or 0)
    except Exception:
        return False
    if at <= 0:
        return False
    win = _LEADER_ROOM_FRESH_S if window is None else float(window)
    t = time.time() if now is None else float(now)
    return (t - at) <= win
TEAM_READY_DELAY = 0.1
_accept_friend_request = True
DEBUG_TEAM_PACKETS = True  # formation diagnosis: log decoded team frames
# HAZU_FRAME_LOG=1 -> hex-dump EVERY inbound gateway frame (and the team
# start-match packet). Used to diagnose matchmaking: shows exactly what the
# server answers during a search instead of only what we send.
FRAME_LOG = os.environ.get('HAZU_FRAME_LOG', '0') == '1'
# CS diagnostic: log the first occurrence of every non-basic UDP cmd seen in a
# match (round/skill/damage messages) so the CS state machine can be built
# from observed, real frames.
CS_FRAME_DIAG = os.environ.get('HAZU_CS_DIAG', '0') == '1'


def _jwt_account_id(jwt_token):
    """Game account id from a login JWT.

    MajorLogin field 1 occasionally comes back empty in production; using the
    guest uid as fallback made the gateway reject the session (0b frame) and
    the squad stuck at 3/4. The JWT claims carry the authoritative id.
    """
    try:
        p = str(jwt_token).split('.')[1]
        p += '=' * (-len(p) % 4)
        v = json.loads(base64.urlsafe_b64decode(p)).get('account_id')
        return int(v) if v else None
    except Exception:
        return None

def bypass_jitter(base, spread=0.35):
    if not (SAFE_PLAY_MODE and BYPASS_TIMING_JITTER):
        return base
    return max(0.02, base + random.uniform(-spread, spread))

def bypass_packet_jitter(base, spread_ratio=0.35):
    if not (SAFE_PLAY_MODE and BYPASS_PACKET_JITTER):
        return base
    return max(0.05, base + random.uniform(-base * spread_ratio, base * spread_ratio))

def bypass_hello_delay():
    if not (SAFE_PLAY_MODE and BYPASS_HELLO_DELAY):
        return 0.0
    return random.uniform(0.005, 0.02)

def bypass_ka_jitter(base=3.0):
    if not (SAFE_PLAY_MODE and BYPASS_KA_JITTER):
        return base
    return max(2.0, base + random.uniform(-0.5, 0.8))

def bypass_human_reconnect_delay(attempt):
    if not (SAFE_PLAY_MODE and BYPASS_TIMING_JITTER):
        return min(attempt * 0.15, 0.5)
    return max(0.05, min(attempt * 0.15, 0.5) + random.uniform(-0.04, 0.08))
GEN_uVer = '2022.3.47f1'
GEN_GameVer = '1.135.4'  # current official remote_version (ver.php 2026-12-17)
GEN_ReleaseVer = 'OB56'
# Wire ReleaseVersion pin for loginbp/clientbp HTTP endpoints (mirrors
# guest_generator.WIRE_RELEASE_VERSION): latest_release_version (OB56)
# stays the payload/jwt claim value, but the request HEADER stays on the
# OB56 on the wire (section 33): OB55 route removed 2026-12-18; the
# old OB56-500s were a stale request-key artifact, not a route gate.
WIRE_RELEASE_VERSION = 'OB56'
GEN_UaUnity = f'UnityPlayer/{GEN_uVer} (UnityWebRequest/1.0, libcurl/8.5.0-DEV)'
GEN_Hkey = '2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3'
GEN_Akey = GEN_Hkey.encode()
GEN_SharedCookie = 'datadome=nmP601L~4DvFBNemgIhE2d3Y~tR68_GHUaV8WhUdKLhjg74S_YsRWpOCnYL8cNtz58Olr_SEm1GSttQImpJO1j15k2AGGY~bFDp0hfrk6p0Dv_JZSGXJUGhhY_QsQ~5H'
GEN_UserAgents = ['GarenaMSDK/4.0.44(Redmi Note 12 Pro;Android 13;bn;BD;app 1.135.1 2019121492;)', 'GarenaMSDK/4.0.44(Samsung SM-M135F;Android 13;bn;BD;app 1.135.1 2019121492;)', 'GarenaMSDK/4.0.44(Realme RMX3630;Android 12;bn;BD;app 1.135.1 2019121492;)', 'GarenaMSDK/4.0.44(Vivo V2149;Android 13;en;BD;app 1.135.1 2019121492;)', 'GarenaMSDK/4.0.44(OnePlus CPH2411;Android 13;en;BD;app 1.135.1 2019121492;)']
GEN_GgreBlob = bytes.fromhex('4747524501010100790200000d06c15740cedbcaf4093f3de6f36bc422fcaac1edfaf5ee123f3623021f22d460b38d1a6039c4eb07e8db1f12500de4977b891ea3d538bf93ace5a079c8ac24a1b1da910fc6efb817a92055506d6227a97463010bfd9545008ad0253a48e2a2ddb2e22177573c7ae57be14989d27017019a435e2a31f3aaad3f26f520550e07e57e1be3c3bd20a127a363c2e5e7d64ae6885338d47250e82911b7c0d60ebfe2bf6a88d9dfced8632b4bee3255c0a82ab09f8b067de17d50750f5f9e81cb70e3ff36f97691a0932d469c3ba1c3cee98e770b61a3c9676837dc03ddf44e8eda525101f28a670e93a890eacb6d047651649954a6951860205cfcf29e1ebd2dc70a64aba96ffadff018e6a5c538e9f8b8e0e9646d7e044e871f7ffd04a7bd458afa65b5f8029451b27cd2d40bc139743462ab982d2c0ebaf3e0d4885b7d7191332d45920871eb12f6127b95a5830438eb0f9a9a9620362507506ca43fa46eb3acac0ec8cd89895f172a16b7313656411e38e0b536413c340836f649c9517c6f494b59e39c9db444573b870afc7aeb80c9caa37df649894c731b266beaaed578fefb6be1b1a6ffe5d3509829bcd1863682199fe0ad844bf718775d93c979693901d36755b266f0d56f395889bceaa6cce406c15b963b15e3832ce26d0c5873211dca4d6c7037084d1c18797c3fa82294ca20223da7d7d93aad92e8f19695c4a82cb24691dad3aa86f567618c4977cfdea0c88d100d488b60f2df6b36f879f2d17744268ae2eebf92fa5f1b7641d7f51750c3b7605798827df5863d5caf7827d27e82f544827d25f9f9496e1ed0ff97f306aa30dbfc4d44432f1660918c1bbe8bcb885d3b4e7a640609e2872894611f6bad92c9b9f3891573199234059725b776a2eb8e445b3f3cc9c59017a865f8fe1f1e7505ae62c4b26b5b099aaae2fdfff8d93a01')
GEN_LoginDataApi = 'http://148.113.25.200:2849/getlogindata'

def _gen_veraddr():
    r = httpx.get('https://version.ggwhitehawk.com/live/ver.php', params={'version': '1.135.4', 'lang': 'bn', 'device': 'android', 'channel': 'android', 'appstore': 'googleplay', 'region': 'BD', 'whitelist_version': '1.3.0', 'whitelist_sp_version': '1.0.0'}, timeout=15, verify=False)
    d = r.json()
    Ob = d['remote_version']
    Ver = d['latest_release_version']
    LoginBp = d['server_url'].replace('https://', '').replace('http://', '').rstrip('/')
    return (Ver, Ob, LoginBp)
GEN_NAME_PREFIX = 'HAZU_'

def _gen_name():
    chars = string.ascii_lowercase + string.digits
    return GEN_NAME_PREFIX + ''.join(random.choices(chars, k=4))

def _gen_pwd():
    return ''.join(random.choices('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789', k=64))

def _gen_sig(payload):
    return hmac.new(GEN_Akey, payload.encode(), hashlib.sha256).hexdigest()

def _gen_reg(app_ver):
    Pwd = _gen_pwd()
    UaStr = random.choice(GEN_UserAgents)
    Url = 'https://100067.connect.garena.com/api/v2/oauth/guest:register'
    Data = {'app_id': 100067, 'client_type': 2, 'password': Pwd, 'source': 2}
    Text = json.dumps(Data, separators=(',', ':'))
    Sig = _gen_sig(Text)
    Hdr = {'User-Agent': UaStr, 'Authorization': f'Signature {Sig}', 'Cookie': GEN_SharedCookie, 'Accept': 'application/json', 'Content-Type': 'application/json; charset=utf-8', 'Host': '100067.connect.garena.com', 'Connection': 'Keep-Alive', 'Accept-Encoding': 'gzip'}
    r = requests.post(Url, headers=Hdr, data=Text, verify=False, timeout=25)
    j = r.json()
    if 'data' in j and 'uid' in j['data']:
        return (j['data']['uid'], Pwd, Sig)
    raise Exception(f'Reg failed: {j}')

def _gen_accs(uid, pwd, app_ver):
    UaStr = random.choice(GEN_UserAgents)
    Url = 'https://100067.connect.garena.com/api/v2/oauth/guest/token:grant'
    Hdr = {'User-Agent': UaStr, 'Accept': 'application/json', 'Content-Type': 'application/json; charset=utf-8', 'Host': '100067.connect.garena.com', 'Connection': 'Keep-Alive', 'Accept-Encoding': 'gzip'}
    Prm = {'client_id': 100067, 'client_secret': GEN_Hkey, 'client_type': 2, 'device_id': '', 'password': pwd, 'response_type': 'token', 'uid': uid}
    payload = json.dumps(Prm, separators=(',', ':'))
    r = requests.post(Url, headers=Hdr, data=payload, verify=False, timeout=25)
    j = r.json()
    if 'data' in j and 'access_token' in j['data']:
        return (j['data']['access_token'], j['data']['open_id'])
    raise Exception(f'Token grant failed: {j}')

def _gen_crvr(n):
    if n < 0:
        return b''
    H = []
    while True:
        S = n & 127
        n >>= 7
        if n:
            S |= 128
        H.append(S)
        if not n:
            break
    return bytes(H)

def _gen_f_vint(f, v):
    return _gen_crvr(f << 3 | 0) + _gen_crvr(v)

def _gen_f_str(f, s):
    enc = s.encode() if isinstance(s, str) else s
    return _gen_crvr(f << 3 | 2) + _gen_crvr(len(enc)) + enc

def _gen_f_bytes(f, b):
    return _gen_crvr(f << 3 | 2) + _gen_crvr(len(b)) + b

def _gen_enaes(hex_data):
    key = bytes([52, 62, 33, 63, 68, 77, 70, 42, 52, 85, 43, 58, 84, 36, 46, 52])
    iv = bytes([116, 114, 117, 49, 42, 101, 78, 33, 116, 73, 67, 46, 98, 125, 106, 126])
    cipher = AES.new(key, AES.MODE_CBC, iv)
    return cipher.encrypt(pad(bytes.fromhex(hex_data), AES.block_size)).hex()

def _gen_encode_open_id(open_id):
    ks = [48, 48, 48, 50, 48, 49, 55, 48, 48, 48, 48, 48, 50, 48, 49, 55, 48, 48, 48, 48, 48, 50, 48, 49, 55, 48, 48, 48, 48, 48, 50, 48]
    return ''.join((chr(ord(c) ^ ks[i % len(ks)]) for i, c in enumerate(open_id))).encode('latin1')

def _gen_majreg(nick, access_tok, open_id, pwd, host, ob, device_id=None):
    Url = f'https://{host}/MajorRegister'
    # Field contract = the set proven live 2026-12-18 (section 33):
    # no 4/17/19, 16=using_version 3, 15=LANGUAGE (BD -> bn),
    # 20=current remote_version (the fetched `ob`), 22=current
    # FIELD_22 blob. GEN flow is BD-pinned (veraddr region=BD).
    fields = {1: nick, 2: access_tok, 3: open_id, 5: 102000007, 6: 4, 7: 1, 13: 1, 14: _gen_encode_open_id(open_id), 15: REGION_LANG.get('BD', 'bn'), 16: 3, 20: str(ob or GEN_GameVer), 21: 1, 22: GEN_GgreBlob}
    body = b''
    for k, v in fields.items():
        if isinstance(v, int):
            body += _gen_f_vint(k, v)
        elif isinstance(v, bytes):
            body += _gen_f_bytes(k, v)
        else:
            body += _gen_f_str(k, v)
    Payload = bytes.fromhex(_gen_enaes(body.hex()))
    Hdr = {'User-Agent': GEN_UaUnity, 'Accept': '*/*', 'Accept-Encoding': 'deflate, gzip', 'Authorization': 'Bearer', 'X-GA': 'v1 1', 'X-GA-SV': str(int(time.time())), 'ReleaseVersion': WIRE_RELEASE_VERSION, 'Content-Type': 'application/x-www-form-urlencoded', 'X-Unity-Version': GEN_uVer, 'Host': host, 'Connection': 'Keep-Alive'}
    return requests.post(Url, headers=Hdr, data=Payload, verify=False, timeout=25)

def _gen_check_active(uid, pwd):
    try:
        r = requests.get(GEN_LoginDataApi, params={'uid': uid, 'pass': pwd}, timeout=20, verify=False)
        return r.json()
    except Exception:
        return {}

def _gen_save_account(uid, pwd):
    filename = ACCOUNTS_FILE
    accounts = []
    if os.path.exists(filename):
        try:
            with open(filename, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    accounts = data
        except Exception:
            accounts = []
    for acc in accounts:
        if str(acc.get('uid')) == str(uid):
            return
    accounts.append({'uid': str(uid), 'password': str(pwd)})
    try:
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(accounts, f, indent=2)
    except Exception as e:
        print(f'  Save error: {e}')

def _gen_one_account(ver, ob, host):
    Uid, Pwd, Sig = _gen_reg(ver)
    AccessTok, OpenId = _gen_accs(Uid, Pwd, ver)
    sfx = ''.join(random.choices(string.ascii_lowercase + string.digits, k=4))
    tag = GEN_NAME_PREFIX.strip().rstrip('_')
    candidates = [f'{tag}_{sfx}', f'{tag}{sfx}', f'vai_{sfx}']
    reg_ok = False
    Nick = candidates[-1]
    for cand in candidates:
        Resp = _gen_majreg(cand, AccessTok, OpenId, Pwd, host, ob)
        if Resp.status_code == 200:
            Nick = cand
            reg_ok = True
            break
        try:
            err_txt = Resp.text[:100]
        except Exception:
            err_txt = '<no body>'
        print(f"  MajReg    => {Resp.status_code} | {err_txt} | rejected: '{cand}'")
        if 'DIRTY_NAME' not in err_txt.upper():
            break
    return (Uid, Pwd, Nick, reg_ok)

async def auto_generate_accounts(count=4):
    print_info(f'GEN: {count} accounts ({GEN_NAME_PREFIX}xxxx)')
    loop = asyncio.get_running_loop()
    try:
        Ver, Ob, Host = await loop.run_in_executor(None, _gen_veraddr)
    except Exception as e:
        print_error(f'version config fail: {e}')
        return 0
    saved = 0
    for i in range(count):
        try:
            Uid, Pwd, Nick, reg_ok = await loop.run_in_executor(None, _gen_one_account, Ver, Ob, Host)
        except Exception as e:
            print_error(f'[{i + 1}/{count}] err: {e}')
            continue
        print_success(f'UID => {Uid}')
        print_success(f'PASS => {Pwd}')
        acc = await process_account_uid_pass(str(Uid), str(Pwd))
        if acc:
            saved += 1
            _gen_save_account(str(Uid), str(Pwd))
        else:
            print_error(f'[{i + 1}/{count}] login fail')
    print_success(f'GEN done: {saved}/{count} saved')
    return saved

_FILE_WRITE_LOCK = threading.Lock()
_IS_LOW_CORE_ENV = (os.cpu_count() or 2) <= 2 or os.path.exists('/data/data/com.termux')

def _atomic_write_json_sync(path: str, payload_str: str) -> None:
    with _FILE_WRITE_LOCK:
        try:
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                f.write(payload_str)
            os.replace(tmp, path)
        except Exception:
            pass

def _bg_write_json(path: str, data: Any, indent=None, default=None) -> None:
    try:
        if indent is not None:
            s = json.dumps(data, indent=indent, default=default)
        else:
            s = json.dumps(data, separators=(',', ':'), default=default)
        threading.Thread(target=_atomic_write_json_sync, args=(path, s), daemon=True).start()
    except Exception:
        pass

def _load_glory() -> int:
    try:
        with open(GLORY_FILE, 'r', encoding='utf-8') as f:
            return int(json.load(f).get('glory', 0))
    except Exception:
        return 0

def _save_glory(n: int) -> None:
    _bg_write_json(GLORY_FILE, {'glory': n, 'updated_at': datetime.now().isoformat()})
GLORY_COUNT = _load_glory()
_glory_lock = asyncio.Lock()

async def add_glory(n: int=1) -> int:
    global GLORY_COUNT
    async with _glory_lock:
        GLORY_COUNT = GLORY_COUNT + n
        _save_glory(GLORY_COUNT)
        total = GLORY_COUNT
    print_success(f'GLORY +{n} => TOTAL: {total}')
    return total
_DEVICES_MEMORY_CACHE: Dict[str, dict] = {}
_DEVICES_CACHE_LOADED = False

def _load_devices_cache_once():
    global _DEVICES_MEMORY_CACHE, _DEVICES_CACHE_LOADED
    if _DEVICES_CACHE_LOADED:
        return
    if os.path.exists(DEVICES_FILE):
        try:
            with open(DEVICES_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
                if isinstance(d, dict):
                    _DEVICES_MEMORY_CACHE = d
        except Exception:
            _DEVICES_MEMORY_CACHE = {}
    _DEVICES_CACHE_LOADED = True

def get_device_for_account(account_identifier):
    _load_devices_cache_once()
    key = str(account_identifier)
    # HAZU: emulator / tablet override wins over the cached+random mobile pool
    _env = get_account_launch_profile(key).get('env', DEFAULT_ENV)
    if _env in ('emulator', 'tablet'):
        prof = PLAYER_ENVS[_env]
        cached = _DEVICES_MEMORY_CACHE.get(key) if isinstance(_DEVICES_MEMORY_CACHE.get(key), dict) else {}
        dev = {
            'unique_device_id': cached.get('unique_device_id') or f'Google|{uuid.uuid4()}',
            'client_ip': cached.get('client_ip') or random.choice([
                f'103.{random.randint(4, 15)}.{random.randint(0, 255)}.{random.randint(1, 254)}',
                f'27.{random.randint(123, 147)}.{random.randint(0, 255)}.{random.randint(1, 254)}',
            ]),
            'brand': prof['brand'],
            'model': prof['model'],
            'gpu_renderer': prof['gpu_renderer'],
            'gpu_version': prof['gpu_version'],
            'system_software': prof['system_software'],
            'processor_details': prof['processor_details'],
            'screen_width': prof['screen_width'],
            'screen_height': prof['screen_height'],
            'screen_dpi': prof['screen_dpi'],
            'memory': prof['memory'],
            'emu': (_env == 'emulator'),
        }
        _DEVICES_MEMORY_CACHE[key] = dev
        _bg_write_json(DEVICES_FILE, dict(_DEVICES_MEMORY_CACHE), indent=2)
        return dev
    if key in _DEVICES_MEMORY_CACHE and isinstance(_DEVICES_MEMORY_CACHE[key], dict):
        return _DEVICES_MEMORY_CACHE[key]
    dev_list = [('Samsung', 'SM-E135F', 'Mali-G52', 'Android OS 14 / API-34', 1672, 750, '338', 3702, 'ARMv7 VFPv3 NEON | 2002 | 8'), ('Samsung', 'SM-G998B', 'Adreno (TM) 660', 'Android OS 12 / API-31', 2400, 1080, '400', 5602, 'ARM64 FP ASIMD AES | 2840 | 8'), ('Xiaomi', '2201122G', 'Adreno (TM) 730', 'Android OS 13 / API-33', 2400, 1080, '400', 6144, 'ARM64 FP ASIMD AES | 3000 | 8'), ('Realme', 'RMX3700', 'Mali-G710', 'Android OS 14 / API-34', 2412, 1080, '394', 5800, 'ARM64 FP ASIMD AES | 2850 | 8'), ('OnePlus', 'CPH2451', 'Adreno (TM) 740', 'Android OS 13 / API-33', 2340, 1080, '410', 6400, 'ARM64 FP ASIMD AES | 3100 | 8'), ('Vivo', 'V2203', 'Mali-G710', 'Android OS 12 / API-31', 2376, 1080, '398', 5500, 'ARM64 FP ASIMD AES | 2800 | 8'), ('Poco', 'M2102J20SG', 'Adreno (TM) 660', 'Android OS 13 / API-33', 2400, 1080, '395', 5602, 'ARM64 FP ASIMD AES | 2960 | 8')]
    brand, model, gpu, os_ver, sw, sh, dpi, mem, proc = random.choice(dev_list)
    dev = {'unique_device_id': f'Google|{uuid.uuid4()}', 'brand': brand, 'model': model, 'gpu_renderer': gpu, 'system_software': os_ver, 'screen_width': sw, 'screen_height': sh, 'screen_dpi': dpi, 'memory': mem, 'processor_details': proc, 'client_ip': random.choice([f'103.{random.randint(4, 15)}.{random.randint(0, 255)}.{random.randint(1, 254)}', f'27.{random.randint(123, 147)}.{random.randint(0, 255)}.{random.randint(1, 254)}', f'202.{random.randint(134, 140)}.{random.randint(0, 255)}.{random.randint(1, 254)}', f'110.{random.randint(232, 235)}.{random.randint(0, 255)}.{random.randint(1, 254)}'])}
    _DEVICES_MEMORY_CACHE[key] = dev
    _bg_write_json(DEVICES_FILE, dict(_DEVICES_MEMORY_CACHE), indent=2)
    return dev
_DNS_CACHE: Dict[str, Tuple[str, float]] = {}
_DNS_CACHE_TTL = 300.0

def _make_ipv4_http_client() -> httpx.AsyncClient:
    lim = httpx.Limits(max_connections=150, max_keepalive_connections=60)
    try:
        tr = httpx.AsyncHTTPTransport(verify=False, local_address='0.0.0.0', retries=1)
        return httpx.AsyncClient(verify=False, timeout=10.0, limits=lim, transport=tr)
    except Exception:
        return httpx.AsyncClient(verify=False, timeout=10.0, limits=lim)

client = _make_ipv4_http_client()

async def resolve_host_cloudflare(hostname, fallback_tcp: bool=False):
    if not hostname:
        return hostname
    h = str(hostname).strip()
    parts = h.split('.')
    if len(parts) == 4 and all((p.isdigit() and 0 <= int(p) <= 255 for p in parts)):
        return h
    now = time.time()
    cached = _DNS_CACHE.get(h)
    if cached and now < cached[1]:
        return cached[0]
    try:
        loop = asyncio.get_running_loop()
        info = await asyncio.wait_for(loop.getaddrinfo(h, None, family=socket.AF_INET), timeout=2.0)
        if info:
            ip = info[0][4][0]
            _DNS_CACHE[h] = (ip, now + _DNS_CACHE_TTL)
            return ip
    except Exception:
        pass
    for doh_url, doh_hdrs in (
        (f'https://1.1.1.1/dns-query?name={h}&type=A', {'accept': 'application/dns-json', 'Host': 'cloudflare-dns.com'}),
        (f'https://8.8.8.8/resolve?name={h}&type=A', {'accept': 'application/json'}),
    ):
        try:
            r = await client.get(doh_url, headers=doh_hdrs, timeout=2.5)
            if r.status_code == 200:
                answers = r.json().get('Answer') or []
                ips = [a['data'] for a in answers if a.get('type') == 1 and a.get('data')]
                if ips:
                    ip = ips[0]
                    _DNS_CACHE[h] = (ip, now + _DNS_CACHE_TTL)
                    return ip
        except Exception:
            pass
    return '202.81.106.94' if fallback_tcp else h

def optimize_tcp_socket(sock):
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
    except Exception:
        pass

def optimize_udp_socket(sock):
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
    except Exception:
        pass
headers = {'User-Agent': 'UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)', 'Accept': '*/*', 'Accept-Encoding': 'deflate, gzip', 'Content-Type': 'application/x-www-form-urlencoded', 'X-Unity-Version': '2022.3.47f1', 'X-GA-SV': str(int(time.time())), 'X-GA': 'v1 1', 'ReleaseVersion': WIRE_RELEASE_VERSION}
AES_KEY = bytes([52, 62, 33, 63, 68, 77, 70, 42, 52, 85, 43, 58, 84, 36, 46, 52])
AES_IV = bytes([116, 114, 117, 49, 42, 101, 78, 33, 116, 73, 67, 46, 98, 125, 106, 126])
# UDP match-auth datagram (REF skilluse.build_auth_datagram): AES-128-CBC +
# PKCS7 over the account JWT under a dedicated key; plaintext header is
# cmd 0x65 + region byte + BE account_id + BE timestamp + BE length.
# REF .env ships the capture-derived all-zero key/IV (GOJO_AUTH_AES_*).
AUTH_CMD = 0x65
AUTH_AES_KEY = bytes(16)
AUTH_AES_IV = bytes(16)
# Other players' state snapshots (REF: CMD_OTHER_STATES/2014) — squad
# formation input: positions of every player in the room.
CMD_OTHER_STATES = 2012
CMD_OTHER_STATES_2014 = 2014
# Squad formation (REF br_engine _BotBrain/plan leader-slot follow):
# each member steers toward its nearest teammate + a per-slot offset.
LEADER_SLOT_MIN = 180.0
LEADER_SLOT_MAX = 300.0
LEADER_SLOT_REFRESH_MIN = 6.0
LEADER_SLOT_REFRESH_MAX = 12.0
SLOT_ANGLE_JITTER = 0.12
LEADER_DEADZONE = 110.0
# C2S clock sync (REF/ZX audit): UDP_SYNC_SERVER_TIME cmd2000 every ~1.85s,
# body=uleb(tick), tick starts 0 and +=60 per tick; msg_key 0x68.
CMD_CLOCK_TICK = 2000
C2S_CLOCK_TICK_SECONDS = 1.85
C2S_CLOCK_TICK_STEP = 60
CRC7_TABLE = bytes([0, 9, 18, 27, 36, 45, 54, 63, 72, 65, 90, 83, 108, 101, 126, 119, 25, 16, 11, 2, 61, 52, 47, 38, 81, 88, 67, 74, 117, 124, 103, 110, 50, 59, 32, 41, 22, 31, 4, 13, 122, 115, 104, 97, 94, 87, 76, 69, 43, 34, 57, 48, 15, 6, 29, 20, 99, 106, 113, 120, 71, 78, 85, 92, 100, 109, 118, 127, 64, 73, 82, 91, 44, 37, 62, 55, 8, 1, 26, 19, 125, 116, 111, 102, 89, 80, 75, 66, 53, 60, 39, 46, 17, 24, 3, 10, 86, 95, 68, 77, 114, 123, 96, 105, 30, 23, 12, 5, 58, 51, 40, 33, 79, 70, 93, 84, 107, 98, 121, 112, 7, 14, 21, 28, 35, 42, 49, 56, 65, 72, 83, 90, 101, 108, 119, 126, 9, 0, 27, 18, 45, 36, 63, 54, 88, 81, 74, 67, 124, 117, 110, 103, 16, 25, 2, 11, 52, 61, 38, 47, 115, 122, 97, 104, 87, 94, 69, 76, 59, 50, 41, 32, 31, 22, 13, 4, 106, 99, 120, 113, 78, 71, 92, 85, 34, 43, 48, 57, 6, 15, 20, 29, 37, 44, 55, 62, 1, 8, 19, 26, 109, 100, 127, 118, 73, 64, 91, 82, 60, 53, 46, 39, 24, 17, 10, 3, 116, 125, 102, 111, 80, 89, 66, 75, 23, 30, 5, 12, 51, 58, 33, 40, 95, 86, 77, 68, 123, 114, 105, 96, 14, 7, 28, 21, 42, 35, 56, 49, 70, 79, 84, 93, 98, 107, 112, 121])
_DELTA = 2654435769
_ROUNDS = 16
_FIELD_SIZES = {0: 1, 1: 2, 2: 2, 3: 1, 4: 2}
_FIELD_NAMES = {0: 'sendOption', 1: 'cmd', 2: 'orderId', 3: 'flags', 4: 'length'}

class Colors:
    GREEN = '\x1b[92m'
    FAIL = '\x1b[91m'
    WARNING = '\x1b[93m'
    CYAN = '\x1b[96m'
    MAGENTA = '\x1b[95m'
    WHITE = '\x1b[97m'
    HEADER = '\x1b[95m'
    ENDC = '\x1b[0m'
    RESET = '\x1b[0m'

def _pb(tag, t, color=Colors.WHITE):
    try:
        if not isinstance(bot_state, _StubState):
            return
        t_str = datetime.now().strftime('%H:%M:%S')
        print(f'{color}[{t_str}] [HAZU{tag}] {t}{Colors.RESET}', flush=True)
    except Exception:
        pass

def print_colored(t, c=Colors.WHITE):
    _pb('', t, c)
    try:
        bot_state.log(t, 'info')
    except Exception:
        pass

def print_success(t):
    _pb(' ✓', t, Colors.GREEN)
    try:
        bot_state.log(t, 'success')
    except Exception:
        pass

def print_error(t):
    _pb(' ✗', t, Colors.FAIL)
    try:
        bot_state.log(t, 'error')
    except Exception:
        pass

def print_warning(t):
    _pb(' !', t, Colors.WARNING)
    try:
        bot_state.log(t, 'warning')
    except Exception:
        pass

def print_info(t):
    _pb(' i', t, Colors.CYAN)
    try:
        bot_state.log(t, 'info')
    except Exception:
        pass

def get_proto_field(d, key, default=None):
    if not d or not isinstance(d, dict):
        return default
    if key in d:
        v = d[key].get('data')
        return v if v is not None else default
    if str(key) in d:
        v = d[str(key)].get('data')
        return v if v is not None else default
    return default
_match_counters: Dict[str, int] = {}
_match_counter_lock = asyncio.Lock()
_active_match_tasks: Dict[str, set] = {}
_clan_file_lock = threading.Lock()

def register_match_task(uid: Any, task: asyncio.Task):
    k = str(uid)
    s = _active_match_tasks.setdefault(k, set())
    s.add(task)

    def _done(_t):
        try:
            _active_match_tasks.get(k, set()).discard(_t)
        except Exception:
            pass
    task.add_done_callback(_done)

def cancel_matches_for_uid(uid: Any):
    k = str(uid)
    tasks = list(_active_match_tasks.pop(k, set()))
    for t in tasks:
        if t and (not t.done()):
            try:
                t.cancel()
            except Exception:
                pass

async def _inc_match(uid):
    async with _match_counter_lock:
        _match_counters[uid] = _match_counters.get(uid, 0) + 1
        return _match_counters[uid]

async def _dec_match(uid):
    async with _match_counter_lock:
        if uid in _match_counters and _match_counters[uid] > 0:
            _match_counters[uid] -= 1
        return _match_counters.get(uid, 0)

def cs_should_reuse_team(cs_flag, alive, persist_code, attempts) -> bool:
    """True when the squad should re-queue on its intact CS team.

    CS teams persist across matches server-side (the cmd4 close does not
    disband them), so the invite-based re-form is a no-op after a CS
    match — field evidence16:52-17:10: cycles #1..#32 with0 accepts.
    BR (cs_flag False) never reuses — BR matches dissolve the team and
    the proven re-form path must stay untouched.
    The attempts cap is the escape hatch: two consecutive reuses without
    an intervening match (MATCH FOUND resets the cap) fall through to a
    full form, so a genuinely dead team cannot loop forever.
    """
    return bool(cs_flag and alive and persist_code and int(attempts or 0) < 2)

def squad_restart_backoff(failed_forms) -> float:
    """Seconds to wait before auto-rebuilding after failed form #n.

    First failure waits SQUAD_RESTART_BACKOFF_BASE, each consecutive
    failure doubles it up to SQUAD_RESTART_BACKOFF_MAX. A form that
    reaches TEAM_SIZE resets the ladder (failed_forms -> 0).
    """
    try:
        n = int(failed_forms or 0)
    except (TypeError, ValueError):
        n = 0
    if n < 0:
        n = 0
    return min(SQUAD_RESTART_BACKOFF_BASE * (2 ** n), SQUAD_RESTART_BACKOFF_MAX)

async def _get_match_count(uid):
    async with _match_counter_lock:
        return _match_counters.get(uid, 0)

async def _get_total_match_count():
    async with _match_counter_lock:
        return sum(_match_counters.values())

# --- CS squad-team reuse state (durable across panel restarts) ---------
# The loop-until-pause directive needs reuse to survive restarts: the
# team code + alive flag were memory-only, so a restart fell back to a
# fresh invite re-form — which the server silently drops for members
# still inside an existing team (invite-storm signature, 2026-12-14
# 22:01+ live: cycles #5..#10, 1/4 joined, join-by-code refused).
_REUSE_STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 'team_reuse_state.json')


def _reuse_state_apply(ts: dict, gid: str) -> None:
    """Restore persisted reuse fields into a freshly created team state."""
    try:
        with open(_REUSE_STATE_FILE, 'r', encoding='utf-8') as f:
            saved = (json.load(f) or {}).get(gid) or {}
    except Exception:
        return
    if saved.get('persist_team_code'):
        ts['persist_team_code'] = str(saved['persist_team_code'])
        ts['squad_team_alive'] = bool(saved.get('squad_team_alive'))
        ts['reuse_attempts'] = int(saved.get('reuse_attempts') or 0)


def _reuse_state_save(ts: dict) -> None:
    """Atomically persist reuse fields (best-effort; never raises)."""
    try:
        gid = str(ts.get('_group_id') or 'default')
        try:
            with open(_REUSE_STATE_FILE, 'r', encoding='utf-8') as f:
                allst = json.load(f) or {}
        except Exception:
            allst = {}
        allst[gid] = {
            'persist_team_code': ts.get('persist_team_code'),
            'squad_team_alive': bool(ts.get('squad_team_alive')),
            'reuse_attempts': int(ts.get('reuse_attempts') or 0),
            'at': time.time(),
        }
        tmp = _REUSE_STATE_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(allst, f, indent=1)
        os.replace(tmp, _REUSE_STATE_FILE)
    except Exception:
        pass


def _new_team_state():
    return {'peers': {}, 'known_uids': set(), 'fixed_leader': None, 'leader_uid': None, 'team_code': None, 'pk_code': None, 'searching': False, 'search_started_at': None, 'epoch': 0, 'consecutive_search_timeouts': 0, 'members': set(), 'confirmed_members': set(), 'ready_members': set(), 'ready_seq': 0, 'all_ready_event': None, 'confirmed_event': None, 'last_accept': {}, 'ready_event': None, 'members_lock': asyncio.Lock(), 'lock': asyncio.Lock(), 'match_rooms': {}, 'room_desync': 0, 'room_shared': 0,
            'mode_active': None, 'mode_pending': None, 'mode_applied_at': None, 'mode_switches': 0,
            'squad_team_alive': False, 'persist_team_code': None, 'reuse_attempts': 0,
            '_group_id': None}

async def _trigger_squad_restart(ts: dict, reason: str='Squad restart', rotate_leader: bool=False):
    async with ts['lock']:
        ts['epoch'] = int(ts.get('epoch', 0)) + 1
        ts['searching'] = False
        ts['search_started_at'] = None
        ts['team_code'] = None
        ts['pk_code'] = None
        ts['last_accept'] = {}
        if rotate_leader and len(ts.get('known_uids') or ()) > 1:
            # JXE ref786-819: cycle the leader so a fresh account drives
            # the next create (one muted/refusing creator must not stall
            # the whole squad forever).
            ordered_uids = sorted(str(u) for u in ts['known_uids'])
            cur_ldr = str(ts.get('fixed_leader') or ts.get('leader_uid') or '')
            if cur_ldr in ordered_uids:
                nxt_idx = (ordered_uids.index(cur_ldr) + 1) % len(ordered_uids)
                nxt_ldr = ordered_uids[nxt_idx]
            else:
                nxt_ldr = ordered_uids[0]
            ts['fixed_leader'] = nxt_ldr
            ts['leader_uid'] = nxt_ldr
        elif ts.get('fixed_leader'):
            ts['leader_uid'] = ts['fixed_leader']
        ev = ts.get('ready_event')
        if ev is not None:
            ev.set()
    # JXE ref: every peer leaves any stale server team on rebuild —
    # members sitting inside an old team silently ignore invites and
    # join-by-code (the 1/4 invite-storm deadlock).
    for p_uid, p_info in list((ts.get('peers') or {}).items()):
        try:
            w = p_info.get('writer')
            k = p_info.get('key')
            iv = p_info.get('iv')
            pdata = p_info.get('data') or {}
            if w and (not w.is_closing()) and k and iv:
                reg = str(pdata.get('region', 'BD') or 'BD')
                aid = int(pdata.get('account_id') or p_uid)
                w.write(leave_team(aid, k, iv, region=reg))
        except Exception:
            pass
    await _team_member_reset(keep_leader=False, ts=ts)
    _ldr_note = f" | next leader: {ts['fixed_leader']}" if rotate_leader and ts.get('fixed_leader') else ''
    print_warning(f"[SQUAD] {reason}{_ldr_note} (cycle #{ts['epoch']})")
_team_state = _new_team_state()
_team_state['_group_id'] = 'default'
_reuse_state_apply(_team_state, 'default')
_team_states: Dict[str, dict] = {'default': _team_state}

def request_mode_switch(group_id: Optional[str] = None, mode: str = DEFAULT_MODE) -> dict:
    """Queue a match-mode change for an existing squad.

    The switch is applied at the NEXT match cycle (the squad keeps playing the
    current match). Returns the queued state.
    """
    m = str(mode or DEFAULT_MODE).upper()
    if m not in MATCH_MODES:
        return {'ok': False, 'error': f'unsupported mode: {mode}'}
    ts = _get_team_state(group_id)
    prev = getattr(ts, '_pending', None)
    ts['mode_pending'] = {'mode': m, 'requested_at': time.time()}
    return {
        'ok': True,
        'queued': True,
        'mode': m,
        'label': MATCH_MODES[m]['label'],
        'applies': 'next_match',
    }


def get_squad_mode(group_id: Optional[str] = None) -> dict:
    ts = _get_team_state(group_id)
    return {
        'mode': ts.get('mode_active') or DEFAULT_MODE,
        'label': MATCH_MODES.get(ts.get('mode_active') or DEFAULT_MODE, MATCH_MODES[DEFAULT_MODE])['label'],
        'pending': (ts.get('mode_pending') or {}).get('mode'),
        'pending_label': MATCH_MODES.get((ts.get('mode_pending') or {}).get('mode') or '', {}).get('label'),
        'applied_at': ts.get('mode_applied_at'),
        'switches': int(ts.get('mode_switches', 0)),
    }


def _get_team_state(group_id: Optional[str]=None) -> dict:
    gid = str(group_id or 'default')
    if gid not in _team_states:
        _team_states[gid] = _new_team_state()
        _team_states[gid]['_group_id'] = gid
        _reuse_state_apply(_team_states[gid], gid)
    return _team_states[gid]

async def _team_member_join(uid, ts=None, confirmed: bool=False):
    ts = ts or _team_state
    uid = str(uid)
    async with ts['members_lock']:
        before = len(ts['members'])
        ts['members'].add(uid)
        if confirmed:
            ts.setdefault('confirmed_members', set()).add(uid)
        after = len(ts['members'])
        conf_after = len(ts.get('confirmed_members', set()))
    if confirmed and conf_after >= TEAM_SIZE:
        cev = ts.get('confirmed_event')
        if cev is not None:
            cev.set()
    if after != before:
        print_success(f'[TEAM]  In team ({after}/{TEAM_SIZE}) | joined: {uid}')
        if after >= TEAM_SIZE:
            ev = ts.get('ready_event')
            if ev is not None:
                ev.set()
        try:
            for p_uid in list(ts['peers'].keys()):
                role = 'LEADER' if ts['leader_uid'] == p_uid else 'MEMBER'
                joined = p_uid in ts['members']
                tag = f'IN_TEAM ({after}/{TEAM_SIZE}) [{role}]' if joined else f'JOINING ({after}/{TEAM_SIZE}) [{role}]'
                bot_state.update_status(p_uid, tag, await _get_match_count(p_uid))
        except Exception:
            pass
    return after

async def _team_member_leave(uid, ts=None):
    ts = ts or _team_state
    async with ts['members_lock']:
        ts['members'].discard(str(uid))
        ts.setdefault('confirmed_members', set()).discard(str(uid))
        ts.setdefault('ready_members', set()).discard(str(uid))

async def _team_member_count(ts=None):
    ts = ts or _team_state
    async with ts['members_lock']:
        return len(ts['members'])

async def _team_member_mark_ready(uid, ts=None):
    """OB56 ready-handshake (JXE mirror): record that this account has
    just sent ready_for_game; fire all_ready_event at full squad size."""
    ts = ts or _team_state
    uid = str(uid)
    async with ts['members_lock']:
        rm = ts.setdefault('ready_members', set())
        rm.add(uid)
        cnt = len(rm)
    if cnt >= TEAM_SIZE:
        aev = ts.get('all_ready_event')
        if aev is not None:
            aev.set()
    return cnt

async def _team_member_reset(keep_leader=True, ts=None):
    ts = ts or _team_state
    async with ts['members_lock']:
        ts['members'].clear()
        ts.setdefault('confirmed_members', set()).clear()
        ts.setdefault('ready_members', set()).clear()
        if keep_leader and ts['leader_uid']:
            ts['members'].add(ts['leader_uid'])
            ts['confirmed_members'].add(ts['leader_uid'])
_token_cache_memo = {}
_token_cache_memo_time = 0.0
_TOKEN_CACHE_MEMO_TTL = 60.0

def _json_serializer(obj):
    if isinstance(obj, (bytes, bytearray)):
        return {'__bytes_hex__': bytes(obj).hex()}
    raise TypeError(f'not serializable: {type(obj)}')

def _json_deserializer(obj):
    if isinstance(obj, dict):
        if '__bytes_hex__' in obj and len(obj) == 1:
            try:
                return bytes.fromhex(obj['__bytes_hex__'])
            except Exception:
                return b''
        return {k: _json_deserializer(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_deserializer(x) for x in obj]
    return obj

def _load_token_cache():
    global _token_cache_memo, _token_cache_memo_time
    now = time.time()
    if _token_cache_memo and now - _token_cache_memo_time < _TOKEN_CACHE_MEMO_TTL:
        return _token_cache_memo
    if not os.path.exists(TOKEN_CACHE_FILE):
        return {}
    try:
        with open(TOKEN_CACHE_FILE, 'r', encoding='utf-8') as f:
            content = f.read().strip()
        if not content:
            return {}
        data = json.loads(content)
        if not isinstance(data, dict):
            raise ValueError('root must be dict')
        parsed = _json_deserializer(data)
        _token_cache_memo = parsed
        _token_cache_memo_time = now
        return parsed
    except Exception as e:
        print_error(f'Token cache corrupt -> delete: {e}')
        try:
            os.remove(TOKEN_CACHE_FILE)
        except Exception:
            pass
        return {}

def _save_token_cache(cache):
    global _token_cache_memo, _token_cache_memo_time
    try:
        snap = dict(cache)
        _token_cache_memo = snap
        _token_cache_memo_time = time.time()
        payload = json.dumps(snap, separators=(',', ':'), default=_json_serializer)
        threading.Thread(target=_atomic_write_json_sync, args=(TOKEN_CACHE_FILE, payload), daemon=True).start()
    except Exception as e:
        print_error(f'Cache save: {e}')

def cache_get(uid):
    cache = _load_token_cache()
    e = cache.get(str(uid))
    if e:
        ca = float(e.get('cached_at') or 0)
        if not e.get('token') or (ca > 0 and time.time() - ca > TOKEN_CACHE_TTL):
            cache_invalidate(uid)
            e = None
    if not e:
        if os.path.exists(ACCOUNTS_FILE):
            try:
                with open(ACCOUNTS_FILE, 'r', encoding='utf-8') as f:
                    accs = json.load(f)
                    for a in accs:
                        if str(a.get('uid')) == str(uid):
                            _dc_epoch = 0.0
                            try:
                                _dc_s = str(a.get('date_created') or '')[:19]
                                if _dc_s:
                                    _dc_epoch = datetime.strptime(_dc_s, '%Y-%m-%d %H:%M:%S').timestamp()
                            except Exception:
                                _dc_epoch = 0.0
                            jwt = a.get('jwt_token') or a.get('token')
                            if jwt:
                                e = {'account_id': int(a.get('account_id') or _jwt_account_id(jwt) or uid), 'nickname': a.get('nickname') or a.get('name') or f'HAZU_{str(uid)[-4:]}', 'region': a.get('region', 'BD'), 'level': int(a.get('level', 2) or 2), 'exp': int(a.get('exp', 48) or 48), 'likes': 0, 'token': jwt, 'server_time': int(a.get('server_time') or time.time()), 'aes_ak': bytes.fromhex(a['aes_ak']) if a.get('aes_ak') and isinstance(a['aes_ak'], str) else a.get('aes_ak') or AES_KEY, 'iv_i': bytes.fromhex(a['iv_i']) if a.get('iv_i') and isinstance(a['iv_i'], str) else a.get('iv_i') or AES_IV, 'functional_addrs': a.get('functional_addrs') or '202.181.78.200:39698', 'informational_addrs': a.get('informational_addrs') or '202.81.106.13:39801', 'release_version': 'OB56', 'client_version': '1.132.21', 'server_url': a.get('server_url') or 'https://clientbp.ppmainecoonghj.com', 'login_host': a.get('server_url') or 'https://clientbp.ppmainecoonghj.com', 'login_payload_data': b'', 'auth_type': 'guest', 'auth_uid': str(uid), 'auth_password': a.get('password', ''), 'access_token': a.get('access_token', ''), 'cached_at': _dc_epoch}
                                cache[str(uid)] = e
                                break
            except Exception:
                pass
        if not e and os.path.exists(TEAMS_DIR):
            try:
                for tf in os.listdir(TEAMS_DIR):
                    if tf.startswith('group_') and tf.endswith('.json'):
                        try:
                            with open(os.path.join(TEAMS_DIR, tf), 'r', encoding='utf-8') as tfp:
                                tdata = json.load(tfp)
                                if time.time() - float(tdata.get('created_at') or 0) > TOKEN_CACHE_TTL:
                                    continue
                                for a in tdata.get('accounts', []):
                                    if str(a.get('uid')) == str(uid):
                                        jwt = a.get('jwt_token') or a.get('token')
                                        if jwt:
                                            e = {'account_id': int(a.get('account_id') or _jwt_account_id(jwt) or uid), 'nickname': a.get('nickname') or a.get('name') or f'HAZU_{str(uid)[-4:]}', 'region': tdata.get('region', 'BD'), 'level': int(a.get('level', 2) or 2), 'exp': int(a.get('exp', 48) or 48), 'likes': 0, 'token': jwt, 'server_time': int(a.get('server_time') or time.time()), 'aes_ak': bytes.fromhex(a['aes_ak']) if a.get('aes_ak') and isinstance(a['aes_ak'], str) else a.get('aes_ak') or AES_KEY, 'iv_i': bytes.fromhex(a['iv_i']) if a.get('iv_i') and isinstance(a['iv_i'], str) else a.get('iv_i') or AES_IV, 'functional_addrs': a.get('functional_addrs') or '202.181.78.200:39698', 'informational_addrs': a.get('informational_addrs') or '202.81.106.13:39801', 'release_version': 'OB56', 'client_version': '1.132.21', 'server_url': a.get('server_url') or 'https://clientbp.ppmainecoonghj.com', 'login_host': a.get('server_url') or 'https://clientbp.ppmainecoonghj.com', 'login_payload_data': b'', 'auth_type': 'guest', 'auth_uid': str(uid), 'auth_password': a.get('password', ''), 'access_token': a.get('access_token', ''), 'cached_at': 0}
                                            cache[str(uid)] = e
                                            break
                                if e:
                                    break
                        except Exception:
                            pass
            except Exception:
                pass
    if not e or not e.get('token'):
        return None
    # Freshness gate for ALL cache sources: never hand a jwt to a worker
    # past its ~6h server TTL (age-blind resurrection of the accounts.json
    # jwt is what fed the clientbp 401 equip storms). cached_at<=0 means
    # the token has no trustworthy issuance time -> force re-login.
    _ca_g = float(e.get('cached_at') or 0)
    if _ca_g <= 0 or time.time() - _ca_g > TOKEN_CACHE_TTL:
        cache_invalidate(uid)
        return None
    _reg_c = str(e.get('region') or 'SG').upper()  # SG-only policy
    e['server_url'] = _normalize_server_url(e.get('server_url'), _reg_c)
    e['login_host'] = _normalize_server_url(e.get('login_host') or e['server_url'], _reg_c)
    if str(e.get('account_id', '')).isdigit():
        e['account_id'] = int(e['account_id'])
    if not isinstance(e.get('login_payload_data'), (bytes, bytearray)):
        if isinstance(e.get('login_payload_data'), str):
            try:
                e['login_payload_data'] = bytes.fromhex(e['login_payload_data'])
            except Exception:
                e['login_payload_data'] = b''
        else:
            e['login_payload_data'] = b''
    if not e.get('functional_addrs'):
        e['functional_addrs'] = '202.181.78.200:39698'
    if isinstance(e.get('aes_ak'), str) and e['aes_ak']:
        try:
            e['aes_ak'] = bytes.fromhex(e['aes_ak'])
        except Exception:
            e['aes_ak'] = AES_KEY
    elif isinstance(e.get('aes_ak'), dict) and '__bytes_hex__' in e['aes_ak']:
        try:
            e['aes_ak'] = bytes.fromhex(e['aes_ak']['__bytes_hex__'])
        except Exception:
            e['aes_ak'] = AES_KEY
    elif not isinstance(e.get('aes_ak'), (bytes, bytearray)):
        e['aes_ak'] = AES_KEY
    if isinstance(e.get('iv_i'), str) and e['iv_i']:
        try:
            e['iv_i'] = bytes.fromhex(e['iv_i'])
        except Exception:
            e['iv_i'] = AES_IV
    elif isinstance(e.get('iv_i'), dict) and '__bytes_hex__' in e['iv_i']:
        try:
            e['iv_i'] = bytes.fromhex(e['iv_i']['__bytes_hex__'])
        except Exception:
            e['iv_i'] = AES_IV
    elif not isinstance(e.get('iv_i'), (bytes, bytearray)):
        e['iv_i'] = AES_IV
    return e

def cache_set(uid, data):
    cache = _load_token_cache()
    e = dict(data)
    jitter = random.uniform(-TOKEN_CACHE_TTL * 0.2, TOKEN_CACHE_TTL * 0.2)
    e['cached_at'] = time.time() + jitter
    cache[str(uid)] = e
    _save_token_cache(cache)
    if DEBUG_TEAM_PACKETS:
        print_success(f'[CACHE] Saved UID {uid}')

def _parse_server_ban_time(raw):
    """Extract the SERVER-reported ban time from a MajorLogin ban body.

    Ban bodies carry field13 = {1:?,3:<epoch_seconds>,4:'Protection Bypass'}
    (+ field15={1:1}). Verified against a raw capture on 2026-12-14 (report
    §27): uid8563154148's body field13.3=1797172448 =2026-12-13T14:34:08Z —
    the actual ban time, delivered only at the NEXT fresh MajorLogin (the
    detection moment). This is what separates ban time from detection time:
    `banned_at` stays the local detection clock; `banned_at_server` is this
    value. Returns an ISO-8601 UTC string, or None when the body carries no
    parseable server time (never guesses).
    """
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        return None
    b = bytes(raw)

    def _unwrap(v):
        if isinstance(v, dict) and 'data' in v:
            return v.get('data')
        return v

    def _ok(t):
        return (isinstance(t, (int, float)) and not isinstance(t, bool)
                and 1577836800 <= t < 1893456000)

    def _reason(v):
        if isinstance(v, (bytes, bytearray)):
            try:
                v = bytes(v).decode('utf-8', 'ignore')
            except Exception:
                return ''
        return str(v or '')

    def _iso(t):
        return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(int(t)))

    try:
        for off in range(0, min(len(b), 160)):
            try:
                c = decode_protobuf_dict_safe(b[off:])
            except Exception:
                continue
            if not c:
                continue
            # path A: the decode IS field13's content {'3': epoch, '4': reason}
            t = _unwrap(c.get('3', c.get(3)))
            if _ok(t) and 'protection bypass' in _reason(
                    _unwrap(c.get('4', c.get(4)))).lower():
                return _iso(t)
            # path B: {'13': <bytes submessage>} -> decode the submessage
            v = _unwrap(c.get('13', c.get(13)))
            if isinstance(v, (bytes, bytearray)):
                try:
                    n = decode_protobuf_dict_safe(bytes(v)) or {}
                except Exception:
                    n = {}
                t = _unwrap(n.get('3', n.get(3)))
                if _ok(t) and 'protection bypass' in _reason(
                        _unwrap(n.get('4', n.get(4)))).lower():
                    return _iso(t)
        return None
    except Exception:
        return None


def mark_account_banned(uid, raw=b'', where=''):
    """Quarantine an account Garena reported as banned (oauth/majorlogin).

    Records only what the SERVER said — never modifies ban state. Flags the
    accounts.json record so pool selection and team restart skip it instead
    of hammering clientbp/majorlogin with a dead account (which produced the
    401 equip storms and feeds abuse signals). Best-effort reason extraction
    from the raw response (MajorLogin ban bodies carry the literal string
    field 'Protection Bypass').

    Time semantics (report §27): `banned_at` = LOCAL detection time (when
    THIS process saw the verdict); `banned_at_server` = the server-reported
    ban time parsed from field13.3 when present — the actual ban moment,
    which can be hours/detection-cycles earlier than `banned_at`.
    """
    uid = str(uid)
    meta = {'banned': True,
            'banned_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
            'ban_source': str(where or 'login')}
    srv_bt = _parse_server_ban_time(raw)
    if srv_bt:
        meta['banned_at_server'] = srv_bt
    try:
        if isinstance(raw, (bytes, bytearray)):
            text = bytes(raw).decode('utf-8', 'ignore').lower()
        else:
            text = str(raw or '').lower()
        meta['ban_reason'] = 'banned'
        for w in ('protection bypass', 'suspend', 'frozen', 'freeze',
                  'terminated', 'blocked', 'disabled', 'restricted'):
            if w in text:
                meta['ban_reason'] = w
                break
    except Exception:
        meta['ban_reason'] = 'banned'
    try:
        with open(ACCOUNTS_FILE, 'r', encoding='utf-8') as f:
            accs = json.load(f)
        hit = False
        for a in accs:
            if isinstance(a, dict) and (str(a.get('uid')) == uid or str(a.get('account_id')) == uid):
                a.update(meta)
                hit = True
        if hit:
            with open(ACCOUNTS_FILE, 'w', encoding='utf-8') as f:
                json.dump(accs, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print_warning(f'[QUARANTINE] could not flag {uid} in pool: {e}')
    print_error(f'[QUARANTINE] {uid} flagged banned (reason={meta.get("ban_reason")}) via {meta["ban_source"]} — pool/team selection will skip it')


_EQUIP_FAIL_STAMP = {}  # auth uid -> monotonic time of last equip failure (storm guard)


async def equip_homer_with_refresh(account_data, jwt, surl, rel, tag=''):
    """equip_homer + one forced re-login on HTTP401 + per-uid failure cooldown.

    REF pattern ('cached session may have been rejected; retry once with
    fresh login'). The cooldown guarantees a dead JWT can never storm
    clientbp again: first failure refreshes once, further attempts are
    quiet for 600s.
    """
    from guest_generator import GarenaClient as _GC
    acct = account_data or {}
    oid = str(acct.get('account_id') or '')
    uid = str(acct.get('auth_uid') or oid)
    pwd = str(acct.get('auth_password') or '')
    gc = _GC()
    try:
        # to_thread (2026-12-20, run #9 RCA): equip_homer does TWO sync
        # requests POSTs + time.sleep(0.4) — called straight on the event
        # loop by 4 squad accounts every ~1s it starved every timer
        # (roster-wait sleep(0.1) measured2.07s/iteration, dilating the
        # roster wait to83s and blowing the UDP handshake budget).
        ok = await asyncio.to_thread(gc.equip_homer, jwt, surl, rel)
    except Exception as e:
        print_warning(f'[EQUIP] {oid or uid} equip error: {e}')
        return False
    if ok:
        _EQUIP_FAIL_STAMP.pop(uid, None)
        return True
    st = int(getattr(gc, 'last_status', 0) or 0)
    last = _EQUIP_FAIL_STAMP.get(uid)
    cooled = last is None or (time.monotonic() - last) > 600
    # force-fresh re-login REMOVED (2026-12-19): back-to-back full
    # MajorLogins tripped Garena's "protection bypass" quarantine (2/2
    # observed within minutes). A 401 here just means we are outside the
    # login window — process_account_uid_pass arms Homer equip there.
    if cooled:
        _EQUIP_FAIL_STAMP[uid] = time.monotonic()
        if st == 401:
            print_info(f'[EQUIP] {oid or uid} 401 outside login window — armed at next real login (cooling down 600s)')
        else:
            print_info(f'[EQUIP] {oid or uid} equip failed (status={st}) — cooling down 600s')
    return False


def cache_invalidate(uid):
    cache = _load_token_cache()
    if str(uid) in cache:
        del cache[str(uid)]
        _save_token_cache(cache)


# One-shot "next login must be a real chain" set (2026-12-19): token-cache
# invalidation alone is not enough — cache_get() falls back to accounts.json
# and a date_created inside TOKEN_CACHE_TTL serves a cached jwt, skipping
# the login chain (and the login-window Homer equip) entirely. The test
# flow arms these uids right before spawning squad workers; the FIRST
# process_account_uid_PASS call for each uid consumes the mark, does one
# paced MajorLogin, and every later reconnect uses the fresh cache.
_FORCE_FRESH_UIDS: set = set()


def force_fresh_once(uid):
    """Mark uid so its next login performs a real MajorLogin chain."""
    _FORCE_FRESH_UIDS.add(str(uid))

def _update_cache_profile(data, level, exp):
    try:
        keys = []
        if data.get('auth_uid'):
            keys.append(str(data['auth_uid']))
        if data.get('auth_token'):
            keys.append(f"tok_{data['auth_token'][:20]}")
        if not keys:
            return
        cache = _load_token_cache()
        ch = False
        for k in keys:
            if k in cache and isinstance(cache[k], dict):
                cache[k]['level'] = level
                cache[k]['exp'] = exp
                ch = True
        if ch:
            _save_token_cache(cache)
    except Exception:
        pass

async def aes_encrypt(payload, key, iv):
    return AES.new(key, AES.MODE_CBC, iv).encrypt(pad(payload, AES.block_size))

async def get_playstore_version():
    loop = asyncio.get_event_loop()
    res = await loop.run_in_executor(None, lambda: play_scraper('com.dts.freefireth', lang='hi', country='id'))
    return res.get('version')
_VER_CACHE: Dict[str, Tuple[Tuple, float]] = {}
_VER_CACHE_LOCK = asyncio.Lock()
_VERCFG_SIGN_CACHE: Dict[str, str] = {}
_APP_VER_CACHE: Dict[str, Tuple[str, float]] = {}
DEFAULT_VERCFG_SIGN = '1.ca0297f5195a4bdf'  # ver.php vercfg_sign (BD), verified 2026-12-17

def version_config_invalidate():
    _VER_CACHE.clear()
    print_warning('[VERSION] Cache invalidated')

async def _get_app_version_async(reg: str) -> str:
    now = time.time()
    cached = _APP_VER_CACHE.get(reg)
    if cached and now - cached[1] < 21600.0:
        return cached[0]
    prof = _get_region_profile(reg)
    try:
        ver = await asyncio.wait_for(asyncio.to_thread(get_app_version, reg), timeout=2.5)
        ver = ver or prof['default_client_version']
    except Exception:
        ver = prof['default_client_version']
    _APP_VER_CACHE[reg] = (ver, now)
    return ver

async def version_config(region='ID'):
    reg = str(region or 'BD').upper()
    now = time.time()
    if reg in _VER_CACHE and now - _VER_CACHE[reg][1] < 7200.0:
        return _VER_CACHE[reg][0]
    async with _VER_CACHE_LOCK:
        if reg in _VER_CACHE and time.time() - _VER_CACHE[reg][1] < 7200.0:
            return _VER_CACHE[reg][0]
        app_version = await _get_app_version_async(reg)
        lang = REGION_LANG.get(reg, 'en')
        url = f'https://version.ggwhitehawk.com/live/ver.php?version={app_version}&lang={lang}&device=android&channel=android&appstore=googleplay&region={reg}&whitelist_version=1.3.0&whitelist_sp_version=1.0.0'
        try:
            r = await client.get(url)
            r.raise_for_status()
            d = r.json()
            su = d.get('server_url')
            rv = d.get('remote_version')
            lr = d.get('latest_release_version')
            gops = [u.strip() for u in d.get('gop_url', '').split(';') if u.strip()]
            gop_1 = gops[0] if gops else 'https://ffmconnect.ppmainecoonghj.com'
            if d.get('vercfg_sign'):
                _VERCFG_SIGN_CACHE[reg] = str(d['vercfg_sign'])
            if su:
                res = (lr or 'OB56', rv or '1.135.4', su, gop_1, app_version)
                _VER_CACHE[reg] = (res, time.time())
                return res
        except Exception as e:
            print_error(f'[VERCONFIG] {e}')
        fallback = ('OB56', '1.135.4', 'https://loginbp.ppmainecoonghj.com/', 'https://ffmconnect.ppmainecoonghj.com', app_version or '1.135.4')
        _VER_CACHE[reg] = (fallback, time.time())
        return fallback

def _login_proxies():
    # ALI2 first: the SG birth proxy these accounts were created through
    # (geo-continuity),15.235 as the live-verified fallback.
    base = [p.strip() for p in os.environ.get(
        'HAZU_LOGIN_PROXY',
        'http://8.222.175.80:6128,http://15.235.140.52:3128').split(',') if p.strip()]
    # Auto-hunter pool (/home/user/sg_proxy_hunter.py rewrites it every
    # ~2.5min with verified-SG proxies): append so the chain gains fresh
    # candidates while the classics flap. Entries older than15min are
    # treated as stale and ignored.
    try:
        _p = '/home/user/sg_proxy_pool.txt'
        if os.path.exists(_p) and (time.time() - os.path.getmtime(_p)) < 900:
            with open(_p) as _f:
                for _line in _f:
                    _px = _line.split('#')[0].strip()
                    if _px and _px not in base:
                        base.append(_px)
    except Exception:
        pass
    return base


# ONE proxy per login attempt (2026-12-22 night bans): SSO grant, NLE and
# MajorLogin must all exit the SAME IP. Independent per-call failover split
# the chain across two IPs whenever a proxy flapped mid-login ->
# protection-bypass verdicts. process_account_uid_pass pins this before the
# chain starts; _login_chain_post obeys it and NEVER fails over to a second
# IP while a pin is active (fail = abort the whole attempt instead).
_CHAIN_PIN = {'proxy': None}


def _chain_set_pin(px):
    _CHAIN_PIN['proxy'] = px


def _chain_clear_pin():
    _CHAIN_PIN['proxy'] = None


async def _pick_sg_proxy(timeout=6.0):
    """Return a proxy that geo-verifies as SG RIGHT NOW, or None.
    Tried in chain order (classics first - their exit IP equals the host
    IP, so geo is deterministic whenever they are alive)."""
    for px in _login_proxies():
        try:
            async with httpx.AsyncClient(proxy=px, timeout=timeout, verify=False) as gc:
                r = await gc.get('http://ip-api.com/json/?fields=countryCode,query')
                j = r.json()
            if j.get('countryCode') == 'SG':
                return px
        except Exception:
            continue
    return None


async def _login_chain_post(url, **kwargs):
    """POST through the SG login-proxy chain (failover, NEVER direct).
    The whole fresh-login chain (SSO grant, NLE telemetry, MajorLogin)
    must exit the SAME SG IP: a mixed-geo chain (SSO/NLE from LK +
    MajorLogin via SG proxy) banned8602390271 within60s live
    2026-12-1913:55, while JXE's all-one-IP chain never bans.
    PINNED MODE: when _CHAIN_PIN is set, only that proxy is used - no
    mid-chain failover to a second IP (same-IP rule above)."""
    pin = _CHAIN_PIN.get('proxy')
    if pin:
        try:
            async with httpx.AsyncClient(proxy=pin, timeout=35.0, verify=False) as pc:
                return await pc.post(url, **kwargs)
        except Exception as e:
            print_warning(f'[LOGIN-PROXY] pinned {pin} for {url.split("//")[-1].split("/")[0]}: {type(e).__name__}: {str(e)[:70]} - aborting chain (no IP switch)')
            raise
    last = None
    for _px in _login_proxies():
        try:
            async with httpx.AsyncClient(proxy=_px, timeout=35.0, verify=False) as pc:
                return await pc.post(url, **kwargs)
        except Exception as e:
            last = e
            print_warning(f'[LOGIN-PROXY] {url.split("//")[-1].split("/")[0]} via {_px}: {type(e).__name__}: {str(e)[:70]}')
    raise last or RuntimeError('no login proxy available')


async def get_access_token(uid, password):
    url = 'https://100067.connect.garena.com/oauth/guest/token/grant'
    hdrs = {'Host': '100067.connect.garena.com', 'User-Agent': 'Dalvik/2.1.0 (Linux; U; Android 12; SM-G998B Build/SP1A.210812.016)', 'Content-Type': 'application/x-www-form-urlencoded', 'Accept-Encoding': 'gzip, deflate, br', 'Connection': 'close'}
    data = {'uid': str(uid), 'password': password, 'response_type': 'token', 'client_type': '2', 'client_secret': HEX_KEY, 'client_id': '100067'}
    _BAN_CODES = {1013, 1014, 1015, 10013, 10014, 10015, 4026531857}
    _BAN_WORDS = ('ban', 'suspend', 'frozen', 'freeze', 'terminated', 'blocked', 'disabled', 'restricted')
    for attempt in range(5):
        try:
            r = await _login_chain_post(url, headers=hdrs, data=data)
            if r.status_code == 403:
                print_error(f'[BANNED] Account {uid} HTTP 403')
                mark_account_banned(uid, getattr(r, 'content', b'') or b'', 'oauth403')
                return 'BANNED'
            if r.status_code == 200:
                j = r.json()
                oid = j.get('open_id')
                at = j.get('access_token')
                pf = j.get('platform', 4)
                if oid and at:
                    return (oid, at, pf)
                ec = j.get('error_code') or j.get('code') or j.get('errno')
                em = str(j.get('error_message') or j.get('msg') or '').lower()
                if ec in _BAN_CODES or any((w in em for w in _BAN_WORDS)):
                    print_error(f'[BANNED] Account {uid} banned/suspended (code={ec})')
                    mark_account_banned(uid, json.dumps(j).encode(), 'oauth')
                    return 'BANNED'
            if r.status_code == 429:
                await asyncio.sleep(2.0 * (attempt + 1) + random.uniform(0.5, 1.5))
                continue
        except Exception:
            pass
        await asyncio.sleep(random.uniform(0.3, 0.8))
    return None

async def parse_results(parsed):
    out = {}
    for r in parsed:
        fd = {'wire_type': r.wire_type}
        if r.wire_type in ('varint', 'string', 'bytes'):
            fd['data'] = r.data
        elif r.wire_type == 'length_delimited':
            fd['data'] = await parse_results(r.data.results)
        out[r.field] = fd
    return out

async def decode_protobuf(data):
    parsed = Parser().parse(data)
    return json.dumps(await parse_results(parsed))

def _manual_dict_to_pb(d):
    if not isinstance(d, dict):
        return d
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out[str(k)] = {'wire_type': 'length_delimited', 'data': _manual_dict_to_pb(v)}
        elif isinstance(v, int):
            out[str(k)] = {'wire_type': 'varint', 'data': v}
        else:
            out[str(k)] = {'wire_type': 'string', 'data': v}
    return out

def decode_protobuf_dict_safe(data):
    try:
        if isinstance(data, (bytes, bytearray, memoryview)):
            raw = bytes(data)
            hex_s = raw.hex()
        else:
            hex_s = str(data)
            raw = bytes.fromhex(hex_s)
        man = _decode_proto_manual(raw)
        if man:
            return _manual_dict_to_pb(man)
        parsed = Parser().parse(hex_s)
        return _recursive_dict(parsed)
    except Exception:
        try:
            hex_s = data.hex() if isinstance(data, (bytes, bytearray, memoryview)) else str(data)
            parsed = Parser().parse(hex_s)
            return _recursive_dict(parsed)
        except Exception:
            return {}

def _recursive_dict(results):
    out = {}
    for r in results:
        fd = {'wire_type': r.wire_type}
        if r.wire_type in ('varint', 'string', 'bytes'):
            fd['data'] = r.data
        elif r.wire_type == 'length_delimited':
            if hasattr(r.data, 'results'):
                fd['data'] = _recursive_dict(r.data.results)
            elif isinstance(r.data, list):
                fd['data'] = _recursive_dict(r.data)
            else:
                fd['data'] = str(r.data)
        out[str(r.field)] = fd
    return out

def _decode_proto_manual(data):
    result = {}
    offset = 0
    data_len = len(data)
    while offset < data_len:
        header = 0
        shift = 0
        while offset < data_len:
            b = data[offset]
            offset += 1
            header |= (b & 127) << shift
            if not b & 128:
                break
            shift += 7
            if shift > 28:
                break
        if header == 0:
            break
        fn = header >> 3
        wt = header & 7
        if fn == 0:
            break
        if wt == 0:
            v = 0
            shift = 0
            while offset < data_len:
                b = data[offset]
                offset += 1
                v |= (b & 127) << shift
                if not b & 128:
                    break
                shift += 7
                if shift > 63:
                    break
            result[fn] = v
        elif wt == 2:
            length = 0
            shift = 0
            while offset < data_len:
                b = data[offset]
                offset += 1
                length |= (b & 127) << shift
                if not b & 128:
                    break
                shift += 7
                if shift > 28:
                    break
            if length > data_len - offset:
                break
            value = data[offset:offset + length]
            offset += length
            try:
                s = value.decode('utf-8')
                if s and all((31 < ord(c) < 127 or ord(c) in (9, 10, 13) for c in s)):
                    result[fn] = s
                else:
                    nested = _decode_proto_manual(value)
                    result[fn] = nested if nested else value.hex()
            except UnicodeDecodeError:
                nested = _decode_proto_manual(value)
                result[fn] = nested if nested else value.hex()
        elif wt == 5:
            offset += 4
        elif wt == 1:
            offset += 8
        else:
            break
    return result

def encode_varint(n):
    if n < 0:
        return b''
    out = bytearray()
    while True:
        b = n & 127
        n >>= 7
        if n:
            b |= 128
        out.append(b)
        if not n:
            break
    return bytes(out)

def build_proto(fields):
    parts = []
    for k, v in fields.items():
        if isinstance(v, dict):
            nested = build_proto(v)
            parts.append(encode_varint(k << 3 | 2) + encode_varint(len(nested)) + nested)
        elif isinstance(v, int):
            parts.append(encode_varint(k << 3 | 0) + encode_varint(v))
        elif isinstance(v, (str, bytes)):
            ev = v.encode() if isinstance(v, str) else v
            parts.append(encode_varint(k << 3 | 2) + encode_varint(len(ev)) + ev)
    return b''.join(parts)

def encrypt_api(plain_hex):
    return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(pad(bytes.fromhex(plain_hex), AES.block_size)).hex()

def encrypt_api_bytes(plain_bytes):
    return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(pad(plain_bytes, AES.block_size))
encrypt_aes = encrypt_api

def _pb_varint(fn, val):
    return encode_varint(fn << 3 | 0) + encode_varint(val)

def _pb_length(fn, val):
    enc = val.encode('utf-8') if isinstance(val, str) else val
    return encode_varint(fn << 3 | 2) + encode_varint(len(enc)) + enc

def create_proto(fields):
    packet = bytearray()
    for field, value in fields.items():
        if isinstance(field, str):
            field = int(field)
        if isinstance(value, dict):
            packet.extend(_pb_length(field, bytes(create_proto(value))))
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    packet.extend(_pb_length(field, bytes(create_proto(item))))
                elif isinstance(item, str):
                    packet.extend(_pb_length(field, item))
                elif isinstance(item, (bytes, bytearray)):
                    packet.extend(_pb_length(field, bytes(item)))
                elif isinstance(item, bool):
                    packet.extend(_pb_varint(field, 1 if item else 0))
                elif isinstance(item, int):
                    packet.extend(_pb_varint(field, item))
        elif isinstance(value, bool):
            packet.extend(_pb_varint(field, 1 if value else 0))
        elif isinstance(value, int):
            packet.extend(_pb_varint(field, value))
        elif isinstance(value, str):
            packet.extend(_pb_length(field, value))
        elif isinstance(value, (bytes, bytearray)):
            packet.extend(_pb_length(field, bytes(value)))
    return bytes(packet)

def create_packet(Pk, N, K, V):
    if isinstance(K, str):
        K = bytes.fromhex(K) if len(K) == 32 else K.encode()
    if isinstance(V, str):
        V = bytes.fromhex(V) if len(V) == 32 else V.encode()
    PkEnc = AES.new(K, AES.MODE_CBC, V).encrypt(pad(bytes.fromhex(Pk), 16)).hex()
    L = len(PkEnc) // 2
    hexlen = hex(L)[2:]
    if len(hexlen) % 2 != 0:
        hexlen = '0' + hexlen
    pad_len = 12 - len(N) - len(hexlen)
    if pad_len < 0:
        pad_len = 0
    return bytes.fromhex(N + '0' * pad_len + hexlen + PkEnc)

def _sq_prefix(base, region='BD'):
    return base + '07'  # official SG session line (dump 2026-12-19: KA/OnLine/cmd03 all 0x07)
# OB56 map-resource ids (JXE ref OB56_MAP_RESOURCES:395/392). The old
# OB55 values (394/391) made the server silently DROP team creates — no
# response frame at all — which starved every formation after the team
# lineage expired (2026-12-21 field evidence: create silence from14:32).
OB55_MAP_RESOURCES = [{1: 3, 2: 395}, {1: 4, 2: 392}, {1: 5, 2: 192}, {1: 29, 2: 204}, {1: 22, 2: 120}, {1: 14, 2: 175}, {1: 21}]

def create_team(key, iv, region='BD', game_version='1.132.21', mode=1, match_mode=1):
    # mode/match_mode come from MATCH_MODES (BR_RANKED: 1/1,
    # CS_RANKED: 15/6 ranked, CS_NORMAL: 15/1 casual);
    # field9 mirrors match_mode exactly like the ref builders (skilluse
    # br_create_squad_pkt field9=1 with match_mode1; ref BR create field9=2).
    region = 'SG'  # SG-only policy
    cmd = _sq_prefix('05', region)
    # run #17 REFUTED: field9 = mode carrier (9:6 -> server assigns
    # gm15/mm6; remapping to9:2 made the server assign gm1/mm1 — wrong
    # queue). Mirror match_mode (original behavior) is CORRECT.
    fields = {1: 1, 2: {2: bytes.fromhex('01'), 3: int(mode), 4: 3, 5: 'en', 8: {1: 'IDC3', 2: 123, 3: region}, 9: int(match_mode), 10: bytes.fromhex('01090a0b1219202729'), 11: 1, 13: int(match_mode), 14: {1: '08FBA33B4BABE2790205390333330000009700050092005F72697EB2134DCBB2467625142201040e38e848dc0e748c3f6aa04d81000000ff1113090dcacfa16d', 2: 478, 3: '7e585d55', 4: 'y[Z]', 6: 12, 7: '15686677735a7506101c', 8: str(game_version), 9: 3, 10: 1, 11: '03626253513637754174'}, 19: 329, 21: bytes.fromhex('374f521955'), 24: OB55_MAP_RESOURCES, 27: 'a_6534489873065906362'}}
    return create_packet(create_proto(fields).hex(), cmd, key, iv)

def team_fresh(account_id, key, iv, region='BD'):
    cmd = _sq_prefix('05', region)
    return create_packet(create_proto({1: 72, 2: {1: int(account_id)}}).hex(), cmd, key, iv)


def leave_team(account_id, key, iv, region='BD'):
    """op7 — leave the current server team (JXE ref br_engine 1448-1451).

    The server rejects create_team while the account still sits in a
    stale team (051801), and invites/join-by-code to members inside an
    old team are silently dropped — leave first, then re-form.
    """
    cmd = _sq_prefix('05', region)
    return create_packet(create_proto({1: 7, 2: {1: int(account_id)}}).hex(), cmd, key, iv)

def invite_player_in_team(target_uid, key, iv, region='BD'):
    reg = str(region).upper() if region else 'BD'
    return create_packet(create_proto({1: 2, 2: {1: int(target_uid), 2: reg, 4: 1}}).hex(), _sq_prefix('05', region), key, iv)

def accept_team_invite(target_uid, group_id, key, iv, region='BD', game_version='1.132.21'):
    reg = str(region).upper() if region else 'BD'
    fields = {1: 4, 2: {1: int(target_uid), 3: int(target_uid), 4: bytes.fromhex('0107090a0b120f19202729'), 8: 1, 9: {1: '08FBA33B0522052002041B0222220007000C00010004000547E265AE1080779546762514110104076fa2e8770e748c3f6a68ed75000000ff08080500cacfa16d', 2: 235, 3: {14: 80, 11: 86}, 4: '{Y\\R', 6: 13, 7: {2: 4}, 8: str(game_version or '1.132.21'), 9: 2, 10: 1, 11: '0362625351'}, 10: str(group_id), 11: {'1': 'IDC3', '2': 107, '3': reg}, 13: 'en', 16: '374f5219', 20: {1: 21}, 23: 'a_6534489873065906362', 24: 'https://dl-sg-production.freefiremobile.com/', 27: {1: 2, 2: 4}}}
    return create_packet(create_proto(fields).hex(), _sq_prefix('05', region), key, iv)

# ── Join squad by TEAM CODE — reference homer_player/skilluse.py
# br_join_team_pkt, ported verbatim (op4 + code field + the reference's
# profile blobs). The reference forms EVERY squad this way for its slaves
# (no invites). Needed when the server stops pushing invite frames: field
# 2026-12-13 — invite ops were acked (len15) at 16:42, then silently
# ignored from 16:52 onward for every sender, including clean accounts.
_C_S1 = "0200044B122D3B02010000000000000000000000000000E3172CED00"
_C_14_1 = b"\x32" + bytes([len(_C_S1)]) + _C_S1.encode() + b"\x30\x30" * 3
_C_14_3 = bytes.fromhex(
    "7e585c521207074f5d030c5c545104570455070f0a555a085201095701025b560601545606010f07100802487d5c4043481e07"
    "1f081a1709034c0757787500566b45627e7a6548407565577a700e7708627a047e7e041005447b5d655070547e437c607f7656"
    "5675704e5877525b5a5b515662410a105f5c5a4c1e637f1c7147430b4f6c557778605b67416b50635850500056575e005a7606"
    "057005067e0c15060045455e56447a665a6672694b5046524b057b79427c715560577b575f0a120e4b470e631b536262186b0f"
    "73406359475343795c481d7918564b47790c13054d1d714b5d75451740515f7e586d414e40595a03000e654e0741507a091b08"
    "4c6668777b1c4c676517505d6e7a4c4e7d7c791f5269057f42440207041005004d7e5c5977037d4a631f560255026b7a647e6b"
    "0007015503746353500e1a0048701a0153626506774f18065e0558610457421856007313771b60010b140745554d7f50477d68"
    "770662600646696876026242541c4a49037f74750a1204074f487402135059457f517b415266604a434506064e79004c5a7b4f"
    "700d14044a58454a5a7c5e5f5b764354425e1267735041537d6041180a6d694305")
_C_14_7 = bytes.fromhex("1d02474b420204030506171d677c716374687d5f557051565753")
_C_14_11 = b"\x03" + (
    "bbSQ69i8H3F5AdV2KyoVlWj2cgPtsEL3Pi8QcWkc/NJiGxtxXsmeZDDwFPKPbvd56sULGeaD3qha9S6hKIkIb3oXVAAFErlI76uU2p2AqNdJyaucxz1ba5ecHPCBohQR6E5Y1UzpsgpxutURpI8pbqY0tCpeL1bOT+F5UaysgFmTeoIalHxxEYPQx7OVJHElCV5el0vpIs98JSA3nB8FWin6ckz5Fd0sG4n2g0B7OUOvcreqilCT737xI24wPxLdidSr1AJ2MK0/m3ugV1iqzPXhttKyvfmMNVY8DoXBBUcYt3vpK7mgbnietrOqJIbJC3O4ygX6IWl/hkp+ngsjfeOZSornpzFnxM/kkqZgZjVOweXe61FRU6JsGSeTeY63kqA/mbCPfdwodSYJE2hXfVJofxRG1644gFPYRkCPUjJazd2l9WAh9kd86kYbjphbxwz55ciWvZ3sDJR11W96ezyxJPhJPD8FQoQVmno6BP4e7QI1xe+h35bkS1epZq6K6xUP5YtHFvqbhARMNQKUYYzXQWRFMNL1JgAeMJNO0+eCPL57+RXzRKtlgM/rVsIWhNw8Oo9SdP+7wsGrMK+HIOJaF1apAXNRQ9mCqxI="
).encode()


def join_team_by_code(code, key, iv, region='BD', game_version='1.132.21'):
    """Join an existing squad by its team code (ref br_join_team_pkt)."""
    reg = str(region or 'BD').upper()
    field9 = {1: _C_14_1, 2: 40, 3: _C_14_3, 4: "w\\Z]", 6: 12, 7: _C_14_7,
              8: game_version or '1.132.21', 9: 6, 10: 2, 11: _C_14_11}
    fields = {1: 4, 2: {
        4: bytes.fromhex("01090a0b121619201d2729"),
        5: str(code), 6: 6, 8: 1, 9: field9,
        11: [{1: "IDC1", 2: 99, 3: reg}, {1: "IDC2", 2: 136, 3: reg}],
        13: "en", 16: bytes.fromhex("374f521955"),
        20: [{1: 3, 2: 360}, {1: 4, 2: 391}, {1: 5, 2: 156},
             {1: 29, 2: 204}, {1: 22, 2: 118}, {1: 14, 2: 139}, {1: 21}],
        27: {1: 2, 2: 4}}}
    return create_packet(create_proto(fields).hex(), _sq_prefix('05', reg), key, iv)


def start_match_team(account_id, key, iv, region='BD', mode=1, match_mode=1):
    # run #18: Dec15-exact body (commit 7a7c1d5 — the proven-working
    # squad start: cs_rank_verify.log 15:28:04, all4 found same second,
    # gm15/mm6): {1:9, 2:{1:uid, 3:mode, 4:3, 7:IDC3/410, 8/13/14:mm}.
    # The run #12 minimal variant {1:9,2:{1:uid,7:idc-list}} and run #16
    # cmd03-only were both refuted solo; run #17 showed field2.3/8/13/14
    # carry the mode (9:6 -> assignment15/6,9:2 -> gm1/mm1 wrong queue).
    cmd = _sq_prefix('05', region)
    reg = str(region).upper() if region else 'BD'
    fields = {1: 9, 2: {1: int(account_id), 3: int(mode), 4: 3, 7: {1: 'IDC3', 2: 410, 3: reg}, 8: int(match_mode), 13: int(match_mode), 14: int(match_mode)}}
    return create_packet(create_proto(fields).hex(), cmd, key, iv)

def ready_for_game(uid, key, iv, region='BD'):
    cmd = _sq_prefix('05', region)
    return create_packet(create_proto({1: 15, 2: {1: int(uid), 2: 1}}).hex(), cmd, key, iv)
REGION_PROFILES: Dict[str, Dict[str, Any]] = { 'DEFAULT': {'pkg_name': 'com.dts.freefireth', 'apk_hash': 'b8e0cd5e295eee42f5860d3c86e483dd', 'app_dir': '/data/app/~~yACsV8QOk9OexgajWQP30A==/com.dts.freefireth-Bi_wPVrrhYM2nYncc29q7Q==', 'lib_arch': 'arm', 'lib_field_73': 2, 'lib_field_76': 1, 'cpu_arch_field_81': '32', 'cpu_details': 'ARMv7 VFPv3 NEON | 2002 | 8', 'screen_w': 1672, 'screen_h': 750, 'dpi': '338', 'mem_field_16': 3702, 'gpu_renderer': 'Mali-G52', 'gpu_version': 'OpenGL ES 3.2 v1.r38p1-01bet0-mbs2v41_0.6d20ec041e51b2f2d25dfc265586ebe8', 'model': 'samsung SM-E135F', 'os_version': 'Android OS 14 / API-34 (UP1A.231005.007/E135FXXSEEZE2)', 'carrier': 'airtel', 'net_type': 'CarrierDataNetwork', 'net_apn': 'airtel', 'net_gen': 'Cellular', 'city': 'Khulna', 'state': 'D', 'client_version_code': '2019121492', 'memory_sig_94': 'KqsHT3Yeqo3RLRl8efNiL3aL/1SHwlSrtK0DwNAqdkNBQz70TeVy+icaIwuR3UK4b65Uf3IG5xBFEv0uu+jQZI+rOYCmNCsXjJT4QcZaYgoaaUGG', 'storage_95': 111107, 'hotfix_106': 'https://dl-bs.ggpolarbear.com/live/ABHotUpdates/|https://core-bs.ggpolarbear.com/live/ABHotUpdates/|6b2078db9d22dd98f8e9386a39af8462', 'hotfix_hash_107': 'c8e41b7a93f02d56e1a94c7b8203f5d1', 'mem_60': 52037, 'mem_61': 5355, 'mem_62': 3723, 'mem_64': 5483, 'mem_65': 52037, 'mem_66': 5483, 'mem_67': 52037, 'field_70': 2, 'region_code_26': 'ID', 'field_104': 53792, 'default_client_version': '1.135.4', 'play_pkg': 'com.dts.freefireth'}}

def _get_region_profile(region: str) -> Dict[str, Any]:
    return REGION_PROFILES.get((region or 'ID').upper(), REGION_PROFILES['DEFAULT'])

def get_app_version(region: str='ID') -> str:
    prof = _get_region_profile(region)
    try:
        return play_scraper(prof['play_pkg']).get('version') or prof['default_client_version']
    except Exception:
        return prof['default_client_version']
_BRR_14_1 = '088B823F5EADA61E020101000000000000130002001100014F7328B60F0000004676251400000000000000000000000000000000000000ff00000000cacfa16d'
_BRR_14_3 = '7e585b531407064e5c060f5c545605510454060e0f565a0855000f5700035a530501545107070f061109074b7d5c47424e1e061e091f1409034b0651787401576e46627e7d644e407464567f730e770f637c047f7f051506447b5a645670557f4279637f76515773704f597657585a5b565764410b115e59594c1e647e1a714642094a606a66470644425348544360134b7f4e400f6f7d705d426a1e410e0a150701447c7d404954417d7c43047e42537d64797c07467f780c5c6e0e797e0b140e4a460f6618536265196d0f7241625c4453437e5d4e1d7819574e44790c14044b1d704a5c70461740565e78586c404f455a5a03070f634e0640517f0a1b084b734f02707b5b4f79080300447a664575624c725b7d5552565b5c02051506004d060f475f4e737f7d5f0c677342414c7066536701705f70615d4c510f1b054b701a0652646507764e1d055e055f600257431957057013771c61070b150644504e7f50407c6e770763610345696871036442551d4b4c007f74720b1404064e49710113505e4479517a405363634a434207004e78014d5f784f700a15024a59444b5f7f5e5f5c774554435f1362705041547c6641190b6c6c4005'
_BRR_14_7 = '1c07444b420505050507161c627f716373697b5f547150535453'
_BRR_14_11 = 'bbSQ68RnTqvPAtV2KyoVlUpGpMXJXdsTiFVIfJ+7BSOgmZQUjUvIfl0abSNF8A1HaobXTtLCKIlke271rUesYIqWs6tBxcqptWSENyp+OpIiHEebgPPkp8mJfTKx7/xyTOd5+r5nUtDiWOsvk4x70kFRzYYsXslFyxgcs7i+Gd8pistEh4oIKBhK/pqObAPonP2MRfykXVlwr2aqYNWaiKvwg160yg5QMrxBhKPEktDUEREOLOOqTn7BgyPCchOSmO3O8665pTjHzZx4wKV+Hz7KcuPNqZMWBrsFwcw8/eACZfvSWDZKhXivvchspGQatFjdQV83z+czsP+ALOPx2Rvf1Yw1LAp5PgOw2clCOQ9hOxyyv8mq4RDK1cJDGOT/L8xrv08eZpExjA7g5P6uf0B8To3U8sKTKHevbdoRAC/lUfWL9PaS6jLp9cN9VLgpe1/xpLkc8dw9X4PpGswKOeeuR2Vm8oX15lhOWj3oLMfzgXssimHxrAQrRG/nHre5Nn4cXhnA/MAG3SrDErspw+lquHeq4ZGjUpxo+fjKk2SymcYgAO2RW0IsyV9b9vJ5j771OZd2PJs05ThGtVgFA/hWg/tAmYv5S0y4y52b1AOiaqtkmp6HNjguqYIaE90v5uOmlBOBeMwMD/Lb3mRs9vQRTZNxN3nsQ/2FZwMbt52n3pUNmSvfLyacmJ1nZy2LDTIXAbRXgk561x4='

def jxe_br_create_team(key, iv, game_version='1.132.21', region='BD', mode_id=1, match_mode=1, cs_flag=0):
    reg = str(region or 'BD').upper()
    fields = {1: 1, 2: {2: bytes.fromhex('01'), 3: int(mode_id), 4: 3, 5: 'en', 8: [{1: 'IDC2', 3: reg}, {1: 'IDC3', 3: reg}, {1: 'IDC1', 3: reg}], 9: 2, 10: bytes.fromhex('01090a0b1219202729'), 11: 1, 13: int(match_mode), 14: {1: _BRR_14_1, 2: 181, 3: bytes.fromhex(_BRR_14_3), 4: 'vYY]', 6: 12, 7: bytes.fromhex(_BRR_14_7), 8: str(game_version or '1.132.21'), 9: (6 if not cs_flag else 4), 10: 1, 11: b'\x03' + _BRR_14_11.encode()}, 19: 329, 21: bytes.fromhex('374f521955'), 24: OB55_MAP_RESOURCES}}
    return jxe_br_create_packet(jxe_br_create_proto(fields).hex(), _jxe_br_prefix(reg), key, iv)

def jxe_br_create_proto(fields):
    return create_proto(fields)

def jxe_br_create_packet(hex_data, prefix, key, iv):
    return create_packet(hex_data, prefix, key, iv)

def _jxe_br_prefix(region='BD'):
    return '0507'  # official SG session line (dump 2026-12-19)

def jxe_br_join_match(account_id, group_id, key, iv, region='BD', game_version='1.132.21', mode_id=1, match_mode=1, cs_flag=0):
    reg = 'SG'  # SG-only policy
    fields = {1: 4, 2: {1: int(account_id), 3: int(account_id), 4: bytes.fromhex('0107090a0b120f19202729'), 8: int(match_mode), 9: {1: '08FBA33B0522052002041B0222220007000C00010004000547E265AE1080779546762514110104076fa2e8770e748c3f6a68ed75000000ff08080500cacfa16d', 2: 235, 3: {14: 80, 11: 86}, 4: '{Y\\R', 6: 13, 7: {2: 4}, 8: str(game_version), 9: (2 if not cs_flag else 3), 10: 1, 11: '0362625351'}, 10: str(group_id), 11: {1: 'IDC3', 2: 107, 3: reg}, 13: 'en', 16: '374f5219', 20: {1: 21}, 23: 'a_6534489873065906362', 24: 'https://dl-sg-production.freefiremobile.com/', 27: {1: 2, 2: 4}}}
    return jxe_br_create_packet(jxe_br_create_proto(fields).hex(), _jxe_br_prefix(reg), key, iv)

def jxe_br_start_match(account_id, key, iv, region='BD'):
    reg = str(region or 'BD').upper()
    fields = {1: 9, 2: {1: int(account_id), 7: {1: 'IDC3', 2: 410, 3: reg}}}
    return jxe_br_create_packet(jxe_br_create_proto(fields).hex(), _jxe_br_prefix(reg), key, iv)

def jxe_br_get_team(account_id, key, iv):
    return jxe_br_create_packet(jxe_br_create_proto({1: 72, 2: {1: int(account_id)}}).hex(), '0507', key, iv)
KaWsAr_create_team = jxe_br_create_team
KaWsAr_create_proto = jxe_br_create_proto
KaWsAr_create_packet = jxe_br_create_packet
_KaWsAr_br_prefix = _jxe_br_prefix
KaWsAr_join_match = jxe_br_join_match
KaWsAr_start_match = jxe_br_start_match
KaWsAr_get_team = jxe_br_get_team
_REAL_CLIENT_PROFILE = {8: 'Android OS 14 / API-34 (UP1A.231005.007/E135FXXSEEZE2)', 9: 'Handheld', 12: 1672, 13: 750, 14: '338', 15: 'ARMv7 VFPv3 NEON | 2002 | 8', 16: 3702, 17: 'Mali-G52', 18: 'OpenGL ES 3.2 v1.r38p1-01bet0-mbs2v41_0.6d20ec041e51b2f2d25dfc265586ebe8', 24: 'Handheld', 25: 'samsung SM-E135F', 57: '7428b253defc164018c604a1ebbfebdf', 60: 52037, 61: 5355, 62: 3723, 63: 3, 64: 5483, 65: 52037, 66: 5483, 67: 52037, 74: '/data/app/~~yACsV8QOk9OexgajWQP30A==/com.dts.freefireth-Bi_wPVrrhYM2nYncc29q7Q==/lib/arm', 77: '7428b253defc164018c604a1ebbfebdf|/data/app/~~yACsV8QOk9OexgajWQP30A==/com.dts.freefireth-Bi_wPVrrhYM2nYncc29q7Q==/base.apk', 90: 'Singapore', 91: 'A', 94: 'KqsHT3Yeqo3RLRl8efNiL3aL/1SHwlSrtK0DwNAqdkNBQz70TeVy+icaIwuR3UK4b65Uf3IG5xBFEv0uu+jQZI+rOYCmNCsXjJT4QcZaYgoaaUGG', 96: '{"cur_rate":null,"support_etc2":false}', 104: 53792, 105: 1, 106: 'https://dl-bs.ggpolarbear.com/live/ABHotUpdates/|https://core-bs.ggpolarbear.com/live/ABHotUpdates/|6b2078db9d22dd98f8e9386a39af8462', 107: DEFAULT_VERCFG_SIGN}

def _pb_encode_ordered(fields: Dict[int, Any]) -> bytes:
    buf = bytearray()
    for num in sorted((int(k) for k in fields.keys())):
        val = fields[num] if num in fields else fields.get(str(num))
        if val is None:
            continue
        if isinstance(val, bool):
            val = int(val)
        if isinstance(val, int):
            buf.extend(_pb_varint(num, val))
        elif isinstance(val, (bytes, bytearray)):
            buf.extend(_pb_length(num, bytes(val)))
        else:
            buf.extend(_pb_length(num, str(val)))
    return bytes(buf)
_FIELD_102_BYTES = bytes.fromhex('4503454457550c0766')

def _build_real_login_fields(access_token, open_id, platform, client_version, dev=None, lang_code='en', region='SG') -> Dict[int, Any]:
    plat_str = str(platform)
    plat_int = int(platform) if str(platform).isdigit() else 4
    reg = 'SG'  # SG-only policy: field26 always Singapore
    f = dict(_REAL_CLIENT_PROFILE)
    f[107] = _VERCFG_SIGN_CACHE.get(reg, DEFAULT_VERCFG_SIGN)
    if isinstance(dev, dict):
        if dev.get('system_software'):
            f[8] = str(dev['system_software'])
        if dev.get('screen_width'):
            try:
                f[12] = int(dev['screen_width'])
            except Exception:
                pass
        if dev.get('screen_height'):
            try:
                f[13] = int(dev['screen_height'])
            except Exception:
                pass
        if f.get(12, 0) < f.get(13, 0):
            f[12], f[13] = (f[13], f[12])
        if dev.get('screen_dpi'):
            f[14] = str(dev['screen_dpi'])
        if dev.get('processor_details'):
            f[15] = str(dev['processor_details'])
        if dev.get('memory'):
            try:
                f[16] = int(dev['memory'])
            except Exception:
                pass
        if dev.get('gpu_renderer'):
            f[17] = str(dev['gpu_renderer'])
        if dev.get('gpu_version'):
            f[18] = str(dev['gpu_version'])
        if dev.get('model'):
            br = str(dev.get('brand') or '').strip()
            md = str(dev['model']).strip()
            f[25] = md if not br or md.lower().startswith(br.lower()) else f'{br} {md}'
    is_arm64 = 'ARM64' in str(f.get(15, '')).upper()
    f.update({3: str(datetime.now())[:-7], 4: 'free fire', 5: 1 if plat_str in ('1', '4') else plat_int, 7: str(client_version or '1.132.21'), 11: 'CarrierDataNetwork', 19: (dev or {}).get('unique_device_id') or f'Google|{uuid.uuid4()}', 20: (dev or {}).get('client_ip') or '103.145.112.210', 21: lang_code, 22: str(open_id), 23: plat_str, 26: reg, 29: str(access_token), 30: 1, 42: 'Cellular', 73: 3 if is_arm64 else 2, 74: '/data/app/~~yACsV8QOk9OexgajWQP30A==/com.dts.freefireth-Bi_wPVrrhYM2nYncc29q7Q==/lib/' + ('arm64' if is_arm64 else 'arm'), 76: 1, 78: 3, 79: 2 if is_arm64 else 1, 81: '64' if is_arm64 else '32', 83: '2019121492', 86: 'OpenGLES2', 87: 8191, 88: plat_int, 92: random.randint(8000, 18000), 93: 'android', 95: 111107, 97: 1, 98: 1, 99: plat_str, 100: plat_str, 102: _FIELD_102_BYTES, 103: 1})
    # Server-side screen consistency check (verified live 2026-12-11): this
    # payload family (engine re-login / get_payload) is accepted ONLY with
    # the exact screen 1672x750 — 1666x750 and 1080x2400 were rejected with
    # BR_AUTH_ABNORMAL_GAME_CLIENT, while 1672x750 passed for ARM, ARM64,
    # emulator and tablet profiles. Pin it after the dev merge so random
    # device entries (dev_list carries 2400x1080 etc.) cannot break re-login.
    f[12] = 1672
    f[13] = 750
    return f

async def get_payload(access_token, open_id, platform, version, lang_code='en', region='ID', uid_hint=None):
    dev = get_device_for_account(str(uid_hint or open_id))
    # UNIFIED LOGIN IDENTITY: reuse the generator's payload family — the
    # exact builder that registered this account and completed its first
    # MajorLogin (screen pinned to the registration blob, same network type,
    # install path, build numbers, timestamp TZ and device_id). The former
    # br_engine-only builder (_build_real_login_fields) disagreed with
    # registration on all of those — a second device identity for one
    # account, which the server cross-checks against MajorRegister FIELD_22.
    # JXE-BORN ACCOUNTS (2026-12-19): the SG guild members were registered
    # by jxe_sg/guest_generator.py — hazu's builder answers
    # BR_USING_VERSION_NOT_ALLOW for them even with the accepted
    # (version, code) pair, so route their MajorLogin through the JXE
    # builder + the JXE device store (the registration identity).
    jdev = None
    try:
        with open('/home/user/jxe_sg/devices.json', 'r', encoding='utf-8') as _jf:
            jdev = json.load(_jf).get(str(uid_hint or ''))
    except Exception:
        jdev = None
    if isinstance(jdev, dict) and jdev.get('unique_device_id'):
        try:
            global _JXE_GG_MOD
            if _JXE_GG_MOD is None:
                import importlib.util as _ilu
                _spec = _ilu.spec_from_file_location('_jxe_gg_mod', '/home/user/jxe_sg/guest_generator.py')
                _JXE_GG_MOD = _ilu.module_from_spec(_spec)
                _spec.loader.exec_module(_JXE_GG_MOD)
            # version = JXE Config.GAME_VERSION (NOT the live vercfg
            # remote_version): that pair (1.135.3 / 2019121489) is what the
            # account was registered with and what loginbp accepted live
            # at12:01 today.
            return _JXE_GG_MOD.build_login_and_data_payloads(
                access_token, open_id, platform, _JXE_GG_MOD.Config.GAME_VERSION,
                lang_code, region,
                device_id=jdev.get('unique_device_id'),
                device_profile=jdev,
            )
        except Exception as _je:
            print_warning(f'[PAYLOAD] JXE builder failed for {uid_hint}: {_je!r} -> hazu builder')
    from guest_generator import build_login_and_data_payloads
    return build_login_and_data_payloads(
        access_token, open_id, platform, version, lang_code, region,
        client_ip=(dev or {}).get('client_ip'),
        device_id=(dev or {}).get('unique_device_id'),
        device_profile=dev if isinstance(dev, dict) else None,
    )

_JXE_GG_MOD = None

async def build_majorlogin_payload(open_id, access_token, platform, client_version, dev, region='BD'):
    try:
        # Same unified identity as get_payload (generator payload family) —
        # see the note there; this was the fallback path that produced a
        # login payload inconsistent with the account's registration.
        from guest_generator import build_login_and_data_payloads
        ml, _ld = build_login_and_data_payloads(
            access_token, open_id, platform, client_version, 'en', region,
            client_ip=(dev or {}).get('client_ip') if isinstance(dev, dict) else None,
            device_id=(dev or {}).get('unique_device_id') if isinstance(dev, dict) else None,
            device_profile=dev if isinstance(dev, dict) else None,
        )
        return ml
    except Exception as e:
        print_error(f'build_majorlogin_payload: {e}')
        return None

async def gl_major_login(payload, login_url, release_version):
    url = f"{login_url.rstrip('/')}/MajorLogin"
    # ReleaseVersion follows WIRE_RELEASE_VERSION (OB56, section 33).
    # (caller passes the config-derived OB56 value).
    req_headers = {'Host': 'loginbp.ppmainecoonghj.com', 'Accept': '*/*', 'Accept-Encoding': 'deflate, gzip', 'Authorization': 'Bearer ', 'Content-Type': 'application/x-www-form-urlencoded', 'ReleaseVersion': WIRE_RELEASE_VERSION, 'User-Agent': 'UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)', 'X-GA': 'v1 1', 'X-GA-SV': str(int(time.time())), 'X-Unity-Version': '2022.3.47f1'}
    try:
        import aiohttp, ssl
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
        conn = aiohttp.TCPConnector(family=socket.AF_INET, ssl=ssl_context)
        async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(url, headers=req_headers, data=payload) as response:
                response_content = await response.read()
                print_info(f'MAJOR-LOGIN status={response.status} len={len(response_content)}')
                if _check_majorlogin_ban(None, response_content):
                    return 'BANNED'
                if response.status != 200 or len(response_content) < 40:
                    return None
                best = None
                best_score = -1
                best_off = 0
                for offset in [0, 64, 48, 32, 80, 16, 128, 8, 96, 60, 56, 40, 24, 20, 12, 4]:
                    if offset >= len(response_content):
                        continue
                    cb = response_content[offset:]
                    cand = None
                    try:
                        cand = decode_protobuf_dict(cb)
                    except Exception:
                        cand = None
                    if not cand:
                        try:
                            c2 = decode_protobuf_2(cb)
                            if c2:
                                cand = {str(k): {'data': v} for k, v in c2.items()}
                        except Exception:
                            cand = None
                    if not cand:
                        continue
                    keys = set(cand.keys())
                    has_jwt = '8' in keys or 8 in keys
                    has_url = '10' in keys or 10 in keys
                    score = len(cand) + (100 if has_jwt else 0) + (50 if has_url else 0)
                    if score > best_score:
                        best = cand
                        best_score = score
                        best_off = offset
                    if has_jwt and has_url:
                        break
                if not best or ('8' not in best and 8 not in best):
                    version_config_invalidate()
                    return None
                best['__RAW_HEX__'] = response_content.hex()
                best['__OFFSET__'] = best_off
                return best
    except Exception as e:
        print_error(f'MAJOR-LOGIN {e}')
        return None

async def gl_get_login_data(payload, jwt_token, server_url, release_version):
    url = f"{server_url.rstrip('/')}/GetLoginData"
    _host = server_url.replace('https://', '').replace('http://', '').split('/')[0] or 'clientbp.ppmainecoonghj.com'
    hdrs = {'Host': _host, 'Accept': '*/*', 'Accept-Encoding': 'deflate, gzip', 'Authorization': f'Bearer {jwt_token}', 'Content-Type': 'application/x-www-form-urlencoded', 'ReleaseVersion': WIRE_RELEASE_VERSION, 'User-Agent': 'UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)', 'X-GA': 'v1 1', 'X-GA-SV': str(int(time.time())), 'X-Unity-Version': '2022.3.47f1'}
    try:
        import aiohttp, ssl
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        conn = aiohttp.TCPConnector(family=socket.AF_INET, ssl=ssl_ctx)
        async with aiohttp.ClientSession(connector=conn, timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.post(url, headers=hdrs, data=payload) as r:
                if r.status != 200:
                    return None
                content = await r.read()
                for off in [0, 64, 48, 32, 80, 16, 128, 8, 96]:
                    if off >= len(content):
                        continue
                    try:
                        from protobuf_decoder.protobuf_decoder import Parser
                        c = {str(f.id): f for f in Parser().parse(content[off:])}
                        if c and len(c) >= 3:
                            return c
                    except Exception:
                        pass
        return None
    except Exception:
        return None

def _check_majorlogin_ban(proto, raw_bytes: bytes=b'') -> bool:
    _BAN_STATUS = {2, 3, 8, 9, 10, 14, 15}
    status = getattr(proto, 'status', None) or getattr(proto, 'error_code', None)
    if status in _BAN_STATUS:
        return True
    _BAN_WORDS = ('protection bypass', 'ban', 'suspend', 'frozen', 'terminat', 'block', 'disabled', 'restricted')
    msg = str(getattr(proto, 'error_msg', '') or getattr(proto, 'msg', '') or '').lower()
    if any((w in msg for w in _BAN_WORDS)):
        return True
    if raw_bytes:
        low_raw = raw_bytes.decode('latin1', errors='ignore').lower()
        if any((w in low_raw for w in ('protection bypass', 'suspended', 'account banned', 'frozen'))):
            return True
    return False

# ==================== DATA-UPLOAD CHANNEL (NetworkLogEvent) ==========
# The real client POSTs {cluster-host}/NetworkLogEvent during every
# session (documented cluster endpoint family: LogEvent,
# NetworkLogEvent — same host/auth as GetLoginData). Accounts whose
# sessions never upload get flagged by Garena's2026 check with the
# in-game ban reason "Disabling data upload" (permanent) — the same
# signature regular players get when VPN/ping tools block the channel.
# Our protocol engine never spoke this channel; these calls restore the
# missing presence signal. Body schema is not yet RE'd (the C# client
# code is in encrypted assets) — v1 is presence-first: the request
# itself is what the check looks for. Cadence (60s throttle /120s
# worker) is best-effort, not client-exact.
_NLE_LAST: Dict[str, float] = {}
_LIVE_SESSIONS: Dict[str, Dict[str, Any]] = {}
NLE_MIN_INTERVAL_S = 60.0
_NLE_LOGGED: set = set()
# regions where the {region}network.ggblueshark.com pattern was
# verified against the live version config (others rely on config only)
_NLE_HOSTS_VERIFIED = ('SG', 'BD', 'IND', 'ID')


def _network_log_hosts(region, server_url) -> list:
    """Candidate data-upload bases, best first: the migrated
    ggpolarbear sibling of the per-region network_log_server, then the
    config value itself (live for unmigrated regions such as NA;
    NXDOMAIN fast-fails harmlessly elsewhere). Pattern fallback for any
    region when config is cold.

    Official-client rule (RCA §23, CONFIRMED §21.2): the upload URL is
    `config.NetworkLogServerAddr + Enum.ToString()` — the official client
    NEVER POSTs NetworkLogEvent/LogEvent to the loginbp auth host or the
    game-cluster server_url. The old server_url fallback produced real
    loginbp…/NetworkLogEvent 404s in live logs (requests the official
    client does not make to the auth endpoint) and is removed.
    server_url stays in the signature for call-site compatibility and
    the failure cache only."""
    hosts = []
    region = str(region or '').upper()
    nls = ''
    try:
        import guest_generator as _gg
        nls = str((getattr(_gg, '_EXTRA_CONFIG', {}) or {})
                  .get(region, {}).get('network_log_server') or '')
    except Exception:
        nls = ''
    if not nls:
        # config cold: bounded fetch (same benign GET the login flow uses)
        try:
            import guest_generator as _gg
            _gg.fetch_version_config(region)
            nls = str((getattr(_gg, '_EXTRA_CONFIG', {}) or {})
                      .get(region, {}).get('network_log_server') or '')
        except Exception:
            nls = ''
    if not nls and region:
        nls = f'https://{region.lower()}network.ggblueshark.com/'
    # Infra migration is SPLIT per region (re-probed 2026-12-18,
    # official-shaped POST with ReleaseVersion): BD's config name
    # bdnetwork.ggblueshark.com is NXDOMAIN while its ggpolarbear
    # sibling answers HTTP200; NA is the exact opposite —
    # nanetwork.ggblueshark.com answers HTTP200 and nanetwork.
    # ggpolarbear.com is NXDOMAIN (the old unconditional swap broke
    # NA pre-login telemetry and the login guard withheld MajorLogin).
    # Return BOTH candidates, migrated sibling first; network_log_event
    # tries each until HTTP200, so every region reaches a live host.
    if 'ggblueshark.com' in nls:
        sibling = str(nls).replace('ggblueshark.com',
                                   'ggpolarbear.com').rstrip('/')
        official = str(nls).rstrip('/')
        if sibling:
            hosts.append(sibling)
        if official and official not in hosts:
            hosts.append(official)
    elif nls:
        hosts.append(str(nls).rstrip('/'))
    return hosts


_NLE_REL_CACHE: dict = {}


def _nle_release(region) -> str:
    """ReleaseVersion for the NLE edge — LIVE-PROBED as REQUIRED
    (report §21.7): empty/garbage/absent ReleaseVersion is rejected by
    the edge with HTTP503 (HAProxy 'no server'); only a well-formed
    value reaches the backend.  Order: warmed login cache -> one bounded
    version-config fetch (benign GET, same endpoint the login flow
    already uses) -> GEN_ReleaseVer constant (= config
    latest_release_version; never an invented value)."""
    reg = str(region or '').upper()
    try:
        if reg and reg in _VER_CACHE:
            v = str(_VER_CACHE[reg][0][0] or '')
            if v:
                return v
    except Exception:
        pass
    if reg and reg in _NLE_REL_CACHE:
        return _NLE_REL_CACHE[reg]
    v = ''
    try:
        url = (f'https://version.ggwhitehawk.com/live/ver.php?version=1.135.4'
               f'&lang=en&device=android&channel=android'
               f'&appstore=googleplay&region={reg or "SG"}'
               f'&whitelist_version=1.3.0&whitelist_sp_version=1.0.0')
        r = httpx.get(url, timeout=8.0, verify=False)
        v = str((r.json() or {}).get('latest_release_version') or '')
    except Exception:
        v = ''
    if not v:
        v = GEN_ReleaseVer
    _NLE_REL_CACHE[reg] = v
    return v


# HTTP_EventLogReq field numbers + EventType enum — RE'd from the APK's
# global-metadata (2026-12-12): fields are {1: event_type, 2: event_payload}
# CONFIRMED contractless (NO ProtoMember attributes
# exist on any field in the build — protobuf-net falls back to
# declaration order), and event_type's enum is typedef6595 'EventType',
# a byte enum whose values read from fieldDefaultValues (stride-verified):
#   NONE=0  WEAPON=2  MAP=4  SUP=6  MOV=8  EVE=10
# Ban-RCA §23 (2026-12-13): the event REQUEST body on this channel is
# JSON (reqDataType=2 / LitJson path — live-probed: protobuf bytes get
# HTTP400 'invalid request body', the JSON shape gets 200), event_type
# is a STRING field (disasm: reference store into HTTP_EventLogReq+0x10),
# and the official vocabulary = EventLogger EVENT_TYPE_* constants
# ("EventTypeProtocolStats", ...) plus the enum member names
# ("EventType_NONE"). NONE (bare) appears in no official vocabulary —
# the enum member name is the honest none-category token.
EVENT_TYPE_ENUM = {'NONE': 0, 'WEAPON': 2, 'MAP': 4, 'SUP': 6,
                   'MOV': 8, 'EVE': 10}
EVENT_TYPE_MEMBER_NAME = {'NONE': 'EventType_NONE', 'WEAPON': 'EventType_WEAPON',
                          'MAP': 'EventType_MAP', 'SUP': 'EventType_SUP',
                          'MOV': 'EventType_MOV', 'EVE': 'EventType_EVE'}
DEFAULT_EVENT_TYPE = 'EventType_NONE'
_NLE_FAILED: list = []
_NLE_FAILED_MAX = 200


def _nle_cache_failure(key, server_url, jwt, region, event_type, payload):
    """Bounded failed-send cache (client: CacheFailedLogs) — retried by
    network_log_worker on its next cycle."""
    _NLE_FAILED.append((key, server_url, jwt, region, event_type, payload))
    if len(_NLE_FAILED) > _NLE_FAILED_MAX:
        del _NLE_FAILED[:-_NLE_FAILED_MAX]


def _nle_body(event_type=None, payload=b'{}') -> bytes:
    """NLE request body in the schema the EDGE ACCEPTS (live-probed
    2026-12-13, report §21.7/§22, re-confirmed §23): a JSON object with
    event_type as a STRING and event_payload as a JSON-text string —
    the official reqDataType=2 (LitJson) serialization of
    HTTP_EventLogReq; protobuf/AES bodies get HTTP400 'invalid request
    body' and numeric event_type is rejected.

    event_type handling (RCA §23):
      None            -> DEFAULT_EVENT_TYPE ('EventType_NONE', the
                         typedef6595 enum member name — honest
                         none-category, no fabricated occurrence);
      str             -> passed through unchanged (official EventLogger
                         EVENT_TYPE_* constants, e.g.
                         'EventTypeProtocolStats');
      int/numeric str -> mapped through EVENT_TYPE_ENUM to the official
                         member name (legacy retry-cache values).
    """
    name = DEFAULT_EVENT_TYPE
    if event_type is not None:
        if isinstance(event_type, str) and event_type.strip():
            name = event_type.strip()
        else:
            try:
                ival = int(event_type)
                name = EVENT_TYPE_MEMBER_NAME.get(
                    next((k for k, v in EVENT_TYPE_ENUM.items() if v == ival),
                         'NONE'), DEFAULT_EVENT_TYPE)
            except Exception:
                name = DEFAULT_EVENT_TYPE
    if isinstance(payload, (bytes, bytearray)):
        try:
            ptxt = bytes(payload).decode('utf-8')
        except UnicodeDecodeError:
            ptxt = bytes(payload).decode('utf-8', 'replace')
    else:
        ptxt = str(payload)
    return json.dumps({'event_type': name, 'event_payload': ptxt},
                      separators=(',', ':')).encode('utf-8')


async def network_log_event(uid, server_url, jwt, region='', force=False,
                            event_type=None, payload=b'{}',
                            paths=None, _client=None) -> bool:
    """Best-effort data-upload presence: POST the cluster event family
    ({base}/NetworkLogEvent + {base}/LogEvent — both paths the client
    uses, same host/auth) with the real client's envelope + headers.

    Header set aligned to the OFFICIAL client's request builder
    (IL2CPP re-trace 2026-12-13, report §21):
      GCommon.UnityHttpRequest.Start(token, releaseVersion)@0x82c2b74
      performs exactly three fixed SetRequestHeader calls —
        Authorization = "Bearer " + token        (String.Concat)
        X-GA          = "v1 1"                  (static strings)
        ReleaseVersion= <releaseVersion arg>    (param)
      — plus one loop applying the per-request customHeaders dict
      (contents not statically extractable; UNKNOWN for this path).
      UploadHandlerRaw is constructed WITHOUT a contentType argument
      and set_contentHandler/set_contentType is never called, so the
      Content-Type is Unity's UploadHandlerRaw default
      (application/octet-stream).  User-Agent is UnityWebRequest's
      native default (no SetRequestHeader for it; no 'User-Agent'
      literal exists in global-metadata).  'X-Unity-Version' has no
      literal in the build and is never set by the builder — it is
      NOT sent on this path.  X-GA-SV / Accept / Accept-Encoding are
      likewise absent from the official default set and unverified
      for this path (customHeaders UNKNOWN) — omitted per the
      no-invented-fields rule.
    Throttled per uid; never raises.  Failures are cached for the
    worker's retry cycle."""
    key = str(uid or '')
    if not jwt or not key or not (server_url or region):
        return False
    now = time.time()
    if not force and now - _NLE_LAST.get(key, 0.0) < NLE_MIN_INTERVAL_S:
        return False
    _NLE_LAST[key] = now
    try:
        import guest_generator as _gg
        unity_v = str(getattr(_gg.Config, 'UNITY_VERSION', ''))
    except Exception:
        unity_v = ''
    rel = _nle_release(region)
    try:
        body = _nle_body(event_type, payload)
    except Exception as e:
        print_warning(f'[NLE] {key} body build failed: {e}')
        return False
    # Both cluster paths from the ServiceMessageTypeHTTP family
    # (NetworkLogEvent + LogEvent), across every candidate host.
    _urls = [f'{b}/{p}' for b in _network_log_hosts(region, server_url)
             for p in (paths or ('NetworkLogEvent', 'LogEvent'))]
    # Known-live host first: ggblueshark answers 200 while the
    # ggpolarbear sibling is dead (NXDOMAIN direct / 500-503 via proxies)
    # and used to burn the whole wait_for budget on proxy failovers
    # (live 2026-12-19 14:21 -> LOGIN-GUARD withheld MajorLogin).
    _urls.sort(key=lambda u: 0 if 'ggblueshark' in u else 1)
    _cli = _client or client
    sent_ok = False
    for url in _urls:
        # Official default header set — see docstring (report §21).
        # Do NOT add X-Unity-Version / X-GA-SV / Accept here: they are
        # not part of the re-traced official builder for this path.
        hdrs = {
            'User-Agent': f'UnityPlayer/{unity_v} (UnityWebRequest/1.0, '
                          f'libcurl/8.5.0-DEV)',
            'Authorization': f'Bearer {jwt}',
            'X-GA': 'v1 1',
            'ReleaseVersion': rel,
            'Content-Type': 'application/octet-stream',
        }
        try:
            # Fresh-login telemetry rides the SAME SG proxy chain as the
            # SSO grant + MajorLogin (mixed-geo = the13:55 ban vector);
            # an explicit _client (registration/legacy paths) wins.
            if _client is not None:
                r = await _client.post(url, headers=hdrs, data=body)
            else:
                r = await _login_chain_post(url, headers=hdrs, data=body)
            logkey = f'{key}|{url}|{r.status_code}'
            if logkey not in _NLE_LOGGED:
                _NLE_LOGGED.add(logkey)
                if r.status_code == 200:
                    print_info(f'[NLE] {key} data-upload OK -> {url} '
                               f'HTTP200')
                else:
                    try:
                        _btxt = ' '.join((r.text or '').split())[:160]
                    except Exception:
                        _btxt = ''
                    print_warning(f'[NLE] {key} {url} -> HTTP '
                                  f'{r.status_code} {_btxt}')
            if r.status_code == 200:
                sent_ok = True
                break   # one200 = upload presence; keep the chain under the caller's wait_for
            else:
                _nle_cache_failure(key, server_url, jwt, region,
                                   event_type, payload)
        except Exception as e:
            logkey = f'{key}|{url}|ERR'
            if logkey not in _NLE_LOGGED:
                _NLE_LOGGED.add(logkey)
                print_warning(f'[NLE] {key} {url} error: {e}')
            _nle_cache_failure(key, server_url, jwt, region,
                               event_type, payload)
    return sent_ok


def network_log_event_sync(uid, server_url, jwt, region='', force=False,
                           timeout=15.0) -> bool:
    """Synchronous wrapper for non-async callers (guest_generator
    registration). Runs network_log_event in its OWN event loop with a
    FRESH HTTP client, so the main loop's shared `client` is never used
    cross-loop. Never raises; returns False on any failure/timeout."""

    async def _run():
        async with _make_ipv4_http_client() as cli:
            return await network_log_event(uid, server_url, jwt,
                                          region=region, force=force,
                                          _client=cli)

    try:
        return bool(asyncio.run(asyncio.wait_for(_run(),
                                                 timeout=timeout)))
    except Exception as e:
        print_warning(f'[NLE-SYNC] {uid}: {e}')
        return False


async def network_log_worker():
    """Periodic data-upload presence for every live session."""
    await asyncio.sleep(20)
    while True:
        try:
            # Retry the failed-send cache first (client: SendCachedLogs)
            # — one pass per cycle; re-failures re-queue for the next.
            _retry_batch = list(_NLE_FAILED)
            _NLE_FAILED.clear()
            for t in _retry_batch:
                try:
                    await network_log_event(t[0], t[1], t[2], region=t[3],
                                            force=True, event_type=t[4],
                                            payload=t[5])
                except Exception:
                    pass
            now = time.time()
            for k in [k for k, v in _LIVE_SESSIONS.items()
                      if now - v.get('ts', 0) > 21600]:
                _LIVE_SESSIONS.pop(k, None)
                _NLE_LOGGED.discard(k)
            for uid, s in list(_LIVE_SESSIONS.items()):
                await network_log_event(uid, s.get('server_url'),
                                        s.get('jwt'),
                                        region=s.get('region', ''))
        except Exception as e:
            print_error(f'[NLE-W] {e}')
        await asyncio.sleep(120)


# X-GA-SV values actually used for each issued jwt (session coherence:
# GetLoginData must present the SAME SV the jwt was minted under — see
# send_getlogin).
_MAJORLOGIN_SV: dict = {}

# Requests session for clientbp session-class POSTs (transport parity
# with the proven creation chain; created lazily at first use).
_GETLOGIN_SESSION = None


def _get_getlogin_session():
    global _GETLOGIN_SESSION
    if _GETLOGIN_SESSION is None:
        import requests as _rq
        _GETLOGIN_SESSION = _rq.Session()
    return _GETLOGIN_SESSION


async def send_majorlogin(data, release_version, server_url, uid=None):
    global LAST_LOGIN_ERROR
    LAST_LOGIN_ERROR = ''
    try:
        url = f'{server_url}MajorLogin' if server_url.endswith('/') else f'{server_url}/MajorLogin'
        hdrs = headers.copy()
        # loginbp routes by ReleaseVersion: the OB56 route answers 500 for
        # ANY input (pre-content). OB55 = the live route — callers pass the
        # config value (OB56), so pin here (same as guest_generator.major_login).
        hdrs['ReleaseVersion'] = WIRE_RELEASE_VERSION
        hdrs['X-GA-SV'] = str(int(time.time()))
        hdrs['Host'] = 'loginbp.ppmainecoonghj.com'
        # SG-lock geo rule: MajorLogin MUST exit an SG IP — a direct-LK
        # MajorLogin on an SG account is the protection-bypass BAN vector
        # (8602266341/8602274571/8602285924). _login_chain_post = failover
        # proxy list, NEVER direct; if every proxy fails it raises, the
        # outer handler prints and returns None (login fails, no ban).
        r = await _login_chain_post(url, headers=hdrs, data=data)
        if r.status_code != 200:
            reason = ''
            try:
                txt = str(getattr(r, 'text', '') or '')[:200].replace('\n', ' ')
                try:
                    import json as _jj
                    j = _jj.loads(txt)
                    if isinstance(j, dict):
                        reason = str(j.get('message') or j.get('error')
                                     or j.get('msg') or '')
                except Exception:
                    reason = txt
            except Exception:
                reason = ''
            LAST_LOGIN_ERROR = (f'HTTP {r.status_code}'
                                + (f': {reason}' if reason else ''))
            print_error(f'[MAJORLOGIN] {LAST_LOGIN_ERROR}')
            return None
        c = r.content
        if _check_majorlogin_ban(None, c):
            if uid:
                mark_account_banned(uid, c, 'majorlogin')
            return 'BANNED'
        if len(c) < 40:
            return None
        for off in [0, 64] + list(range(128)):
            try:
                m = thunderFF_pb2.MajorLoginRes()
                m.ParseFromString(c[off:])
                if _check_majorlogin_ban(m, c):
                    if uid:
                        mark_account_banned(uid, c, 'majorlogin')
                    return 'BANNED'
                if m.region and m.token:
                    _MAJORLOGIN_SV[str(m.token)] = str(hdrs.get('X-GA-SV') or '')
                    return m
            except Exception:
                continue
        version_config_invalidate()
        return None
    except Exception as e:
        print_error(f'[MAJORLOGIN] {e}')
        if 'DecodeError' in repr(e):
            version_config_invalidate()
        return None

async def send_getlogin(data, base_url, token, release_version):
    try:
        url = f"{base_url.rstrip('/')}/GetLoginData"
        hdrs = headers.copy()
        # loginbp/clientbp route by ReleaseVersion like MajorLogin: OB55 =
        # live route (OB56 = 500/401 signature-invalid). Pin regardless of
        # the config-derived caller value.
        hdrs['ReleaseVersion'] = WIRE_RELEASE_VERSION
        # Session-coherence probe (19:44-19:59 x12: 401/503 with a fresh
        # ts): reuse the EXACT X-GA-SV this jwt was issued under in
        # MajorLogin — same value, same session, no derivation involved.
        hdrs['X-GA-SV'] = (_MAJORLOGIN_SV.get(str(token))
                            or str(int(time.time())))
        # Header parity with guest_generator.get_login_data (the builder
        # that completed GetLoginData in the17:56 creation chain): that
        # request carried X-EP-Counter: 1.
        hdrs['X-EP-Counter'] = '1'
        hdrs['Authorization'] = f'Bearer {token}'
        # Transport parity (2026-12-1920:06: still 401 after payload,
        # header, SV and Host fixes - the one remaining delta vs the
        #17:56 creation chain that got clientbp 200s is the HTTP stack:
        # creation ran on python-requests (GarenaClient.session), the bot
        # on httpx. Same headers, same payload, requests transport.
        r = await asyncio.to_thread(
            lambda: _get_getlogin_session().post(
                url, headers=hdrs, data=data, verify=False, timeout=10))
        if r.status_code != 200:
            print_error(f'[GETLOGIN] HTTP {r.status_code} url={url} '
                        f'sv={hdrs.get("X-GA-SV")} '
                        f'body={bytes(r.content or b"")[:80]!r}')
            return None
        c = r.content
        rp = thunderFF_pb2.GetLoginDataRes()
        ok = False
        try:
            rp.ParseFromString(c)
            if rp.functional_addrs or rp.informational_addrs:
                ok = True
        except Exception:
            pass
        if not ok:
            for off in range(min(128, len(c))):
                try:
                    cand = thunderFF_pb2.GetLoginDataRes()
                    cand.ParseFromString(c[off:])
                    if cand.functional_addrs or cand.informational_addrs:
                        rp = cand
                        break
                except Exception:
                    continue
        dd = {}
        try:
            man = _decode_proto_manual(c)
            if man:
                dd = {str(k): {'data': v} for k, v in man.items()}
            else:
                parsed = Parser().parse(c.hex())
                dd = await parse_results(parsed)
        except Exception:
            pass
        return (rp, dd)
    except Exception as _ge:
        print_error(f'[GETLOGIN] exception {_ge!r}')
        return None

async def send_ping(account_id, token, release_version, ping_url=None):
    try:
        try:
            acc = int(account_id)
        except Exception:
            acc = 0
        now_ms = int(time.time() * 1000)
        payload = struct.pack('<Q', acc & 18446744073709551615) + struct.pack('<Q', now_ms & 18446744073709551615)
        req_id = secrets.token_urlsafe(18)[:22]
        # ReleaseVersion is edge-required (report §21.7): empty/garbage
        # values are answered with HTTP503 — never send an empty one.
        release_version = str(release_version or '').strip() or GEN_ReleaseVer
        # loginbp/Ping routes by ReleaseVersion like MajorLogin — pin the
        # live OB55 route regardless of the config-derived caller value.
        hdrs = {'accept': '*/*', 'accept-encoding': 'deflate, gzip', 'authorization': f'Bearer {token}', 'content-type': 'application/x-www-form-urlencoded', 'releaseversion': WIRE_RELEASE_VERSION, 'user-agent': 'UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)', 'x-ga': 'v1 1', 'x-unity-version': '2022.3.47f1'}
        r = await client.post(str(ping_url or PING_URL), headers=hdrs, content=payload, timeout=PING_TIMEOUT)
        return r.status_code == 200
    except Exception:
        return False

async def ping_worker(account_id, token, release_version, region='ID', ping_url=None):
    if not ENABLE_HTTP_PING:
        return
    _purl = str(ping_url or PING_URL)
    uid_str = str(account_id)
    ok_count = 0
    fails = 0
    try:
        await asyncio.sleep(5.0 + random.uniform(0, 2.0))
        while True:
            ok = await send_ping(uid_str, token, release_version, _purl)
            if ok:
                ok_count += 1
                fails = 0
                if DEBUG_TEAM_PACKETS and ok_count % 10 == 0:
                    print_info(f'[PING] {uid_str} OK total={ok_count}')
            else:
                fails += 1
                if DEBUG_TEAM_PACKETS and fails <= 3:
                    print_warning(f'[PING] {uid_str} fail #{fails}')
            await asyncio.sleep(max(5.0, PING_INTERVAL + random.uniform(-3.0, 3.0)))
    except asyncio.CancelledError:
        pass
    finally:
        if DEBUG_TEAM_PACKETS:
            print_info(f'[PING] Stopped {uid_str} OK={ok_count}')

async def build_tcp_startup_packet(account_id, token, server_time, key, iv, region='ID', typ='OnLine'):
    if isinstance(key, str) and key:
        try:
            key = bytes.fromhex(key)
        except Exception:
            key = AES_KEY
    elif isinstance(key, dict) and '__bytes_hex__' in key:
        try:
            key = bytes.fromhex(key['__bytes_hex__'])
        except Exception:
            key = AES_KEY
    elif not isinstance(key, (bytes, bytearray)):
        key = AES_KEY
    if isinstance(iv, str) and iv:
        try:
            iv = bytes.fromhex(iv)
        except Exception:
            iv = AES_IV
    elif isinstance(iv, dict) and '__bytes_hex__' in iv:
        try:
            iv = bytes.fromhex(iv['__bytes_hex__'])
        except Exception:
            iv = AES_IV
    elif not isinstance(iv, (bytes, bytearray)):
        iv = AES_IV
    uid_hex = f'{int(account_id):016x}'
    ts_hex = f'{int(server_time):08x}'
    enc = (await aes_encrypt(token.encode(), key, iv)).hex()
    enc_len = f'{len(enc) // 2:08x}'
    reg = 'SG'  # SG-only policy
    # OB56 gateway envelope (REF tcp-vip xAuThSTarTuP): nonce byte in
    # 101..149 + region line byte; OnLine carries a SECOND timestamp
    # (send-time, ts2) between the pad and the cipher length. The missing
    # ts2 field = the structural delta vs the OB56-era reference -> the
    # server's parser reads garbage lengths and closes (drop loop,
    # run #3). Region line byte keeps our proven BD/IND/SG mapping.
    line = '19' if reg in ('ID', 'BD') else '14' if reg == 'IND' else '07'
    nonce = f'{random.randint(101, 149):02x}'
    if typ == 'OnLine':
        ts2_hex = f'{int(time.time()):08x}'
        return f'{nonce}{line}{uid_hex}{ts_hex}00000000{ts2_hex}{enc_len}{enc}'
    return f'{nonce}{line}{uid_hex}{ts_hex}{enc_len}{enc}'

async def send_keep_alive(region='BD'):
    try:
        return bytes.fromhex('0207')  # official SG keepalive (dump 2026-12-19: 58x 0207)
    except Exception:
        return bytes.fromhex('0207')
BR_HEX = '080112800a0a010110013a110a044944433110aa011a064555524f50453a100a044944433210311a064555524f504540014a0801090a0b1219202758016291090a8001303838463832424630324139363736373032303130313030303030303030303030303031363030303130303135303030323232463937454545304630303030303034363736323531343030303030303030303030303030303030303030303030303030303030303030303030303066663030303030303030636163666131366410241afb02735d5e571400024a775d45414d1a041b1c001f11010449715f4243481a001e1d071c1703004b1a4066785c524570735c51486775421b5c5a4c07504042685a63610816054e19025e75196001477c015165406370195f5547404e4550640103020f1304064863754268676c755f65576e40467e5f0a417a4701026d675d6e73670b1108495a4c6a0b78470b740065645e525a057258425f584a447d4e6759440c11044e7c596d7f4b625f7d04055a47505c4e1d6b5b4107447d7201057d7f0f14084e430457674f7e517d72015172415d027473577c4d615f79535256780911030f4d5e027a797f614165067806505d53777750475e75064257076500460817014e741e7e5078487e7a7c465e7669767153497064605a7376677773550d160148037e18675966787f4c42607a645f577e7b441b460776026b18685d0b110205490060020f70676175654674706671797f41067346677c4e06585e780f15074c57047b40517075415f6364027259674b5b0166407f7340600407770a22047a5d5c52300b3a0a167305067162727516134208312e3133302e3232480350015ae90403626253513635686e556f4e36416456324b796f566c636f477776484f624e56526c4d727073504b4f43654177616848494176795556497273743752737149734a7a786b3247525268377a2f637664626d504f6a73552f79626d38547a4c69586d2f474351696d494b53486833447955726f39515152756c34545350626d6d624b7949565937545671577059455372323646572f59624578507338514f706d317372785455736c30796a434144444d4f34616a654b615753366361496c554b4963797a494e396d52516f715277687939797257476d337a644345337a6a61436f492f5a585233656f65365a42647a64677654636b6b665733356e4d4c6a6a565072564b6433523172756174394e50514150724a5546627859696c4c5a3859707336654d5447666b6649793574666a526c314d4648706b51774c6373374439656378566c41636f374e664f6d2b30654756466c4434744478706771385533595973587645384842502f70666c767a737138316a32524f4d7857437556445442492f684735625462773166456e4249725162762b636144775147696f74554e316d4c4b77734379456f4766706746614251457645672b736a764c4c78704743334c304a5344532f74526169504354553344374e6249306547516651622f5a466f4c36455630775a324d6f583932414c572f5049752f56634663584e70596b356f7966326151416a536971486a2f363276354843644f525551303578754e6171795251625653704654303137655237675255636b4966366c6f447476342b514e4a4670766d74757077707774396a5a5974437a4b56743657726d6e36785837706658456251555434684f3758a201050803108703a201050804108103a20105080510c001a20105081d10cc01a2010408161078a20105080e10af01a201020815'

async def start_game_battle_royale(region, client_version, writer, key, iv):
    packet = bytes.fromhex(BR_HEX)
    try:
        proto = JXE_X.StartMatch()
        proto.ParseFromString(packet)
        if hasattr(proto.main, 'region_list') and len(proto.main.region_list) > 0:
            proto.main.region_list[0].region = region
            if len(proto.main.region_list) > 1:
                proto.main.region_list[1].region = region
        if hasattr(proto.main, 'client_version'):
            proto.main.client_version.remote_version = client_version
        packet = proto.SerializeToString()
    except Exception:
        pass
    enc = (await aes_encrypt(packet, key, iv)).hex()
    plen = len(enc) // 2
    hl = hex(plen)[2:]
    hl = hl if len(hl) > 1 else '0' + hl
    reg = str(region).upper() if region else 'BD'
    pfx = '031900' if reg in ('BD', 'ID') else '031400' if reg == 'IND' else '030700'
    final = pfx + '0' * (6 - len(hl)) + hl + enc
    writer.write(bytes.fromhex(final))
    await writer.drain()
    print_info(f'[BR] search sent ({plen}B) R={reg}')

def _udp_send(loop, sock_or_transport, data: bytes, addr):
    if hasattr(sock_or_transport, 'sendto') and not isinstance(sock_or_transport, socket.socket):
        sock_or_transport.sendto(data, addr)
        return None
    return loop.sock_sendto(sock_or_transport, data, addr)

def _sync_has_ssan_zig(n):
    z = (n << 1) & 18446744073709551615
    out = bytearray()
    while z >= 128:
        out.append((z & 127) | 128)
        z >>= 7
    out.append(z)
    return bytes(out)

async def has_ssan_zig(n):
    return _sync_has_ssan_zig(n)

def _uleb_raw(n):
    out = bytearray()
    while True:
        b = n & 127
        n >>= 7
        if n:
            out.append(b | 128)
        else:
            out.append(b)
            break
    return bytes(out)

_ULEB_SMALL = tuple(_uleb_raw(i) for i in range(4096))

def _sync_uleb_encode(n):
    if 0 <= n < 4096:
        return _ULEB_SMALL[n]
    return _uleb_raw(n)

async def uleb_encode(n):
    return _sync_uleb_encode(n)

def _sync_zigzag_encode_signed(n):
    try:
        n = int(n)
    except Exception:
        n = 0
    zz = (n << 1) ^ (n >> 63)
    if zz < 0:
        zz = -zz
    out = bytearray()
    while True:
        b = zz & 127
        zz >>= 7
        if zz:
            b |= 128
        out.append(b)
        if not zz:
            break
    return bytes(out)

async def zigzag_encode_signed(n):
    return _sync_zigzag_encode_signed(n)

def _sync_tea_enc(v0, v1, k0, k1, k2, k3):
    s = 0
    delta = _DELTA
    for _ in range(_ROUNDS):
        s = (s + delta) & 4294967295
        v0 = (v0 + ((((v1 << 4) & 4294967295) + k0) & 4294967295 ^ (v1 + s) & 4294967295 ^ ((v1 >> 5) + k1) & 4294967295)) & 4294967295
        v1 = (v1 + ((((v0 << 4) & 4294967295) + k2) & 4294967295 ^ (v0 + s) & 4294967295 ^ ((v0 >> 5) + k3) & 4294967295)) & 4294967295
    return (v0, v1)

async def tea_enc(v0, v1, k0, k1, k2, k3):
    return _sync_tea_enc(v0, v1, k0, k1, k2, k3)

def _sync_tea_dec(v0, v1, k0, k1, k2, k3):
    delta = _DELTA
    s = (delta * _ROUNDS) & 4294967295
    for _ in range(_ROUNDS):
        v1 = (v1 - ((((v0 << 4) & 4294967295) + k2) & 4294967295 ^ (v0 + s) & 4294967295 ^ ((v0 >> 5) + k3) & 4294967295)) & 4294967295
        v0 = (v0 - ((((v1 << 4) & 4294967295) + k0) & 4294967295 ^ (v1 + s) & 4294967295 ^ ((v1 >> 5) + k1) & 4294967295)) & 4294967295
        s = (s - delta) & 4294967295
    return (v0, v1)

async def tea_dec(v0, v1, k0, k1, k2, k3):
    return _sync_tea_dec(v0, v1, k0, k1, k2, k3)

def _sync_tea_cbc_encrypt(padded, key_bytes):
    k0, k1, k2, k3 = struct.unpack_from('<4I', key_bytes, 0)
    n = len(padded)
    out = bytearray(n)
    unpack_2I = struct.unpack_from
    pack_2I = struct.pack_into
    pc0 = pc1 = 0
    pi0 = pi1 = 0
    delta = _DELTA
    rounds = _ROUNDS
    M = 4294967295
    for i in range(0, n, 8):
        p0, p1 = unpack_2I('<2I', padded, i)
        x0 = p0 ^ pc0
        x1 = p1 ^ pc1
        v0, v1 = x0, x1
        s = 0
        for _ in range(rounds):
            s = (s + delta) & M
            v0 = (v0 + ((((v1 << 4) & M) + k0) & M ^ (v1 + s) & M ^ ((v1 >> 5) + k1) & M)) & M
            v1 = (v1 + ((((v0 << 4) & M) + k2) & M ^ (v0 + s) & M ^ ((v0 >> 5) + k3) & M)) & M
        o0 = v0 ^ pi0
        o1 = v1 ^ pi1
        pack_2I('<2I', out, i, o0, o1)
        pc0, pc1 = o0, o1
        pi0, pi1 = x0, x1
    return bytes(out)

async def tea_cbc_encrypt(padded, key_bytes):
    return _sync_tea_cbc_encrypt(padded, key_bytes)

def _sync_tea_cbc_decrypt(body, key_bytes):
    k0, k1, k2, k3 = struct.unpack_from('<4I', key_bytes, 0)
    n = len(body)
    out = bytearray(n)
    unpack_2I = struct.unpack_from
    pack_2I = struct.pack_into
    pi0 = pi1 = 0
    pc0 = pc1 = 0
    delta = _DELTA
    rounds = _ROUNDS
    M = 4294967295
    s_init = (delta * rounds) & M
    for i in range(0, n, 8):
        b0, b1 = unpack_2I('<2I', body, i)
        v0 = b0 ^ pi0
        v1 = b1 ^ pi1
        s = s_init
        for _ in range(rounds):
            v1 = (v1 - ((((v0 << 4) & M) + k2) & M ^ (v0 + s) & M ^ ((v0 >> 5) + k3) & M)) & M
            v0 = (v0 - ((((v1 << 4) & M) + k0) & M ^ (v1 + s) & M ^ ((v1 >> 5) + k1) & M)) & M
            s = (s - delta) & M
        pack_2I('<2I', out, i, v0 ^ pc0, v1 ^ pc1)
        pc0, pc1 = b0, b1
        pi0, pi1 = v0, v1
    return bytes(out)

async def tea_cbc_decrypt(body, key_bytes):
    return _sync_tea_cbc_decrypt(body, key_bytes)

def _sync_build_padded(content):
    pad_len = (8 - (len(content) + 10) % 8) % 8
    return bytes([pad_len, 0, 0]) + b'\x00' * pad_len + content + b'\x00' * 7

async def build_padded(content):
    return _sync_build_padded(content)

def _safe_layout(layout, mask=None):
    """Header layouts are digit masks over 0..4 (sendOption, cmd, orderId, flags, length).

    A server-issued match code can contain digits outside that set. That used to raise
    KeyError inside _sync_encode_header, which the match loop reported as
    "[FUNC] Match parse: 5" and then discarded the found match. Fall back to the
    canonical non-RUDP layout instead of failing the match.
    """
    try:
        # NOTE: a list layout intentionally stringifies to failure and falls
        # back to [0,1,3,4] — build_match_startup_packets passes match_code
        # as a list, and [0,1,3,4] is the BR join format the server has
        # proven to accept (pinned by tests/test_cs_join.py). Callers that
        # need a specific so=0 layout (CS keepalive/skill nr=[0,1,4,3]) must
        # pass it as a digit string, e.g. ''.join(str(c) for c in nr).
        codes = [int(c) for c in str(layout).strip()]
    except Exception:
        return [0, 1, 3, 4]
    if not codes or any(c not in _FIELD_SIZES for c in codes):
        if mask is not None:
            return _safe_layout(mask)
        return [0, 1, 3, 4]
    return codes


def _sync_encode_header(layout, so, cmd, oid, flags, length, k, v80):
    out = bytearray()
    for code in layout:
        if code not in _FIELD_SIZES:
            continue
        if code == 0:
            val = so
        elif code == 1:
            val = cmd
        elif code == 2:
            val = oid
        elif code == 3:
            val = flags
        else:
            val = length
        if _FIELD_SIZES[code] == 1:
            out.append((val & 255) ^ k)
        else:
            v = ((val & 65535) ^ v80) & 65535
            out.append(v & 255)
            out.append((v >> 8) & 255)
    return bytes(out)

async def encode_header(layout, so, cmd, oid, flags, length, k, v80):
    return _sync_encode_header(layout, so, cmd, oid, flags, length, k, v80)

def _sync_crc7_buff(crc, buf):
    c = crc & 127
    tbl = CRC7_TABLE
    for b in buf:
        c = tbl[((c << 1) ^ b) & 255]
    return c & 127

async def crc7_buff(crc, buf):
    return _sync_crc7_buff(crc, buf)

def _sync_sv_frame(msg_key, layout, so, cmd, oid, flags, content, key, encrypted=True):
    layout = _safe_layout(layout)
    k = key[0]
    v80 = (k << 8 | k) & 65535
    body = _sync_tea_cbc_encrypt(_sync_build_padded(content), key) if encrypted else content
    hdr = _sync_encode_header(layout, so, cmd, oid, flags, len(body), k, v80)
    pkt = bytearray(2 + len(hdr) + len(body))
    pkt[0] = msg_key
    pkt[2:2 + len(hdr)] = hdr
    pkt[2 + len(hdr):] = body
    pkt[1] = _sync_crc7_buff(0, memoryview(pkt)[2:]) & 127
    return bytes(pkt)

async def sv_frame(msg_key, layout, so, cmd, oid, flags, content, key, encrypted=True):
    return _sync_sv_frame(msg_key, layout, so, cmd, oid, flags, content, key, encrypted=encrypted)

def _sync_build_packet(msg_key, layout, so, cmd, oid, flags, content, key, encrypted=True):
    layout = _safe_layout(layout)
    k = key[0]
    v80 = (k << 8 | k) & 65535
    body = _sync_tea_cbc_encrypt(_sync_build_padded(content), key) if encrypted else content
    hdr = _sync_encode_header(layout, so, cmd, oid, flags, len(body), k, v80)
    pkt = bytearray(2 + len(hdr) + len(body))
    pkt[0] = msg_key
    pkt[2:2 + len(hdr)] = hdr
    pkt[2 + len(hdr):] = body
    pkt[1] = _sync_crc7_buff(0, memoryview(pkt)[2:]) & 127
    return bytes(pkt)

async def build_packet(msg_key, layout, so, cmd, oid, flags, content, key, encrypted=True):
    return _sync_build_packet(msg_key, layout, so, cmd, oid, flags, content, key, encrypted=encrypted)

_LAYOUT_CACHE: Dict[str, Tuple[list, list]] = {}
# account ids whose Homer loadout (character102000037 + skill5506) has been
# confirmed equipped this process — CS-only, populated by the pre-queue pass.
_HOMER_EQUIPPED: set = set()
# acc_ids whose login-window Give/Select came back 401 (state beats the
# rolling600-line log buffer - the flow's equip gate reads this).
_EQUIP_401_SEEN: set = set()

def _sync_layouts_from_mask(mask):
    ms = str(mask).strip()
    cached = _LAYOUT_CACHE.get(ms)
    if cached is not None:
        return cached
    ru = [int(c) for c in ms]
    nr = [c for c in ru if c != 2]
    if any(c not in _FIELD_SIZES for c in ru):
        print_warning(f'[RUDP] match code {ms} is not a valid header layout -> using default layout')
        ru = [0, 1, 2, 3, 4]
        nr = [0, 1, 3, 4]
    res = (ru, nr)
    if len(_LAYOUT_CACHE) < 1024:
        _LAYOUT_CACHE[ms] = res
    return res

async def layouts_from_mask(mask):
    return _sync_layouts_from_mask(mask)

def _sync_build_hello_packet(text, key, layout):
    data = text.encode('utf-8')
    if len(data) > 25:
        raise ValueError('too long')
    content = b'\x10\x00\x00\x00' + data + b'\x00' * (29 - 4 - len(data))
    k = key[0] if key else 10
    v80 = (k << 8 | k) & 65535
    layout = _safe_layout(layout)
    padded = _sync_build_padded(content)
    enc_body = _sync_tea_cbc_encrypt(padded, key)
    hdr = _sync_encode_header(layout, 1, 1, 0, 1, len(enc_body), k, v80)
    pkt = bytearray(2 + len(hdr) + len(enc_body))
    pkt[0] = 99
    pkt[2:2 + len(hdr)] = hdr
    pkt[2 + len(hdr):] = enc_body
    pkt[1] = _sync_crc7_buff(0, memoryview(pkt)[2:]) & 127
    return bytes(pkt).hex()

async def build_hello_packet(text, key, layout):
    return _sync_build_hello_packet(text, key, layout)

def _sync_classify(frame):
    cmd = frame['cmd']
    name = MESSAGE_ID_TO_NAME.get(cmd, f'UNKNOWN_{cmd}')
    if name == 'UDP_HELLO':
        return 'HELLO'
    if name == 'UDP_ACK':
        return 'ACK'
    if name == 'UDP_PING':
        return 'PING'
    if name == 'RUDP_JOIN_MATCH':
        return 'JOIN_MATCH'
    if name.startswith('RUDP_'):
        return name
    if name.startswith('UDP_'):
        return name
    return 'DATA'

async def classify(frame):
    return _sync_classify(frame)

def _sync_reply_for(frame, key, mask, ack_key=104, ping_key=109, hello_key=91, ack_style='short'):
    _, nr = _sync_layouts_from_mask(mask)
    nr_s = ''.join(str(c) for c in nr)  # digit-string keeps _safe_layout exact (nr=[0,1,4,3])
    typ = _sync_classify(frame)
    if typ == 'HELLO':
        if ack_style == 'echo':
            content = frame['content'] if frame['content'] else b'\x10\x00\x00\x00'
            return (typ, _sync_build_packet(hello_key, nr_s, 1, 1, None, 1, content, key))
        return (typ, _sync_build_packet(ack_key, nr_s, 0, 2, None, 1, b'\x01\x00', key))
    if typ == 'ACK':
        content = frame['content'] if frame['content'] else b'\x01\x00'
        return (typ, _sync_build_packet(ack_key, nr_s, 0, 2, None, 1, content, key))
    if typ == 'PING':
        c = frame['content']
        counter = c[:4] if len(c) >= 4 else c
        return (typ, _sync_build_packet(ping_key, nr_s, 0, 3, None, 0, counter + b'\x00\x00\x00', key, encrypted=False))
    if typ == 'JOIN_MATCH':
        return (typ, _sync_build_packet(ack_key, nr_s, 0, 2, None, 1, b'\x02\x00', key))
    return (typ, None)

async def reply_for(frame, key, mask, ack_key=104, ping_key=109, hello_key=91, ack_style='short'):
    return _sync_reply_for(frame, key, mask, ack_key=ack_key, ping_key=ping_key, hello_key=hello_key, ack_style=ack_style)

_PROC_T0 = time.monotonic()

async def keepalive_ping(sock, ip, port, key_bytes, mask, stop_event):
    nr = _sync_layouts_from_mask(mask)[1]
    nr_s = ''.join(str(c) for c in nr)
    # Dec19 official dump: C2S UDP_PING (cmd3) every ~1.0s, msg_key chosen
    # from the official unreliable band 100..109 (observed 64..6d), nr-layout
    # hdr so=0 flags=0, body = u32LE monotonic-ms counter + 2 zero bytes.
    ping_keys = list(range(100, 110))
    loop = asyncio.get_running_loop()
    i = 0
    while not stop_event.is_set():
        pk = ping_keys[i % len(ping_keys)]
        counter = (int((time.monotonic() - _PROC_T0) * 1000) + 120000) & 4294967295
        pkt = _sync_build_packet(pk, nr_s, 0, 3, None, 0, struct.pack('<I', counter) + b'\x00\x00', key_bytes, encrypted=False)
        try:
            res = _udp_send(loop, sock, pkt, (ip, port))
            if res is not None:
                await res
        except Exception:
            pass
        i += 1
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=bypass_packet_jitter(1.0, 0.2))
        except asyncio.TimeoutError:
            pass

def _sync_try_header(buf, layout, k, v80):
    off = 2
    n = len(buf)
    out = {}
    for code in layout:
        size = _FIELD_SIZES[code]
        if off + size > n:
            return None
        out[_FIELD_NAMES[code]] = (buf[off] ^ k) if size == 1 else (((buf[off] | (buf[off + 1] << 8)) ^ v80) & 65535)
        off += size
    out['headerLen'] = off
    return out

async def try_header(buf, layout, k, v80):
    return _sync_try_header(buf, layout, k, v80)

def _sync_oicq_unpad(padded):
    if not padded or len(padded) < 8:
        return None
    if padded[-7:] != b'\x00\x00\x00\x00\x00\x00\x00':
        return None
    pad_len = padded[0] & 7
    s = 3 + pad_len
    e = len(padded) - 7
    return padded[s:e] if s < e else b''

async def oicq_unpad(padded):
    return _sync_oicq_unpad(padded)

def _sync_decode_packet(packet, key, mask=None, needed_cmds=None):
    data = bytes(packet) if isinstance(packet, (bytes, bytearray, memoryview)) else bytes.fromhex(packet)
    n = len(data)
    if n < 8:
        return None
    k = key[0]
    v80 = (k << 8 | k) & 65535
    crc_ok = None
    candidates = []
    if mask:
        ru, nr = _sync_layouts_from_mask(mask)
        layouts = (('RUDP', ru), ('nonRUDP', nr))
    else:
        layouts = [('RUDP', list(p)) for p in itertools.permutations([0, 1, 2, 3, 4])]
        layouts += [('nonRUDP', list(p)) for p in itertools.permutations([0, 1, 3, 4])]
    for kind, layout in layouts:
        f = _sync_try_header(data, layout, k, v80)
        if not f:
            continue
        if f['flags'] > 7 or f['sendOption'] > 7:
            continue
        if f['flags'] & 4:
            if f['headerLen'] + 3 > n:
                continue
            ack_ext = 3 + (data[f['headerLen'] + 2] ^ k)
        else:
            ack_ext = 0
        hdr_len = f['headerLen'] + ack_ext
        if hdr_len + f['length'] != n:
            continue
        cmd = f['cmd']
        if needed_cmds is not None:
            if cmd not in needed_cmds:
                return {'kind': kind, 'layout': layout, 'headerLen': hdr_len, 'msgKey': data[0], 'cmd': cmd, 'flags': f['flags'], 'sendOption': f['sendOption'], 'orderId': f.get('orderId'), 'length': f['length'], 'content': b'', 'strippedHead': data[hdr_len:hdr_len + min(f['length'], n - hdr_len)].hex(), 'crcOk': True, 'score': 2, 'total': n}
            if cmd == MSG_PLAYER_STATE_SYNC and not (f['flags'] & 1):
                flen = f['length']
                if flen < 16 or data[hdr_len] != 0 or data[hdr_len + 1] != 2:
                    return {'kind': kind, 'layout': layout, 'headerLen': hdr_len, 'msgKey': data[0], 'cmd': cmd, 'flags': f['flags'], 'sendOption': f['sendOption'], 'orderId': f.get('orderId'), 'length': flen, 'content': b'', 'strippedHead': data[hdr_len:hdr_len + min(flen, n - hdr_len)].hex(), 'crcOk': True, 'score': 2, 'total': n}
        if crc_ok is None:
            crc_ok = (data[1] & 127) == _sync_crc7_buff(0, memoryview(data)[2:])
        body = data[hdr_len:hdr_len + f['length']]
        if f['flags'] & 1:
            if needed_cmds is not None and cmd not in needed_cmds:
                content = b''
            else:
                if len(body) < 8 or len(body) % 8 != 0:
                    continue
                padded = _sync_tea_cbc_decrypt(body, key)
                content = _sync_oicq_unpad(padded)
                if content is None:
                    continue
        else:
            content = body
        score = (1 if crc_ok else 0) + (1 if content is not None else 0)
        cand = {'kind': kind, 'layout': layout, 'headerLen': hdr_len, 'msgKey': data[0], 'cmd': cmd, 'flags': f['flags'], 'sendOption': f['sendOption'], 'orderId': f.get('orderId'), 'length': f['length'], 'content': content, 'crcOk': crc_ok, 'score': score, 'total': n}
        if mask and crc_ok:
            return cand
        candidates.append(cand)
    if not candidates:
        return None
    if len(candidates) > 1:
        candidates.sort(key=lambda c: c['score'], reverse=True)
    return candidates[0]

async def decode_packet(packet, key, mask=None):
    return _sync_decode_packet(packet, key, mask=mask)

async def build_match_startup_packets(token, udp_key, match_code, account_id, block_val, server_ip='', region='ID', client_version='1.132.21', client_version_code='2019121492', access_token='', mode_id=BR_MODE_ID, map_id=BR_MAP_ID, match_mode_id=None):
    """Build the BR cmd-447/448 join pair.

    ``match_mode_id`` is the found-frame assignment (r5 field 8):
    1 = classic, 2 = ranked. The reference builder documents the contract
    exactly: "For an assigned ranked match, also signal type 2 in the
    legacy compatibility body and use the observed 1060-byte split"
    (br_rank_startup.TOKEN_SPLIT). Classic (None/1) keeps the legacy
    660-split and type byte 1 — byte-identical to the previous behaviour.

    Root cause (live 2026-12-13, squad hz1): the server assigned
    match_mode=2 on all four workers but this builder always emitted the
    classic type byte and split the 871-byte join token mid-JWT at 660 —
    the server rejected the join preparation and never spawned the
    players (no S2C cmd2001 own-state, no cmd101 PLAYER_JOIN, loading_end
    retried forever).
    """
    token = token.strip()
    udp_key = bytes.fromhex(udp_key)
    # Header layout = the match-code digits (REF builds prepare/post with the
    # match code itself as the field order; a digit outside 0..4 falls back
    # to [0,1,3,4] inside _safe_layout, as before).
    match_code = str(match_code).strip()
    if isinstance(match_mode_id, bool):
        raise ValueError('BR loading match type must be1 (classic) or2 (ranked)')
    if match_mode_id in (None, '', 0, '0'):
        join_match_mode = 1
    else:
        try:
            join_match_mode = int(match_mode_id)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('BR loading match type must be1 (classic) or2 (ranked)') from None
    if join_match_mode not in (1, 2):
        raise ValueError('BR loading match type must be1 (classic) or2 (ranked)')
    if join_match_mode == 2:
        # Ranked assignment: REF splits the join token at the observed
        # 1060-byte boundary (two-part prepare/post; tail may be empty).
        if isinstance(token, str):
            try:
                raw = token.encode('ascii')
            except UnicodeEncodeError:
                raise ValueError('join token must be non-empty ASCII without whitespace') from None
        elif isinstance(token, bytes):
            raw = token
        else:
            raise ValueError('join token must be non-empty ASCII without whitespace')
        if not raw or any(c <= 32 or c > 126 for c in raw):
            raise ValueError('join token must be non-empty ASCII without whitespace')
        if len(raw) > 2120:
            raise ValueError('ranked join token exceeds the two-part startup')
        if type(mode_id) is not int or mode_id != BR_MODE_ID:
            raise ValueError('ranked BR loading requires game mode1, not game mode2')
        eth, esh = raw[:1060], raw[1060:]
    else:
        thunder_jwt = token[:660] if len(token) > 660 else token
        sharma_jwt = token[660:] if len(token) > 660 else ''
        eth = thunder_jwt.encode() if isinstance(thunder_jwt, str) else thunder_jwt
        esh = sharma_jwt.encode() if isinstance(sharma_jwt, str) else sharma_jwt
    garena420 = _sync_has_ssan_zig(len(eth)) + eth
    reg = str(region).upper() if region else 'ID'
    # Byte-identical to REF nggl_build_match_startup_packets (classic BR):
    # inherited legacy csoversea bytes + match-type byte (1=classic).
    # REF explicitly keeps these bytes intact — no invented launch ticks.
    csoversea_block = bytes.fromhex('ca0163736f7665727365612e7374726f6e67686f6c642e66726565666972656d6f62696c652e636f6d3b302e302e302e303b33342e3132362e37362e34353b33342e38372e3137372e31343b33342e38372e3137302e3233303b33352e3138352e3138332e353700000000000001000000000000000000000000010000080000010000000000')
    # Match-type byte:1 classic /2 ranked (REF: "For an assigned ranked
    # match, also signal type2 in the legacy compatibility body").
    csoversea_block += bytes((join_match_mode, 0)) + bytes.fromhex('a8a2d7bebd8d8bdf110200')
    mid = bytes.fromhex('0000000001000102030101') + _sync_has_ssan_zig(len(reg)) + reg.encode()
    mid += bytes.fromhex('0001030003000004')
    mid += _sync_has_ssan_zig(len(client_version)) + client_version.encode()
    mid += _sync_has_ssan_zig(len(client_version_code)) + client_version_code.encode()
    mid += csoversea_block
    clean_ip = server_ip.split(':')[0] if server_ip else '0.0.0.0'
    mid += _sync_has_ssan_zig(len(clean_ip)) + clean_ip.encode()
    if access_token:
        clean_acc = access_token.strip()
        mid += _sync_has_ssan_zig(len(clean_acc)) + clean_acc.encode()
    mid += _sync_has_ssan_zig(len(esh)) + esh
    tg = _sync_uleb_encode(int(account_id)) + _sync_uleb_encode(int(block_val)) + _sync_uleb_encode(1) + _sync_uleb_encode(int(mode_id)) + _sync_uleb_encode(int(block_val)) + _sync_uleb_encode(int(map_id)) + mid
    process = _sync_sv_frame(94, match_code, 2, 447, 0, 1, garena420, udp_key)
    loading = _sync_sv_frame(90, match_code, 2, 448, 1, 1, tg, udp_key)
    return (process.hex(), loading.hex())

# ===================== CS RANK join (cmd 447/448) =====================
# Byte-for-byte from the reference CS-rank spec (projectgtp/FFGuildGloryBot
# homer_worker.py, itself ported from the working CS RANK UDP CONNECTION solo
# start script + OB55 pcaps csranksolostaft.pcap / csranksquadstart.pcap):
# the live match-found (0300) frame carries ONLY match_id/server/udp_key/JWT —
# no game mode, ranked type or header mask — so CS RANK is signalled with
# CONSTANTS in a compact cmd-448 body: GameMode 15 (clash squad) + ranked
# MatchMode 6. The long JoinMatchReqInfo (BR path) carries no MatchMode,
# which is why a BR-style join into a CS room gets no round (silent server).
# The JWT is split across 447/448 at _CS_TOKEN_SPLIT: the server needs BOTH
# halves (448-only leaves an incomplete token → stuck in matchmaking).
_CS_TOKEN_SPLIT = 1060
_M448_A = bytes.fromhex("01000000000000010202010104494e0002030001000004")
_M448_B_HEAD = bytes.fromhex(
    "0000000000000001000000000000000000000000010000000000010000000003")
_M448_B_TAIL = b"\x02\x00"
_CS_UDP_DEVICE_ID = "2019118527"
_CS_UDP_CLIENT_IP = "127.0.0.1"
_CS_UDP_DEVICE_HASH = (
    "8996cc6627ec7b44200f36c3d439dbd750b489f43023837aa412c1b43ab05e48")
_CS_GAME_MODE = 0x0F      # 15 = clash squad game mode
_CS_RANK_MODE = 6         # ranked match mode (CS RANK)


def _csrank_zig_str(s: str) -> bytes:
    """uleb(len<<1) + utf8 — same encoding as _sync_has_ssan_zig."""
    return _sync_has_ssan_zig(len(s)) + s.encode()


def _csrank_compact_448_body(player_id: int, match_id: int, token_tail: str,
                             client_version: str, session: int = 0) -> bytes:
    """Compact C2S_RUDP_JoinMatchPost (cmd 448) body for a CS RANK join.

    Byte-for-byte the reference script's pkt_auth448 body: GameMode 15 +
    ranked MatchMode 6, with the JWT tail (token[1060:]) as the final field.
    """
    def _var(n):
        n = int(n) & ((1 << 64) - 1)
        out = bytearray()
        while True:
            b = n & 0x7F
            n >>= 7
            if n:
                out.append(b | 0x80)
            else:
                out.append(b)
                break
        return bytes(out)
    return (b""
            + _var(player_id)
            + _var(match_id)
            + bytes([0x01, _CS_GAME_MODE & 0xFF])
            + _var(match_id)
            + _M448_A
            + _csrank_zig_str(client_version)
            + _csrank_zig_str(_CS_UDP_DEVICE_ID)
            + _M448_B_HEAD
            + bytes([_CS_RANK_MODE & 0xFF, 0x00])
            + _var(session)
            + _M448_B_TAIL
            + _csrank_zig_str(_CS_UDP_CLIENT_IP)
            + _csrank_zig_str(_CS_UDP_DEVICE_HASH)
            + _csrank_zig_str(token_tail))


_CS_CLIENT_URLS = ('csoversea.stronghold.freefiremobile.com;0.0.0.0;'
                   '34.126.76.45;34.87.177.14;34.87.170.230;35.185.183.57')


def _cs_put_varint(out, v):
    v = int(v)
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)


def _cs_put_string(out, s):
    raw = (s or '').encode('utf-8') if isinstance(s, str) else bytes(s or b'')
    ln = len(raw)
    _cs_put_varint(out, (ln << 1) ^ (ln >> 63))
    out += raw
    return out


def _cs_split_token(token):
    """Reference ff_udp.split_token: 85% of the JWT rounded to 40, MTU-guarded."""
    p1 = int(len(token) * 0.85)
    p1 -= p1 % 40

    def _dg_size(n):
        zv = bytearray()
        vv = n << 1
        while vv >= 0x80:
            zv.append((vv & 0x7F) | 0x80)
            vv >>= 7
        zv.append(vv)
        body = len(zv) + n
        return 10 + ((body + 15) // 16) * 16
    while 40 + _dg_size(p1) > 1300 and p1 > 40:
        p1 -= 40
    return token[:p1], token[p1:]


def build_join_info_head(account_id, game_mode=15, match_mode=1, map_id=1,
                         country="IN", client_version="1.132.9",
                         client_version_code="2019121492",
                         client_url=("csoversea.stronghold.freefiremobile.com;"
                                     "0.0.0.0;34.126.76.45;34.87.177.14;"
                                     "34.87.170.230;35.185.183.57"),
                         room_id=0, match_id=0,
                         enable_antihack_tick=1, friend_count=0,
                         client_ip="", session_tag=0, is_emulator=1):
    """Byte-exact port of reference homer_player/skilluse.py
    build_join_info_head (the WORKING CS join body)."""
    room = int(match_id or room_id)
    b = bytearray()
    _cs_put_varint(b, int(account_id)); _cs_put_varint(b, room)
    b.append(1); b.append(int(game_mode) & 0xFF); _cs_put_varint(b, room)
    b.append(int(map_id) & 0xFF); b.append(0)
    _cs_put_varint(b, 0); _cs_put_varint(b, 0); b.append(0); b.append(int(is_emulator) & 0xFF)
    b.append(1); b.append(1); b.append(1); b.append(3)
    b.append(int(enable_antihack_tick) & 0xFF); b.append(1)
    _cs_put_string(b, country); _cs_put_varint(b, 0)
    b.append(1); b.append(3); b.append(0); b.append(1); b.append(0); b.append(0); b.append(4)
    _cs_put_string(b, client_version); _cs_put_string(b, client_version_code); _cs_put_string(b, client_url)
    b.append(0); b.append(0)
    _cs_put_varint(b, int(friend_count)); b.append(0)
    _cs_put_varint(b, 0); _cs_put_string(b, "")
    b.append(1); _cs_put_string(b, ""); _cs_put_string(b, ""); b.append(0)
    _cs_put_varint(b, 0); _cs_put_varint(b, 0); b.append(0); b.append(0); b.append(0)
    _cs_put_varint(b, 0); _cs_put_string(b, ""); _cs_put_varint(b, 0)
    b.append(0); b.append(1); b.append(0); b.append(0)
    _cs_put_varint(b, 0); _cs_put_varint(b, 0); b.append(0); b.append(1)
    _cs_put_string(b, ""); _cs_put_varint(b, 2); b.append(0); b.append(0); b.append(3)
    b.append(int(match_mode) & 0xFF); b.append(0)
    _cs_put_varint(b, int(session_tag)); b.append(2); b.append(0)
    _cs_put_string(b, client_ip or "")
    return bytes(b)


# legacy alias (old name used by earlier experiment wiring)
_cs_long_join_head = build_join_info_head


async def build_cs_long_join_packets(token, udp_key, match_code, account_id,
                                     block_val=0, region='BD',
                                     client_version='1.132.21',
                                     client_version_code='2019121492',
                                     match_mode=2, game_mode=15, map_id=1,
                                     server_ip=''):
    """Byte-exact mirror of reference skilluse.build_join_match_startup:
    447 = zigzag-string(token part1, 85% split), 448 = join_info_head +
    TokenPart2. Returns FULLY FRAMED hex packets (msg_key 94/90, so=2,
    oid 0/1, flags=1) — the BR transport contract; content-only hex is
    sent raw by play_game and the server silently drops it."""
    key_bytes = bytes.fromhex(udp_key) if udp_key else bytes(16)
    jt = (token or '').strip()
    et = jt.encode('utf-8')
    # Dec19 official join splits the ranked token at 1060 (c810 = zig 1060),
    # not the legacy 85% boundary — byte-diffed against the capture.
    part1, part2 = et[:_CS_TOKEN_SPLIT], et[_CS_TOKEN_SPLIT:]
    pb = bytearray()
    _cs_put_string(pb, part1)
    # Dec19 official 447 carries two trailing empty fields after part1
    # (content ends ...NFdrNDR 0000; clen 1064 = zig2+1060+0000).
    pb += b"\x00\x00"
    thunder = [_sync_sv_frame(94, match_code, 2, 447, 0, 1, bytes(pb), key_bytes).hex()]
    # Dec19 official sends a SECOND cmd447 (oid1) between the token frame and
    # the 448 post: uleb0 + zig(64-hex fingerprint) + zig(376) session blob
    # (content = 445B exactly). The real fingerprint/blob are session-opaque
    # (not udp_key-encrypted, not derivable), so emit the byte structure with
    # a token-derived fingerprint — also restores official oid layout 0/1/2.
    b2 = bytearray()
    _cs_put_varint(b2, 0)
    _cs_put_string(b2, hashlib.sha256(jt.encode('utf-8')).hexdigest().encode())
    _cs_put_string(b2, bytes(376))
    thunder.append(_sync_sv_frame(94, match_code, 2, 447, 1, 1, bytes(b2), key_bytes).hex())
    body = bytearray(build_join_info_head(
        account_id, game_mode=game_mode, match_mode=match_mode, map_id=map_id,
        country=region or 'BD', client_version='1.135.4',
        client_version_code='2019121489',
        match_id=int(block_val or 0),
        client_ip=(server_ip.split(':')[0] if server_ip else '')))
    _cs_put_string(body, part2)
    sharma = _sync_sv_frame(90, match_code, 2, 448, 2, 1, bytes(body), key_bytes).hex()
    return thunder, sharma


async def build_cs_match_startup_packets(token: str, udp_key: str,
                                         match_code, account_id,
                                         match_id: int = 0,
                                         client_version: str = '1.132.21'):
    """CS RANK join: list of cmd-447 prepare packets + one compact cmd-448.

    Returns (thunder_list, sharma_hex). 447 parts carry token chunks of at
    most _CS_TOKEN_SPLIT chars; 448 carries the tail. Order ids: 447 parts
    get 0..n-1, 448 gets n (reference: session.c2s_order_id = n+1).
    """
    key_bytes = bytes.fromhex(udp_key) if udp_key else bytes(16)
    token = (token or '').strip()
    if len(token) > _CS_TOKEN_SPLIT * 2:
        head = token[:-_CS_TOKEN_SPLIT]
        tail = token[-_CS_TOKEN_SPLIT:]
        chunks = [head[i:i + _CS_TOKEN_SPLIT] for i in range(0, len(head), _CS_TOKEN_SPLIT)]
    else:
        chunks = [token[:_CS_TOKEN_SPLIT]]
        tail = token[_CS_TOKEN_SPLIT:]
    thunder_list = []
    for idx, chunk in enumerate(chunks):
        body = _csrank_zig_str(chunk)
        thunder_list.append(_sync_sv_frame(94, match_code, 2, 447, idx, 1, body, key_bytes).hex())
    body448 = _csrank_compact_448_body(int(account_id or 0),
                                       int(match_id or 0), tail,
                                       client_version or '1.132.21')
    sharma = _sync_sv_frame(90, match_code, 2, 448, len(thunder_list), 1, body448, key_bytes).hex()
    return thunder_list, sharma


async def build_movement_packet_2001(key_bytes, msg_key, player_state, x, y, z, tick, counter, move_state, account_uid, room_code, phase='arena'):
    if phase == 'game':
        TAIL = b'\x00' * 7 + b'\x93\xca\xd5\xf9\x0b' + b'\x8e\xfe\xfc\xf7\x0b' + b'\xf4\xe0\xfe\xf7\x03' + b'\x00\x00'
    else:
        TAIL = b'\x00' * 7 + b'\xbd\xb6\xe1\xf3\x03' + b'\x00' + b'\xc4\xb6\xe1\xfb\x0b' + b'\x00\x00'
    body = bytearray()
    body += await uleb_encode(int(account_uid))
    body += await uleb_encode(int(player_state))
    body += await zigzag_encode_signed(int(x))
    body += await zigzag_encode_signed(int(y))
    body += await zigzag_encode_signed(int(z))
    body += b'\x00'
    body += await uleb_encode(int(move_state))
    body += TAIL
    body += await uleb_encode(int(tick))
    body += b'\x00\x00\x00'
    body += await uleb_encode(int(counter))
    body = bytes(body)
    k = key_bytes[0]
    v80 = (k << 8 | k) & 65535
    h = bytearray()
    h.append(msg_key & 255)
    h.append(0)
    h.append(0 ^ k)
    h += ((2001 ^ v80) & 65535).to_bytes(2, 'little')
    h += ((len(body) ^ v80) & 65535).to_bytes(2, 'little')
    h.append(0 ^ k)
    h[1] = await crc7_buff(0, bytes(h[2:]) + body) & 127
    return bytes(h) + body

class MovementTracker:
    PLAYER_STATE = {'idle': 0, 'walk': 1, 'run': 2, 'sprint': 3, 'jump': 4, 'crouch': 5, 'prone': 6}

    def __init__(self, pattern='circle', radius=180):
        self.pattern = pattern
        self.radius = int(radius)
        self.tick = 0
        self.counter = 0
        self.angle = random.uniform(0, 6.2832)
        self.speed_multiplier = 1.0
        self.dir_flip = 1
        self._next_speed_roll = time.time()
        self.state = 'walk'
        self.state_start = time.time()
        self.state_duration = random.uniform(2.0, 4.0)
        self._roll_new_speed()

    def _roll_new_speed(self):
        try:
            lo, hi = (float(MOVEMENT_SPEED_MIN), float(MOVEMENT_SPEED_MAX))
            if hi < lo:
                lo, hi = (hi, lo)
            self.speed_multiplier = round(random.uniform(lo, hi), 2)
        except Exception:
            self.speed_multiplier = 1.0
        self._next_speed_roll = time.time() + MOVEMENT_UPDATE_SPEED_EVERY

    def _pick_next_state(self):
        r = random.random()
        ci = MOVEMENT_STATE_IDLE_CHANCE
        cw = ci + MOVEMENT_STATE_WALK_CHANCE
        cr = cw + MOVEMENT_STATE_RUN_CHANCE
        cs = cr + MOVEMENT_STATE_SPRINT_CHANCE
        cj = cs + MOVEMENT_STATE_JUMP_CHANCE
        cc = cj + MOVEMENT_STATE_CROUCH_CHANCE
        if r < ci:
            return ('idle', random.uniform(0.6, 1.6))
        elif r < cw:
            return ('walk', random.uniform(1.6, 3.0))
        elif r < cr:
            return ('run', random.uniform(2.0, 4.0))
        elif r < cs:
            return ('sprint', random.uniform(1.2, 2.5))
        elif r < cj:
            return ('jump', random.uniform(0.35, 0.65))
        elif r < cc:
            return ('crouch', random.uniform(1.2, 2.5))
        else:
            return ('prone', random.uniform(1.5, 3.5))

    def _generate_movement(self):
        p = (self.pattern or 'circle').lower()
        x = y = z = 0
        ms = 0
        if p == 'circle':
            self.angle += 0.35 * self.dir_flip
            if self.angle > 6.2832:
                self.angle -= 6.2832
            elif self.angle < 0:
                self.angle += 6.2832
            x = int(self.radius * random.uniform(0.9, 1.1) * (1.0 if self.angle % 3.14 < 1.57 else -1.0))
            y = int(self.radius * random.uniform(0.4, 0.6))
            z = int(self.radius * random.uniform(0.9, 1.1) * (1.0 if self.angle % 6.28 < 3.14 else -1.0))
            ms = 15
        else:
            x = random.randint(-self.radius, self.radius)
            y = random.randint(-40, 40)
            z = random.randint(-self.radius, self.radius)
            ms = random.choice([1, 2, 4, 8, 15])
        return (x, y, z, ms)

    def next(self):
        now = time.time()
        if now >= self._next_speed_roll:
            self._roll_new_speed()
        if now - self.state_start > self.state_duration:
            old = self.state
            self.state, self.state_duration = self._pick_next_state()
            self.state_start = now
            if old != self.state:
                print_info(f'[MOVE] {old} -> {self.state} ({self.state_duration:.2f}s)')
        self.tick = self.tick + 1 & 4294967295
        self.counter = self.counter + 1 & 4294967295
        ps = self.PLAYER_STATE.get(self.state, 1)
        if self.state in ('idle', 'crouch', 'prone'):
            x = y = z = 0
            move_state = 0
        else:
            x, y, z, move_state = self._generate_movement()
        return (ps, x, y, z, move_state, self.tick, self.counter, self.speed_multiplier, self.state)

async def movement_worker(sock, ip, port, udp_key_bytes, match_code, account_id, stop_event, match_index):
    loop = asyncio.get_event_loop()
    addr = (ip, port)
    tracker = MovementTracker(pattern=MOVEMENT_PATTERN, radius=MOVEMENT_RADIUS)
    sent = 0
    try:
        await asyncio.sleep(bypass_jitter(3.0, 0.5))
        while not stop_event.is_set():
            try:
                ps, x, y, z, ms, tick, cnt, sm, st = tracker.next()
                pkt = await build_movement_packet_2001(udp_key_bytes, 107, ps, x, y, z, tick, cnt, ms, account_id, match_code, phase='arena')
                await loop.sock_sendto(sock, pkt, addr)
                sent += 1
                if sent % 30 == 0:
                    print_info(f'[MOVE] #{match_index} sent={sent} {st}({ps}) rate={sm}x')
                base = MOVEMENT_TICK_MS / 1000.0
                try:
                    smx = max(0.7, min(float(sm), 1.6))
                except Exception:
                    smx = 1.0
                wait = max(0.1, min(base / smx, 0.4))
                wait = bypass_packet_jitter(wait, 0.2)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=wait)
                    break
                except asyncio.TimeoutError:
                    pass
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(0.5)
    except asyncio.CancelledError:
        pass
    finally:
        print_info(f'[MOVE] #{match_index} stopped sent={sent}')

async def send_anti_afk_fire(sock, addr, udp_key_bytes, match_code, account_id):
    try:
        _, nr = _sync_layouts_from_mask(match_code)
        nr_s = ''.join(str(c) for c in nr)
        try:
            pid = int(account_id)
        except Exception:
            pid = 0
        ts = int(time.time() * 1000) & 4294967295
        wid = random.choice([101, 102, 103, 201, 202])
        fire = struct.pack('<IIHB', pid & 4294967295, ts, wid, 1)
        fp = _sync_build_packet(104, nr_s, 0, 104, None, 0, fire, udp_key_bytes, encrypted=False)
        loop = asyncio.get_running_loop()
        res = _udp_send(loop, sock, fp, addr)
        if res is not None:
            await res
        await asyncio.sleep(bypass_jitter(random.uniform(0.15, 0.3), 0.05))
        stop = struct.pack('<IIHB', pid & 4294967295, ts + 200, wid, 0)
        sp = _sync_build_packet(104, nr_s, 0, 105, None, 0, stop, udp_key_bytes, encrypted=False)
        res2 = _udp_send(loop, sock, sp, addr)
        if res2 is not None:
            await res2
        return True
    except Exception:
        return False

async def anti_afk_worker(sock, ip, port, udp_key_bytes, match_code, account_id, stop_event, match_index):
    addr = (ip, port)
    fires = 0
    try:
        await asyncio.sleep(bypass_jitter(6.0, 0.8))
        while not stop_event.is_set():
            try:
                if await send_anti_afk_fire(sock, addr, udp_key_bytes, match_code, account_id):
                    fires += 1
                w = random.uniform(ANTI_AFK_MIN_INTERVAL, ANTI_AFK_MAX_INTERVAL)
                w = bypass_packet_jitter(w, 0.25)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=w)
                    break
                except asyncio.TimeoutError:
                    pass
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(1.0)
    except asyncio.CancelledError:
        pass
    finally:
        if DEBUG_TEAM_PACKETS and fires > 0:
            print_info(f'[AFK] #{match_index} Fires={fires}')

def read_varint(data: bytes, offset: int) -> Tuple[int, int]:
    r, s = (0, 0)
    while True:
        if offset >= len(data):
            raise IndexError('offset out of bounds')
        b = data[offset]
        offset += 1
        r |= (b & 127) << s
        if not b & 128:
            break
        s += 7
    return (r, offset)
MSG_PLAYER_STATE_SYNC = next((mid for mid, name in MESSAGE_ID_TO_NAME.items() if name == 'UDP_PLAYER_STATE_SYNC'), 2001)

_ZIGZAG_SMALL = tuple(_sync_uleb_encode(((i << 1) ^ (i >> 63)) & 18446744073709551615) for i in range(-2048, 2048))

def _sync_zigzag_encode(n):
    if -2048 <= n < 2048:
        return _ZIGZAG_SMALL[n + 2048]
    z = ((n << 1) ^ (n >> 63)) & 18446744073709551615
    return _sync_uleb_encode(z)

async def zigzag_encode(n):
    return _sync_zigzag_encode(n)

def _rd_varint_b(buf, p):
    """Little-endian varint reader at offset p -> (value|None, next_p)."""
    shift = 0
    val = 0
    while p < len(buf):
        b = buf[p]
        p += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, p
        shift += 7
        if shift > 63:
            return None, p
    return None, p


def decode_players_v2(body):
    """Port of REF skilluse.decode_players_v2 — other players' snapshot
    from cmd2012/2014: sid byte, zigzag x/y/z + velocities, rotations,
    physx state/pose. Returns {sid: {'pos': (x,y,z), ...}}; malformed or
    out-of-range data stops the parse (never guesses)."""
    players = {}
    if body is None or len(body) < 4:
        return players
    p = 2
    while p < len(body) - 1:
        sid = body[p]
        p += 1
        vals = []
        ok = True
        for _i in range(6):  # x y z vx vy vz
            v, p = _rd_varint_b(body, p)
            if v is None:
                ok = False
                break
            vals.append(v)
        if not ok or p + 5 > len(body):
            break
        yr = body[p]
        ay = body[p + 1]
        axz = body[p + 2]
        ps = body[p + 3]
        pp = body[p + 4]
        p += 5
        _pl, p = _rd_varint_b(body, p)
        if _pl is None or p >= len(body):
            break
        p += 1  # trailing counter byte
        pos = (zigzag_decode(vals[0]), zigzag_decode(vals[1]), zigzag_decode(vals[2]))
        if not (1 <= sid <= 64):
            break
        if any(abs(v) > 4000000 for v in pos):
            break
        players[sid] = {"pos": pos,
                        "vel": (zigzag_decode(vals[3]), zigzag_decode(vals[4]),
                                zigzag_decode(vals[5])),
                        "yrot": yr, "aim_y": ay, "aim_xz": axz,
                        "physx_state": ps, "physx_pose": pp}
    return players


def formation_leader_pos(my_pos, other_players, roster_full, squad_uids, self_uid):
    """Nearest known teammate position (REF update_positions: leader_pos =
    closest teammate) — None when formation data is missing. Pure; tested
    in tests/test_squad_formation.py."""
    squad = {str(u) for u in (squad_uids or ()) if str(u) != ''}
    if not squad or not my_pos:
        return None
    best = None
    best_d = None
    for sid, pv in (other_players or {}).items():
        pu = (roster_full or {}).get(sid)
        if not pu or pu not in squad or pu == str(self_uid or ''):
            continue
        pp = pv.get('pos') if isinstance(pv, dict) else None
        if not pp:
            continue
        d = (pp[0] - my_pos[0]) ** 2 + (pp[2] - my_pos[2]) ** 2
        if best_d is None or d < best_d:
            best_d = d
            best = pp
    return best


# CS enemy engagement (REF gtp skilluse.py live CS path: "Enemy CHASE ->
# ORBIT", capture-derived constants). Their priority order is enemy chase/
# orbit, then safe zone (cmd117), then wide patrol; we adopt the enemy
# priority only — no cmd117 zone parser exists here, and the existing
# formation/random-walk remains the no-enemy fallback so bootstrap, solo
# and decode-miss movement never regress.
CS_ORBIT_START_DIST = 500.0    # beyond: straight chase (their ORBIT_START_DIST)
CS_ORBIT_RADIUS = 350.0        # orbit circle radius around the enemy
CS_ORBIT_SPEED = 3.0           # rad/s (their ORBIT_SPEED)


def nearest_enemy(my_pos, other_players, roster_full, squad_uids, self_uid):
    """Raw nearest-known-enemy -> (pos_xyz, dist_2d, sid) or None.

    Same selection as enemy_chase_target (roster-known, outside squad,
    unknown roster skipped — documented deviation from ref). Shared by the
    chase/orbit aim, the combat fire-reach check, and the skill cast's
    enemy aim/target (sid carries the roster lookup for the enemy's full
    entity id). Pure.
    """
    squad = {str(u) for u in (squad_uids or ()) if str(u) != ''}
    if not squad or not my_pos:
        return None
    best = None
    best_d = None
    best_sid = None
    for sid, pv in (other_players or {}).items():
        pu = (roster_full or {}).get(sid)
        if not pu or pu in squad or pu == str(self_uid or ''):
            continue
        pp = pv.get('pos') if isinstance(pv, dict) else None
        if not pp:
            continue
        d = math.hypot(pp[0] - my_pos[0], pp[2] - my_pos[2])
        if best_d is None or d < best_d:
            best_d = d
            best = pp
            best_sid = sid
    if best is None:
        return None
    return best, best_d, best_sid


def enemy_chase_target(my_pos, other_players, roster_full, squad_uids,
                       self_uid, orbit_angle, dt_s):
    """Nearest known-enemy chase/orbit aim point (REF skilluse.py).

    Enemy selection is nearest_enemy() (shared with the fire-reach check).
    Beyond CS_ORBIT_START_DIST returns the enemy position (chase); inside
    returns a point on the CS_ORBIT_RADIUS circle, angle advanced by
    CS_ORBIT_SPEED * dt_s. Pure; tested in tests/test_squad_formation.py.
    Returns (target_xyz, new_angle, orbiting) or None when no known enemy
    exists.
    """
    found = nearest_enemy(my_pos, other_players, roster_full, squad_uids,
                          self_uid)
    if found is None:
        return None
    best, best_d, _sid = found
    if best_d > CS_ORBIT_START_DIST:
        # Far: straight chase (their first-round style closes the distance).
        return (best[0], my_pos[1], best[2]), orbit_angle, False
    # Close: circle the enemy on the orbit ring.
    ang = orbit_angle + CS_ORBIT_SPEED * max(0.0, float(dt_s))
    tgt = (best[0] + CS_ORBIT_RADIUS * math.cos(ang), my_pos[1],
           best[2] + CS_ORBIT_RADIUS * math.sin(ang))
    return tgt, ang, True


def zigzag_decode(n):
    return n >> 1 ^ -(n & 1)

def read_varints(buf):
    out = []
    off = 0
    while off < len(buf):
        v, off = read_varint(buf, off)
        out.append(v)
    return out

def float_to_u32(f):
    return struct.unpack('<I', struct.pack('<f', float(f) + 0.0))[0]
AUTO_MOVE_SPAWN_TIMEOUT = 15.0
AUTO_MOVE_TICK_INTERVAL = 0.16
AUTO_MOVE_DEFAULT_RTT = 45
AUTO_MOVE_MSG_KEYS = [100, 101, 102, 103, 104, 105, 106, 107, 108, 109]
AUTO_MOVE_RUN_SPEED = 450.0
AUTO_MOVE_TURN_PER_TICK = 18.0
AUTO_MOVE_RADIUS = 2500.0
ENABLE_LEGACY_ANTI_AFK_FIRE = False

class MoveState:

    def __init__(self):
        self.session_start = time.time()
        self.slot = None
        self.server_pos = None
        self.server_physx_state = None
        self.server_vel_y = 0
        self.server_update_seq = 0
        self.pending_ack = None
        self.rtt_ms = None
        self.ping_sent = {}
        self.cmd_counts = collections.Counter()
        self.undecoded = 0
        self.last_2001_head = None
        self._stripped_logged = False
        self.owner_uid = None
        self.bootstrap = False
        # Squad formation inputs (2026-12-14): latest other-player snapshot
        # (sid -> info) and the sid -> uid roster learned from cmd101.
        self.other_players = {}
        self.roster_full = {}

    def diagnostics(self):
        top = ', '.join((f'{c}x{n}' for c, n in self.cmd_counts.most_common(10))) or 'none'
        return f'cmds[{top}] | undecoded {self.undecoded} | 2001 seq {self.server_update_seq} | slot {self.slot}'

    def on_server_frame(self, frame):
        self.cmd_counts[frame['cmd']] += 1
        if frame.get('kind') == 'RUDP' and frame.get('orderId') is not None:
            oid = frame['orderId']
            if self.pending_ack is None or oid - self.pending_ack & 65535 < 32768:
                self.pending_ack = oid
        if frame['cmd'] == 101:
            # RUDP_PLAYER_JOIN: (uid, samo_id, full entity, name) — roster
            # for formation (sid = full & 0xFF, REF my_short convention).
            try:
                _ident = _join_identity(frame.get('content') or b'')
                if _ident is not None:
                    self.roster_full[int(_ident[1]) & 0xFF] = str(_ident[0])
            except Exception:
                pass
        elif frame['cmd'] in (CMD_OTHER_STATES, CMD_OTHER_STATES_2014):
            try:
                _pl = decode_players_v2(frame.get('content') or b'')
                if _pl:
                    self.other_players = _pl
            except Exception:
                pass
        _fcmd = frame['cmd']
        if _fcmd == MSG_PLAYER_STATE_SYNC:
            if not frame.get('content') and frame.get('strippedHead') \
                    and not self._stripped_logged:
                self._stripped_logged = True
                print_warning(f'[OWN-STATE] cmd2001 body stripped by decoder '
                              f'(head={frame["strippedHead"]}) — phase layout change?')
            self._on_own_state(frame['content'] or b'', cmd=_fcmd)
        elif _fcmd in (CMD_OWN_STATE_WAITING, CMD_OWN_STATE_INLEAGUE):
            self._on_own_state(frame['content'] or b'', cmd=_fcmd, guard_slot=True)
        elif frame['cmd'] == 3:
            c = frame['content'] or b''
            if len(c) >= 4:
                sent = self.ping_sent.pop(struct.unpack_from('<I', c, 0)[0], None)
                if sent is not None:
                    self.rtt_ms = int((time.time() - sent) * 1000)

    def _on_own_state(self, content, cmd=2001, guard_slot=False):
        if not content or len(content) < 16:
            return
        try:
            v = read_varints(content)
        except Exception:
            self.last_2001_head = f'unparseable {content[:12].hex()}'
            return
        if len(v) >= 16 and v[0] == 0 and v[1] == 2:
            if guard_slot and self.slot is not None and int(v[2]) != int(self.slot):
                # phase-variant broadcast carrying a FOREIGN player — never
                # adopt it as our own snapshot.
                return
            self.last_2001_head = v[:4]
            self.slot = v[2]
            self.server_pos = (zigzag_decode(v[3]), zigzag_decode(v[4]), zigzag_decode(v[5]))
            self.server_vel_y = zigzag_decode(v[12])
            self.server_physx_state = v[14]
            self.server_update_seq += 1
            return
        # Relaxed path: a phase-variant body whose marker byte changed (the
        # 2026-12-15 live freeze: cmd2001 kept arriving but with a new head,
        # so the strict (0,2) check starved server_pos while skills kept
        # casting from a stale position). Accept ONLY when the snapshot's
        # slot is ours and the position is sane.
        if self.slot is None or v[0] != 0:
            return
        try:
            if int(v[2]) != int(self.slot):
                return
            pos = (zigzag_decode(v[3]), zigzag_decode(v[4]), zigzag_decode(v[5]))
        except Exception:
            return
        if max(abs(float(p)) for p in pos) > 2_000_000:
            return
        self.last_2001_head = f'relaxed(cmd{cmd}) {content[:8].hex()}'
        self.server_pos = pos
        self.server_update_seq += 1

_LIVE_UDP_GAMES = 0
# CS (Clash Squad) ranked messages consumed by the CS state machine: join
# phases, round results, spawn-point sync, active-skill sync/fail, damage and
# kill events, and the waiting-phase player-state variant.
_CS_MSG_NAMES = frozenset((
    'RUDP_JOIN_MATCH_PREPARE', 'RUDP_JOIN_MATCH_POST', 'RUDP_JOIN_MATCH_FINISHED',
    'RUDP_CS_CURROUND_RESULT', 'RUDP_CS_CURROUND_SPECTATOR_RESULT', 'RUDP_SYNC_CSSO_ROUND_RESULT',
    'RUDP_S2C_SYNC_CS_TEAM_SPAWN_POINTS_INDEX',
    'RUDP_USE_ACTIVE_SKILL', 'RUDP_STOP_ACTIVE_SKILL', 'RUDP_SYNC_ACTIVE_SKILL_STATE',
    'RUDP_SYNC_ACTSKILL', 'RUDP_USE_ACTIVE_SKILL_FAIL', 'RUDP_RETRIGGER_ACTIVE_SKILL',
    'RUDP_S2C_SYNC_PLAYER_SKILL_HUD_FLASH', 'RUDP_S2C_SYNC_PLAYER_SKILL_HUD_BRIGHT',
    'RUDP_S2C_SYNC_PLAYER_SKILL_PASSIVE_CD', 'RUDP_S2C_BAN_SKILLACTIVE', 'RUDP_S2C_RECOVER_SKILLACTIVE',
    'RUDP_TAKE_DAMAGE', 'RUDP_SHOW_DAMAGE', 'UDP_PLAYER_HURT', 'RUDP_EXECUTE_KILL',
    'RUDP_S2C_CSSO_PLAYERKILLINFO', 'RUDP_S2C_KILLER_UPDATE',
    'UDP_PLAYER_STATE_SYNC_WAITINGPHASE', 'UDP_PLAYER_STATE_SYNC_InLeague',
    # Reference cs_homer_lifecycle integration: server disconnect (4) and
    # death/revive subjects (107 is already in the base set) feed the CS
    # state machine's close + self-down tracking. Decode-only for BR —
    # _sync_classify returns the raw name, so the BR dispatch falls
    # through these exactly as it did when they were not decoded.
    'UDP_BYEBYE', 'RUDP_KNOCK_DOWN',
    'RUDP_PLAYER_Notify_Enter_PENDING_REVIVE', 'RUDP_NOTIFYREVIVE',
    # gun play: cmd-111 carries our weapon unique_id (ref on_pickup)
    'RUDP_PICKUP_INVENTORY',
))
_CS_UDP_CMDS = frozenset(mid for mid, name in MESSAGE_ID_TO_NAME.items() if name in _CS_MSG_NAMES)
# cmd 16: uncatalogued server frame seen only on the CS path after our join
# (50 bytes) — decoded here so its payload can identify why the room stays
# silent. Not treated as basic so [CS-FRAME] prints its head once.
_UDP_NEEDED_CMDS = frozenset((1, 2, 3, 16, 100, 101, 103, 107, 1900, 1901, MSG_PLAYER_STATE_SYNC,
                              CMD_OTHER_STATES, CMD_OTHER_STATES_2014)) | _CS_UDP_CMDS
# Own-state phase variants: the server switches the player-state body when a
# CS round goes live (waiting-phase / InLeague). Starving these froze
# server_pos ~2 min into every match (skills cast from a stale position,
# round progression never saw fresh own-state).
CMD_OWN_STATE_WAITING = 2038   # UDP_PLAYER_STATE_SYNC_WAITINGPHASE
CMD_OWN_STATE_INLEAGUE = 2054  # UDP_PLAYER_STATE_SYNC_InLeague
_DIAG_BASIC_CMDS = frozenset((1, 2, 3, 100, 101, 103, 107, MSG_PLAYER_STATE_SYNC))

def _adaptive_move_interval() -> float:
    n = _LIVE_UDP_GAMES
    if _IS_LOW_CORE_ENV:
        if n <= 14:
            return AUTO_MOVE_TICK_INTERVAL
        return min(0.36, AUTO_MOVE_TICK_INTERVAL + (n - 14) * 0.005)
    if n <= 24:
        return AUTO_MOVE_TICK_INTERVAL
    return min(0.32, AUTO_MOVE_TICK_INTERVAL + (n - 24) * 0.004)

def _sync_build_player_state_sync_2001(key_bytes, mask, msg_key, slot, pos, stick, move_input, vel, physx_state, physx_pose, facing, net_tick, counter_ms, ack_order=None):
    body = bytearray()
    body += _sync_uleb_encode((5 << 24) | int(slot))
    for value in (*pos, *stick, *move_input, *vel):
        body += _sync_zigzag_encode(int(round(value)))
    body += _sync_uleb_encode(int(physx_state))
    body += _sync_uleb_encode(int(physx_pose))
    body += struct.pack('<I', float_to_u32(facing[0]))
    body += struct.pack('<I', float_to_u32(facing[2]))
    body += _sync_uleb_encode(int(net_tick))
    body += b'\x00\x00\x00'
    body += _sync_uleb_encode(int(counter_ms))
    k = key_bytes[0]
    v80 = (k << 8 | k) & 65535
    flags = 4 if ack_order is not None else 0
    nr = _sync_layouts_from_mask(mask)[1]
    hdr = bytearray([msg_key & 255, 0])
    hdr += _sync_encode_header(nr, 0, MSG_PLAYER_STATE_SYNC, None, flags, len(body), k, v80)
    if ack_order is not None:
        a = ((int(ack_order) & 65535) ^ v80) & 65535
        hdr += bytes([a & 255, a >> 8, k])
    packet = bytearray(hdr) + body
    packet[1] = _sync_crc7_buff(0, memoryview(packet)[2:]) & 127
    return bytes(packet)

async def build_player_state_sync_2001(key_bytes, mask, msg_key, slot, pos, stick, move_input, vel, physx_state, physx_pose, facing, net_tick, counter_ms, ack_order=None):
    return _sync_build_player_state_sync_2001(key_bytes, mask, msg_key, slot, pos, stick, move_input, vel, physx_state, physx_pose, facing, net_tick, counter_ms, ack_order=ack_order)

async def phase_tick_2000_worker(sock, ip, port, key_bytes, mask, state, stop_event):
    loop = asyncio.get_running_loop()
    nr = _sync_layouts_from_mask(mask)[1]
    tick_val = 60
    prev_physx = None
    try:
        while not stop_event.is_set():
            if state.slot is not None:
                cur_px = state.server_physx_state
                if prev_physx is not None and prev_physx != cur_px and (cur_px in (3, 4)):
                    tick_val = 60
                prev_physx = cur_px
                tick_val += 60
                body = _sync_uleb_encode(tick_val)
                ack_ord = None
                if state.pending_ack is not None:
                    ack_ord, state.pending_ack = (state.pending_ack, None)
                flags = 4 if ack_ord is not None else 0
                k = key_bytes[0]
                v80 = (k << 8 | k) & 65535
                hdr = bytearray([random.choice(AUTO_MOVE_MSG_KEYS) & 255, 0])
                hdr += _sync_encode_header(nr, 0, 2000, None, flags, len(body), k, v80)
                if ack_ord is not None:
                    a = ((int(ack_ord) & 65535) ^ v80) & 65535
                    hdr += bytes([a & 255, a >> 8, k])
                pkt = bytearray(hdr) + body
                pkt[1] = _sync_crc7_buff(0, memoryview(pkt)[2:]) & 127
                try:
                    res = _udp_send(loop, sock, bytes(pkt), (ip, port))
                    if res is not None:
                        await res
                except Exception:
                    pass
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=bypass_packet_jitter(1.85, 0.15))
                return
            except asyncio.TimeoutError:
                pass
    except asyncio.CancelledError:
        pass

async def auto_move_loop(sock, ip, port, key_bytes, mask, state, stop_event, label='', cs_sm=None, squad_uids=(), bot_uid=None):
    loop = asyncio.get_running_loop()
    sent = 0
    last_report = time.time() + 10.0

    async def wait(seconds):
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=seconds)
            return True
        except asyncio.TimeoutError:
            return False
    # The server does not always send our own-state (cmd 2001) right away — sometimes
    # never. Waiting for it silently meant the bot sent ZERO input, looked AFK, and got
    # dropped back to the squad ("stays in match 1 min, then back in team").
    # After AUTO_MOVE_SPAWN_TIMEOUT we start moving from a bootstrap position instead.
    next_report = time.time() + AUTO_MOVE_SPAWN_TIMEOUT
    _waited = 0.0
    while state.slot is None or state.server_pos is None:
        if cs_sm is not None:
            # CS: the reference bot streams position from connection time;
            # the server's own-state echo (slot + server_pos) only comes
            # back AFTER we send cmd-2001, so waiting here deadlocks the
            # join (observed: zero S2C 2001, round never starts). Bootstrap
            # immediately and let the server snap our position.
            state.bootstrap = True
            print_info(f'[MOVE]{label} CS bootstrap position (no own-state yet)')
            break
        if _waited >= AUTO_MOVE_SPAWN_TIMEOUT:
            state.bootstrap = True
            print_warning(f'[MOVE]{label} no own-state after {AUTO_MOVE_SPAWN_TIMEOUT:.0f}s -> '
                          f'bootstrap movement so the player is not dropped for idling')
            break
        if time.time() > next_report:
            if DEBUG_TEAM_PACKETS or _waited >= AUTO_MOVE_SPAWN_TIMEOUT / 2:
                print_warning(f'[MOVE]{label} waiting own-state ({_waited:.0f}s): {state.diagnostics()}')
            next_report = time.time() + 5.0
        if await wait(0.5):
            return
        _waited += 0.5
    pos = list(state.server_pos) if state.server_pos else (
        # Reference map coordinate for BOTH CS and BR (skilluse.py
        # `state.my_pos = (128749, 15456, 590657)`; REF brief §2.5
        # "movement starts before join with the reference map position").
        # (0,0,0) is outside the playable area and the server drops such
        # sessions — live BR evidence 2026-12-13 squad hz1: bootstrap
        # cmd-2001 @ (0,0,0) got no own-state echo ever, loading_end
        # retried for minutes while the server never spawned the player.
        [128749.0, 15456.0, 590657.0])
    if state.slot is None:
        state.slot = 0
    seen_seq = state.server_update_seq
    heading = random.uniform(-math.pi, math.pi)
    anchor = list(pos)
    target = None
    target_set_at = 0.0
    last_send = time.time()
    # Squad formation context (REF _BotBrain): stable slot angle per member,
    # offset around the nearest known teammate, refreshed every6-12s.
    _squad_set = {str(u) for u in (squad_uids or ()) if str(u) != ''}
    _self_uid = str(bot_uid) if bot_uid else ''
    _slot_index = 0
    if _self_uid in _squad_set:
        _slot_index = sorted(_squad_set).index(_self_uid)
    _base_ang = ((2 * math.pi / max(1, len(_squad_set))) * _slot_index
                 if _squad_set else 0.0)
    _leader_off = (0.0, 0.0)
    _leader_off_until = 0.0
    _form_logged = [False]
    _orbit = [0.0]        # enemy-orbit angle (enemy_chase_target state)
    _emy_logged = [False]
    while not stop_event.is_set():
        now = time.time()
        dt_ms = max(10.0, (now - last_send) * 1000.0)
        last_send = now
        if cs_sm is not None and not cs_sm.allows_movement():
            # CS: hold only after MATCH_END — allows_movement() documents
            # why phase holds deadlock bootstrap (the server waits for our
            # cmd-2001 traffic before echoing own-state; live 2026-12-11).
            if await wait(0.5):
                return
            continue
        if state.server_update_seq != seen_seq and state.server_pos:
            seen_seq = state.server_update_seq
            sx, sy, sz = state.server_pos
            if (state.server_physx_state or 0) != 0 or math.hypot(sx - pos[0], sz - pos[2]) > 800.0 or abs(sy - pos[1]) > 300.0:
                pos = [sx, sy, sz]
                if (state.server_physx_state or 0) == 0:
                    anchor = list(pos)
        px_state = int(state.server_physx_state or 0)
        ux, uz = (math.sin(heading), math.cos(heading))
        stick = (round(ux * 100), 0.0, round(uz * 100))
        if px_state != 0:
            move_input = (-71, 71) if px_state in (2, 4) else (0, 0)
            vel = (0, int(state.server_vel_y or 0), 0)
            pose = 5 if px_state == 4 else 0
            heading += random.uniform(-0.08, 0.08)
        else:
            # CS enemy engagement (REF gtp skilluse.py live CS path):
            # nearest known enemy — chase straight beyond CS_ORBIT_START_DIST,
            # orbit the enemy inside it. Formation below stays the fallback
            # when no known enemy exists (bootstrap, solo, decode miss, BR)
            # so current movement never regresses.
            _form_aim = None
            _used_enemy = False
            _emy_orbit = False
            if cs_sm is not None and _squad_set:
                _emy = enemy_chase_target(pos, state.other_players,
                                          state.roster_full, _squad_set,
                                          _self_uid, _orbit[0],
                                          dt_ms / 1000.0)
                if _emy is not None:
                    _orbit[0] = _emy[1]
                    _form_aim = _emy[0]
                    _used_enemy = True
                    _emy_orbit = bool(_emy[2])
                    if not _emy_logged[0]:
                        _emy_logged[0] = True
                        _ed = int(math.hypot(_form_aim[0] - pos[0],
                                             _form_aim[2] - pos[2]))
                        print_info(f'[MOVE]{label} enemy '
                                   f'{"orbit" if _emy_orbit else "chase"} '
                                   f'dist={_ed}m')
            if _form_aim is None and _squad_set:
                # Squad formation (2026-12-14, REF plan()): when a teammate's
                # position is known from cmd2012/2014, aim at nearest teammate
                # + own slot offset — the squad moves as one.
                _lead = formation_leader_pos(pos, state.other_players,
                                             state.roster_full, _squad_set,
                                             _self_uid)
                if _lead is not None:
                    if now >= _leader_off_until:
                        _ang = (_base_ang
                                + random.uniform(-SLOT_ANGLE_JITTER, SLOT_ANGLE_JITTER))
                        _rad = random.uniform(LEADER_SLOT_MIN, LEADER_SLOT_MAX)
                        _leader_off = (math.cos(_ang) * _rad, math.sin(_ang) * _rad)
                        _leader_off_until = (now + random.uniform(
                            LEADER_SLOT_REFRESH_MIN, LEADER_SLOT_REFRESH_MAX))
                    _form_aim = (_lead[0] + _leader_off[0], pos[1],
                                 _lead[2] + _leader_off[1])
            if _used_enemy:
                target = _form_aim
                target_set_at = now
            elif _form_aim is not None:
                if not _form_logged[0]:
                    _form_logged[0] = True
                    _fd = int(math.hypot(_form_aim[0] - pos[0],
                                         _form_aim[2] - pos[2]))
                    print_info(f'[MOVE]{label} formation: slot {_slot_index} '
                               f'following teammate dist={_fd}m')
                target = _form_aim
                target_set_at = now
            elif target is None or now - target_set_at > 8.0:
                ang = random.uniform(-math.pi, math.pi)
                dist = random.uniform(400.0, AUTO_MOVE_RADIUS)
                target = (anchor[0] + math.sin(ang) * dist, pos[1], anchor[2] + math.cos(ang) * dist)
                target_set_at = now
            dx = target[0] - pos[0]
            dz = target[2] - pos[2]
            # Orbit tracking needs a tighter stop radius than plain walking,
            # otherwise the bot parks on the ring point instead of circling.
            _stop_d = 40.0 if (_used_enemy and _emy_orbit) else 120.0
            if math.hypot(dx, dz) < _stop_d:
                target = None
                move_input = (0, 0)
                vel = (0, 0, 0)
                pose = 0
            else:
                want = math.atan2(dx, dz)
                diff = (want - heading + math.pi) % (2 * math.pi) - math.pi
                max_turn = math.radians(AUTO_MOVE_TURN_PER_TICK)
                heading += max(-max_turn, min(max_turn, diff))
                ux, uz = (math.sin(heading), math.cos(heading))
                stick = (ux * 100, 0.0, uz * 100)
                move_input = (stick[0], stick[2])
                speed = AUTO_MOVE_RUN_SPEED * random.uniform(0.85, 1.05)
                step = speed * dt_ms / 100.0
                vel = (ux * speed, 0, uz * speed)
                pose = 2
                pos[0] += ux * step
                pos[2] += uz * step
        facing = (math.sin(heading), 0.0, math.cos(heading))
        rtt = state.rtt_ms if state.rtt_ms is not None else AUTO_MOVE_DEFAULT_RTT
        ack = None
        if state.pending_ack is not None:
            ack, state.pending_ack = (state.pending_ack, None)
        try:
            pkt = _sync_build_player_state_sync_2001(key_bytes, mask, random.choice(AUTO_MOVE_MSG_KEYS), state.slot, pos, stick, move_input, vel, px_state, pose, facing, max(10, min(1000, rtt)), int((now - state.session_start) * 1000), ack_order=ack)
            res = _udp_send(loop, sock, pkt, (ip, port))
            if res is not None:
                await res
            sent += 1
            if time.time() >= last_report:
                # periodic control telemetry (the send itself is silent):
                # proves live movement to operators/flow gates without
                # flooding the log (every 10s, matching movement_worker's
                # `sent=` marker format)
                last_report = time.time() + 10.0
                print_info(f'[MOVE]{label} sent={sent} '
                           f'bootstrap={bool(getattr(state, "bootstrap", False))} '
                           f'slot={state.slot} rtt={int(rtt)}ms')
        except Exception as e:
            if DEBUG_TEAM_PACKETS:
                print_warning(f'[MOVE]{label} send err: {e}')
        if await wait(bypass_packet_jitter(_adaptive_move_interval(), 0.2)):
            return

class _MatchUDPProtocol(asyncio.DatagramProtocol):
    def __init__(self, on_pkt, on_err):
        self.on_pkt = on_pkt
        self.on_err = on_err
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        self.on_pkt(data, addr)

    def error_received(self, exc):
        self.on_err(exc)

def build_match_auth_datagram(token, account_id, region='BD', ts=None):
    """Port of REF skilluse.build_auth_datagram — the cmd0x65 UDP session
    auth sent BEFORE hello at match connect (phone capture 2026-12-09:
    the real client sends it at every session start). Skipped during the
    CS port as "unobtainable"; joins completed without it but the server
    never armed the session (no own-state / round start -> idle-die)."""
    payload = token.encode('utf-8') if isinstance(token, str) else bytes(token)
    p = 16 - (len(payload) % 16)
    data = AES.new(AUTH_AES_KEY, AES.MODE_CBC, AUTH_AES_IV).encrypt(payload + bytes([p]) * p)
    rbyte = 0x15  # SG-only policy: Singapore region byte
    out = bytearray()
    out.append(AUTH_CMD & 0xFF)
    out.append(rbyte & 0xFF)
    out += struct.pack('>Q', int(account_id) & 0xFFFFFFFFFFFFFFFF)
    out += struct.pack('>I', int(time.time() if ts is None else ts) & 0xFFFFFFFF)
    out += struct.pack('>i', len(data))
    out += data
    return bytes(out)


def squad_wipe_complete(squad_uids, dead_uids, spawned_uids, now, t0, grace_s=60.0):
    """True when every squad member is out of the match -> honest early end.

    Directive (2026-12-14, user watching a live SG match): once ALL
    teammates are dead the match is over for the squad — do not idle until
    the real room closes minutes later.

    A member is 'out' when observed dead (RUDP_DEAD/107 attributed via the
    cmd-101 identity map), or when they never spawned and the spawn grace
    expired (join-never-initialized clients — the stuck-loading case).
    Guards, all enforced:
      * >= 2 squad members in the snapshot (never fire solo/unknown)
      * at least one death OBSERVED — an all-stuck squad (nobody spawned,
        nobody died) must fall back to the idle close, never claim a wipe
      * any spawned member still alive blocks the close
      * within grace_s of match start an unspawned member may still load
    Offline-tested only (tests/test_squad_wipe.py); live verification pending.
    """
    squad = {str(u) for u in (squad_uids or ()) if str(u) != ''}
    dead = {str(u) for u in (dead_uids or ()) if str(u) != ''}
    spawned = {str(u) for u in (spawned_uids or ()) if str(u) != ''}
    if len(squad) < 2:
        return False
    if not (dead & squad):
        return False
    for u in squad:
        if u in dead:
            continue
        if u in spawned:
            return False
        if now - t0 <= grace_s:
            return False
    return True


# CS round-boundary events that keep the series 'alive' for the quiet gate.
_CS_ROUND_RESULT_CMDS = frozenset((415, 416, 463))  # CURROUND_RESULT x2, CSSO_ROUND_RESULT


def cs_apply_round_event(dead, ev, uid=None, round_no=None, cur_round=None):
    """Pure CS squad-dead lifecycle (2026-12-14, testable reducer).

    ev: 'phase' (cmd1901 GRI) -> a NEW round_no clears stale deaths (the
    whole squad respawns); 'revive' -> uid leaves the dead set; 'death'
    -> uid joins it; 'result'/'anything else' -> no change.
    Mutates `dead` in place (closures hold the set by reference) and
    returns the updated cur_round. Offline-tested in
    tests/test_squad_wipe.py: losing one round must never end the match;
    a final-round wipe with a quiet series must.
    """
    if ev == 'phase':
        if round_no is not None and round_no != cur_round:
            dead.clear()
            return round_no
        return cur_round
    if ev == 'revive' and uid:
        dead.discard(str(uid))
        return cur_round
    if ev == 'death' and uid:
        dead.add(str(uid))
        return cur_round
    return cur_round


def squad_close_allowed(cs_mode, squad_out, last_round_event, now,
                        quiet_s=CS_SERIES_QUIET_S):
    """Gate the squad-wipe close per mode (CS support, 2026-12-14).

    BR: an out squad closes immediately (the original directive).
    CS: every lost round respawns the squad, so 'all out' recurs each
    round — closing on it would end the match after round 1. Only close
    once round/phase/revive/death events have gone quiet for quiet_s
    seconds: the series is decided and the room is only lingering.
    Offline-tested (tests/test_squad_wipe.py); live verification pending.
    """
    if not squad_out:
        return False
    if not cs_mode:
        return True
    return (now - last_round_event) >= quiet_s


async def play_game(server_ip_port, thunder, sharma, udp_key, match_code, account_id, player_region, client_version, key, iv, match_index, on_match_complete=None, bot_uid=None, cs_mode=False, mode_label='', auth_token=None, squad_uids=(), team_state=None):
    global _LIVE_UDP_GAMES
    _LIVE_UDP_GAMES += 1
    t0 = time.time()
    # GS handshake step 1/2: announce ready-to-join on the functional gateway
    # (Proto_GS_JOIN_READY=20) before connecting the match server.
    if GS_HANDSHAKE_ENABLED and bot_uid:
        try:
            if await gs_send_frame(bot_uid, GS_JOIN_READY, key, iv, player_region):
                print_info(f'[GS] join-ready(20) sent uid={bot_uid}')
        except Exception as _e:
            print_info(f'[GS] join-ready(20) failed uid={bot_uid}: {_e}')
    cs_sm = (CSMatchStateMachine(str(account_id), log=print_info)
             if cs_mode else None)
    if cs_sm is not None:
        cs_sm.configure_skill(SKILL_HOMER, equipped=True, mode_label=mode_label)
        print_info(f'[CS] #{match_index} state machine up '
                   f'(skill={SKILL_HOMER} char={102000037})')
    ping_task = anti_task = move_task = tick_task = diag_task = clock_task = None
    _to_cancel = []
    transport = None
    ping_stop = asyncio.Event()
    anti_stop = asyncio.Event()
    move_stop = asyncio.Event()
    wake_event = asyncio.Event()
    uid_str = str(account_id)
    stat_uid = str(bot_uid or account_id)
    move_state = MoveState()
    move_state.owner_uid = uid_str
    # pb8006 roster (match_pb session stores it on the team state) — seed
    # the sid->uid map the formation/kill logic reads, as a substitute for
    # the cmd101 PLAYER_JOIN roster that post-OB56 arrives (if at all) only
    # after the pb join our bot never used to send.
    # 2026-12-20 run #9 RCA: the old sequential wait ran FROM match-found
    # while the pb join only lands ~+14s (dispatch+connect), and it blocked
    # the UDP handshake past its budget (empty roster -> +83s dilation ->
    # instant handshake timeout at found+30s). Seed in the BACKGROUND:
    # handshake starts immediately; the event wakes the seeder the moment
    # the pb session stores a roster (or gives up bounded at 20s).
    async def _seed_roster_bg():
        try:
            if not isinstance(team_state, dict):
                return
            _ev = team_state.setdefault('pb_roster_event', asyncio.Event())
            _pb_ros = team_state.get("pb_roster")
            if not _pb_ros:
                try:
                    await asyncio.wait_for(_ev.wait(), timeout=20.0)
                except asyncio.TimeoutError:
                    pass
                _pb_ros = team_state.get("pb_roster")
            if _pb_ros:
                for _u in _pb_ros:
                    try:
                        move_state.roster_full[int(str(_u)) & 0xFF] = str(_u)
                    except Exception:
                        pass
                print_info(f"[PB8006] seeded roster {list(_pb_ros)} "
                           f"(+{time.time() - t0:.1f}s since match-found)")
            else:
                print_info(f'[PB8006] roster empty after 20s '
                           f'(+{time.time() - t0:.1f}s) — handshake proceeds')
        except Exception:
            pass
    try:
        _to_cancel.append(asyncio.create_task(_seed_roster_bg()))
    except Exception:
        pass
    _dbg_t = time.time()
    print_info(f'[MATCH #{match_index}] dbg: pre-split +{time.time() - t0:.1f}s')
    completed = False
    try:
        ip, port = server_ip_port.split(':')
        port = int(port)
        rip = await resolve_host_cloudflare(ip)
        loop = asyncio.get_running_loop()
        udp_key_bytes = bytes.fromhex(udp_key)
        _, nr_mask = _sync_layouts_from_mask(match_code)
        nr_mask_s = ''.join(str(c) for c in nr_mask)  # so=0 acks must encode nr order exactly

        # RUDP_C2S_LOADING_END (cmd899) — REF/ZX: sent at match startup, on
        # inbound cmd130 (JOIN_MATCH_FINISHED) and on inbound JOIN_MATCH.
        # Empty body is the ZX-audit guess (phone-unproven) — same as REF.
        loading_end_points: set = set()

        _loading_end_pair_bytes: list = []
        def _send_loading_end_pair():
            """cmd899 pair (PCAP-verified OB55 flow): TWO frames on the FULL
            ru layout, msg_key 0x60, so=2, flags=1, empty body.
            OID DISCIPLINE (Dec19 official dump, run #28 RCA): the reliable
            channel is a CONTIGUOUS oid stream — official sends 447/447/448
            at oids 0/1/2 then 1364@3, 737@4, 1079@5... never skipping. The
            old fixed oids (2, 8) collided with sharma's oid2 and left a
            3..7 hole: the server acked only up to oid2 (srv_ack=3) and
            NEVER processed our LOADING_END -> round never started -> no
            own-state/spawn. Build the pair ONCE from the shared c2s_order;
            retries resend the SAME bytes => idempotent RUDP dedup."""
            nonlocal c2s_order
            if not _loading_end_pair_bytes:
                _ru, _nr = _sync_layouts_from_mask(match_code)
                _ru_s = ''.join(str(c) for c in _ru)
                for _n in range(2):
                    _oid = c2s_order
                    c2s_order += 1
                    _loading_end_pair_bytes.append(
                        _sync_build_packet(0x60, _ru_s, 2, 899, _oid, 1, b'',
                                           udp_key_bytes))
            for pkt in _loading_end_pair_bytes:
                transport.sendto(pkt, (rip, port))

        def _send_loading_end(point):
            if point in loading_end_points:
                return
            try:
                if transport is None:
                    return
                _send_loading_end_pair()
                loading_end_points.add(point)
                print_info(f'[LOADING_END] #{match_index} cmd899 x2 '
                           f'(key0x60, ru, so=2, oid2+8) sent ({point})')
            except Exception:
                pass

        async def _loading_end_retry_loop():
            """Resend the cmd899 pair every 8s until the server's own-state
            (S2C2001 slot+pos) arrives — mirrors the reference retry."""
            while (not ping_stop.is_set()) and (not local_closed) and \
                    (move_state.server_pos is None):
                await asyncio.sleep(8.0)
                if ping_stop.is_set() or local_closed or \
                        (move_state.server_pos is not None):
                    break
                try:
                    _send_loading_end_pair()
                    print_info(f'[LOADING_END] #{match_index} cmd899 x2 retry '
                               f'(still no own-state)')
                except Exception:
                    pass


        async def _squad_status_loop():
            """Publish own spawn to the shared team set and re-check the
            squad-wipe close when the spawn grace expires (stuck-loading
            members never publish, so a wiped squad still completes)."""
            while (not ping_stop.is_set()) and (not local_closed):
                try:
                    if move_state.server_pos is not None and bot_uid:
                        _spawned_ref.add(str(bot_uid))
                        if not _spawn_marked[0]:
                            # Honest spawn evidence: the server's own-state
                            # (cmd2001) arrived for THIS client. Flow gates
                            # count these per uid — bootstrap movement alone
                            # must never look like a4/4 spawn.
                            _spawn_marked[0] = True
                            move_state.bootstrap = False
                            print_success(f'[MATCH #{match_index}] own-state acquired '
                                          f'slot={move_state.slot} uid={bot_uid} -> spawned')
                    _so = squad_wipe_complete(_squad_uid_set, _squad_dead,
                                              _spawned_ref, time.time(), t0)
                    if _so and not _out_logged[0]:
                        # Transition print: proves a wipe was observed while
                        # the CS quiet-gate decides (never closes before the
                        # series actually goes quiet — one lost round only).
                        _out_logged[0] = True
                        print_info(f'[MATCH #{match_index}] squad all out '
                                   f'({len(_squad_dead)}/{len(_squad_uid_set)} down)'
                                   + (f' — CS series quiet-gate watching '
                                      f'({int(time.time() - _round_ev[0])}s since last '
                                      f'round event / {int(CS_SERIES_QUIET_S)}s threshold)'
                                      if cs_mode else ''))
                    if not _so:
                        _out_logged[0] = False
                    if squad_close_allowed(cs_mode, _so,
                                           _round_ev[0], time.time()):
                        _close_squad_wiped()
                        return
                except Exception:
                    pass
                await asyncio.sleep(2.0)

        async def _join_retransmit_loop():
            """ROOT-CAUSE FIX (2026-12-14, stuck-join2/4): startup join
            (447/448) was single-shot UDP — one lost datagram and the room
            never initializes the player (historical diag: cmds[1x13,2x3]
            only — no join response ever). Identical bytes => identical
            oids => server-side RUDP dedup makes resends idempotent. Stop
            as soon as own-state proves the join landed."""
            for _k in range(1, 9):
                await asyncio.sleep(4.0)
                if ping_stop.is_set() or local_closed:
                    return
                if move_state.server_pos is not None:
                    return
                try:
                    async with send_lock:
                        if move_state.server_pos is not None:
                            return
                        for _tpart in thunder_list:
                            transport.sendto(_tpart, (rip, port))
                            await asyncio.sleep(0.1)
                        _ackj = _sync_build_packet(104, nr_mask_s, 0, 2, None, 1, b'\x01\x00', udp_key_bytes)
                        transport.sendto(_ackj, (rip, port))
                        await asyncio.sleep(0.2)
                        transport.sendto(sharma_bytes, (rip, port))
                    print_info(f'[MATCH #{match_index}] startup retransmit {_k}/8 '
                               f'(no own-state yet)')
                except Exception:
                    return

        async def _c2s_clock_tick_loop():
            """C2S UDP_SYNC_SERVER_TIME (cmd2000) — REF/ZX: the phone sends
            this every ~1.85s with body=uleb(tick) (0, 60, 120, ...).
            Bounded and tied to ping_stop so it dies with the match."""
            tick = 0
            _n = 0
            while (not ping_stop.is_set()) and _n < 900:
                if move_state.slot is not None:
                    print_info(f'[CLOCK] #{match_index} slot assigned -> '
                               f'phase tick_2000 takes over')
                    break
                try:
                    if transport is not None:
                        pkt = _sync_build_packet(104, nr_mask_s, 0, CMD_CLOCK_TICK,
                                                 None, 1, _sync_uleb_encode(tick),
                                                 udp_key_bytes)
                        transport.sendto(pkt, (rip, port))
                except Exception:
                    pass
                tick += C2S_CLOCK_TICK_STEP
                _n += 1
                try:
                    await asyncio.wait_for(ping_stop.wait(),
                                           timeout=C2S_CLOCK_TICK_SECONDS)
                except asyncio.TimeoutError:
                    pass
        ack_state = 'waiting_for_hello_reply'
        thunder_sent = False
        join_match_rcv = False
        local_closed = False
        send_lock = asyncio.Lock()
        anti_started = False
        udp_stats = {'acks_in': 0, 'pings_replied': 0, 'hello_retries': 0, 'frames_in': 0, 'ping_loop_guard': 0}
        _diag_seen = set()
        last_activity = time.time()
        consecutive_resets = 0
        thunder_list = [bytes.fromhex(t) for t in (thunder if isinstance(thunder, (list, tuple)) else [thunder])]
        sharma_bytes = bytes.fromhex(sharma)
        # Reliable C2S order counter: startup consumed oids 0..len(thunder_list)
        # (447 parts + 448), so the next reliable frame (skill 248) starts here.
        c2s_order = len(thunder_list) + 1

        # ---- squad-wipe tracking (2026-12-14 directive) --------------------
        # _full_to_uid: full entity id -> uid learned from RUDP_PLAYER_JOIN
        # (cmd101) broadcasts; _squad_dead: squad uids observed dead from
        # RUDP_DEAD (cmd107); _spawned_ref: SHARED set (team_state) of squad
        # uids whose own-state arrived — stuck-loading members never enter it.
        _squad_uid_set = {str(u) for u in (squad_uids or ()) if str(u) != ''}
        _squad_dead = set()
        _full_to_uid = {}
        _spawned_ref = set()
        _round_ev = [t0]      # last CS round/phase/result/revive/death event
        _gri_unparsed = []    # cmd1901 heads parse_gri_phase could not read
        _pri_heads = []       # cmd1900 VAR_SYNC_PRI_DATA heads (first2)
        _cs_round = [-1]      # last seen CS round_no (clears dead on change)
        _spawn_marked = [False]  # one honest own-state marker per client
        _out_logged = [False]    # one print per squad-watched wipe episode
        if team_state is not None:
            try:
                _spawned_ref = team_state.setdefault('match_spawned', set())
            except Exception:
                _spawned_ref = set()

        def _close_squad_wiped():
            nonlocal completed, local_closed
            if completed or local_closed:
                return
            print_success(f'[MATCH #{match_index}] Squad wiped ({len(_squad_dead)}/{len(_squad_uid_set)} down) '
                          f'-> marking match end (all teammates out)')
            completed = True
            local_closed = True
            try:
                anti_stop.set()
                move_stop.set()
                ping_stop.set()
            except Exception:
                pass
            if transport is not None:
                try:
                    transport.close()
                except Exception:
                    pass
            wake_event.set()

        def _on_datagram(resp, saddr):
            nonlocal last_activity, consecutive_resets, ack_state, join_match_rcv, completed, local_closed
            if local_closed or not resp:
                return
            last_activity = time.time()
            consecutive_resets = 0
            frame = _sync_decode_packet(resp, udp_key_bytes, match_code, needed_cmds=_UDP_NEEDED_CMDS)
            if not frame:
                return
            udp_stats['frames_in'] += 1
            if CS_FRAME_DIAG and frame['cmd'] not in _DIAG_BASIC_CMDS and frame['cmd'] not in _diag_seen:
                _diag_seen.add(frame['cmd'])
                print_info(f'[CS-FRAME] cmd={frame["cmd"]} {MESSAGE_ID_TO_NAME.get(frame["cmd"], "UNKNOWN")} '
                           f'total={frame.get("total")} mk={frame.get("msgKey")} kind={frame.get("kind")} '
                           f'so={frame.get("sendOption")} oid={frame.get("orderId")} flags={frame.get("flags")} '
                           f'head={(frame.get("content") or b"")[:32].hex()}')
            try:
                move_state.on_server_frame(frame)
            except Exception:
                pass
            cmd = frame['cmd']
            if cs_sm is not None:
                # Feed the CS state machine: phase (1901) needs GRI parsing;
                # everything else goes through the id-driven transitions.
                try:
                    if cmd == 1901:
                        _ph = parse_gri_phase(frame.get('content') or b'')
                        if _ph is not None:
                            cs_sm.observe_phase(_ph[0], _ph[1], time.time())
                            _round_ev[0] = time.time()
                            # new round -> squad respawns (reducer clears
                            # stale deaths; same round -> no change)
                            _prev_round = _cs_round[0]
                            _cs_round[0] = cs_apply_round_event(
                                _squad_dead, 'phase', round_no=_ph[1],
                                cur_round=_cs_round[0])
                            if _ph[1] is not None and _cs_round[0] != _prev_round:
                                # CS Ranked is first-to-4 (min4 / max7 rounds);
                                # one honest line per transition so a live run
                                # can prove the FULL series ran.
                                print_info(f'[CS-ROUND] #{match_index} round '
                                           f'{_prev_round} -> {_cs_round[0]} '
                                           f'(phase {_ph[0]})')
                        elif len(_gri_unparsed) < 2:
                            _gri_unparsed.append(1)
                            print_info(f'[CS-GRI] #{match_index} cmd1901 unparsed '
                                       f'head={(frame.get("content") or b"")[:24].hex()}')
                    else:
                        if cmd == 1900 and frame.get('content') \
                                and len(_pri_heads) < 2:
                            _pri_heads.append(1)
                            print_info(f'[CS-PRI] #{match_index} cmd1900 head='
                                       f'{(frame.get("content") or b"")[:24].hex()}')
                        cs_sm.on_frame(cmd, frame.get('content') or b'', time.time())
                        if cmd == 393:  # RUDP_NOTIFYREVIVE
                            _round_ev[0] = time.time()
                            _rv = _subject_entity(frame.get('content') or b'')
                            if _rv is not None:
                                _rvu = _full_to_uid.get(int(_rv))
                                if _rvu:
                                    _cs_round[0] = cs_apply_round_event(
                                        _squad_dead, 'revive', uid=_rvu,
                                        cur_round=_cs_round[0])
                        elif cmd in _CS_ROUND_RESULT_CMDS:
                            _round_ev[0] = time.time()
                            print_info(f'[CS-ROUND] #{match_index} round result '
                                       f'cmd={cmd} '
                                       f'({MESSAGE_ID_TO_NAME.get(cmd, "ROUND_RESULT")}) '
                                       f'round={_cs_round[0]}')
                except Exception:
                    pass
            # Match end is cmd 103 (RUDP_MATCH_END) per the protocol catalog.
            # cmd 107 is RUDP_DEAD (a player-death event) and must NOT end the
            # match — the reference implementation treats it the same way.
            if cmd == 103:
                print_success(f'[MATCH #{match_index}] END cmd={cmd}')
                try:
                    _cc = move_state.cmd_counts
                    _key = {k: _cc.get(k, 0) for k in
                            (16, 101, 107, 1900, 1901, 415, 416, 463,
                             2001, 2038, 2054)}
                    print_info(f'[MATCH #{match_index}] recv-cmds top='
                               f'{dict(_cc.most_common(12))} key={_key} '
                               f'own_seq={move_state.server_update_seq} '
                               f'slot={move_state.slot} pos={move_state.server_pos} '
                               f'gri_unparsed={len(_gri_unparsed)} '
                               f'pri_heads={len(_pri_heads)}')
                except Exception:
                    pass
                completed = True
                local_closed = True
                anti_stop.set()
                move_stop.set()
                ping_stop.set()
                if transport is not None:
                    try:
                        transport.close()
                    except Exception:
                        pass
                wake_event.set()
                return
            if cmd == 101:
                try:
                    # RUDP_PLAYER_JOIN prefix: (uid, samo_id, full entity,
                    # name) — map full entity -> uid so RUDP_DEAD subjects
                    # can be attributed to squad members.
                    _ident101 = _join_identity(frame.get('content') or b'')
                    if _ident101 is not None:
                        _full_to_uid[int(_ident101[1])] = str(_ident101[0])
                except Exception:
                    pass
                try:
                    # Dynamic reliable ack (reference behaviour: every
                    # incoming reliable frame is acked with orderId+1).
                    _oid101 = frame.get('orderId')
                    _ackc = (((int(_oid101) + 1) & 0xFFFF).to_bytes(2, 'little')
                             if _oid101 is not None else b'\x01\x00')
                    a = _sync_build_packet(104, nr_mask_s, 0, 2, None, 1, _ackc, udp_key_bytes)
                    if transport is not None:
                        transport.sendto(a, saddr)
                except Exception:
                    pass
                return
            if cmd == 107:  # RUDP_DEAD — final death; NOT a match end by itself
                try:
                    _round_ev[0] = time.time()
                    _subj107 = _subject_entity(frame.get('content') or b'')
                    if _subj107 is not None and _squad_uid_set:
                        _victim = _full_to_uid.get(int(_subj107))
                        if _victim is not None and _victim in _squad_uid_set \
                                and _victim not in _squad_dead:
                            _cs_round[0] = cs_apply_round_event(
                                _squad_dead, 'death', uid=_victim,
                                cur_round=_cs_round[0])
                            print_info(f'[MATCH #{match_index}] squad member {_victim} down '
                                       f'({len(_squad_dead)}/{len(_squad_uid_set)})')
                            if squad_close_allowed(cs_mode,
                                                   squad_wipe_complete(_squad_uid_set, _squad_dead,
                                                                       _spawned_ref, time.time(), t0),
                                                   _round_ev[0], time.time()):
                                _close_squad_wiped()
                except Exception:
                    pass
            pt = _sync_classify(frame)
            if frame.get('cmd') == 130:
                _send_loading_end('cmd130')
            if pt == 'JOIN_MATCH':
                _send_loading_end('join_match')
            if pt in ('ACK', 'PING', 'HELLO', 'JOIN_MATCH'):
                if pt == 'HELLO' and ack_state == 'waiting_for_hello_reply':
                    _, r = _sync_reply_for(frame, udp_key_bytes, match_code, ack_style='short')
                    if r and transport is not None:
                        transport.sendto(r, saddr)
                    ack_state = 'ack_sent_waiting'
                elif pt == 'ACK':
                    udp_stats['acks_in'] += 1
                    try:
                        _ac = frame.get('content') or b''
                        if len(_ac) >= 2:
                            udp_stats['srv_ack'] = int.from_bytes(_ac[:2], 'little')
                    except Exception:
                        pass
                    if ack_state == 'waiting_for_hello_reply':
                        _, r = _sync_reply_for(frame, udp_key_bytes, match_code)
                        if r and transport is not None:
                            transport.sendto(r, saddr)
                        ack_state = 'ready_to_send_thunder'
                        wake_event.set()
                    elif ack_state == 'ack_sent_waiting':
                        ack_state = 'ready_to_send_thunder'
                        wake_event.set()
                    # NOTE: an ACK after the handshake is complete is NOT answered.
                    # Replying to it made both sides ACK each other forever
                    # (measured 72k ACKs / 10s against the mock server).
                elif pt == 'PING':
                    # The reply to a PING is itself a cmd-3 frame. If we always answer,
                    # the peer answers our answer: an infinite ping-pong (measured
                    # 362k PINGs in 15s against the mock server). So:
                    #   1) ignore a PING that echoes the counter we just replied with
                    #   2) hard cap the number of replies per match
                    c = frame.get('content') or b''
                    counter = bytes(c[:4]) if len(c) >= 4 else bytes(c)
                    if counter and counter == udp_stats.get('_last_ping_echo'):
                        udp_stats['ping_loop_guard'] += 1
                    elif udp_stats['pings_replied'] >= 2000:
                        udp_stats['ping_loop_guard'] += 1
                    else:
                        _, r = _sync_reply_for(frame, udp_key_bytes, match_code)
                        if r and transport is not None:
                            transport.sendto(r, saddr)
                        udp_stats['pings_replied'] += 1
                        udp_stats['_last_ping_echo'] = counter
                elif pt == 'JOIN_MATCH' and (not join_match_rcv):
                    _, r = _sync_reply_for(frame, udp_key_bytes, match_code)
                    if r and transport is not None:
                        transport.sendto(r, saddr)
                        join_match_rcv = True
            else:
                # ROOT-CAUSE FIX (CS room silence): the CS server streams
                # reliable cmd-16 frames (account-id notices) from the first
                # seconds. Without an ack of orderId+1 its retransmit state
                # wedges (observed as 16x500 floods) and the join is never
                # processed. Reference skilluse acks EVERY reliable frame:
                #   if mk < 100 and oid is not None: ack((oid + 1) & 0xFFFF)
                if frame.get('kind') == 'RUDP' and frame.get('orderId') is not None:
                    try:
                        _ackc = ((int(frame['orderId']) + 1) & 0xFFFF).to_bytes(2, 'little')
                        _ra = _sync_build_packet(104, nr_mask_s, 0, 2, None, 1, _ackc, udp_key_bytes)
                        if transport is not None:
                            transport.sendto(_ra, saddr)
                        _na = udp_stats.get('reliable_acks', 0) + 1
                        udp_stats['reliable_acks'] = _na
                        if _na <= 5 or (_na % 500) == 0:
                            print_info(f'[CS-ACK] #{match_index} sent reliable-ack #{_na} '
                                       f'cmd={frame["cmd"]} oid={frame["orderId"]} -> {_ackc.hex()}')
                    except Exception:
                        pass

        def _on_udp_err(exc):
            nonlocal consecutive_resets
            is_reset = isinstance(exc, ConnectionResetError) or getattr(exc, 'winerror', 0) in (10054, 10053, 10052) or getattr(exc, 'errno', 0) in (111, 104)
            if is_reset:
                consecutive_resets += 1
                if ack_state == 'thunder_sharma_sent' and consecutive_resets >= 3 and (time.time() - t0 >= 20.0):
                    wake_event.set()
                elif consecutive_resets >= 6 and (time.time() - t0 >= 20.0):
                    wake_event.set()

        transport, _ = await loop.create_datagram_endpoint(lambda: _MatchUDPProtocol(_on_datagram, _on_udp_err), local_addr=('0.0.0.0', 0))
        raw_udp_sock = transport.get_extra_info('socket')
        if raw_udp_sock:
            optimize_udp_socket(raw_udp_sock)

        # Match auth datagram (REF skilluse:2001) — cmd0x65 UDP session auth
        # goes out BEFORE hello; it was skipped as "unobtainable" during the
        # port, and matches then joined but never received own-state/round
        # start (idle-die -> back to team).
        # ROOT-CAUSE FIX (2026-12-14, stuck-join2/4): the auth datagram was
        # single-shot UDP — one lost datagram and the server never armed the
        # session (documented failure: join completes, no own-state, no
        # spawn) while hello already had a retry for exactly this class of
        # loss. Resend the SAME bytes (timestamp/oids fixed) until armed.
        async def _auth_retry_loop(auth_bytes):
            for _k in range(1, 11):
                await asyncio.sleep(0.8)
                if ping_stop.is_set() or local_closed:
                    return
                if move_state.server_pos is not None:
                    return  # session armed (own-state arrived)
                try:
                    transport.sendto(auth_bytes, (rip, port))
                    print_info(f'[MATCH #{match_index}] auth retransmit {_k}/10 '
                               f'(no own-state yet)')
                except Exception:
                    return

        _auth_bytes = None
        if auth_token:
            try:
                _auth_bytes = build_match_auth_datagram(auth_token, account_id, player_region)
                transport.sendto(_auth_bytes, (rip, port))
            except Exception:
                _auth_bytes = None
        if _auth_bytes is not None:
            try:
                asyncio.ensure_future(_auth_retry_loop(_auth_bytes))
            except Exception:
                pass
        await asyncio.sleep(bypass_hello_delay())
        hello_tag = f'{account_id}_{random.randint(1000, 9999)}'
        hello = _sync_build_hello_packet(hello_tag, udp_key_bytes, match_code)
        transport.sendto(bytes.fromhex(hello), (rip, port))
        # Reference (skilluse.py hello_retry_loop): resend hello up to 8x
        # every 0.8s until the reply arrives — a single lost hello UDP
        # datagram used to stall the whole session forever.
        async def _hello_retry_loop():
            for _ in range(8):
                await asyncio.sleep(0.8)
                if ping_stop.is_set() or ack_state != 'waiting_for_hello_reply':
                    return
                try:
                    transport.sendto(bytes.fromhex(hello), (rip, port))
                except Exception:
                    return
        hello_retry_task = asyncio.create_task(_hello_retry_loop())
        ping_task = asyncio.create_task(keepalive_ping(transport, rip, port, udp_key_bytes, match_code, ping_stop))
        if CS_FRAME_DIAG:
            async def _cs_diag_loop():
                while not ping_stop.is_set():
                    await asyncio.sleep(15)
                    if ping_stop.is_set():
                        break
                    _sm = cs_sm.summary() if cs_sm is not None else {}
                    print_info(f'[CS-DIAG] #{match_index} {move_state.diagnostics()} | udp_frames_in={udp_stats["frames_in"]}'
                               f' | srv_ack={udp_stats.get("srv_ack", "-")} acks_in={udp_stats.get("acks_in", 0)}'
                               + (f' | cs={_sm}' if _sm else ''))
            diag_task = asyncio.create_task(_cs_diag_loop())
        last_activity = time.time()
        print_info(f'[MATCH #{match_index}] UDP Handshake -> {server_ip_port} (+{time.time() - t0:.1f}s since match-found, +{time.time() - _dbg_t:.1f}s since init)')

        async def start_workers():
            nonlocal anti_task, move_task, tick_task, anti_started
            if anti_started:
                return
            anti_started = True
            tick_task = asyncio.create_task(phase_tick_2000_worker(transport, rip, port, udp_key_bytes, match_code, move_state, move_stop))
            move_task = asyncio.create_task(auto_move_loop(transport, rip, port, udp_key_bytes, match_code, move_state, move_stop, label=f' #{match_index}', cs_sm=cs_sm, squad_uids=squad_uids, bot_uid=bot_uid))
            if ENABLE_LEGACY_ANTI_AFK_FIRE:
                anti_task = asyncio.create_task(anti_afk_worker(transport, rip, port, udp_key_bytes, match_code, account_id, anti_stop, match_index))
                if DEBUG_TEAM_PACKETS:
                    print_success(f'[AFK] Worker #{match_index}')

        async def skill_loop():
            """CS active-skill worker — deep-dive 2026-12-15 (user: a
            correctly-used skill hits ONE enemy for 25).

            The ref's live cast (skilluse.movement_loop -> HomorSkill) aims
            at the NEAREST ENEMY and targets its full entity id in the
            crc16 cast body (ff_udp.build_cs_homer_cast_body). The old
            self-aimed homer_source body (target=0, own pos) is the css3
            layout the ref says the SERVER SILENTLY DROPS — our field acks
            were 1/11 with it. Enemy + pid required BEFORE maybe_activate
            so a skipped cast never consumes the single-flight slot."""
            nonlocal c2s_order
            _last_noenemy = 0.0
            while not local_closed:
                await asyncio.sleep(0.5)
                try:
                    if bot_state.is_paused(stat_uid):
                        continue
                    own = move_state.server_pos
                    if not own or len(own) < 3:
                        continue
                    pid = cs_sm.self_full_id
                    if pid is None:
                        continue
                    found = nearest_enemy(own, move_state.other_players,
                                          move_state.roster_full,
                                          squad_uids, bot_uid)
                    if found is None:
                        if time.time() - _last_noenemy > 15.0:
                            _last_noenemy = time.time()
                            print_info(f'[CS-SKILL] #{match_index} no ENEMY '
                                       f'target yet (skill skipped)')
                        continue
                    epos, edist, esid = found
                    euid = str((move_state.roster_full or {}).get(esid) or '')
                    efid = cs_sm.player_full_by_uid.get(euid) if euid else None
                    if efid is None:
                        # ref skilluse fallback: fid guess from short id
                        efid = (int(esid) & 0xFF) | 0x01000000
                    d = cs_sm.maybe_activate()
                    if not d.activate:
                        continue
                    x, y, z = int(epos[0]), int(epos[1]), int(epos[2])
                    content = build_homer_cast_body(pid, SKILL_HOMER,
                                                    x, y, z, efid)
                    # Reference cast sequence (skilluse.py): four frames,
                    # msg_key 0x6B, so=0 (unreliable), oid=None, same body:
                    #   1412, 1414, 248 (CMD_USE_ACTIVE_SKILL), 250.
                    # PLUS a reliable cmd248 copy (so=2) for ack visibility —
                    # server echoes cmd248 only when the cast is accepted
                    # (skilluse.mark_accepted).
                    nr = _sync_layouts_from_mask(match_code)[1]
                    nr_s = ''.join(str(c) for c in nr)
                    for _sk_cmd in (1412, 1414, 248, 250):
                        pkt = _sync_build_packet(0x6B, nr_s, 0, _sk_cmd, None, 1,
                                                 content, udp_key_bytes)
                        if transport is None:
                            continue
                        transport.sendto(pkt, (rip, port))
                    try:
                        import random as _rnd
                        _ru = _sync_layouts_from_mask(match_code)[0]
                        _ru_s = ''.join(str(c) for c in _ru)
                        # ref ff_udp.gen_msg_key: reliable packets carry a
                        # msg_key in [90,100) — decode classifies reliable
                        # as msg_key < MSG_KEY_MID(100). The old 0x6B(107)
                        # sat in the UNRELIABLE band (skill acks 1/11).
                        # OID: contiguous c2s_order (run #28 RCA — random
                        # oids stall the server's reliable watermark).
                        _r_pkt = _sync_build_packet(_rnd.randint(90, 99),
                                                    _ru_s, 2, 248,
                                                    c2s_order, 1,
                                                    content, udp_key_bytes)
                        c2s_order += 1
                        if transport is not None:
                            transport.sendto(_r_pkt, (rip, port))
                    except Exception:
                        pass
                    cs_sm.on_request_sent()
                    print_info(f'[CS-SKILL] #{match_index} round={d.round_no} '
                               f'target_fid=0x{int(efid):08X} sid={esid} '
                               f'dist={int(edist)} aim=({x},{y},{z}) '
                               f'body={content[:12].hex()} '
                               f'seq=1412/1414/248/250+r248')
                except Exception as e:
                    if DEBUG_TEAM_PACKETS:
                        print_warning(f'[CS-SKILL] {e}')

        async def combat_loop():
            """Gun play — REF toolsudp ActiveSession.act().

            PREPARE (raw GRI phase 1): buy CS shop items + switch to our
            weapon once per round. FIGHT: start/stop-fire bursts (cmds
            104/105) at the nearest known enemy within reach, with the
            weapon unique_id captured from our cmd-111 pickups. Guns are
            the damage source — the old build only moved + cast Homer, so
            outgoing damage was 0 and the server-side guild avg-damage
            never advanced (user report 2026-12-15). The skill loop is
            unchanged (self-cast body matches ref ff_match.use_skill).
            """
            _bought_round = None
            _switched_round = None
            _last_burst = 0.0
            _ammo = CLIP_SIZE
            _fires = 0
            try:
                _layouts = _sync_layouts_from_mask(match_code)
                _ru_s = ''.join(str(c) for c in _layouts[0])
            except Exception:
                _ru_s = None

            def _send_rel(cmd, body):
                # Reliable framing mirrors the skill loop's so=2 pair; the
                # msg_key band is ref gen_msg_key (reliable = 90..99).
                # OID: contiguous c2s_order (run #28 RCA — random oids
                # stall the server's reliable watermark at the last
                # contiguous frame).
                nonlocal c2s_order
                if transport is None or not _ru_s:
                    return False
                try:
                    pkt = _sync_build_packet(random.randint(90, 99), _ru_s, 2,
                                             cmd, c2s_order, 1,
                                             body, udp_key_bytes)
                    c2s_order += 1
                    transport.sendto(pkt, (rip, port))
                    return True
                except Exception:
                    return False

            while not local_closed:
                await asyncio.sleep(0.25)
                try:
                    if bot_state.is_paused(stat_uid):
                        continue
                    st = cs_sm.state
                    rnd_no = cs_sm.round_no
                    if st not in (SPAWN_PHASE, ACTIVE):
                        continue
                    if rnd_no is None or rnd_no < 1:
                        continue
                    now = time.time()
                    pid = cs_sm.self_full_id
                    # PREPARE: buy + (re)switch. Gated on the RAW GRI phase,
                    # not our state — own-state echoes flip state to ACTIVE
                    # ~0.1s after the buy window opens (transitions show it),
                    # which would starve a state-gated buy.
                    if cs_sm.gri_phase == PHASE_PREPARE:
                        if _bought_round != rnd_no:
                            ok = True
                            for item_id, qty in CS_BUY_ITEMS:
                                ok = _send_rel(CMD_PURCHASE,
                                               build_purchase(item_id, qty)) and ok
                            if ok:
                                _bought_round = rnd_no
                                if rnd_no <= 2:
                                    print_info(f'[CS-BUY] #{match_index} '
                                               f'round={rnd_no} '
                                               f'items={list(CS_BUY_ITEMS)}')
                        if (_switched_round != rnd_no
                                and cs_sm.weapon_unique is not None and pid
                                and _send_rel(CMD_CHANGE_INVENTORY,
                                              build_switch_weapon(
                                                  pid, cs_sm.weapon_unique))):
                            _switched_round = rnd_no
                            if rnd_no <= 2:
                                print_info(f'[CS-SWITCH] #{match_index} '
                                           f'round={rnd_no} weapon_unique='
                                           f'{cs_sm.weapon_unique}')
                    # FIGHT: fire bursts (ref: Action_Interval cadence, reach
                    # gate, alive gate; start_fire then stop_fire +6 ticks).
                    if st == ACTIVE and cs_sm.gri_phase in (None, PHASE_FIGHT):
                        if (now - _last_burst) >= FIRE_INTERVAL_S:
                            _last_burst = now
                            if (pid and not cs_sm.self_down
                                    and cs_sm.weapon_unique is not None
                                    and move_state.server_pos
                                    and cs_sm.last_own_state_at is not None
                                    and (now - cs_sm.last_own_state_at)
                                    <= MAX_POSITION_AGE_S):
                                found = nearest_enemy(
                                    move_state.server_pos,
                                    move_state.other_players,
                                    move_state.roster_full,
                                    squad_uids, bot_uid)
                                if found is not None:
                                    _epos, dist, _esid = found
                                    if dist <= FIRE_REACH_DISTANCE:
                                        tick = int((now - t0) * 1000)
                                        sent = _send_rel(
                                            CMD_START_FIRE,
                                            build_start_fire(
                                                pid, cs_sm.weapon_unique,
                                                tick))
                                        _ammo = max(0, _ammo - 1)
                                        if _ammo == 0:
                                            _ammo = CLIP_SIZE
                                        sent = _send_rel(
                                            CMD_STOP_FIRE,
                                            build_stop_fire(
                                                pid, cs_sm.weapon_unique,
                                                _ammo,
                                                tick + FIRE_BURST_TICKS)) and sent
                                        if sent:
                                            _fires += 1
                                            cs_sm.on_fire_sent()
                                            if _fires <= 4 or _fires % 20 == 0:
                                                print_info(
                                                    f'[CS-FIRE] #{match_index} '
                                                    f'round={rnd_no} '
                                                    f'dist={int(dist)} '
                                                    f'ammo={_ammo} '
                                                    f'fires={_fires}')
                except Exception as e:
                    if DEBUG_TEAM_PACKETS:
                        print_warning(f'[CS-FIRE] {e}')

        async def send_startup():
            nonlocal ack_state, thunder_sent, clock_task
            if thunder_sent:
                return
            async with send_lock:
                if thunder_sent:
                    return
                try:
                    for _tpart in thunder_list:
                        transport.sendto(_tpart, (rip, port))
                        thunder_sent = True
                        await asyncio.sleep(bypass_jitter(0.1, 0.05))
                    ack = _sync_build_packet(104, nr_mask_s, 0, 2, None, 1, b'\x01\x00', udp_key_bytes)
                    transport.sendto(ack, (rip, port))
                    await asyncio.sleep(bypass_jitter(0.2, 0.05))
                    transport.sendto(sharma_bytes, (rip, port))
                    await asyncio.sleep(bypass_jitter(0.25, 0.05))
                    ack_state = 'thunder_sharma_sent'
                    print_success(f'[MATCH #{match_index}] Startup delivered')
                    _send_loading_end('startup')
                    _to_cancel.append(asyncio.create_task(_loading_end_retry_loop()))
                    _to_cancel.append(asyncio.create_task(_join_retransmit_loop()))
                    _to_cancel.append(asyncio.create_task(_squad_status_loop()))
                    # GS handshake step 2/2: loading complete -> ready to start
                    # the round (Proto_GS_START_GAME_READY=18).
                    if GS_HANDSHAKE_ENABLED and bot_uid:
                        try:
                            if await gs_send_frame(bot_uid, GS_START_GAME_READY, key, iv, player_region):
                                print_info(f'[GS] start-game-ready(18) sent uid={bot_uid}')
                        except Exception as _e:
                            print_info(f'[GS] start-game-ready(18) failed uid={bot_uid}: {_e}')
                    if clock_task is None:
                        clock_task = asyncio.create_task(_c2s_clock_tick_loop())
                        print_info(f'[CLOCK] #{match_index} c2s cmd2000 tick loop '
                                   f'started ({C2S_CLOCK_TICK_SECONDS:g}s, '
                                   f'step{C2S_CLOCK_TICK_STEP})')
                    if cs_sm is not None:
                        cs_sm.on_joined()
                        _to_cancel.append(asyncio.create_task(skill_loop()))
                        _to_cancel.append(asyncio.create_task(combat_loop()))
                    await start_workers()
                except Exception as e:
                    print_error(f'[MATCH #{match_index}] startup: {e}')

        while not local_closed:
            now = time.time()
            if now - t0 > MAX_MATCH_DURATION:
                break
            if bot_state.is_paused(stat_uid):
                break
            if ack_state == 'ready_to_send_thunder' and (not thunder_sent):
                await start_startup_safe(send_startup)
            elif ack_state == 'waiting_for_hello_reply':
                # exponential backoff: 1.5s, 3s, 6s ... max 4 attempts (was: retry every 5s forever)
                _hello_delay = min(8.0, 1.5 * (2 ** udp_stats['hello_retries']))
                if now - last_activity > _hello_delay:
                    if udp_stats['hello_retries'] >= 4:
                        print_warning(f'[MATCH #{match_index}] Handshake timeout after {udp_stats["hello_retries"]} retries '
                                      f'(room={match_code} server={rip}:{port} frames_in={udp_stats["frames_in"]}) '
                                      f'-> room likely never accepted the join')
                        break
                    try:
                        hp = _sync_build_hello_packet(hello_tag, udp_key_bytes, match_code)
                        transport.sendto(bytes.fromhex(hp), (rip, port))
                    except Exception:
                        pass
                    udp_stats['hello_retries'] += 1
                    last_activity = now
                # 2026-12-20: re-based from match-found (t0) to handshake
                # init (_dbg_t) — run #9's83s roster wait made t0+30 long
                # past by the time the first hello went out, so this check
                # fired in the SAME second as the send and killed the
                # handshake before any reply could arrive.
                if now - _dbg_t > 30.0:
                    print_warning(f'[MATCH #{match_index}] Handshake timeout (+{now - t0:.0f}s since match-found)')
                    break
            elif ack_state == 'thunder_sharma_sent':
                if (consecutive_resets >= 3 and (now - t0 >= 20.0)) or (now - last_activity > MATCH_IDLE_TIMEOUT):
                    reason = f'UDP closed {int(now - t0)}s' if consecutive_resets >= 3 else 'UDP idle'
                    print_success(f'[MATCH #{match_index}] Finished naturally ({reason})')
                    completed = True
                    break
            elif consecutive_resets >= 6 and (now - t0 >= 20.0):
                break

            wake_event.clear()
            if local_closed:
                break
            if ack_state == 'ready_to_send_thunder' and (not thunder_sent):
                continue
            try:
                await asyncio.wait_for(wake_event.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass

        if completed:
            try:
                await add_glory(1)
            except Exception:
                pass
        return f'match #{match_index} finished'
    except Exception as e:
        print_error(f'[MATCH #{match_index}] {e}')
        return f'match #{match_index} error'
    finally:
        _LIVE_UDP_GAMES = max(0, _LIVE_UDP_GAMES - 1)
        if completed:
            try:
                bot_state.increment_match(stat_uid)
            except Exception:
                pass
            if on_match_complete:
                try:
                    asyncio.create_task(on_match_complete())
                except Exception:
                    pass
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass
        anti_stop.set()
        move_stop.set()
        ping_stop.set()
        _to_cancel = ([t for t in (anti_task, move_task, tick_task, ping_task, diag_task, clock_task) if t and not t.done()]
                      + [t for t in _to_cancel if t and not t.done()])
        for t in _to_cancel:
            t.cancel()
        if _to_cancel:
            try:
                await asyncio.gather(*_to_cancel, return_exceptions=True)
            except Exception:
                pass
        if udp_stats['frames_in'] or udp_stats['acks_in']:
            print_info(f'[MATCH #{match_index}] UDP stats: frames_in={udp_stats["frames_in"]} '
                       f'acks_in={udp_stats["acks_in"]} pings_replied={udp_stats["pings_replied"]} '
                       f'hello_retries={udp_stats["hello_retries"]} ping_loop_guard={udp_stats["ping_loop_guard"]}')
            # LogProtocolStats analog: real measured match telemetry on
            # the data-upload channel (actual counters, nothing faked).
            try:
                _ls = _LIVE_SESSIONS.get(str(account_id)) or {}
                asyncio.ensure_future(network_log_event(
                    account_id, _ls.get('server_url'), auth_token,
                    region=_ls.get('region', ''), force=True,
                    # official EventLogger constant for real protocol
                    # statistics (EVENT_TYPE_PROTOCOL_STATS, RCA §23)
                    event_type='EventTypeProtocolStats',
                    payload=json.dumps({
                        'evt': 'protocol_stats',
                        'room': str(match_code),
                        'frames_in': udp_stats['frames_in'],
                        'acks_in': udp_stats['acks_in'],
                        'pings_replied': udp_stats['pings_replied'],
                        'hello_retries': udp_stats['hello_retries'],
                    }).encode()))
            except Exception:
                pass
        rem = await _dec_match(stat_uid)
        _cap_txt = f'{rem}/{MAX_CONCURRENT_MATCHES}' if MAX_CONCURRENT_MATCHES > 0 else f'{rem} live'
        if completed:
            print_success(f'[MATCH #{match_index}] Complete | UID: {stat_uid} | Active: {_cap_txt} · Next slot ready')
        else:
            total = await _get_total_match_count()
            print_success(f'[MATCH #{match_index}] Match Closed | Active: {_cap_txt} | Total Live: {total}')
        try:
            bot_state.update_status(stat_uid, 'IN_MATCH' if rem > 0 else 'ONLINE', rem)
        except Exception:
            pass

async def start_startup_safe(fn):
    try:
        await fn()
    except Exception:
        pass

def _jwt_lock_region(jwt_token):
    """Server-signed region binding from the login JWT (lock_region,
    fallback note_region/noti_region). Empty when the claims carry no
    binding — callers must not confuse that with a real 'ID' lock."""
    try:
        p = jwt_token.split('.')[1]
        p += '=' * (-len(p) % 4)
        d = json.loads(base64.urlsafe_b64decode(p))
        r = str(d.get('lock_region') or d.get('note_region')
                or d.get('noti_region') or '').upper()
        # SG-only policy: a server binding only counts when it is SG;
        # every other region (IND/NA/BD/...) = NO binding.
        return r if r == 'SG' else ''
    except Exception:
        return ''


def _get_region_from_jwt(jwt_token):
    try:
        p = jwt_token.split('.')[1]
        p += '=' * (-len(p) % 4)
        d = json.loads(base64.urlsafe_b64decode(p))
        return (d.get('lock_region') or d.get('noti_region') or 'ID').upper()
    except Exception:
        return 'ID'

def _get_region_url(region):
    # SG-only policy: Singapore is the bot's ONLY region.
    return 'https://clientbp.ppmainecoonghj.com'

def _normalize_server_url(url, region=''):
    u = str(url or '').strip().rstrip('/')
    # JWT cluster host is BINDING: the wrong host answers HTTP401
    # "signature is invalid" (live-proven2026-12-21 — IND tokens on
    # ppmainecoonghj401, same token on freefireind.in200-class). Keep
    # whatever the server returned (mresp.url) as-is; default only
    # when missing.
    if u.startswith('http://') or u.startswith('https://'):
        return u
    return _get_region_url(region)

def _create_clan_payload(clan_id):
    try:
        # reqClan shape per the reference engine's _create_clan_payload:
        # pb {1: clan_id, 2: 1} (tag8 = field1 varint, tag16 = field2
        # varint = garena flag, mirrors GuildReq.garena=1).
        raw = (encode_varint(8) + encode_varint(int(clan_id))
               + encode_varint(16) + encode_varint(1))
        return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(pad(raw, AES.block_size))
    except Exception:
        return None

async def join_clan(jwt_token, clan_id, region_hint=None, server_url=None):
    try:
        region = 'SG'  # SG-only policy: hint/jwt region ignored
        base_url = _normalize_server_url(server_url or _get_region_url(region), region)
        # Authoritative host from the JWT lock_region claim: stale cache
        # entries still carry the old forced ppmainecoonghj, but an IND
        # token only validates on the IND cluster host (401 signature
        # is invalid anywhere else).
        try:
            _p = str(jwt_token).split('.')[1]
            _cl = json.loads(base64.urlsafe_b64decode(
                _p + '=' * (-len(_p) % 4)))
            if str(_cl.get('lock_region') or '').upper() == 'IND':
                base_url = 'https://clientbp.freefireind.in'
        except Exception:
            pass
        payload = _create_clan_payload(clan_id)
        if not payload:
            return (False, 'payload build failed')
        # clientbp routes by ReleaseVersion; wire = OB56 (section 33).
        # The old OB56-401/OB55-live split was a stale-key artifact.
        # X-GA-SV MUST be the exact SV this JWT was minted under during
        # MajorLogin (_MAJORLOGIN_SV) — a fresh/foreign SV is answered
        # 401 "signature is invalid" (probed live2026-12-21: urllib,
        # httpx AND requests all401'd with stale SV; only the mint SV
        # is accepted — same session-coherence rule as send_getlogin).
        _sv = _MAJORLOGIN_SV.get(str(jwt_token)) or str(int(time.time()))
        hdrs = {'User-Agent': 'UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)',
                'Accept': '*/*', 'Accept-Encoding': 'deflate, gzip',
                'X-GA-SV': _sv, 'Authorization': f'Bearer {jwt_token}',
                'X-GA': 'v1 1', 'ReleaseVersion': WIRE_RELEASE_VERSION,
                'Content-Type': 'application/octet-stream',
                'X-Unity-Version': '2022.3.47f1'}

        def _do_join():
            # python-requests transport (same stack as the proven
            # creation chain and send_getlogin — httpx was the delta
            # that kept clientbp answering401).
            return _get_getlogin_session().post(
                base_url.rstrip('/') + '/RequestJoinClan',
                headers=hdrs, data=payload, verify=False, timeout=15.0)
        r = await asyncio.to_thread(_do_join)
        _body = (getattr(r, 'text', '') or '').strip()
        print_info(f'[CLAN] Join status: {r.status_code} | Region: {region} | Host: {base_url} | {_body[:80]}')
        if r.status_code == 200:
            print_success(f'[CLAN] Join request sent for clan {clan_id}')
            return (True, '')
        return (False, _body[:120])
    except Exception as e:
        print_error(f'[CLAN] Join error: {e}')
        return (False, str(e))

async def _process_social_packet(raw_bytes, account_data, tag='MAIN'):
    try:
        hex_data = raw_bytes.hex()
        candidates = []
        if len(raw_bytes) >= 6:
            plen = raw_bytes[4]
            if 0 < plen <= len(raw_bytes) - 5:
                try:
                    inner = bytes(raw_bytes[5:5 + plen])
                    d0 = decode_protobuf_dict_safe(inner) or _wrap_manual(inner)
                    if d0:
                        candidates.append((5, d0))
                except Exception:
                    pass
        for off in [5, 6, 10, 8, 12, 4, 0]:
            if off >= len(hex_data):
                continue
            try:
                inner = bytes.fromhex(hex_data[off:])
            except Exception:
                continue
            decoded = decode_protobuf_dict_safe(inner) or _wrap_manual(inner)
            if decoded:
                candidates.append((off, decoded))
        if not candidates:
            return
        candidates.sort(key=lambda x: len(x[1]) if isinstance(x[1], dict) else 0, reverse=True)
        best_off, decoded = candidates[0]

        def _v(c, k):
            if not isinstance(c, dict):
                return None
            v = c.get(k) if k in c else c.get(str(k))
            if isinstance(v, dict) and 'data' in v:
                return v['data']
            return v
        f5w = decoded.get('5') or decoded.get(5) if isinstance(decoded, dict) else None
        f5 = f5w['data'] if isinstance(f5w, dict) and 'data' in f5w else f5w
        target = None
        if isinstance(f5, dict):
            for fk in [1, 2, 3, 4, 6]:
                c = _v(f5, fk)
                if c and str(c).isdigit() and (6 <= len(str(c)) <= 15):
                    target = str(c)
                    break
        if not target:
            return
        own = str(account_data.get('account_id', '')) if account_data else ''
        if own and target == own:
            return
        if not _accept_friend_request or not account_data:
            return
        jwt = account_data.get('token')
        srv = account_data.get('server_url')
        rel = account_data.get('release_version')
        own_id = account_data.get('account_id')
        if not (jwt and srv and rel and own_id):
            return
        url = f"{srv.rstrip('/')}/ConfirmFriendRequest"
        fields = {'1': int(target), '2': int(own_id)}
        try:
            payload = bytes.fromhex(encrypt_api(create_proto(fields).hex()))
            hdrs = {'authorization': f'Bearer {jwt}', 'host': srv.replace('https://', '').replace('http://', '').split('/')[0], 'x-ga': 'v1 1', 'content-type': 'application/x-www-form-urlencoded', 'accept-encoding': 'deflate, gzip', 'releaseversion': WIRE_RELEASE_VERSION, 'user-agent': 'UnityPlayer/2022.3.47f1', 'accept': '*/*', 'x-unity-version': '2022.3.47f1'}
            r = await client.post(url, headers=hdrs, content=payload, timeout=8.0)
            if r.status_code == 200 and len(r.content) > 0:
                print_success(f'[FRIEND-{tag}]  {target}')
        except Exception:
            pass
    except Exception:
        pass

def _wrap_manual(inner):
    try:
        alt = _decode_proto_manual(inner)
        if alt and len(alt) > 0:
            return {str(k): {'data': v} for k, v in alt.items()}
    except Exception:
        pass
    return None

def _raw_fields_multi(data: bytes) -> dict:
    out = {}
    offset = 0
    data_len = len(data)
    while offset < data_len:
        header = 0
        shift = 0
        while offset < data_len:
            b = data[offset]
            offset += 1
            header |= (b & 127) << shift
            if not b & 128:
                break
            shift += 7
            if shift > 28:
                break
        if header == 0:
            break
        fn = header >> 3
        wt = header & 7
        if wt == 0:
            v = 0
            shift = 0
            while offset < data_len:
                b = data[offset]
                offset += 1
                v |= (b & 127) << shift
                if not b & 128:
                    break
                shift += 7
        elif wt == 2:
            ln = 0
            shift = 0
            while offset < data_len:
                b = data[offset]
                offset += 1
                ln |= (b & 127) << shift
                if not b & 128:
                    break
                shift += 7
            if ln > data_len - offset:
                break
            v = bytes(data[offset:offset + ln])
            offset += ln
        elif wt == 5:
            v = bytes(data[offset:offset + 4])
            offset += 4
        elif wt == 1:
            v = bytes(data[offset:offset + 8])
            offset += 8
        else:
            break
        out.setdefault(fn, []).append(v)
    return out

def _parse_team_roster(inner: bytes):
    team_code = None
    code_src = None
    uids = set()
    try:
        top = _raw_fields_multi(inner)
        subcmd = top.get(4, [None])[0]
        team_objs = []
        for f5 in top.get(5, []):
            if not isinstance(f5, (bytes, bytearray)):
                continue
            mf = _raw_fields_multi(bytes(f5))
            team_objs.append(mf)
            for f1 in mf.get(1, []):
                if isinstance(f1, (bytes, bytearray)):
                    sub_f1 = _raw_fields_multi(bytes(f1))
                    if subcmd == 12:
                        for v in sub_f1.get(1, []):
                            if isinstance(v, int) and v > 100000:
                                uids.add(str(v))
                    else:
                        team_objs.append(sub_f1)
        for obj in team_objs:
            for code_b in obj.get(11, []):
                if isinstance(code_b, (bytes, bytearray)):
                    s = bytes(code_b).decode('utf-8', 'ignore').strip()
                    if s.isdigit() and len(s) == 7:
                        team_code = s
                        code_src = 'f11'
            if team_code is None:
                # fallback: the code may sit in any nested field as a
                # 7-digit string or varint (ref cmd32 accepts str|int)
                for _k, _vals in obj.items():
                    for _v in (_vals if isinstance(_vals, list) else [_vals]):
                        if isinstance(_v, (bytes, bytearray)):
                            s = bytes(_v).decode('utf-8', 'ignore').strip()
                            if s.isdigit() and len(s) == 7:
                                team_code = s
                                code_src = 'f%s' % _k
                                break
                        elif isinstance(_v, int) and 1000000 <= _v <= 9999999:
                            team_code = str(_v)
                            code_src = 'f%s(int)' % _k
                            break
                    if team_code:
                        break
            for m in obj.get(6, []):
                if isinstance(m, (bytes, bytearray)):
                    mm = _raw_fields_multi(bytes(m))
                    for v in mm.get(1, []):
                        if isinstance(v, int) and v > 100000:
                            uids.add(str(v))
                            break
    except Exception:
        pass
    return (team_code, uids, code_src)

async def _handle_team_invite(hex_data, pl, uid_str, current_account_data, current_key, current_iv, writer, ts=None):
    ts = ts or _team_state
    try:
        if DEBUG_TEAM_PACKETS:
            print_info(f'[TEAM-IN {uid_str}] len={pl} hex={hex_data[:80]}')
        try:
            for _roff in (10, 8, 6):
                if len(hex_data) <= _roff + 8:
                    continue
                try:
                    _tc, _uids, _tcsrc = _parse_team_roster(bytes.fromhex(hex_data[_roff:]))
                except Exception:
                    continue
                if _tc:
                    async with ts['lock']:
                        _had_code = bool(ts.get('team_code'))
                        if not _had_code:
                            ts['team_code'] = _tc
                    if not _had_code:
                        print_info(f'[SQUAD] team code acquired from frame: {_tc} (src={_tcsrc})')
                if _tc or _uids:
                    # run #15: stamp every server team frame — the reuse
                    # path verifies against this (a dead team answers the
                    # leader's rejoin-by-code with silence: runs #13/#14
                    # reused phantom teams, local 4/4, zero frames, and
                    # the leader then queued SOLO).
                    ts['last_server_team_frame'] = time.time()
                if _uids:
                    # visibility (run #10): any server team frame carrying
                    # uids — e.g. the response to a member's join-by-code —
                    # is evidence of server-side squad membership.
                    print_info(f'[SQUAD] team frame uids={list(_uids)} code={_tc or "-"} (src={_tcsrc}) frame={hex_data[:40]}')
                for _u in _uids:
                    await _team_member_join(_u, ts=ts, confirmed=True)
                if _tc or _uids:
                    break
        except Exception:
            pass
        # Direct content pass for the official formation sequence — runs
        # BEFORE candidate scanning so a small cmd32 frame (len26) can never
        # be skipped when candidate decoding comes up empty.
        try:
            _cont0 = bytes.fromhex(hex_data[10:]) if len(hex_data) > 10 else b''
            _cd0 = decode_protobuf_dict_safe(_cont0) if _cont0 else None
            if isinstance(_cd0, dict) and _cd0:
                _cv0 = _cd0.get('4')
                if isinstance(_cv0, dict):
                    _cv0 = _cv0.get('data')
                if _cv0 == 32:
                    _d0 = _cd0.get('5')
                    if isinstance(_d0, dict):
                        _d0 = _d0.get('data')
                    if isinstance(_d0, (bytes, bytearray)):
                        _d0 = decode_protobuf_dict_safe(bytes(_d0)) or {}
                    _t0 = _d0.get('1') if isinstance(_d0, dict) else None
                    if isinstance(_t0, dict):
                        _t0 = _t0.get('data')
                    _t0 = str(_t0).strip() if _t0 is not None else ''
                    _f10v = _cd0.get('1')
                    if isinstance(_f10v, dict):
                        _f10v = _f10v.get('data')
                    if (_t0 and _t0.isdigit() and len(_t0) >= 5
                            and _t0 != str(_f10v or '')):
                        async with ts['lock']:
                            _prev0 = ts.get('team_code')
                            ts['team_code'] = _t0
                            ts['team_code_ready'] = True
                        if _prev0 != _t0:
                            print_info(f'[SQUAD] team code from cmd32: {_t0}')
        except Exception as _ed0:
            print_warning(f'[SQUAD] cmd32 direct decode: {_ed0}')
        candidates = []
        for off in [10, 8, 6, 12, 14, 4, 16, 0, 20, 2]:
            if off >= len(hex_data) or len(hex_data) - off < 4:
                continue
            try:
                inner = bytes.fromhex(hex_data[off:])
            except Exception:
                continue
            alt = _decode_proto_manual(inner)
            if alt and len(alt) >= 2:
                candidates.append((off, 'manual', {str(k): {'data': v} for k, v in alt.items()}))
                break
            dec = decode_protobuf_dict_safe(inner)
            if dec and isinstance(dec, dict) and (len(dec) > 0):
                candidates.append((off, 'parser', dec))
                if len(dec) >= 2:
                    break
        if not candidates:
            return False
        candidates.sort(key=lambda x: len(x[2]) if isinstance(x[2], dict) else 0, reverse=True)
        best_off, decoder, dec = candidates[0]
        if DEBUG_TEAM_PACKETS:
            print_info(f'[TEAM-IN {uid_str}] decoded@{best_off}/{decoder} fields={list(dec.keys())[:20]}')

        def _unwrap(d, keys):
            if not isinstance(d, dict):
                return None
            for k in keys:
                v = d.get(k) if k in d else d.get(str(k))
                if isinstance(v, dict) and 'data' in v:
                    return v['data']
                if isinstance(v, dict):
                    return v
            return None
        target_dict = None
        for kp in [['5'], ['4'], ['6'], ['2'], ['1']]:
            u = _unwrap(dec, kp)
            if isinstance(u, dict) and len(u) >= 3:
                target_dict = u
                if DEBUG_TEAM_PACKETS:
                    print_info(f'[TEAM-IN {uid_str}] nested@{kp[0]}')
                break
        if target_dict is None:
            target_dict = dec

        def _g(d, k):
            if not isinstance(d, dict):
                return None
            v = d.get(k) if k in d else d.get(str(k))
            if isinstance(v, dict) and 'data' in v:
                return v['data']
            if isinstance(v, dict):
                for kk in ['1', '2', '3', '4', '5', '6', '7', '8']:
                    vv = v.get(kk) if kk in v else v.get(int(kk))
                    if isinstance(vv, dict) and 'data' in vv:
                        return vv['data']
            return v
        # ── Official squad-formation sequence (ref skilluse.py1860-1899 /
        # br_engine.py4340-4362): on cmd1 (create reply) the CREATING side
        # sends op31(gid=f5.1) exactly once; cmd32 carries the joinable team
        # code (f1) and is AUTHORITATIVE over the f11 room-display value —
        # joining with the f11 value alone returns
        # ErrCode_GROUPSECRETCODENOTMATCH (len15 {3:50}) live 2026-12-13.
        try:
            _cmdv = _g(dec, '4')
            if _cmdv == 32:
                _d5 = _g(dec, '5')
                # _g() unwraps {'type','data'} to raw nested bytes — decode
                # the nested message to reach f5.1 = the joinable code
                # (live frame: 0a0732363432383432 -> {"1": "2642842"}).
                if isinstance(_d5, (bytes, bytearray)):
                    try:
                        _d5 = decode_protobuf_dict_safe(bytes(_d5)) or {}
                    except Exception:
                        _d5 = {}
                _t32 = _d5.get('1') if isinstance(_d5, dict) else None
                if isinstance(_t32, dict):
                    _t32 = _t32.get('data')
                _t32 = str(_t32).strip() if _t32 is not None else ''
                # sanity: never accept the owner uid standing in f1 (root)
                if (not _t32 or not _t32.isdigit() or len(_t32) < 5
                        or _t32 == str(_g(dec, '1') or '')):
                    _t32 = ''
                if not _t32:
                    _t32 = str(dec.get('1') or '').strip()
                    if _t32 == str(_g(dec, '1') or ''):
                        _t32 = ''
                if _t32 and _t32.isdigit() and len(_t32) >= 5:
                    async with ts['lock']:
                        ts['team_code'] = _t32
                        ts['team_code_ready'] = True
                    print_info(f'[SQUAD] team code from cmd32: {_t32}')
            elif _cmdv == 1:
                async with ts['lock']:
                    _do31 = (ts.get('leader_uid') == uid_str) and not ts.get('op31_sent')
                if _do31:
                    _gid31 = None
                    _d51 = _g(dec, '5')
                    if isinstance(_d51, dict):
                        _gid31 = _d51.get('1')
                    if isinstance(_gid31, dict):
                        _gid31 = _gid31.get('data')
                    try:
                        _gid31 = int(_gid31)
                    except Exception:
                        _gid31 = int(str(uid_str))
                    _reg31 = str((current_account_data or {}).get('region') or 'BD').upper()
                    _p31 = create_packet(
                        create_proto({1: 31, 2: {1: _gid31}}).hex(),
                        _sq_prefix('05', _reg31),
                        current_key, current_iv)
                    if writer and not writer.is_closing():
                        writer.write(_p31)
                        await writer.drain()
                        async with ts['lock']:
                            ts['op31_sent'] = True
                        print_info(f'[SQUAD] op31 sent (gid={_gid31}) — official post-create step')
        except Exception as _e31:
            if DEBUG_TEAM_PACKETS:
                print_warning(f'[SQUAD] op31/cmd32: {_e31}')
        async with ts['members_lock']:
            confirmed_in_team = uid_str in ts.get('confirmed_members', set())

        def _is_valid_group_id(val):
            if not isinstance(val, str):
                return False
            s = val.strip()
            if not 16 <= len(s) <= 48:
                return False
            if s.startswith(('a_', 'http', 'OB', 'IDC', 'com.')):
                return False
            return True
        group_id = None
        for k in list(target_dict.keys()):
            c = _g(target_dict, k)
            if _is_valid_group_id(c):
                group_id = c
                if DEBUG_TEAM_PACKETS or not confirmed_in_team:
                    print_success(f'[TEAM-IN {uid_str}]  group_id@f{k}: {c[:24]}...')
                break
        if not group_id:
            for k in list(dec.keys()):
                c = _g(dec, k)
                if _is_valid_group_id(c):
                    group_id = c
                    if DEBUG_TEAM_PACKETS or not confirmed_in_team:
                        print_success(f'[TEAM-IN {uid_str}] group_id@root.f{k}: {c[:24]}...')
                    break
        if group_id:
            # persist for invite-free self-accept: members can fire the
            # NA-proven accept packet with leader+group_id even when the
            # server stops pushing invite frames.
            async with ts['lock']:
                _had_gid = not ts.get('group_id')
                if _had_gid:
                    ts['group_id'] = group_id
            if _had_gid:
                print_info(f'[SQUAD] group_id acquired from frame: {group_id[:24]}')
        all_f = list(target_dict.keys()) + list(dec.keys())
        tc = None
        for k in all_f:
            c = _g(target_dict, k) or _g(dec, k)
            if c and str(c).isdigit() and (len(str(c)) == 7):
                tc = str(c)
                break
        if tc:
            async with ts['lock']:
                prev_tc = ts.get('team_code')
                ts['team_code'] = tc
            if prev_tc != tc or DEBUG_TEAM_PACKETS:
                print_success(f'[TEAM-IN {uid_str}]  Team Code: {tc}')
        own_acc = str(current_account_data.get('account_id')) if current_account_data else None
        async with ts['lock']:
            known_peers = set(ts.get('peers', {}).keys()) | set(ts.get('known_uids', set()))
            ldr_uid = ts.get('leader_uid')
        inviter = None
        candidates_uid = []
        for k in all_f:
            c = _g(target_dict, k) or _g(dec, k)
            cs = str(c) if c is not None else ''
            if cs.isdigit() and 8 <= len(cs) <= 15 and (cs != uid_str) and (cs != own_acc) and (cs != tc):
                candidates_uid.append(cs)
        if ldr_uid and ldr_uid in candidates_uid:
            inviter = ldr_uid
        else:
            for cs in candidates_uid:
                if cs in known_peers:
                    inviter = cs
                    break
        if not inviter and ldr_uid and (ldr_uid != uid_str):
            inviter = ldr_uid
        elif not inviter and candidates_uid:
            inviter = candidates_uid[0]
        is_member = ldr_uid != uid_str
        if inviter and group_id and is_member:
            if confirmed_in_team:
                return True
            cur_ep = int(ts.get('epoch', 0))
            last_map = ts.setdefault('last_accept', {})
            prev_ts = last_map.get((uid_str, cur_ep, group_id), 0.0)
            if time.time() - prev_ts < 2.5:
                return True
            last_map[uid_str, cur_ep, group_id] = time.time()
            print_success(f'[TEAM-IN {uid_str}]  ACCEPT: inviter={inviter} group={group_id[:16]}...')
            accepted = False
            _reg = str(current_account_data.get('region', 'BD')) if isinstance(current_account_data, dict) else 'BD'
            _gv = str(current_account_data.get('client_version', '1.132.21')) if isinstance(current_account_data, dict) else '1.132.21'
            for attempt in range(3):
                try:
                    acc = accept_team_invite(int(inviter), group_id, current_key, current_iv, region=_reg, game_version=_gv)
                    if writer and (not writer.is_closing()):
                        writer.write(acc)
                        await writer.drain()
                        try:
                            own_id = current_account_data.get('account_id', uid_str) if isinstance(current_account_data, dict) else uid_str
                            rdy = ready_for_game(int(own_id), current_key, current_iv, region=_reg)
                            writer.write(rdy)
                            await writer.drain()
                        except Exception:
                            pass
                        print_success(f'[SQUAD] {uid_str} accepted invite')
                        accepted = True
                        break
                except Exception as e:
                    print_warning(f'[SQUAD] {uid_str} accept err #{attempt + 1}: {e}')
                await asyncio.sleep(0.1)
            if accepted:
                await _team_member_join(uid_str, ts=ts, confirmed=False)
            return True
        return False
    except Exception as e:
        print_warning(f'[TEAM-IN {uid_str}] error: {e}')
        return False

async def _close_writer_fast(writer):
    if not writer:
        return
    try:
        writer.close()
        await asyncio.wait_for(writer.wait_closed(), timeout=0.35)
    except Exception:
        pass


def apply_squad_mode_resync(ts, current_mode, uid=None):
    """Re-read the squad-wide mode (ts['mode_active']) into a worker-local
    mode binding.

    request_mode_switch() queues ts['mode_pending'], but that flag is
    consumed by the FIRST worker to start a new match cycle — every other
    worker (and any worker whose gateway session restarts later, e.g. the
    session-refresh path) keeps its stale local mode. Observed live
    2026-12-13: BR_RANKED queued for squad hz1, one member applied it, the
    leader's restarted session still queueed Normal Clash Squad (mode=15)
    against a dead queue. Every mode-consuming scope (coordinator,
    member trigger, match-found path) must re-sync from ts before using
    its local _mode/_mode_id/_match_mode/_cs_flag.

    Returns (mode, changed). Side effect: when changed and uid is given,
    that uid's launch profile is updated so later sessions spawn with the
    squad mode too.
    """
    am = str(ts.get('mode_active') or '').upper()
    cur = str(current_mode or '').upper()
    if am and am in MATCH_MODES and am != cur:
        try:
            if uid:
                set_account_launch_profile(
                    uid, mode=am,
                    player_env=get_account_launch_profile(uid).get(
                        'env', DEFAULT_ENV))
        except Exception:
            pass
        return am, True
    return (cur if cur in MATCH_MODES else DEFAULT_MODE), False


async def functional_battle_royale(addrs, starter_packet, account_region, client_version, key, iv, account_id='', account_data=None, account_level=2, max_reconnects=10, group_id=None, mode=None, player_env=None):
    account_region = 'SG'  # SG-only policy: gateway wire is always Singapore
    ts = _get_team_state(group_id)
    _mode = str(mode or get_account_launch_profile(account_id).get('mode') or DEFAULT_MODE).upper()
    if _mode not in MATCH_MODES:
        _mode = DEFAULT_MODE
    _mode_id, _match_mode, _cs_flag = mode_ids(_mode)
    print_info(f'[MODE] {account_id} -> {MATCH_MODES[_mode]["label"]} (mode={_mode_id} match_mode={_match_mode} cs={_cs_flag}) env={player_env or get_account_launch_profile(account_id).get("env")}')
    reconnects = 0
    if not addrs or ':' not in str(addrs):
        addrs = '202.181.78.200:39698'
    ip, port = addrs.split(':')
    play_matches: List[asyncio.Task] = []
    no_response_count = 0
    search_attempts = 0
    last_start_time = 0.0
    uid_str = str(account_id)
    current_level = int(account_level or 2)
    consecutive_parse_failures = 0
    current_token = starter_packet
    current_key = key
    current_iv = iv
    current_account_data = account_data
    reconnect_count_total = 0
    region_index = 0
    current_search_region = str(account_region or 'SG').upper()
    _writer_ref = {'w': None}
    _team_active = {'flag': True}
    _search_started_at = {'t': None}
    session_loaded_at = time.time()
    instant_drops = 0
    conn_opened_at = 0.0
    _tcp_pkt_cache = None
    _tcp_pkt_bytes = bytes.fromhex(current_token) if current_token else b''

    _last_pm_refresh = {'t': 0.0}

    async def trigger_post_match_refresh():
        try:
            # CS: the squad team survives the cmd4 close server-side —
            # arm the reuse flag so the next Forming pass skips the
            # invite re-form (see the _reuse_team block in _team_coordinator).
            if _cs_flag:
                async with ts['lock']:
                    if ts.get('persist_team_code'):
                        ts['squad_team_alive'] = True
                        _reuse_state_save(ts)
            now_r = time.time()
            if now_r - _last_pm_refresh['t'] < 15.0:
                return
            _last_pm_refresh['t'] = now_r
            await asyncio.sleep(4.0)
            cd = bot_state.account_credentials.get(uid_str)
            if cd:
                await refresh_account_profile(cd)
            cb = getattr(bot_state, 'on_match_complete_cb', None)
            if cb:
                try:
                    await cb(uid_str)
                except Exception:
                    pass
        except Exception:
            pass

    async def _team_coordinator(my_epoch: int):
        nonlocal _mode, _mode_id, _match_mode, _cs_flag
        _m2, _ch = apply_squad_mode_resync(ts, _mode, uid_str)
        if _ch:
            _mode = _m2
            _mode_id, _match_mode, _cs_flag = mode_ids(_mode)
            print_success(f'[MODE] {uid_str} re-synced squad mode -> '
                          f'{MATCH_MODES[_mode]["label"]} (mode={_mode_id} '
                          f'match_mode={_match_mode} cs={_cs_flag})')
        try:
            wait_log_at = time.time()
            while _team_active['flag']:
                if bot_state.is_paused(uid_str) or ts.get('epoch') != my_epoch:
                    return
                async with ts['lock']:
                    n = len(ts['peers'])
                    is_leader = ts['leader_uid'] == uid_str
                if is_leader and n >= TEAM_BOTS:
                    await asyncio.sleep(0.1)
                    async with ts['lock']:
                        n = len(ts['peers'])
                        is_leader = ts['leader_uid'] == uid_str
                    if is_leader and n >= TEAM_BOTS:
                        # diagnostic only — run #8 proved gating the
                        # PRE-formation wait on member_count deadlocks
                        # (members join only AFTER Forming team).
                        _mc = await _team_member_count(ts=ts)
                        print_info(f'[SQUAD] squad online — pre-formation member_count={_mc}/{TEAM_SIZE} ts={id(ts)}')
                        break
                elif is_leader and time.time() - wait_log_at >= 15.0:
                    print_info(f'[SQUAD] Waiting for full squad ({n}/{TEAM_BOTS} online) before creating team...')
                    wait_log_at = time.time()
                await asyncio.sleep(0.05 if is_leader else 0.1)
            if not _team_active['flag'] or ts.get('epoch') != my_epoch:
                return
            hold_logged = False
            # Squad busy-gate: ONE match cycle at a time. The old guard
            # was `while MAX_CONCURRENT_MATCHES > 0` — with MAX=0 (the
            # production value) the hold NEVER ran, so the coordinator
            # re-formed and re-searched while the squad was already in
            # a match and the server kept assigning new matches every
            # few seconds (field evidence:6 matches /30s,23 live).
            # MAX=0 now means "uncapped concurrency across separate
            # cycles", NOT "ignore live matches while queueing".
            _hold_limit = MAX_CONCURRENT_MATCHES if MAX_CONCURRENT_MATCHES > 0 else 1
            while _team_active['flag'] and (ts.get('epoch') == my_epoch):
                if bot_state.is_paused(uid_str):
                    return
                async with ts['lock']:
                    is_leader = ts['leader_uid'] == uid_str
                if not is_leader:
                    await asyncio.sleep(1.5)
                    continue
                _am = await _get_match_count(uid_str)
                _busy = _am >= _hold_limit
                if not _busy:
                    async with ts['lock']:
                        peer_ids = [p for p in ts['peers'].keys() if p != uid_str]
                    for _p in peer_ids:
                        if await _get_match_count(_p) >= _hold_limit:
                            _busy = True
                            break
                if not _busy:
                    break
                if not hold_logged:
                    print_info(f'[SQUAD] {uid_str} holding — squad match in progress '
                               f'(live={_am}, limit={_hold_limit}); waiting for match end...')
                    hold_logged = True
                await asyncio.sleep(2.0)
            if not _team_active['flag'] or ts.get('epoch') != my_epoch:
                return
            async with ts['lock']:
                n = len(ts['peers'])
                if ts['leader_uid'] != uid_str or n < TEAM_BOTS:
                    return
            # CS squad-team reuse (post-cmd4): a CS team PERSISTS across
            # matches server-side — invite-based re-form is a no-op there
            # (members never receive the invite; field evidence16:52-17:10:
            # cycle #1..#32 twice,0 accepts, fresh re-login did not help).
            # Reuse the intact team instead of creating a new one. The
            # reuse_attempts cap (2) is the escape hatch: if the reused
            # team is actually dead, search times out -> ladder -> full
            # form after two tries.
            _reuse_team = False
            _reuse_n = 0
            if _cs_flag:
                async with ts['lock']:
                    _alive = bool(ts.get('squad_team_alive'))
                    _persist = ts.get('persist_team_code')
                    _reuse_n = int(ts.get('reuse_attempts', 0) or 0)
                if cs_should_reuse_team(_cs_flag, _alive, _persist, _reuse_n):
                    _reuse_team = True
                    async with ts['lock']:
                        ts['team_code'] = _persist
                        # squad_team_alive is NOT consumed here: it means
                        # "server team is intact", which reuse confirms
                        # rather than destroys. Consuming it made the NEXT
                        # search-timeout restart fall through to a fresh
                        # invite re-form (live22:01:53: search timeout ->
                        # Forming team -> invite storm cycles #5..#10).
                        # The reuse_attempts cap + reset-on-MATCH-FOUND
                        # still bounds reuse (two misses -> full form).
                        ts['searching'] = False
                        ts['search_started_at'] = None
                        ts['last_accept'] = {}
                        ts['reuse_attempts'] = _reuse_n + 1
                        _reuse_state_save(ts)
            await asyncio.sleep(TEAM_READY_DELAY)
            if _reuse_team:
                print_success(f'[SQUAD] {uid_str} reusing intact CS squad team '
                              f'(attempt {_reuse_n + 1}/2, skip re-form)')
                async with ts['lock']:
                    _rp = list(ts.get('peers', {}).keys())
                    _leader_rejoin = (ts.get('leader_uid') == uid_str)
                for _p in _rp:
                    await _team_member_join(_p, ts=ts, confirmed=True)
                if _leader_rejoin and _persist:
                    # Physical re-place: a prior invite-storm cycle may
                    # have hopped the LEADER into a fresh empty team
                    # (create succeeds, members never join). Local-only
                    # joins would leave the leader searching outside the
                    # intact team — rejoin it by code; members already
                    # inside are unaffected.
                    try:
                        _rjp = join_team_by_code(_persist, current_key,
                                                 current_iv,
                                                 region=account_region,
                                                 game_version=str(client_version or '1.132.21'))
                        _w = _writer_ref['w']
                        if _w and (not _w.is_closing()):
                            if FRAME_LOG:
                                print_info(f'[FRAME-OUT {uid_str}] rejoin_by_code team={_persist} len={len(_rjp)} hex={_rjp.hex()[:96]}')
                            _w.write(_rjp)
                            await _w.drain()
                            print_info(f'[SQUAD] leader rejoin-by-code sent '
                                       f'(team {_persist})')
                            # A rejoin that is a NO-OP (leader already in
                            # the team) answers with silence — query team
                            # state (op72 team_fresh): the server replies
                            # with the roster frame whenever the account is
                            # inside a team, so a live team verifies even
                            # when the join itself pushes nothing.
                            try:
                                _w.write(team_fresh(int(uid_str),
                                                    current_key,
                                                    current_iv,
                                                    region=account_region))
                                await _w.drain()
                            except Exception:
                                pass
                            # run #15: a dead/poisoned team silently drops
                            # the rejoin — runs #13/#14 reused a phantom
                            # (local 4/4, zero server frames) and the
                            # leader queued SOLO. Require a server team
                            # frame within 3s or fall through to fresh form.
                            _t_reuse = time.time()
                            _srv_deadline = _t_reuse + 3.0
                            _srv_seen = False
                            while time.time() < _srv_deadline:
                                async with ts['lock']:
                                    _srv_seen = float(ts.get('last_server_team_frame') or 0.0) >= _t_reuse
                                if _srv_seen:
                                    break
                                await asyncio.sleep(0.1)
                            if not _srv_seen:
                                # A rejoin that is a NO-OP (leader already in
                                # the team) produces no new frame, yet tearing
                                # the team down then invites the known silent
                                # drop (members still inside a persisted CS
                                # team -> 1/4 forever). Keep the team when
                                # server team frames are still CURRENT; only
                                # a stale/quiet leader view = phantom.
                                async with ts['lock']:
                                    _fs = float(ts.get('last_server_team_frame') or 0.0)
                                if _fs >= _t_reuse - 15.0:
                                    print_info('[SQUAD] rejoin silent (already in team) with current server team frame -> keep reuse team')
                                else:
                                    print_warning(f'[SQUAD] reuse UNVERIFIED — no server team frame after rejoin (dead/poisoned team) -> fresh form')
                                    _reuse_team = False
                    except Exception as _rje:
                        print_warning(f'[SQUAD] leader rejoin-by-code failed: {_rje}')
            else:
                print_info(f'[SQUAD] Forming team ({n}/{TEAM_BOTS} online) · Leader: {uid_str}')
            if not _reuse_team:
                async with ts['lock']:
                    ts['team_code'] = None
                    ts['pk_code'] = None
                    ts['searching'] = False
                    ts['search_started_at'] = None
                    ts['last_accept'] = {}
            own_id_num = None
            if current_account_data:
                own_id_num = current_account_data.get('account_id')
            if not own_id_num:
                try:
                    own_id_num = int(uid_str)
                except Exception:
                    own_id_num = 0
            if not _reuse_team:
                # JXE ref4513-4549: a create that answers with no team
                # code = rejected (051801, account still in a stale team)
                # or timed out — leave any stale server team (op7) and
                # retry; give up only after3 attempts.
                async with ts['lock']:
                    ts['fresh_form_epoch'] = int(ts.get('fresh_form_epoch') or 0) + 1
                _created_ok = False
                for _cr in range(3):
                    if not _team_active['flag'] or ts.get('epoch') != my_epoch:
                        break
                    try:
                        pkt = create_team(current_key, current_iv, region=account_region, game_version=client_version, mode=_mode_id, match_mode=_match_mode)
                        # new room -> the official post-create op31 must fire for
                        # THIS create (ref: sent once per cmd1 reply)
                        async with ts['lock']:
                            ts['op31_sent'] = False
                        if _writer_ref['w'] and (not _writer_ref['w'].is_closing()):
                            if FRAME_LOG:
                                print_info(f'[FRAME-OUT {uid_str}] create_team len={len(pkt)} hex={pkt.hex()[:96]}')
                            _writer_ref['w'].write(pkt)
                            await _writer_ref['w'].drain()
                            await _team_member_reset(keep_leader=False, ts=ts)
                            await _team_member_join(uid_str, ts=ts, confirmed=True)
                    except Exception as e:
                        print_error(f'[SQUAD] create_team error: {e}')
                    # WAIT WINDOW (2026-12-22 field fix): yesterday's working
                    # formations logged Forming -> team code in ~2s (bot-panel
                    # logs20:00:07->09,18:44:18->19). The old1.0s window
                    # expired BEFORE the server's reply landed, so every
                    # attempt "missed", left the team, and re-created — the
                    #1s-race churn that starved formation AND produced the
                    # reconnect storms the server wave-bans (flow#12 live).
                    # Give the reply4s to land; leave only if it never does.
                    _cw_deadline = time.time() + 4.0
                    await asyncio.sleep(0.15)
                    while time.time() < _cw_deadline:
                        if not _team_active['flag'] or ts.get('epoch') != my_epoch:
                            break
                        async with ts['lock']:
                            if ts.get('team_code'):
                                break
                        await asyncio.sleep(0.05)
                    async with ts['lock']:
                        _tc_now = ts.get('team_code')
                    if _tc_now:
                        # a FRESH team was created and confirmed — remember it
                        # as the reusable squad team and reset the escape cap.
                        async with ts['lock']:
                            ts['persist_team_code'] = _tc_now
                            ts['reuse_attempts'] = 0
                        ts['_fail_sweeps'] = 0
                        _created_ok = True
                        break
                    print_warning(f'[SQUAD] create attempt {_cr + 1}/3 got no team code -> leave stale team & retry')
                    async with ts['lock']:
                        ts.pop('team_code', None)
                        ts['team_code_ready'] = False
                    try:
                        if _writer_ref['w'] and (not _writer_ref['w'].is_closing()):
                            _writer_ref['w'].write(leave_team(int(own_id_num or uid_str), current_key, current_iv, region=account_region))
                            await _writer_ref['w'].drain()
                    except Exception:
                        pass
                    await asyncio.sleep(0.25)
                if not _created_ok and _team_active['flag'] and ts.get('epoch') == my_epoch:
                    # all3 creates answered with nothing — rotate to the
                    # next account as leader and rebuild (JXE ref4549).
                    # Backoff: pace the rotations (one sweep =4 leaders),
                    # long cooldown every sweep — NEVER spin creates at
                    # machine-gun pace (that is its own abuse signal and
                    # drowns the server's responses; run #40 hit cycle220).
                    _sweep = int(ts.get('_fail_sweeps') or 0) + 1
                    ts['_fail_sweeps'] = _sweep
                    if _sweep % 4 == 0:
                        print_warning(f'[SQUAD] create-fail sweep {_sweep} -> 60s cooldown')
                        await asyncio.sleep(60.0)
                    else:
                        await asyncio.sleep(6.0)
                    if _team_active['flag'] and ts.get('epoch') == my_epoch:
                        await _trigger_squad_restart(
                            ts, 'create_team failed -> rebuilding team',
                            rotate_leader=True)
            heartbeat_stop = asyncio.Event()
            ready_ev = asyncio.Event()
            ts['ready_event'] = ready_ev

            async def heartbeat_loop():
                while not heartbeat_stop.is_set():
                    try:
                        if _writer_ref['w'] and (not _writer_ref['w'].is_closing()):
                            pkt = team_fresh(int(own_id_num), current_key, current_iv, region=account_region)
                            _writer_ref['w'].write(pkt)
                            await _writer_ref['w'].drain()
                    except Exception:
                        pass
                    try:
                        await asyncio.wait_for(heartbeat_stop.wait(), timeout=TEAM_HEARTBEAT_INTERVAL)
                    except asyncio.TimeoutError:
                        pass
            hb_task = asyncio.create_task(heartbeat_loop())
            invite_start = time.time()
            cycle = 0
            _invite_ops = 0
            _budget_logged = False
            while time.time() - invite_start < TEAM_INVITE_MAX_TIME:
                if not _team_active['flag'] or ts.get('epoch') != my_epoch or bot_state.is_paused(uid_str):
                    break
                if _reuse_team:
                    break
                cnt = await _team_member_count(ts=ts)
                if cnt >= TEAM_SIZE:
                    print_success(f'[SQUAD] Full team ({cnt}/{TEAM_SIZE}) ready!')
                    break
                async with ts['lock']:
                    live_peers = dict(ts['peers'])
                invite_targets = []
                for peer_uid, info in live_peers.items():
                    if peer_uid == uid_str:
                        continue
                    pa = None
                    try:
                        pa = info['data'].get('account_id')
                    except Exception:
                        pass
                    invite_targets.append(int(pa or peer_uid))
                if USER_GAME_UID:
                    invite_targets.append(int(USER_GAME_UID))
                cycle += 1
                sent_any = False
                for tuid in invite_targets:
                    if _invite_ops >= TEAM_INVITE_OPS_BUDGET:
                        break
                    async with ts['members_lock']:
                        joined = str(tuid) in ts.get('confirmed_members', set()) or (str(tuid) in ts['members'] and cycle == 1)
                    if joined:
                        continue
                    try:
                        inv = invite_player_in_team(tuid, current_key, current_iv, region=account_region)
                        if _writer_ref['w'] and (not _writer_ref['w'].is_closing()):
                            if FRAME_LOG:
                                print_info(f'[FRAME-OUT {uid_str}] invite -> {tuid} len={len(inv)} hex={inv.hex()[:80]}')
                            _writer_ref['w'].write(inv)
                            await _writer_ref['w'].drain()
                            sent_any = True
                    except Exception as e:
                        if DEBUG_TEAM_PACKETS:
                            print_warning(f'[SQUAD] invite err: {e}')
                    _invite_ops += 1
                    await asyncio.sleep(0.02)
                if _invite_ops >= TEAM_INVITE_OPS_BUDGET and not sent_any:
                    # budget spent and nothing accepted — stop firing into
                    # a dead path; keep waiting for ready_ev until the
                    # form window ends, then the rebuild backoff applies.
                    if not _budget_logged:
                        _budget_logged = True
                        print_warning(f'[SQUAD] invite budget spent ({TEAM_INVITE_OPS_BUDGET} ops, {cnt}/{TEAM_SIZE} joined) -> holding')
                if sent_any and (cycle == 1 or cycle % 4 == 0):
                    print_info(f'[SQUAD] Sent invites -> {cnt}/{TEAM_SIZE} joined (cycle #{cycle})')
                # Backoff: rounds past the early window slow to2s so a dead
                # invite path cannot hammer the gateway (the minutes-long
                # invite storm preceded a server-side team-op cooldown).
                _iv_wait = TEAM_INVITE_CYCLE_WAIT if cycle <= 20 else 2.0
                try:
                    await asyncio.wait_for(ready_ev.wait(), timeout=_iv_wait)
                except asyncio.TimeoutError:
                    pass
                if heartbeat_stop.is_set():
                    break
            final_cnt = await _team_member_count(ts=ts)
            heartbeat_stop.set()
            try:
                hb_task.cancel()
                await asyncio.gather(hb_task, return_exceptions=True)
            except Exception:
                pass
            if final_cnt < TEAM_SIZE and _team_active['flag'] and ts.get('epoch') == my_epoch:
                # Rebuild backoff: the unthrottled loop (invite storm +
                # full squad relogin every ~31s) is what got the gateway's
                # invite ops silently dropped. Wait out the ladder first,
                # watching for a late accept that completes the squad.
                _ff = int(ts.get('failed_forms', 0) or 0)
                _bf = squad_restart_backoff(_ff)
                print_info(f'[SQUAD] form incomplete ({final_cnt}/{TEAM_SIZE}) -> '
                           f'rebuild in {int(_bf)}s (failed #{_ff + 1})')
                _bf_end = time.time() + _bf
                while time.time() < _bf_end:
                    if not _team_active['flag'] or ts.get('epoch') != my_epoch \
                            or bot_state.is_paused(uid_str):
                        return
                    if await _team_member_count(ts=ts) >= TEAM_SIZE:
                        break
                    await asyncio.sleep(1.0)
                final_cnt = await _team_member_count(ts=ts)
            if final_cnt < TEAM_SIZE:
                if _team_active['flag'] and ts.get('epoch') == my_epoch:
                    ts['failed_forms'] = int(ts.get('failed_forms', 0) or 0) + 1
                    await _trigger_squad_restart(ts, f'Incomplete squad ({final_cnt}/{TEAM_SIZE}) -> auto-rebuilding team')
                return
            ts['failed_forms'] = 0
            await asyncio.sleep(TEAM_FINAL_WAIT)
            search_logged = False
            incomplete_since = None
            last_start_sent_at = 0.0
            while _team_active['flag'] and ts.get('epoch') == my_epoch:
                _m2, _ch = apply_squad_mode_resync(ts, _mode, uid_str)
                if _ch:
                    _mode = _m2
                    _mode_id, _match_mode, _cs_flag = mode_ids(_mode)
                    print_success(f'[MODE] {uid_str} re-synced squad mode -> '
                                  f'{MATCH_MODES[_mode]["label"]} (mode={_mode_id} '
                                  f'match_mode={_match_mode} cs={_cs_flag})')
                try:
                    if bot_state.is_paused(uid_str):
                        break
                    if MAX_CONCURRENT_MATCHES > 0 and await _get_match_count(uid_str) >= MAX_CONCURRENT_MATCHES:
                        _search_started_at['t'] = None
                        search_logged = False
                        last_start_sent_at = 0.0
                        await asyncio.sleep(1.0)
                        continue
                    async with ts['lock']:
                        if ts['leader_uid'] != uid_str:
                            # CS: each member equips Homer (character102000037
                            # + skill5506) for ITSELF before stepping aside for
                            # the leader — the equip+start block below is
                            # leader-only, so without this every non-leader
                            # squad mate queued with the default loadout.
                            if _cs_flag and current_account_data \
                                    and str(current_account_data.get('account_id') or '') not in _HOMER_EQUIPPED:
                                try:
                                    from guest_generator import GarenaClient as _GC
                                    _jwt_m = current_account_data.get('token') or ''
                                    _surl_m = current_account_data.get('server_url') or ''
                                    _rel_m = current_account_data.get('release_version') or 'OB56'
                                    _oid_m = str(current_account_data.get('account_id') or '')
                                    if _jwt_m and _oid_m:
                                        _ok_m = await equip_homer_with_refresh(current_account_data, _jwt_m, _surl_m, _rel_m)
                                        print_info(f'[EQUIP] {_oid_m} Homer equip {"OK" if _ok_m else "FAILED"} (member)')
                                        if _ok_m:
                                            _HOMER_EQUIPPED.add(_oid_m)
                                except Exception as _em:
                                    print_warning(f'[EQUIP] member equip error: {_em}')
                            break
                    _tcnt = await _team_member_count(ts=ts)
                    if _tcnt < TEAM_SIZE:
                        if incomplete_since is None:
                            incomplete_since = time.time()
                        elif time.time() - incomplete_since >= 2.0:
                            await _trigger_squad_restart(ts, f'Member dropped ({_tcnt}/{TEAM_SIZE}) -> auto-rebuilding team')
                            break
                        await asyncio.sleep(0.5)
                        continue
                    incomplete_since = None
                    now_t = time.time()
                    if not ts.get('searching') or now_t - last_start_sent_at >= 12.0:
                        oid = current_account_data.get('account_id', own_id_num) if current_account_data else own_id_num
                        # never (re)queue while this account is already
                        # inside a live match — start_match_team during a
                        # match makes the server assign ANOTHER match
                        if await _get_match_count(int(oid)) > 0:
                            await asyncio.sleep(1.0)
                            continue
                        # OB56 ready handshake (JXE _sync_reready_and_start):
                        # clear ready_members, bump ready_seq so every member
                        # re-sends ready_for_game NOW instead of on its 12s
                        # cadence, then wait (bounded) for all4 to mark —
                        # never hard-block (gate-A lesson).
                        async with ts['members_lock']:
                            ts.setdefault('ready_members', set()).clear()
                        async with ts['lock']:
                            ts['all_ready_event'] = asyncio.Event()
                            ts['ready_seq'] = int(ts.get('ready_seq', 0) or 0) + 1
                        try:
                            rdy = ready_for_game(int(oid), current_key, current_iv, region=account_region)
                            if _writer_ref['w'] and (not _writer_ref['w'].is_closing()):
                                _writer_ref['w'].write(rdy)
                                await _writer_ref['w'].drain()
                                await _team_member_mark_ready(uid_str, ts=ts)
                        except Exception as e:
                            if DEBUG_TEAM_PACKETS:
                                print_warning(f'[SQUAD] ready err: {e}')
                        _arev = ts.get('all_ready_event')
                        if _arev is not None:
                            try:
                                await asyncio.wait_for(_arev.wait(), timeout=1.5)
                            except asyncio.TimeoutError:
                                pass
                            async with ts['members_lock']:
                                _rdy_n = len(ts.get('ready_members', set()))
                            if _rdy_n < TEAM_SIZE:
                                print_info(f'[SQUAD] ready handshake {_rdy_n}/{TEAM_SIZE} after 1.5s — continuing (bounded)')
                        await asyncio.sleep(0.15)
                        if await _team_member_count(ts=ts) < TEAM_SIZE:
                            # Solo-queue fallback: formation has failed a
                            # full leader-rotation sweep (create_team
                            # silently dropped server-side) — play matches
                            # anyway instead of blocking the run forever.
                            # The bounded queue gates below still apply.
                            if int(ts.get('_fail_sweeps') or 0) >= 4:
                                print_warning(f'[SQUAD] formation dead (sweep={ts.get("_fail_sweeps")}) — leader solo-queue fallback')
                            else:
                                continue
                        if _cs_flag and current_account_data and str(oid) not in _HOMER_EQUIPPED:
                            # CS requires the Homer character + active skill
                            # (5506) equipped BEFORE the match entry — grant
                            # newbie roles + select Preset 1 loadout once.
                            try:
                                from guest_generator import GarenaClient as _GC
                                _jwt = current_account_data.get('token') or ''
                                _surl = current_account_data.get('server_url') or ''
                                _rel = current_account_data.get('release_version') or 'OB56'
                                if _jwt:
                                    _ok = await equip_homer_with_refresh(current_account_data, _jwt, _surl, _rel)
                                    print_info(f'[EQUIP] {oid} Homer equip {"OK" if _ok else "FAILED"}')
                                    if _ok:
                                        _HOMER_EQUIPPED.add(str(oid))
                            except Exception as _e:
                                print_warning(f'[EQUIP] {oid} Homer equip error: {_e}')
                        # Pre-queue gate: run #7 queued at 14:50:44 while
                        # members' join-by-code was still in flight
                        # (14:50:44-47) -> server placed the LEADER SOLO.
                        # Here the team already exists (Forming team ran),
                        # so waiting on member_count can't deadlock like the
                        # pre-formation gate did (run #8). Bounded + settle
                        # like the ref (skilluse SETTLE_AFTER_ALL_JOIN=1.5s).
                        _q_w0 = time.time()
                        while True:
                            _q_mc = await _team_member_count(ts=ts)
                            if _q_mc >= TEAM_SIZE:
                                break
                            if time.time() - _q_w0 > 30.0:
                                print_warning(f'[SQUAD] queue gate: members {_q_mc}/{TEAM_SIZE} after30s — queueing anyway')
                                break
                            await asyncio.sleep(0.5)
                        # Server-confirmed membership gate (JXE): a local 4/4
                        # built from invite-frame parses can be fiction — run
                        # #9 queued at local 4/4 and the server placed the
                        # LEADER SOLO. Bounded 10s — queue anyway rather
                        # than deadlock (gate-A lesson).
                        _cf_w0 = time.time()
                        while True:
                            async with ts['members_lock']:
                                _cf_n = len(ts.get('confirmed_members', set()))
                            if _cf_n >= TEAM_SIZE:
                                break
                            if time.time() - _cf_w0 > 10.0:
                                print_warning(f'[SQUAD] confirmed gate: {_cf_n}/{TEAM_SIZE} server-confirmed after 10s — queueing anyway')
                                break
                            await asyncio.sleep(0.5)
                        await asyncio.sleep(1.5)
                        async with ts['members_lock']:
                            _cf_f = len(ts.get('confirmed_members', set()))
                            _rdy_f = len(ts.get('ready_members', set()))
                        print_info(f'[SQUAD] queue gate: members {await _team_member_count(ts=ts)}/{TEAM_SIZE} '
                                   f'confirmed {_cf_f}/{TEAM_SIZE} ready {_rdy_f}/{TEAM_SIZE} ts={id(ts)} — start_match_team')
                        # run #17: op9 restored for CS too — run #16 showed
                        # cmd03-only loses the team's mode (found gm=1 mm=1
                        # instead of15/6): the op9 start is what makes the
                        # server read the team's mode. Run #16's cmd03-only
                        # gate reverted; create field9 fix is the hypothesis.
                        sm = start_match_team(int(oid), current_key, current_iv, region=account_region, mode=_mode_id, match_mode=_match_mode)
                        if _writer_ref['w'] and (not _writer_ref['w'].is_closing()):
                            _writer_ref['w'].write(sm)
                            await _writer_ref['w'].drain()
                            if FRAME_LOG:
                                print_info(f'[FRAME-OUT {uid_str}] start_match_team len={len(sm)} hex={sm.hex()[:160]}')
                            last_start_sent_at = time.time()
                            # run #18: leader cmd03 REMOVED — Dec15's proven
                            # squad flow sent op9 ONLY (start_game_battle_royale
                            # was solo-path-only at br:6426); runs #13-#15
                            # added cmd03 after op9 and still got solo.
                            now_s = asyncio.get_running_loop().time()
                            if _search_started_at['t'] is None:
                                _search_started_at['t'] = now_s
                            async with ts['lock']:
                                ts['searching'] = True
                                if ts.get('search_started_at') is None:
                                    ts['search_started_at'] = now_s
                                if _cs_flag and ts.get('team_code'):
                                    # CS teams persist server-side across
                                    # matches; snapshot the intact team code
                                    # NOW — at search time team_code is the
                                    # real team, while after MATCH FOUND the
                                    # room consensus overwrites it with the
                                    # match code. The post-match reuse path
                                    # (squad_team_alive + persist_team_code)
                                    # depends on this snapshot to re-queue
                                    # without the invite re-form that the
                                    # server silently drops (field evidence:
                                    # cycles with0 accepts).
                                    ts['persist_team_code'] = ts['team_code']
                                    _reuse_state_save(ts)
                            if not search_logged:
                                print_info(f'[SEARCH] Searching {MATCH_MODES.get(_mode, MATCH_MODES[DEFAULT_MODE])["label"]} match ({current_search_region}, 4/4 squad, {int(MATCH_SEARCH_TIMEOUT)}s timeout)...')
                                search_logged = True
                            try:
                                for _puid in list(ts['peers'].keys()):
                                    _pam = await _get_match_count(_puid)
                                    if MAX_CONCURRENT_MATCHES <= 0 or _pam < MAX_CONCURRENT_MATCHES:
                                        bot_state.update_status(_puid, 'SEARCHING', _pam)
                            except Exception:
                                pass
                except Exception as e:
                    if DEBUG_TEAM_PACKETS:
                        print_warning(f'[SQUAD] start err: {e}')
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print_error(f'[SQUAD] coordinator error: {e}')

    async def _member_match_trigger(my_epoch: int):
        nonlocal _mode, _mode_id, _match_mode, _cs_flag
        _m2, _ch = apply_squad_mode_resync(ts, _mode, uid_str)
        if _ch:
            _mode = _m2
            _mode_id, _match_mode, _cs_flag = mode_ids(_mode)
            print_success(f'[MODE] {uid_str} re-synced squad mode -> '
                          f'{MATCH_MODES[_mode]["label"]} (mode={_mode_id} '
                          f'match_mode={_match_mode} cs={_cs_flag})')
        try:
            await asyncio.sleep(TEAM_READY_DELAY + TEAM_MEMBER_START_DELAY)
            while _team_active['flag'] and ts.get('epoch') == my_epoch:
                async with ts['lock']:
                    is_ldr = ts['leader_uid'] == uid_str
                _am = await _get_match_count(uid_str)
                if not is_ldr and (MAX_CONCURRENT_MATCHES <= 0 or _am < MAX_CONCURRENT_MATCHES):
                    break
                await asyncio.sleep(0.2 if is_ldr else 0.3)
            if not _team_active['flag'] or ts.get('epoch') != my_epoch:
                return
            my_id = current_account_data.get('account_id', uid_str) if current_account_data else uid_str
            last_ready_sent_at = 0.0
            last_ready_seq = -1
            # join-by-code state (invite-free squad join, ref skilluse)
            _jc_state = {'t': 0.0, 'n': 0}
            while _team_active['flag'] and ts.get('epoch') == my_epoch:
                _m2, _ch = apply_squad_mode_resync(ts, _mode, uid_str)
                if _ch:
                    _mode = _m2
                    _mode_id, _match_mode, _cs_flag = mode_ids(_mode)
                try:
                    if bot_state.is_paused(uid_str):
                        break
                    async with ts['lock']:
                        if ts['leader_uid'] == uid_str:
                            await asyncio.sleep(0.5)
                            continue
                    # CS: each non-leader member equips Homer (character
                    # 102000037 + skill 5506) for ITSELF — the coordinator's
                    # equip + start_match block is leader-only, so without
                    # this every squad mate queued with the default loadout.
                    if _cs_flag and current_account_data \
                            and str(current_account_data.get('account_id') or '') not in _HOMER_EQUIPPED:
                        try:
                            from guest_generator import GarenaClient as _GC
                            _jwt_m = current_account_data.get('token') or ''
                            _surl_m = current_account_data.get('server_url') or ''
                            _rel_m = current_account_data.get('release_version') or 'OB56'
                            _oid_m = str(current_account_data.get('account_id') or '')
                            if _jwt_m and _oid_m:
                                _ok_m = await equip_homer_with_refresh(current_account_data, _jwt_m, _surl_m, _rel_m)
                                print_info(f'[EQUIP] {_oid_m} Homer equip {"OK" if _ok_m else "FAILED"} (member)')
                                if _ok_m:
                                    _HOMER_EQUIPPED.add(_oid_m)
                        except Exception as _em:
                            print_warning(f'[EQUIP] member equip error: {_em}')
                    if MAX_CONCURRENT_MATCHES > 0 and await _get_match_count(uid_str) >= MAX_CONCURRENT_MATCHES:
                        _search_started_at['t'] = None
                        last_ready_sent_at = 0.0
                        await asyncio.sleep(0.5)
                        continue
                    _tcnt = await _team_member_count(ts=ts)
                    if _tcnt < TEAM_SIZE:
                        last_ready_sent_at = 0.0
                        # Fresh-form escape (JXE ref: members leave stale
                        # server teams before rejoining): once per fresh-
                        # form epoch, leave the old team so the join-by-
                        # code below can actually land instead of being
                        # silently dropped (member still inside a team).
                        try:
                            async with ts['lock']:
                                _ffe = int(ts.get('fresh_form_epoch') or 0)
                            if _ffe > 0 and _ffe != int(_jc_state.get('left_epoch') or -1):
                                if _writer_ref['w'] and not _writer_ref['w'].is_closing():
                                    _writer_ref['w'].write(leave_team(int(uid_str), current_key, current_iv, region=account_region))
                                    await _writer_ref['w'].drain()
                                    _jc_state['left_epoch'] = _ffe
                                    print_info(f'[SQUAD] {uid_str} leave stale team (fresh-form epoch {_ffe}) before join')
                                    await asyncio.sleep(0.4)
                                    continue
                        except Exception:
                            pass
                        # Ref-exact slave join (skilluse.py1942-1946): wait
                        # for cmd32 (team_code_ready), then br_join_team_pkt
                        # x3 at 0.8s spacing. NO accept op — the reference
                        # never sends one, and a blind accept without a
                        # pending invite is rejected live as len34
                        # {4:102,5:{1:71,"Abnormal Data"}} (2026-12-13).
                        try:
                            async with ts['lock']:
                                _ready_j = ts.get('team_code_ready')
                            _tc_j = ts.get('team_code')
                            async with ts['members_lock']:
                                _in_j = uid_str in ts.get('confirmed_members', set()) \
                                    or uid_str in ts.get('members', set())
                            _now_j = time.time()
                            if ((not _in_j) and _ready_j and _tc_j
                                    and (_now_j - _jc_state['t'] >= 6.0)
                                    and _jc_state['n'] < 6
                                    and _writer_ref['w']
                                    and not _writer_ref['w'].is_closing()):
                                for _k in range(3):
                                    _writer_ref['w'].write(join_team_by_code(
                                        _tc_j, current_key, current_iv,
                                        region=account_region,
                                        game_version=str(client_version or '1.132.21')))
                                    await _writer_ref['w'].drain()
                                    if _k < 2:
                                        await asyncio.sleep(0.8)
                                _jc_state['t'] = _now_j
                                _jc_state['n'] += 1
                                print_info(f'[SQUAD] {uid_str} join-by-code x3 '
                                          f'(ref attempt {_jc_state["n"]}/6, '
                                          f'code={_tc_j}, '
                                          f'member_count={_tcnt}/{TEAM_SIZE}, '
                                          f'ts={id(ts)})')
                        except Exception as _ej:
                            print_warning(f'[SQUAD] join-by-code err: {_ej}')
                        # Solo-queue fallback: formation is dead (leader
                        # create sweeps failing) — enroll this account
                        # solo with op9 so it actually PLAYS matches instead
                        # of looping join-by-code forever. The match-count
                        # gate above stops re-queue while a match runs, so
                        # this becomes a self-sustaining play loop.
                        if int(ts.get('_fail_sweeps') or 0) >= 4:
                            # THROTTLE (20:26): the old code re-sent op9
                            # every 5s PER MEMBER — the18:01-20:18 flood
                            # (741 fallback lines) preceded the20:20 squad
                            # ban wave and is the prime behavior suspect.
                            # ts is shared squad-wide: one op9 per 45s for
                            # the whole squad; members stagger naturally.
                            _now_fb = time.time()
                            if _now_fb - float(ts.get('_last_fb_op9') or 0.0) >= 45.0:
                                ts['_last_fb_op9'] = _now_fb
                                try:
                                    _sm_m = start_match_team(int(my_id), current_key, current_iv, region=account_region, mode=_mode_id, match_mode=_match_mode)
                                    if _writer_ref['w'] and not _writer_ref['w'].is_closing():
                                        _writer_ref['w'].write(_sm_m)
                                        await _writer_ref['w'].drain()
                                        print_info(f'[SQUAD] {uid_str} solo-queue fallback (op9, formation dead)')
                                except Exception as _smx:
                                    print_warning(f'[SQUAD] {uid_str} solo-queue err: {_smx}')
                                # bounded wait for a match instead of blind
                                # re-sleep; formation-dead → wait expires and
                                # the next allowed op9 is 45s away anyway.
                                _wdl = _now_fb + 45.0
                                while time.time() < _wdl and int(ts.get('match_count') or 0) < 1:
                                    await asyncio.sleep(5.0)
                            else:
                                await asyncio.sleep(5.0)
                            continue
                        await asyncio.sleep(0.25)
                        continue
                    now_m = time.time()
                    # OB56 ready handshake: re-send the MOMENT the leader
                    # bumps ready_seq (JXE member watcher), not only on the
                    # 12s cadence — the leader's start_match_team follows
                    # within ~1.5s of the bump.
                    _cur_rseq = int(ts.get('ready_seq', 0) or 0)
                    # run #13: members also enroll into matchmaking with the
                    # official cmd03 StartMatch (leader bump = queue start;
                    # refresh while the shared state is searching) — the
                    # solo path uses cmd03 but squad members never sent any
                    # search packet, so the matchmaker never saw them.
                    # pristine -1->0 = genuine first send (no bump yet);
                    # -1->N with N>0 means the leader bumped BEFORE our
                    # first fire — that IS a bump (run #13 missed it and
                    # members never sent cmd03: only one "[BR] search
                    # sent" in the whole log).
                    _is_rseq_bump = (_cur_rseq != last_ready_seq) and not (int(last_ready_seq) < 0 and int(_cur_rseq) == 0)
                    if (not ts.get('searching') and last_ready_sent_at == 0.0) \
                            or now_m - last_ready_sent_at >= 12.0 \
                            or _cur_rseq != last_ready_seq:
                        if _writer_ref['w'] and (not _writer_ref['w'].is_closing()):
                            try:
                                rdy = ready_for_game(int(my_id), current_key, current_iv, region=account_region)
                                _writer_ref['w'].write(rdy)
                                await _writer_ref['w'].drain()
                                _was_first = (last_ready_sent_at == 0.0)
                                last_ready_sent_at = now_m
                                last_ready_seq = _cur_rseq
                                if _was_first or _is_rseq_bump:
                                    print_info(f'[SQUAD] member ready sent uid={my_id} rseq={_cur_rseq} first={_was_first} bump={_is_rseq_bump}')
                                if _is_rseq_bump or ts.get('searching'):
                                    # run #18: members send op9 start themselves
                                    # (SG hypothesis: the matchmaker enrolls
                                    # per-op9-sender — BD auto-attached the
                                    # leader's team, SG never pushed founds to
                                    # members in runs #10-#17). Replaces the
                                    # run #13 cmd03 (refuted: solo anyway).
                                    try:
                                        _sm_m = start_match_team(int(my_id), current_key, current_iv, region=account_region, mode=_mode_id, match_mode=_match_mode)
                                        _writer_ref['w'].write(_sm_m)
                                        await _writer_ref['w'].drain()
                                        print_info(f'[SQUAD] member start sent uid={my_id} mode={_mode_id}/{_match_mode}')
                                    except Exception as _e1:
                                        if DEBUG_TEAM_PACKETS:
                                            print_warning(f'[SQUAD] member search-pkt err: {_e1}')
                                await _team_member_mark_ready(uid_str, ts=ts)
                                if ts.get('searching') and ts.get('search_started_at'):
                                    _search_started_at['t'] = ts.get('search_started_at')
                                try:
                                    bot_state.update_status(uid_str, 'SEARCHING', await _get_match_count(uid_str))
                                except Exception:
                                    pass
                            except Exception as e:
                                if DEBUG_TEAM_PACKETS:
                                    print_warning(f'[SQUAD] member ready err: {e}')
                except Exception:
                    pass
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
    try:
        while True:
            writer = None
            gateway_ping_task = None
            team_coord_task = None
            member_trigger_task = None
            # ---- queued match-mode switch: applied here, i.e. at the start of
            # every new match cycle, so the current match is never disturbed ----
            try:
                _pend = ts.get('mode_pending')
                if _pend and _pend.get('mode') and _pend['mode'] != _mode:
                    _prev_mode = _mode
                    _mode = _pend['mode']
                    _mode_id, _match_mode, _cs_flag = mode_ids(_mode)
                    ts['mode_active'] = _mode
                    ts['mode_applied_at'] = time.time()
                    ts['mode_switches'] = int(ts.get('mode_switches', 0)) + 1
                    ts['mode_pending'] = None
                    set_account_launch_profile(uid_str, mode=_mode,
                                               player_env=get_account_launch_profile(uid_str).get('env', DEFAULT_ENV))
                    print_success(f'[MODE] Squad mode switch applied: {MATCH_MODES[_prev_mode]["label"]} -> '
                                  f'{MATCH_MODES[_mode]["label"]} (uid {uid_str}, mode={_mode_id} match_mode={_match_mode} '
                                  f'cs={_cs_flag}) — takes effect from this match cycle')
                elif not ts.get('mode_active'):
                    ts['mode_active'] = _mode
            except Exception as _me:
                print_warning(f'[MODE] pending switch error: {_me}')
            try:
                if bot_state.is_paused(uid_str):
                    try:
                        bot_state.update_status(uid_str, 'PAUSED', await _get_match_count(uid_str))
                    except Exception:
                        pass
                    await asyncio.sleep(2.0)
                    continue
                if current_account_data:
                    fresh = None
                    lookup_uid = str(current_account_data.get('auth_uid') or current_account_data.get('uid') or '')
                    if lookup_uid:
                        fresh = cache_get(lookup_uid)
                    if not fresh and current_account_data.get('auth_token'):
                        fresh = cache_get(f"tok_{current_account_data['auth_token'][:20]}")
                    if not fresh and current_account_data.get('account_id'):
                        fresh = cache_get(str(current_account_data['account_id']))
                    if fresh:
                        if time.time() - session_loaded_at >= TOKEN_CACHE_TTL:
                            print_warning(f'[FUNC] Session age >{TOKEN_CACHE_TTL}s for {uid_str} -> forcing fresh MajorLogin')
                            try:
                                if current_account_data.get('auth_uid'):
                                    cache_invalidate(str(current_account_data['auth_uid']))
                                if current_account_data.get('auth_token'):
                                    cache_invalidate(f"tok_{current_account_data['auth_token'][:20]}")
                                if current_account_data.get('account_id'):
                                    cache_invalidate(str(current_account_data['account_id']))
                            except Exception:
                                pass
                            raise ConnectionError('Cache expired')
                        current_account_data = fresh
                        if fresh.get('functional_addrs') and ':' in str(fresh['functional_addrs']):
                            ip, port = str(fresh['functional_addrs']).split(':', 1)
                        current_key = fresh['aes_ak']
                        current_iv = fresh['iv_i']
                        _pkt_k = (str(fresh['account_id']), str(fresh['token']), int(fresh['server_time']), bytes(current_key), bytes(current_iv), str(fresh.get('region', account_region)))
                        if _tcp_pkt_cache and _tcp_pkt_cache[0] == _pkt_k:
                            current_token = _tcp_pkt_cache[1]
                            _tcp_pkt_bytes = _tcp_pkt_cache[2]
                        else:
                            current_token = await build_tcp_startup_packet(fresh['account_id'], fresh['token'], fresh['server_time'], current_key, current_iv, region=fresh.get('region', account_region), typ='OnLine')
                            _tcp_pkt_bytes = bytes.fromhex(current_token)
                            _tcp_pkt_cache = (_pkt_k, current_token, _tcp_pkt_bytes)
                        session_loaded_at = time.time()
                        try:
                            lv = int(fresh.get('level', current_level) or current_level)
                            if lv != current_level:
                                current_level = lv
                        except Exception:
                            pass
                    elif not current_token or (reconnect_count_total > 0 and time.time() - session_loaded_at >= TOKEN_CACHE_TTL):
                        print_warning(f'[FUNC] Cache miss/expired {uid_str} -> re-login')
                        try:
                            if current_account_data.get('auth_uid'):
                                cache_invalidate(str(current_account_data['auth_uid']))
                            if current_account_data.get('auth_token'):
                                cache_invalidate(f"tok_{current_account_data['auth_token'][:20]}")
                        except Exception:
                            pass
                        raise ConnectionError('Cache expired')
                try:
                    if uid_str in bot_state.accounts:
                        ll = int(bot_state.accounts[uid_str].get('level', current_level) or current_level)
                        if ll != current_level:
                            print_info(f'[LEVEL] {uid_str}: {current_level} -> {ll}')
                            current_level = ll
                except Exception:
                    pass
                rip = await resolve_host_cloudflare(ip, fallback_tcp=True)
                reader, writer = await asyncio.wait_for(asyncio.open_connection(rip, int(port), family=socket.AF_INET), timeout=8.0)
                conn_opened_at = time.time()
                _writer_ref['w'] = writer
                raw_sock = writer.get_extra_info('socket')
                if raw_sock:
                    optimize_tcp_socket(raw_sock)
                await asyncio.sleep(bypass_hello_delay())
                writer.write(_tcp_pkt_bytes or bytes.fromhex(current_token))
                await writer.drain()
                try:
                    ka = await send_keep_alive(account_region)
                    if ka and (not writer.is_closing()):
                        writer.write(ka)
                        await asyncio.wait_for(writer.drain(), timeout=3)
                except Exception:
                    pass

                async def func_gateway_keepalive():
                    ka_bytes = await send_keep_alive(account_region)
                    while True:
                        await asyncio.sleep(bypass_ka_jitter(3.0))
                        try:
                            if writer and (not writer.is_closing()):
                                writer.write(ka_bytes)
                                await writer.drain()
                        except Exception:
                            break
                gateway_ping_task = asyncio.create_task(func_gateway_keepalive())
                connection_start_time = asyncio.get_running_loop().time()
                last_watchdog_check = connection_start_time
                _search_started_at['t'] = None
                search_attempts = 0
                if account_region:
                    current_search_region = str(account_region).upper()
                elif reconnect_count_total > 0 and reconnect_count_total % REGION_ROTATE_EVERY_N == 0:
                    region_index = (region_index + 1) % len(REGION_ROTATION_LIST)
                    current_search_region = REGION_ROTATION_LIST[region_index]
                    print_warning(f'[REGION ROTATE] {uid_str} -> {current_search_region}')
                else:
                    current_search_region = REGION_ROTATION_LIST[region_index]
                async with ts['lock']:
                    my_epoch = int(ts.get('epoch', 0))
                    ts['peers'][uid_str] = {'writer': writer, 'data': current_account_data, 'key': current_key, 'iv': current_iv}
                    _FUNC_WRITERS[uid_str] = writer   # GS gateway handshake channel
                    ts.setdefault('known_uids', set()).add(uid_str)
                    if len(ts['known_uids']) >= TEAM_BOTS:
                        # Lock the leader once — do NOT re-lock to min on
                        # every reconnect (the flow re-logins the squad
                        # ~every65s, which wiped leader rotations and
                        # pinned creation to the same muted account).
                        if not ts.get('fixed_leader'):
                            ts['fixed_leader'] = min(ts['known_uids'])
                        ts['leader_uid'] = ts['fixed_leader']
                    elif ts.get('fixed_leader'):
                        ts['leader_uid'] = ts['fixed_leader']
                    elif ts['leader_uid'] is None or uid_str < str(ts['leader_uid']):
                        ts['leader_uid'] = uid_str
                print_success(f'[ONLINE] {uid_str} connected (Lv.{current_level} · {current_search_region})')
                if TEAM_MODE:
                    team_coord_task = asyncio.create_task(_team_coordinator(my_epoch))
                    member_trigger_task = asyncio.create_task(_member_match_trigger(my_epoch))
                else:
                    await start_game_battle_royale(current_search_region, client_version, writer, current_key, current_iv)
                    _search_started_at['t'] = asyncio.get_running_loop().time()
                    print_info(f'[SEARCH] Solo {MATCH_MODES.get(_mode, MATCH_MODES[DEFAULT_MODE])["label"]} searching ({current_search_region})...')
                recv_buf = bytearray()

                async def _read_next_frame():
                    while True:
                        if len(recv_buf) >= 5:
                            if recv_buf[1] == 0:
                                flen = int.from_bytes(recv_buf[2:5], 'big')
                                total_len = 5 + flen
                                if 0 < flen <= 65536:
                                    while len(recv_buf) < total_len:
                                        more = await asyncio.wait_for(reader.read(8192), timeout=2.0)
                                        if not more:
                                            raise ConnectionError('closed')
                                        recv_buf.extend(more)
                                    frame = bytes(recv_buf[:total_len])
                                    del recv_buf[:total_len]
                                    return frame
                            frame = bytes(recv_buf)
                            recv_buf.clear()
                            return frame
                        if recv_buf:
                            try:
                                more = await asyncio.wait_for(reader.read(8192), timeout=0.15)
                                if not more:
                                    raise ConnectionError('closed')
                                recv_buf.extend(more)
                                continue
                            except asyncio.TimeoutError:
                                frame = bytes(recv_buf)
                                recv_buf.clear()
                                return frame
                        chunk = await asyncio.wait_for(reader.read(8192), timeout=1.0)
                        if not chunk:
                            raise ConnectionError('closed')
                        recv_buf.extend(chunk)
                while True:
                    if TEAM_MODE and int(ts.get('epoch', 0)) != my_epoch:
                        raise ConnectionError('Squad cycle restart')
                    play_matches[:] = [m for m in play_matches if not m.done()]
                    active = await _get_match_count(uid_str)
                    if bot_state.is_paused(uid_str):
                        try:
                            bot_state.update_status(uid_str, 'PAUSED', active)
                        except Exception:
                            pass
                        await asyncio.sleep(1.0)
                        last_watchdog_check = asyncio.get_running_loop().time()
                        no_response_count = 0
                        continue
                    holding_max = MAX_CONCURRENT_MATCHES > 0 and active >= MAX_CONCURRENT_MATCHES
                    _m2, _ch = apply_squad_mode_resync(ts, _mode, uid_str)
                    if _ch:
                        _mode = _m2
                        _mode_id, _match_mode, _cs_flag = mode_ids(_mode)
                    forming_team = TEAM_MODE and await _team_member_count(ts=ts) < TEAM_SIZE
                    if TEAM_MODE and (not forming_team) and ts.get('searching') and (_search_started_at['t'] is None):
                        _search_started_at['t'] = ts.get('search_started_at') or asyncio.get_running_loop().time()
                    if holding_max:
                        st_label = 'IN_MATCH'
                    elif _search_started_at['t'] is not None or (TEAM_MODE and ts.get('searching') and (not forming_team)):
                        st_label = 'SEARCHING'
                    elif active > 0:
                        st_label = 'IN_MATCH'
                    elif TEAM_MODE and forming_team:
                        st_label = 'IN_TEAM'
                    else:
                        st_label = 'ONLINE'
                    try:
                        bot_state.update_status(uid_str, st_label, active)
                    except Exception:
                        pass
                    now = asyncio.get_running_loop().time()
                    any_peer_holding = False
                    if MAX_CONCURRENT_MATCHES > 0 and TEAM_MODE and (forming_team or _search_started_at['t'] is None) and (not holding_max):
                        try:
                            async with ts['lock']:
                                _pids = list(ts['peers'].keys())
                            for _pid in _pids:
                                if await _get_match_count(_pid) >= MAX_CONCURRENT_MATCHES:
                                    any_peer_holding = True
                                    break
                        except Exception:
                            pass
                    waiting_peers = TEAM_MODE and len(ts['peers']) < TEAM_BOTS
                    if holding_max or any_peer_holding or waiting_peers:
                        connection_start_time = now
                        last_watchdog_check = now
                        no_response_count = 0
                    elif forming_team or _search_started_at['t'] is None:
                        no_response_count = 0
                        if now - connection_start_time >= MATCH_SEARCH_TIMEOUT + 30.0:
                            await _trigger_squad_restart(ts, f'Team wait >{int(MATCH_SEARCH_TIMEOUT + 30)}s -> restarting squad')
                            raise ConnectionError('Team wait restart')
                    elif now - last_watchdog_check >= MATCH_WATCHDOG_CHECK:
                        last_watchdog_check = now
                        search_attempts += 1
                        s_start = ts.get('search_started_at') if TEAM_MODE and ts.get('searching') else _search_started_at['t']
                        sd = now - s_start if s_start is not None else 0.0
                        is_leader_now = not TEAM_MODE or ts.get('leader_uid') == uid_str
                        if sd >= MATCH_SEARCH_TIMEOUT and is_leader_now:
                            print_info(f'[SEARCH] Still searching {int(sd)}s / {int(MATCH_SEARCH_TIMEOUT)}s...')
                        if is_leader_now and (sd >= MATCH_SEARCH_TIMEOUT or search_attempts >= MAX_SEARCH_ATTEMPTS) or (not is_leader_now and sd >= MATCH_SEARCH_TIMEOUT + 15.0):
                            async with ts['lock']:
                                ts['consecutive_search_timeouts'] = int(ts.get('consecutive_search_timeouts', 0)) + 1
                                c_timeouts = ts['consecutive_search_timeouts']
                            if c_timeouts >= 2:
                                print_warning(f'[SEARCH] {c_timeouts}x search timeouts -> refreshing login session for squad')
                                async with ts['lock']:
                                    ts['consecutive_search_timeouts'] = 0
                                    for _pinfo in ts['peers'].values():
                                        _pd = _pinfo.get('data') or {}
                                        for _ck in (_pd.get('auth_uid'), _pd.get('account_id')):
                                            if _ck:
                                                cache_invalidate(str(_ck))
                                if current_account_data:
                                    for _ck in (current_account_data.get('auth_uid'), current_account_data.get('account_id')):
                                        if _ck:
                                            cache_invalidate(str(_ck))
                                await _trigger_squad_restart(ts, f'No match in {int(MATCH_SEARCH_TIMEOUT)}s x{c_timeouts} -> refreshing session')
                                raise ConnectionError('Cache expired')
                            await _trigger_squad_restart(ts, f'No match in {int(MATCH_SEARCH_TIMEOUT)}s -> restarting search')
                            raise ConnectionError('Search timeout 90s - restart')
                    try:
                        data = await _read_next_frame()
                    except asyncio.TimeoutError:
                        if not holding_max and (not forming_team) and (_search_started_at['t'] is not None):
                            no_response_count += 1
                            if TEAM_MODE:
                                if no_response_count > max(30, int(TEAM_IDLE_ITERS_TEAM * 0.3)):
                                    raise ConnectionError('Team idle timeout')
                            elif no_response_count > 36:
                                raise ConnectionError('idle')
                        continue
                    if not data:
                        raise ConnectionError('closed')
                    hex_data = data.hex()
                    pl = len(data)
                    no_response_count = 0
                    if FRAME_LOG:
                        print_info(f'[FRAME-IN {uid_str}] len={pl} hex={hex_data}')
                    if pl == 9 and data[:4] == b'\x0b\x00\x00\x00':
                        _INITFAIL_TS[uid_str] = time.time()
                        _au = str((current_account_data or {}).get('auth_uid') or '')
                        if _au:
                            _INITFAIL_TS[_au] = time.time()
                        print_error(f'[FRAME-IN {uid_str}]0b INITFAIL '
                                    f'{{2:11,4:11}} (OB56 §30 cannot-identify: '
                                    f'bad st/aes in record) -> stop, no reconnect cycles')
                    # run#21 SG found-push fallback — evaluated on EVERY
                    # frame (heartbeats included). The match room already
                    # contains every squad member (found-frame f18×4 = all4
                    # uids+names), but the gateway delivers the found push
                    # ONLY to the leader's connection (runs #10-#22: members
                    # get6-12B heartbeats; Dec15-BD pushed all4 with the
                    # same packets). After a5s grace (an own push still
                    # wins — it would arrive as0300/≥150 and skip this
                    # branch), synthesize the leader's published room as a
                    # local found-frame and let the EXACT same0300 pipeline
                    # (parse → consensus → CS-JOIN → play_game → pb8006)
                    # process it. Latch = one adoption per team epoch.
                    if ((pl < 150 or not hex_data.startswith('0300'))
                            and TEAM_MODE and SQUAD_ROOM_CONSENSUS
                            and str(ts.get('leader_uid') or '') != str(uid_str)
                            and _ADOPTED_ROOM.get(uid_str) != int(ts.get('epoch', 0))):
                        async with ts['lock']:
                            _cand2 = (ts.get('match_rooms') or {}).get(str(ts.get('leader_uid') or ''))
                        _age2 = time.time() - float((_cand2 or {}).get('at') or 0)
                        # window15s: default4s freshness < the5s own-push
                        # grace made the pair unsatisfiable (run#21 never
                        # fired); latest leader publish still wins.
                        if _leader_room_fresh(_cand2, window=15.0) and _age2 >= 5.0:
                            _code = str(_cand2.get('match_code') or '')
                            _payload = {
                                # own account id — NOT the leader's (the
                                # room's f18 entry for THIS member uses it)
                                '1': str(account_id or uid_str),
                                '42': _code,
                                '5': {
                                    '1': int(_cand2.get('block_val') or 0),
                                    '2': str(_cand2.get('server_ip_port') or ''),
                                    '3': str(_cand2.get('udp_key') or ''),
                                    '4': str(_cand2.get('token') or ''),
                                    '6': int(_cand2.get('cs_map') or 1),
                                    '7': int(_cand2.get('cs_gm') or 15),
                                    '8': int(_cand2.get('cs_mm') or 6),
                                    '42': _code,
                                },
                                # pad so pl≥150 (the found-branch threshold)
                                '9': 'x' * 160,
                            }
                            _cand_hex = '0300000000' + create_proto(_payload).hex()
                            if len(_cand_hex) // 2 < 150:
                                continue  # retry next frame, latch unset
                            _ADOPTED_ROOM[uid_str] = int(ts.get('epoch', 0))
                            hex_data = _cand_hex
                            pl = len(hex_data) // 2
                            print_success(f'[SQUAD] {uid_str} ADOPTS leader room {_code} '
                                          f'(no own push; +{_age2:.1f}s) -> local found-frame '
                                          f'gm={_payload["5"]["7"]} mm={_payload["5"]["8"]}')
                    if DEBUG_TEAM_PACKETS and (not hex_data.startswith('0300')) and (not hex_data.startswith('0600')):
                        print_info(f'[RAW-IN {uid_str}] len={pl} prefix={hex_data[:24]}')
                    if hex_data.startswith('0600') and pl > 20:
                        await _process_social_packet(data, current_account_data, tag='MAIN')
                        continue
                    if hex_data.startswith('05') and pl > 10:
                        await _handle_team_invite(hex_data, pl, uid_str, current_account_data, current_key, current_iv, writer, ts=ts)
                        continue
                    if hex_data.startswith('0300') and 10 < pl < 30:
                        continue
                    if hex_data.startswith('0300') and pl >= 150:
                        print_success(f'[MATCH FOUND] {uid_str} ({current_search_region}) -> connecting UDP...')
                        async with ts['lock']:
                            ts['searching'] = False
                            ts['search_started_at'] = None
                            ts['consecutive_search_timeouts'] = 0
                        _search_started_at['t'] = None
                        for tk in (team_coord_task, member_trigger_task):
                            if tk and (not tk.done()):
                                tk.cancel()
                        team_coord_task = None
                        member_trigger_task = None
                        _team_active['flag'] = False
                        try:
                            res = {}
                            try:
                                res = decode_protobuf_dict_safe(hex_data[10:])
                            except Exception:
                                res = {}
                            if not isinstance(res, dict) or ('5' not in res and '42' not in res):
                                for _moff in (10, 8, 6, 12, 4, 0):
                                    if _moff >= len(hex_data):
                                        continue
                                    try:
                                        _cand = decode_protobuf_dict_safe(hex_data[_moff:])
                                        if not (isinstance(_cand, dict) and ('5' in _cand or '42' in _cand)):
                                            _cand = _recursive_dict(Parser().parse(hex_data[_moff:]))
                                        if isinstance(_cand, dict) and ('5' in _cand or '42' in _cand):
                                            res = _cand
                                            break
                                    except Exception:
                                        pass
                            if CS_FRAME_DIAG:
                                try:
                                    print_info(f'[CS-ROOM] {uid_str} found-frame={json.dumps(res, default=str)[:1800]}')
                                except Exception:
                                    print_info(f'[CS-ROOM] {uid_str} found-frame keys={list(res)}')
                            token = udp_key = match_code = server_ip_port = None
                            match_account_id = block_val = None
                            cs_gm = cs_mm = cs_map = None
                            if '42' in res and 'data' in res['42']:
                                match_code = res['42']['data']
                            if '5' in res and 'data' in res['5']:
                                r5 = res['5']['data']
                                server_ip_port = r5.get('2', {}).get('data')
                                udp_key = r5.get('3', {}).get('data')
                                token = r5.get('4', {}).get('data')
                                cs_map = r5.get('6', {}).get('data')
                                cs_gm = r5.get('7', {}).get('data')
                                cs_mm = r5.get('8', {}).get('data')
                                if '42' in r5:
                                    match_code = r5['42']['data']
                            if '1' in res and 'data' in res['1']:
                                match_account_id = res['1']['data']
                            if '5' in res and 'data' in res['5']:
                                block_val = res['5']['data'].get('1', {}).get('data')
                            effective = match_account_id or account_id or 'BD_BOT'

                            # ---------- SQUAD ROOM CONSENSUS ----------
                            # Each bot has its own gateway connection, so Garena can answer
                            # with a different room. If the squad joins different rooms, you
                            # see one player in the match and the rest stuck in the team lobby.
                            if TEAM_MODE and SQUAD_ROOM_CONSENSUS and (token and udp_key and match_code and server_ip_port):
                                async with ts['lock']:
                                    rooms = ts.setdefault('match_rooms', {})
                                    my_leader = ts.get('leader_uid') == uid_str
                                    leader_room = rooms.get(str(ts.get('leader_uid')))
                                # leader: publish its room; members: adopt the leader's room
                                if my_leader:
                                    async with ts['lock']:
                                        rooms[uid_str] = {
                                            'match_code': str(match_code), 'udp_key': str(udp_key),
                                            'token': token, 'server_ip_port': str(server_ip_port),
                                            'block_val': block_val, 'at': time.time(),
                                            # run#21: mode/map travel with the
                                            # publish so push-less members can
                                            # build their own CS-JOIN packets
                                            'cs_gm': cs_gm, 'cs_mm': cs_mm,
                                            'cs_map': cs_map,
                                            'account_id': match_account_id,
                                        }
                                        ts['match_rooms'] = rooms
                                else:
                                    # Only a FRESH leader publish (current match)
                                    # may be adopted — see _LEADER_ROOM_FRESH_S.
                                    _waited_room = 0.0
                                    lroom = None
                                    while _waited_room < SQUAD_LEADER_ROOM_WAIT:
                                        async with ts['lock']:
                                            rooms = ts.get('match_rooms', {}) or {}
                                        cand = rooms.get(str(ts.get('leader_uid')))
                                        if _leader_room_fresh(cand):
                                            lroom = cand
                                            break
                                        await asyncio.sleep(0.2)
                                        _waited_room += 0.2
                                    if lroom:
                                        same = (str(lroom.get('match_code')) == str(match_code)
                                                and str(lroom.get('server_ip_port')) == str(server_ip_port))
                                        if same:
                                            async with ts['lock']:
                                                ts['room_shared'] = int(ts.get('room_shared', 0)) + 1
                                            print_success(f'[SQUAD] {uid_str} joins leader room {match_code} (same as leader)')
                                        else:
                                            print_warning(
                                                f'[SQUAD] ROOM DESYNC: {uid_str} was given room {match_code}@{server_ip_port} '
                                                f'but leader {ts.get("leader_uid")} is in {lroom.get("match_code")}@'
                                                f'{lroom.get("server_ip_port")} -> following the leader '
                                                f'(only the leader\'s token is valid for that room)')
                                            async with ts['lock']:
                                                ts['room_desync'] = int(ts.get('room_desync', 0)) + 1
                                            match_code = lroom['match_code']
                                            udp_key = lroom['udp_key']
                                            server_ip_port = lroom['server_ip_port']
                                            token = lroom['token']
                                            block_val = lroom.get('block_val') or block_val
                                            effective = lroom.get('account_id') or effective
                                    elif SQUAD_SHARE_LEADER_ROOM:
                                        print_warning(f'[SQUAD] {uid_str} got no leader room in '
                                                      f'{SQUAD_LEADER_ROOM_WAIT:.0f}s -> joining own room {match_code}')
                            # run#21 SG found-push fallback: the match room
                            # lists every squad member (found-frame f18×4 =
                            # all4 uids + names), but the gateway delivers
                            # the found push ONLY to the leader's connection
                            # (runs #10-#20: members' FRAME-IN at found time
                            # = heartbeats only; Dec15-BD pushed all4 — same
                            # packets). Adopt the leader's fresh publish
                            # after a 5s grace (an own push still wins) and
                            # join through the exact same connect path — the
                            # ROOM DESYNC branch above already proves the
                            # leader's token is valid for that room. Runs on
                            # every heartbeat frame; the latch prevents
                            # double-connect (locals reset per iteration).
                            if (not (token and udp_key and match_code and server_ip_port)
                                    and TEAM_MODE and SQUAD_ROOM_CONSENSUS
                                    and str(ts.get('leader_uid') or '') != str(uid_str)
                                    and _ADOPTED_ROOM.get(uid_str) != int(ts.get('epoch', 0))):
                                async with ts['lock']:
                                    _cand2 = (ts.get('match_rooms') or {}).get(str(ts.get('leader_uid') or ''))
                                _age2 = time.time() - float((_cand2 or {}).get('at') or 0)
                                # window widened to15s for adoption: the
                                # default4s freshness < the5s own-push grace
                                # made the two conditions unsatisfiable (run#21
                                # never fired). Latest publish still wins.
                                if _leader_room_fresh(_cand2, window=15.0) and _age2 >= 5.0:
                                    match_code = str(_cand2.get('match_code') or '')
                                    udp_key = str(_cand2.get('udp_key') or '')
                                    token = _cand2.get('token')
                                    server_ip_port = str(_cand2.get('server_ip_port') or '')
                                    block_val = _cand2.get('block_val') or block_val
                                    cs_gm = _cand2.get('cs_gm') or cs_gm or 15
                                    cs_mm = _cand2.get('cs_mm') or cs_mm or 6
                                    cs_map = _cand2.get('cs_map') or cs_map or 1
                                    _ADOPTED_ROOM[uid_str] = int(ts.get('epoch', 0))
                                    print_success(f'[SQUAD] {uid_str} ADOPTS leader room {match_code} '
                                                  f'(no own push; leader publish +{_age2:.1f}s, '
                                                  f'gm={cs_gm} mm={cs_mm} map={cs_map})')
                            if token and udp_key and match_code and server_ip_port:
                                try:
                                    async with ts['lock']:
                                        ts['pk_code'] = str(match_code)
                                        ts['team_code'] = str(match_code)
                                    if DEBUG_TEAM_PACKETS:
                                        print_colored(f'[PK] Room={match_code} Server={server_ip_port} Key={udp_key}', Colors.MAGENTA)
                                except Exception:
                                    pass
                                acc_tok = current_account_data.get('access_token', '') if current_account_data else ''
                                if _cs_flag:
                                    mid, mp = (_mode_id, BR_MAP_ID)
                                    tag = 'CS_RANK'
                                    # CS join variant switch (root-cause
                                    # isolation; HAZU_CS_JOIN overrides).
                                    # DEFAULT 'long' = the ONLY live-proven CS
                                    # join (Free-Fire-Glory-Bot
                                    # CS_RANK_LIVE_EVIDENCE.md runs #13/#14/#20:
                                    # framed reference LONG body + found-frame
                                    # gm/mm/map -> cmd130 JOIN_MATCH_FINISHED,
                                    # srv_ack=2, LOBBY->JOINING, own-state).
                                    # 'compact' FAILED live twice (runs #5/#6:
                                    # "Startup delivered; room silent; cmd16
                                    # flood" — the exact signature seen again in
                                    # the NA live test 2026-12-14 20:06), so it
                                    # is no longer the default. br15/br2 remain
                                    # for A/B (both silent in live runs #7+).
                                    _csm = os.environ.get('HAZU_CS_JOIN', 'long')
                                    if _csm == 'compact':
                                        thunder, sharma = await build_cs_match_startup_packets(token, udp_key, match_code, effective, match_id=block_val or 0, client_version=client_version)
                                        print_info(f'[CS-JOIN] {uid_str} variant=compact room={match_code}')
                                    elif _csm.startswith('long'):
                                        _mm = 6 if _csm == 'long6' else (cs_mm or 1)
                                        _gm = cs_gm or 15
                                        _mp = cs_map or 1
                                        _vcode = (REGION_PROFILES.get(account_region or '', REGION_PROFILES.get('DEFAULT', {})).get('client_version_code') or '2019121492')
                                        thunder, sharma = await build_cs_long_join_packets(token, udp_key, match_code, effective, block_val or 0, region=account_region or 'BD', client_version=client_version, client_version_code=_vcode, match_mode=_mm, game_mode=_gm, map_id=_mp, server_ip=str(server_ip_port or ''))
                                        print_info(f'[CS-JOIN] {uid_str} variant={_csm} room={match_code} gm={_gm} mm={_mm} map={_mp} (frame f5.7/f5.8/f5.6: {cs_gm}/{cs_mm}/{cs_map})')
                                    else:
                                        _mid_cs = 15 if _csm == 'br15' else 2
                                        thunder, sharma = await build_match_startup_packets(token, udp_key, match_code, effective, block_val or 0, server_ip=server_ip_port, region=account_region, client_version=client_version, access_token=acc_tok, mode_id=_mid_cs, map_id=BR_MAP_ID)
                                        print_info(f'[CS-JOIN] {uid_str} variant={_csm} room={match_code}')
                                else:
                                    # Assignment comes from the found frame
                                    # (r5): field7 game mode, field6 map,
                                    # field8 match mode (1 classic /2 ranked)
                                    # — mirrors the reference caller
                                    # (real_game_mode/real_map_id/
                                    # real_match_mode). Field8 drives the
                                    # ranked join (type byte +1060 split).
                                    mid, mp = (_mode_id, BR_MAP_ID)
                                    tag = 'BATTLE_ROYALE'
                                    thunder, sharma = await build_match_startup_packets(token, udp_key, match_code, effective, block_val or 0, server_ip=server_ip_port, region=account_region, client_version=client_version, access_token=acc_tok, mode_id=(cs_gm if isinstance(cs_gm, int) and cs_gm else mid), map_id=(cs_map if isinstance(cs_map, int) and cs_map else mp), match_mode_id=cs_mm)
                                match_index = await _inc_match(uid_str)
                                try:
                                    bot_state.increment_match_started()
                                except Exception:
                                    pass
                                try:
                                    async with ts['members_lock']:
                                        _sq_wipe = ({str(m) for m in ts.get('members', set())}
                                                    | {str(m) for m in ts.get('confirmed_members', set())})
                                    if ts.get('leader_uid'):
                                        _sq_wipe.add(str(ts['leader_uid']))
                                except Exception:
                                    _sq_wipe = set()
                                _sq_wipe.add(uid_str)
                                new_match = asyncio.create_task(play_game(server_ip_port, thunder, sharma, udp_key, match_code, effective, current_search_region, client_version, current_key, current_iv, match_index=match_index, on_match_complete=trigger_post_match_refresh, bot_uid=uid_str, cs_mode=bool(_cs_flag), mode_label=_mode, auth_token=token, squad_uids=sorted(_sq_wipe), team_state=ts))
                                # pb8006/dispatch signaling session (wire
                                # spec ffdump_pulled.log) — registers room
                                # presence + delivers the f1{36} roster (the
                                # empty-lobby match_spawn blocker). Non-fatal.
                                try:
                                    _prev_pb = ts.get('_pb_task')
                                    if _prev_pb and not _prev_pb.done():
                                        _prev_pb.cancel()
                                    _room = match_pb.normalize_room(str(match_code))
                                    _pb_stop = asyncio.Event()
                                    def _pb_log(m, lvl='info', _i=print_info, _s=print_success, _w=print_warning):
                                        if lvl == 'success':
                                            _s(m)
                                        elif lvl in ('warning', 'error'):
                                            _w(m)
                                        else:
                                            _i(m)
                                    _pb_task = asyncio.create_task(
                                        match_pb.pb_match_session(
                                            room_full=_room,
                                            uid=str(effective),
                                            dev_uuid=match_pb.uuid_for(str(effective)),
                                            log=_pb_log,
                                            on_roster=lambda _uids, _ts=ts: (
                                                _ts.__setitem__('pb_roster', list(_uids)),
                                                _ts.setdefault('pb_roster_event', asyncio.Event()).set(),
                                                print_success(f'[PB8006] roster stored {list(_uids)}')),
                                            stop=_pb_stop,
                                            label=uid_str,
                                        ))
                                    ts['_pb_task'] = _pb_task
                                    ts['_pb_stop'] = _pb_stop
                                    print_info(f'[PB8006] session started room=…{_room[-24:]}')
                                except Exception as _pbe:
                                    print_warning(f'[PB8006] start error: {_pbe}')
                                register_match_task(uid_str, new_match)
                                if current_account_data and current_account_data.get('auth_uid'):
                                    register_match_task(str(current_account_data['auth_uid']), new_match)
                                play_matches.append(new_match)
                                consecutive_parse_failures = 0
                                active_now = match_index
                                try:
                                    bot_state.update_status(uid_str, 'IN_MATCH', active_now)
                                except Exception:
                                    pass
                                _mcap = f'{active_now}/{MAX_CONCURRENT_MATCHES}' if MAX_CONCURRENT_MATCHES > 0 else f'{active_now} live'
                                print_success(f'[MATCH FOUND] {uid_str} ({current_search_region}) -> {server_ip_port} | Match #{match_index} ({_mcap}) · Instant reconnect')
                                try:
                                    # a real match started on the current
                                    # squad team — clear the reuse escape cap
                                    async with ts['lock']:
                                        ts['reuse_attempts'] = 0
                                except Exception:
                                    pass
                                async with ts['lock']:
                                    ts['peers'].pop(uid_str, None)
                                await _team_member_leave(uid_str, ts=ts)
                                await _close_writer_fast(writer)
                                await asyncio.sleep(NEW_MATCH_DELAY)
                                reconnects = 0
                                reconnect_count_total += 1
                                break
                            else:
                                consecutive_parse_failures += 1
                                print_warning(f'[FUNC] Non-match big pkt #{consecutive_parse_failures}')
                                if consecutive_parse_failures >= MAX_CONSECUTIVE_PARSE_FAILURES:
                                    consecutive_parse_failures = 0
                                await _close_writer_fast(writer)
                                await asyncio.sleep(NON_MATCH_RECONNECT_DELAY)
                                break
                        except Exception as e:
                            print_error(f'[FUNC] Match parse failed: {type(e).__name__}: {e} '
                                        f'(head={hex_data[:24]})')
                            consecutive_parse_failures += 1
                            await _close_writer_fast(writer)
                            await asyncio.sleep(NON_MATCH_RECONNECT_DELAY)
                            break
                    if 30 <= pl <= 40:
                        continue
            except asyncio.CancelledError:
                print_warning(f'[FUNC] Cancelled — cancel {len(play_matches)} UDP')
                for m in play_matches:
                    if not m.done():
                        m.cancel()
                if play_matches:
                    await asyncio.gather(*play_matches, return_exceptions=True)
                play_matches.clear()
                if gateway_ping_task:
                    gateway_ping_task.cancel()
                async with ts['lock']:
                    ts['peers'].pop(uid_str, None)
                    if not ts.get('fixed_leader') and ts['leader_uid'] == uid_str:
                        ts['leader_uid'] = min(ts['peers'].keys()) if ts['peers'] else None
                        if DEBUG_TEAM_PACKETS and ts['leader_uid']:
                            print_info(f"[TEAM] new leader: {ts['leader_uid']}")
                await _team_member_leave(uid_str, ts=ts)
                raise
            except Exception as e:
                if gateway_ping_task:
                    gateway_ping_task.cancel()
                err_s = str(e)
                is_clean_restart = 'restart' in err_s.lower() or 'search timeout' in err_s.lower()
                if not is_clean_restart:
                    print_warning(f'[RECONNECT] {uid_str}: {err_s}')
                play_matches[:] = [m for m in play_matches if not m.done()]
                await _close_writer_fast(writer)
                if 'Cache expired' in err_s:
                    print_warning(f'[LOGIN] Refreshing session for {uid_str}')
                    break
                if time.time() - float(_INITFAIL_TS.get(str(uid_str), 0.0)) < 60.0:
                    #0b INITFAIL already seen this session (OB56 §30): the
                    # server cannot identify this account from our init —
                    # the same bytes will be rejected forever, and each
                    # quick retry is ban fuel (flow#17:3 dead in4s).
                    print_warning(f'[LOGIN] {uid_str}: INITFAIL0b seen -> '
                                  f'ending session, no reconnect cycle')
                    break
                if conn_opened_at and time.time() - conn_opened_at < 4.0 and (not is_clean_restart):
                    instant_drops += 1
                    if instant_drops >= 3:
                        #2026-12-22 run#10: invalidating here forced a REAL
                        # MajorLogin mid-run — with flappy egress that login
                        # split/misgeo'd and the server issued protection-
                        # bypass bans on the whole squad. Cached-token
                        # reconnects never ban (0/6): keep the jwt, let the
                        # outer loop rebuild the session from the record.
                        print_warning(f'[LOGIN] {uid_str} dropped immediately {instant_drops}x -> reconnecting from cached session (NO re-login: mid-run MajorLogin is the ban vector)')
                        break
                elif conn_opened_at and time.time() - conn_opened_at >= 10.0:
                    instant_drops = 0
                if is_clean_restart:
                    reconnects = 0
                    await asyncio.sleep(0.1)
                    continue
                reconnect_count_total += 1
                reconnects += 1
                if reconnects > max_reconnects:
                    reconnects = 0
                    await asyncio.sleep(0.5)
                    continue
                if conn_opened_at and time.time() - conn_opened_at < 4.0:
                    # Short-lived connection: rapid open/close cycles are
                    # what the server wave-bans (flow#17 live). Back off
                    # hard instead of the0.15-0.5s humanish delay.
                    await asyncio.sleep(8.0)
                else:
                    await asyncio.sleep(bypass_human_reconnect_delay(reconnects))
            finally:
                _team_active['flag'] = False
                for tk in (team_coord_task, member_trigger_task):
                    if tk and (not tk.done()):
                        tk.cancel()
                        try:
                            await tk
                        except (asyncio.CancelledError, Exception):
                            pass
                if gateway_ping_task:
                    gateway_ping_task.cancel()
                await _close_writer_fast(writer)
                async with ts['lock']:
                    ts['peers'].pop(uid_str, None)
                    if not ts.get('fixed_leader') and ts['leader_uid'] == uid_str:
                        ts['leader_uid'] = min(ts['peers'].keys()) if ts['peers'] else None
                        if DEBUG_TEAM_PACKETS and ts['leader_uid']:
                            print_info(f"[TEAM] new leader: {ts['leader_uid']}")
                await _team_member_leave(uid_str, ts=ts)
                _team_active['flag'] = True
    except asyncio.CancelledError:
        for m in play_matches:
            if not m.done():
                m.cancel()
        if play_matches:
            await asyncio.gather(*play_matches, return_exceptions=True)
        play_matches.clear()
        raise

async def informational(addrs, starter_packet, key, iv, region='ID', max_reconnects=3):
    region = 'SG'  # SG-only policy
    reconnects = 0
    if not addrs or ':' not in str(addrs):
        return
    ip, port = addrs.split(':')
    if str(port) == '39699':
        return
    while True:
        writer = None
        ping_task = None
        try:
            rip = await resolve_host_cloudflare(ip, fallback_tcp=True)
            reader, writer = await asyncio.wait_for(asyncio.open_connection(rip, int(port), family=socket.AF_INET), timeout=8.0)
            rs = writer.get_extra_info('socket')
            if rs:
                optimize_tcp_socket(rs)
            writer.write(bytes.fromhex(starter_packet))
            await writer.drain()
            reconnects = 0
            try:
                ka = await send_keep_alive(region)
                if ka and (not writer.is_closing()):
                    writer.write(ka)
                    await asyncio.wait_for(writer.drain(), timeout=3)
            except Exception:
                pass

            async def info_ka():
                ka = await send_keep_alive(region)
                while True:
                    await asyncio.sleep(bypass_ka_jitter(8.0))
                    try:
                        if writer and (not writer.is_closing()):
                            writer.write(ka)
                            await writer.drain()
                    except Exception:
                        break
            ping_task = asyncio.create_task(info_ka())
            while True:
                data = await reader.read(8192)
                if not data:
                    raise ConnectionError('closed')
        except asyncio.CancelledError:
            if ping_task:
                ping_task.cancel()
            if writer:
                try:
                    writer.close()
                    await writer.wait_closed()
                except Exception:
                    pass
            raise
        except Exception:
            if ping_task:
                ping_task.cancel()
            if writer:
                try:
                    writer.close()
                    await writer.wait_closed()
                except Exception:
                    pass
            reconnects += 1
            if reconnects > max_reconnects:
                await asyncio.sleep(3)
                reconnects = 0
            else:
                await asyncio.sleep(1)

def _register_credentials(ad):
    try:
        acc_id = str(ad['account_id'])
        bot_state.account_credentials[acc_id] = ad
        if ad.get('auth_uid'):
            bot_state.account_credentials[str(ad['auth_uid'])] = ad
        if ad.get('auth_token'):
            bot_state.account_credentials[f"tok_{ad['auth_token'][:20]}"] = ad
    except Exception:
        pass

async def refresh_account_profile(ad_or_uid):
    try:
        if isinstance(ad_or_uid, str):
            uid = str(ad_or_uid)
            ad = bot_state.account_credentials.get(uid)
        else:
            ad = ad_or_uid
            uid = str(ad.get('account_id')) if ad else '?'
        if not ad:
            return
        url = ad.get('server_url')
        token = ad.get('token')
        rel = ad.get('release_version')
        payload = ad.get('login_payload_data')
        if not (url and token and rel and payload):
            return
        res = await send_getlogin(payload, url, token, rel)
        if not res:
            return
        rp, dd = res

        def _si(v, d):
            try:
                if v is None or v == '':
                    return d
                return int(v)
            except Exception:
                return d
        level = _si(get_proto_field(dd, 6, None), None)
        exp = _si(get_proto_field(dd, 7, None), None)
        likes = _si(get_proto_field(dd, 8, None), None)
        try:
            nick = rp.nickname or get_proto_field(dd, 4, '') or ''
        except Exception:
            nick = ''
        if level is None and exp is None:
            return
        level = level if level is not None else 1
        exp = exp if exp is not None else 0
        likes = likes if likes is not None else 0
        acc_id = str(ad['account_id'])
        old_lv = 0
        old_ex = 0
        try:
            if acc_id in bot_state.accounts:
                old_lv = int(bot_state.accounts[acc_id].get('level', 0) or 0)
                old_ex = int(bot_state.accounts[acc_id].get('exp', 0) or 0)
        except Exception:
            pass
        try:
            bot_state.update_exp(acc_id, exp, level)
        except Exception:
            pass
        if likes > 0 and acc_id in bot_state.accounts:
            bot_state.accounts[acc_id]['likes'] = likes
        if nick and acc_id in bot_state.accounts:
            bot_state.accounts[acc_id]['nickname'] = nick
        _update_cache_profile(ad, level, exp)
        ad['level'] = level
        ad['exp'] = exp
        if likes > 0:
            ad['likes'] = likes
        if nick:
            ad['nickname'] = nick
        pass
    except Exception:
        pass

async def process_account_uid_pass(uid, password, region_hint=None, force_fresh=False):
    global LAST_LOGIN_ERROR
    _ff = force_fresh or (str(uid) in _FORCE_FRESH_UIDS)
    if _ff:
        # EGRESS GATE (2026-12-22 night bans): a fresh chain may only start
        # when ONE verified-SG proxy is available — the entire chain (SSO +
        # NLE + MajorLogin) is then pinned to that single IP (_CHAIN_PIN).
        # Without a proxy the attempt would either fail noisily or split
        # across IPs (protection-bypass verdicts, run#10 live 21:06). When
        # no proxy is alive: skip fresh, KEEP the mark armed (retry later
        # when the hunter finds a window), ride the cached session —
        # "cached-token logins never ban (0/6)" per the guard comment.
        _pin = await _pick_sg_proxy()
        if not _pin:
            # DEFER = ride the cached session for the WHOLE run, and DROP the
            # mark: a later retry-fresh MajorLogin (e.g. after formation-phase
            # drops) would go out AFTER the account already carried direct
            # game traffic -> login-IP/play-IP mismatch -> protection-bypass
            # verdict -> squad cohort wave (flow#11 live 08:46:58: one
            # post-drop majorlogin banned the uid and waved its team-mates).
            # Cached-token logins never ban (0/6). The next flow launch arms
            # its own fresh marks.
            print_warning(f'[LOGIN-GUARD] {uid}: no verified-SG login proxy right now - fresh MajorLogin deferred, using cached session (mark dropped: no mid-run fresh)')
            _FORCE_FRESH_UIDS.discard(str(uid))
            _ff = False  # local only; the mark is gone
        else:
            _chain_set_pin(_pin)
            # Keep the mark ARMED until this attempt SUCCEEDS (the discard
            # happens right before `return ad`). Discarding up-front made any
            # failed fresh chain (NLE guard / proxy error) fall back to the
            # stale record cache on retry — old jwt + old gateway addrs ->
            # the gateway RST loop (run#5 live 14:06). Retries stay spaced by
            # the login backoffs (JXE's own major_login retries=3 likewise).
            cache_invalidate(uid)
    cached = None if _ff else cache_get(uid)
    if cached and cached.get('token') and cached.get('access_token'):
        if DEBUG_TEAM_PACKETS:
            print_success(f'[CACHE] {uid} loaded')
        acc_id = str(cached['account_id'])
        bot_state.register_account(uid=acc_id, nickname=cached.get('nickname', f'Player_{acc_id}'), region='SG', level=cached.get('level', 1), exp=cached.get('exp', 0), likes=cached.get('likes', 0), token=cached.get('token'), auth_uid=str(uid))
        _register_credentials(cached)
        try:
            _LIVE_SESSIONS[str(uid)] = {
                'server_url': cached.get('server_url'),
                'jwt': cached.get('token'),
                'region': 'SG',  # SG-only policy
                'ts': time.time(),
            }
        except Exception:
            pass
        return cached
    print_info(f'[LOGIN] UID {uid}...')
    try:
        region_hint = str(region_hint or 'SG').upper()  # SG-only policy
        lang_hint = REGION_LANG.get(region_hint, 'en')
        vc = await version_config(region_hint)
        if not vc:
            LAST_LOGIN_ERROR = 'version_config failed'
            return None
        rel, cv, su, _gop_1, _app_ver = vc
        tg = await get_access_token(uid, password)
        if tg == 'BANNED':
            return 'BANNED'
        if not tg:
            LAST_LOGIN_ERROR = 'access_token (SSO) failed'
            return None
        oid, at, pf = tg
        dev = get_device_for_account(uid)
        lpd_gl = None
        try:
            ml_payload, gl_payload = await get_payload(at, oid, str(pf), cv, lang_code=lang_hint, region=region_hint, uid_hint=uid)
            lpd = ml_payload
            lpd_gl = gl_payload
        except Exception:
            lpd = await build_majorlogin_payload(oid, at, pf, cv, dev, region=region_hint)
        if not lpd:
            LAST_LOGIN_ERROR = 'majorlogin payload build failed'
            return None
        # SAFEGUARD (ban root-cause, see report): all6 observed
        # "protection bypass" bans happened at a full MajorLogin while the
        # pre-login EventLogger upload (SendBeforeLoginEventLog) failed.
        # The real client uploads it BEFORE MajorLogin — do not repeat a
        # MajorLogin without it. Cached-token logins never ban (0/6).
        # Break-glass override: HAZU_FORCE_LOGIN=1.
        nle_ok = False
        # transient NLE failures (ggblueshark resets happen ~1-in-4 live)
        # must not starve the login: retry3x with a short backoff before
        # withholding — the ban vector is MajorLogin WITHOUT telemetry,
        # not a slow upload.
        for _nle_try in range(3):
            try:
                nle_ok = bool(await asyncio.wait_for(
                    network_log_event(uid, su, at, region=region_hint, force=True),
                    timeout=30.0))
            except Exception:
                nle_ok = False
            if nle_ok:
                break
            if _nle_try < 2:
                await asyncio.sleep(3)
        if (not nle_ok) and (os.environ.get('HAZU_FORCE_LOGIN') != '1'):
            LAST_LOGIN_ERROR = (
                'pre-login telemetry (NLE) failed - MajorLogin withheld to '
                'avoid a protection-bypass ban (set HAZU_FORCE_LOGIN=1 to '
                'override)')
            print_error(f'[LOGIN-GUARD] {uid}: {LAST_LOGIN_ERROR}')
            return None
        mresp = await send_majorlogin(lpd, rel, su, uid=uid)
        # Chain complete (SSO+NLE+MajorLogin all exited the pinned IP):
        # release the pin so between-login telemetry can failover normally.
        _chain_clear_pin()
        if mresp == 'BANNED':
            return 'BANNED'
        if mresp is None:
            LAST_LOGIN_ERROR = LAST_LOGIN_ERROR or 'MajorLogin returned no session'
            return None
        eff_region = 'SG'  # SG-only policy: server/hint regions ignored
        # The JWT lock_region is the server's binding (geo-lock: an LK IP
        # registers IND-locked). The launch region is only a preference —
        # forcing it onto the gateway wire makes the server RST every
        # session (WinError 10054/64, dropped-3x loop, live 2026-12-19).
        _lock = _jwt_lock_region(mresp.token)
        if _lock:
            eff_region = _lock
        eff_srv_url = _normalize_server_url(mresp.url, eff_region)
        # GetLoginData payload must carry the freshly-issued JWT in field
        # 29 (section 33: rebuilt once the JWT is known — proven in the
        # 17:56 creation chain). The pre-login build has no JWT, and
        # clientbp answers 401 "signature is invalid" without it (live
        # 19:44/19:48, all four accounts, both header shapes).
        try:
            from guest_generator import build_login_and_data_payloads as _blp2
            _dev2 = get_device_for_account(str(uid))
            _, lpd_gl = _blp2(
                at, oid, str(pf), cv, lang_hint, region_hint,
                client_ip=(_dev2 or {}).get('client_ip'),
                device_id=(_dev2 or {}).get('unique_device_id'),
                device_profile=_dev2 if isinstance(_dev2, dict) else None,
                jwt_token=mresp.token,
            )
            print_info(f'[GETLOGIN] payload rebuilt with jwt (len={len(lpd_gl)})')
        except Exception as _bre:
            print_warning(f'[GETLOGIN] jwt payload rebuild failed: {_bre!r}'
                          ' (falling back to pre-login payload)')
        gl = await send_getlogin(lpd_gl or lpd, eff_srv_url, mresp.token, rel)
        if gl is None:
            # NON-FATAL (2026-12-1920:12): GetLoginData answers 401
            # "signature is invalid" through payload/header/SV/transport
            # parity (16x since 19:44). It only feeds nickname and
            # level/exp/likes on this path - connect functional/informational
            # addrs come from the credentials dict with hardcoded fallbacks
            # (202.81.106.94/13). Blocking here would forfeit the fresh
            # jwt + login-window equip + BR for a cosmetic profile fetch.
            print_warning(f'[GETLOGIN] non-fatal for uid {uid}: '
                          f'{LAST_LOGIN_ERROR or "no data"} - defaults in use')
            rp, dd = None, None
        else:
            rp, dd = gl
        # MajorLogin field 1 occasionally comes back empty; the JWT claims
        # carry the authoritative account id (a guest-uid session gets the
        # gateway 0b reject frame).
        _fb_id = _jwt_account_id(mresp.token)
        acc_id = str(mresp.account_id or _fb_id or '')
        if not acc_id or acc_id == 'None':
            print_error(f'process_account_uid_pass: empty account_id for {uid} (jwt fallback failed)')
            return None
        level = int(get_proto_field(dd, 6, 1) or 1)
        exp = int(get_proto_field(dd, 7, 0) or 0)
        likes = int(get_proto_field(dd, 8, 0) or 0)
        nick = ((rp.nickname if rp else None)
                or get_proto_field(dd, 4, None)
                or f'Player_{acc_id}')
        region = 'SG'  # SG-only policy
        eff_srv_url = _normalize_server_url(eff_srv_url, region)
        # Login-window Homer equip (2026-12-19 live A/B, three refutations):
        # clientbp answers 401 "signature is invalid" to every jwt-authed
        # POST that opens a NEW connection (fresh GarenaClient session =
        # the flow attempt; any age; any payload), while the creation flow
        # got 200 by posting on the SAME keep-alive session that carried
        # its login chain. send_getlogin just ran on module `client` — post
        # the two equip calls through it, immediately, to ride that pooled
        # connection. Never a new session, never a mid-flow relogin (2/2
        # burst bans today).
        try:
            from guest_generator import GarenaClient as _GCW
            _gcw = _GCW()
            print_info(f'[EQUIP] {acc_id} login-window attempt (conn-ride)')
            _hdrs = headers.copy()
            _hdrs['Authorization'] = f'Bearer {mresp.token}'
            _hdrs['X-GA-SV'] = str(int(time.time()))
            _hdrs['ReleaseVersion'] = WIRE_RELEASE_VERSION
            _base = (eff_srv_url or 'https://clientbp.ppmainecoonghj.com').rstrip('/')
            _p1 = AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(
                pad(create_proto({1: 1}), AES.block_size))
            _p2 = AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(
                pad(create_proto(_gcw.homer_preset_fields()), AES.block_size))
            _r1 = await client.post(f'{_base}/GiveAccountNewbieRoles',
                                    headers=_hdrs, data=_p1)
            await asyncio.sleep(0.4)
            _r2 = await client.post(f'{_base}/SelectPresetLoadout',
                                    headers=_hdrs, data=_p2)
            _ok1 = (_r1.status_code == 200 or
                    (_r1.status_code == 400 and
                     b'BR_INVENTORY_PURCHASE_FAIL' in _r1.content))
            _ok2 = _r2.status_code == 200
            if _ok1 and _ok2:
                _HOMER_EQUIPPED.add(str(acc_id))
                print_info(f'[EQUIP] {acc_id} Homer equip OK (login window)')
            else:
                _b1 = bytes(_r1.content or b'')[:90]
                _b2 = bytes(_r2.content or b'')[:90]
                if _r1.status_code == 401 or _r2.status_code == 401:
                    _EQUIP_401_SEEN.add(str(acc_id))
                print_info(f'[EQUIP] {acc_id} login-window equip http='
                           f'{_r1.status_code}/{_r2.status_code} '
                           f'b1={_b1!r} b2={_b2!r} (non-fatal)')
        except Exception as _ewe:
            print_warning(f'[EQUIP] login-window equip error: {_ewe}')
        bot_state.register_account(uid=acc_id, nickname=nick, region=region, level=level, exp=exp, likes=likes, token=mresp.token, auth_uid=str(uid))
        print_success(f'[OK] {acc_id} | {nick} | Lvl{level} | BATTLE ROYALE')
        ad = {'account_id': mresp.account_id or _fb_id, 'nickname': nick, 'region': region, 'level': level, 'exp': exp, 'likes': likes, 'open_id': oid, 'access_token': at, 'platform': str(pf), 'token': mresp.token, 'server_time': mresp.server_time, 'aes_ak': mresp.aes_ak, 'iv_i': mresp.iv_i, 'functional_addrs': ((rp.functional_addrs if rp else None) or get_proto_field(dd, 14) or '202.181.78.200:39698'), 'informational_addrs': ((rp.informational_addrs if rp else None) or get_proto_field(dd, 32) or '202.81.106.13:39801'), 'release_version': rel, 'client_version': cv, 'server_url': eff_srv_url, 'login_host': str(su), 'login_payload_data': lpd_gl or lpd, 'auth_type': 'guest', 'auth_uid': uid, 'auth_password': password}
        _register_credentials(ad)
        cache_set(uid, ad)
        # register the live session for the data-upload worker + fire an
        # immediate NetworkLogEvent (missing channel = "Disabling data
        # upload" bans; see network_log_event docstring)
        _LIVE_SESSIONS[str(uid)] = {
            'server_url': eff_srv_url,
            'jwt': mresp.token,
            'region': str(region or region_hint or '').upper(),
            'ts': time.time(),
        }
        try:
            asyncio.ensure_future(network_log_event(
                uid, eff_srv_url, mresp.token,
                region=str(region or region_hint or '').upper(), force=True))
        except Exception:
            pass
        if _ff:
            _FORCE_FRESH_UIDS.discard(str(uid))   # fresh chain succeeded -> one-shot complete
        return ad
    except Exception as e:
        print_error(f'process_account_uid_pass: {e}')
        traceback.print_exc()
        return None

async def process_account_token(access_token):
    global LAST_LOGIN_ERROR
    cache_key = f'tok_{access_token[:20]}'
    cached = cache_get(cache_key)
    if cached:
        acc_id = str(cached['account_id'])
        bot_state.register_account(uid=acc_id, nickname=cached.get('nickname', f'Player_{acc_id}'), region='SG', level=cached.get('level', 1), exp=cached.get('exp', 0), likes=cached.get('likes', 0))
        _register_credentials(cached)
        return cached
    print_info('[LOGIN] Token...')
    try:
        vc = await version_config()
        if not vc:
            return None
        rel, cv, su, _gop_1, _app_ver = vc
        import requests
        url = f'https://100067.connect.garena.com/oauth/token/inspect?token={access_token}'
        hdrs = {'User-Agent': 'GarenaMSDK/4.0.19P4(G011A ;Android 9;en;US;)'}
        resp = await asyncio.to_thread(requests.get, url, headers=hdrs, timeout=10)
        d = resp.json()
        if 'error' in d:
            return None
        oid = d.get('open_id')
        pf = d.get('platform', 4)
        if not oid:
            return None
        dev = get_device_for_account(oid)
        lpd, lpd_gl = await get_payload(access_token, oid, str(pf), cv, region='ID', uid_hint=oid)
        if not lpd:
            return None
        # SAFEGUARD (ban RCA, report §9): identical gate to
        # process_account_uid_pass — a fresh MajorLogin must not fire
        # while the pre-login EventLogger upload (NLE) fails. The old
        # code was fire-and-forget AND referenced an undefined `uid`
        # (NameError before any send); both are corrected here.
        # Break-glass override: HAZU_FORCE_LOGIN=1.
        uid = str(oid)
        nle_ok = False
        for _nle_try in range(3):
            try:
                nle_ok = bool(await asyncio.wait_for(
                    network_log_event(uid, su, access_token, force=True),
                    timeout=30.0))
            except Exception:
                nle_ok = False
            if nle_ok:
                break
            if _nle_try < 2:
                await asyncio.sleep(3)
        if (not nle_ok) and (os.environ.get('HAZU_FORCE_LOGIN') != '1'):
            LAST_LOGIN_ERROR = (
                'pre-login telemetry (NLE) failed - MajorLogin withheld to '
                'avoid a protection-bypass ban (set HAZU_FORCE_LOGIN=1 to '
                'override)')
            print_error(f'[LOGIN-GUARD] token-path: {LAST_LOGIN_ERROR}')
            return None
        mresp = await send_majorlogin(lpd, rel, su, uid=uid)
        if mresp == 'BANNED':
            return 'BANNED'
        if mresp is None:
            return None
        gl = await send_getlogin(lpd_gl or lpd, mresp.url, mresp.token, rel)
        if gl is None:
            return None
        rp, dd = gl
        _fb_id = _jwt_account_id(mresp.token)
        acc_id = str(mresp.account_id or _fb_id or '')
        if not acc_id or acc_id == 'None':
            print_error(f'process_account_token: empty account_id (jwt fallback failed)')
            return None
        level = int(get_proto_field(dd, 6, 1) or 1)
        exp = int(get_proto_field(dd, 7, 0) or 0)
        likes = int(get_proto_field(dd, 8, 0) or 0)
        nick = rp.nickname or get_proto_field(dd, 4, f'Player_{acc_id}')
        region = 'SG'  # SG-only policy
        bot_state.register_account(uid=acc_id, nickname=nick, region=region, level=level, exp=exp, likes=likes, token=mresp.token)
        ad = {'account_id': mresp.account_id or _fb_id, 'nickname': nick, 'region': region, 'level': level, 'exp': exp, 'likes': likes, 'open_id': oid, 'access_token': access_token, 'platform': str(pf), 'token': mresp.token, 'server_time': mresp.server_time, 'aes_ak': mresp.aes_ak, 'iv_i': mresp.iv_i, 'functional_addrs': rp.functional_addrs or get_proto_field(dd, 14), 'informational_addrs': rp.informational_addrs or get_proto_field(dd, 32), 'release_version': rel, 'client_version': cv, 'server_url': mresp.url, 'login_payload_data': lpd, 'auth_type': 'token', 'auth_token': access_token}
        _register_credentials(ad)
        cache_set(cache_key, ad)
        return ad
    except Exception as e:
        print_error(f'process_account_token: {e}')
        return None

async def run_account_worker(ad, label, group_id=None, clan_id=None):
    acc_id = str(ad['account_id'])
    info_task = None
    exp_task = None
    ping_task = None
    cap_task = None
    if not ad.get('token'):
        print_warning(f'[CACHE] {label} missing JWT token -> re-login')
        cache_invalidate(str(ad.get('auth_uid') or label))
        return
    try:
        reg = ad.get('region', 'ID')
        ad['server_url'] = _normalize_server_url(ad.get('server_url'), reg)
        tcp_online = await build_tcp_startup_packet(ad['account_id'], ad['token'], ad['server_time'], ad['aes_ak'], ad['iv_i'], region=reg, typ='OnLine')
        tcp_chat = await build_tcp_startup_packet(ad['account_id'], ad['token'], ad['server_time'], ad['aes_ak'], ad['iv_i'], region=reg, typ='ChaT')
        _target_clan = str(clan_id or CLAN_ID or '').strip()
        if (AUTO_JOIN_CLAN or bool(clan_id)) and _target_clan:
            _auid = str(ad.get('auth_uid') or acc_id)
            with _clan_file_lock:
                _done = set()
                if os.path.exists(CLAN_STATE_FILE):
                    try:
                        with open(CLAN_STATE_FILE, 'r', encoding='utf-8') as _cf:
                            _done = set(json.load(_cf))
                    except Exception:
                        _done = set()
            if _auid in _done:
                print_info(f'[CLAN] {_auid} already in clan (saved) - skip')
            else:
                _okj = False
                # Retries span the login-token settle window (the old
                # 1s/15s pair both landed pre-settle -> chronic401 and
                # nobody ever joined the guild).4 attempts /91s total.
                for _ct in range(4):
                    try:
                        await asyncio.sleep((1.0, 15.0, 30.0, 45.0)[_ct])
                        _okj, _errj = await join_clan(ad['token'], _target_clan, region_hint=reg, server_url=ad.get('server_url'))
                        if _okj:
                            break
                        _eu = str(_errj or '').upper()
                        if any(_m in _eu for _m in _CLAN_ALREADY_MARKERS) or 'ALREADY' in _eu:
                            print_info(f'[CLAN] {_auid} already in a clan - done')
                            _okj = True
                            break
                    except Exception as _ce:
                        print_warning(f'[CLAN] {_ce}')
                if _okj:
                    with _clan_file_lock:
                        _done2 = set()
                        if os.path.exists(CLAN_STATE_FILE):
                            try:
                                with open(CLAN_STATE_FILE, 'r', encoding='utf-8') as _cf:
                                    _done2 = set(json.load(_cf))
                            except Exception:
                                _done2 = set()
                        _done2.add(_auid)
                        try:
                            with open(CLAN_STATE_FILE, 'w', encoding='utf-8') as _cf:
                                json.dump(sorted(_done2), _cf)
                        except Exception:
                            pass
        if USER_GAME_UID:

            async def _cap_friend_loop():
                while True:
                    await asyncio.sleep(20)
                    try:
                        _url = f"{ad['server_url'].rstrip('/')}/ConfirmFriendRequest"
                        _pl = bytes.fromhex(encrypt_api(create_proto({'1': int(USER_GAME_UID), '2': int(acc_id)}).hex()))
                        _hd = {'authorization': f"Bearer {ad['token']}", 'host': ad['server_url'].replace('https://', '').split('/')[0], 'x-ga': 'v1 1', 'content-type': 'application/x-www-form-urlencoded', 'accept-encoding': 'deflate, gzip', 'releaseversion': WIRE_RELEASE_VERSION, 'user-agent': 'UnityPlayer/2022.3.47f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)', 'accept': '*/*', 'x-unity-version': '2022.3.47f1'}
                        await client.post(_url, headers=_hd, content=_pl, timeout=8.0)
                    except Exception:
                        pass
            cap_task = asyncio.create_task(_cap_friend_loop())
        info_task = None
        if ad.get('informational_addrs') and ad['informational_addrs'] != ad.get('functional_addrs'):
            try:
                info_task = asyncio.create_task(informational(ad['informational_addrs'], tcp_chat, ad['aes_ak'], ad['iv_i'], region=reg))
            except Exception:
                info_task = None
        if ENABLE_HTTP_PING:
            _phost = str(ad.get('login_host') or PING_URL).rstrip('/')
            _purl = _phost if _phost.endswith('/Ping') else _phost + '/Ping'
            ping_task = asyncio.create_task(ping_worker(acc_id, ad['token'], ad.get('release_version', 'OB56'), region=reg, ping_url=_purl))
            if DEBUG_TEAM_PACKETS:
                print_success(f'[PING] Started {acc_id}')

        async def exp_refresher():
            try:
                f = bot_state.account_credentials.get(acc_id)
                if f:
                    await refresh_account_profile(f)
            except Exception:
                pass
            while True:
                await asyncio.sleep(EXP_REFRESH_INTERVAL + random.uniform(-3.0, 3.0))
                try:
                    f = bot_state.account_credentials.get(acc_id)
                    if f:
                        await refresh_account_profile(f)
                except Exception:
                    pass
        exp_task = asyncio.create_task(exp_refresher())
        # Launch profiles are keyed by auth uid (the caller's uid); acc_id is
        # the game id, which never matches — falling back to defaults made
        # emulator squads log env=mobile here.
        _lp = (_ACCOUNT_LAUNCH_PROFILE.get(str(ad.get('auth_uid') or ''))
               or get_account_launch_profile(acc_id))
        await functional_battle_royale(ad['functional_addrs'], tcp_online, ad.get('region', 'BD'), ad.get('client_version', '1.132.21'), ad['aes_ak'], ad['iv_i'], account_id=acc_id, account_data=ad, account_level=int(ad.get('level', 2) or 2), group_id=group_id, mode=_lp['mode'], player_env=_lp['env'])
    except asyncio.CancelledError:
        raise
    except Exception as e:
        print_error(f'run_account_worker {label}: {e}')
    finally:
        for t in (info_task, exp_task, ping_task, cap_task):
            if t and (not t.done()):
                t.cancel()
        for t in (info_task, exp_task, ping_task, cap_task):
            if t:
                try:
                    await t
                except asyncio.CancelledError:
                    # Child-task cancellation (we cancelled it above) must not kill
                    # this worker; only re-raise if THIS task is being cancelled.
                    cur = asyncio.current_task()
                    if cur is not None and _task_cancelling(cur):
                        raise
                except Exception:
                    pass

def _task_cancelling(cur):
    """Task.cancelling() exists on Python 3.11+; some Windows hosts run
    older interpreters where it raises AttributeError (observed live
    2026-12-19: '_asyncio.Task' object has no attribute 'cancelling')."""
    fn = getattr(cur, "cancelling", None)
    if callable(fn):
        return bool(fn())
    return bool(getattr(cur, "_cancel_requested", False))


async def account_loop_guest(uid, password, region_override=None, clan_override=None, group_id=None,
                          mode=None, player_env=None):
    if mode or player_env:
        set_account_launch_profile(uid, mode=mode or DEFAULT_MODE, player_env=player_env or DEFAULT_ENV)
    _fast_ends = []
    _login_fails = 0
    while True:
        try:
            print_info(f'[LOGIN] Guest {uid}...')
            try:
                bot_state.update_status(str(uid), 'CONNECTING', None)
            except Exception:
                pass
            ad = await process_account_uid_pass(uid, password, region_hint=region_override)
            if ad == 'BANNED':
                # "permanently" was an unverified claim (period semantics
                # unknown — report §27); report only what the server said.
                print_error(f'[BANNED] Account {uid} banned (server verdict) — stopping worker')
                try:
                    bot_state.update_status(str(uid), 'ERROR')
                except Exception:
                    pass
                break
            if not ad:
                _login_fails += 1
                _sl = min(2 + _login_fails * 3, 20)
                print_error(f'Login failed {uid} ({LAST_LOGIN_ERROR or "no-detail"}), retry {_sl}s (fail #{_login_fails})')
                try:
                    bot_state.update_status(str(uid), 'ERROR')
                except Exception:
                    pass
                await asyncio.sleep(_sl)
                continue
            _login_fails = 0
            if region_override and not ad.get('region'):
                # server-reported region wins (an IND-locked account must
                # not be forced onto the launch region — the gateway
                # drops those sessions: WinError 10054/64 loop)
                ad['region'] = region_override
            if ad.get('account_id'):
                bot_state.register_account(uid=str(ad['account_id']), nickname=ad.get('nickname', f"Player_{ad['account_id']}"), region=ad.get('region', 'BD'), level=ad.get('level', 1), exp=ad.get('exp', 0), likes=ad.get('likes', 0), token=ad.get('token'), auth_uid=str(uid))
            await run_account_worker(ad, uid, group_id=group_id, clan_id=clan_override)
            # OB56 §30: a 0b INITFAIL frame means the server cannot identify
            # this account from our init (st/aes mismatch in the record).
            # The same init is rejected forever, and the rapid reconnect
            # cycles are what gets accounts banned (flow#17: 3 dead within
            # 4s of their first 0b). STOP here; repair the record's
            # server_time/aes_ak/iv_i (fresh MajorLogin), then relaunch.
            if time.time() - float(_INITFAIL_TS.get(str(uid), 0.0)) < 60.0:
                print_error(f'Worker {uid}: 0b INITFAIL on last session '
                            f'(OB56 30 cannot-identify) -> stopping worker '
                            f'(no reconnect cycles; repair record server_time/aes_ak/iv_i)')
                _INITFAIL_TS.pop(str(uid), None)
                try:
                    bot_state.update_status(str(uid), 'ERROR')
                except Exception:
                    pass
                break
            # Pathological sessions (e.g. gateway reject loop from a broken
            # registration) end every few seconds; stop instead of spinning.
            # Tightened 2026-12-23: 3 ends/60s (old 5/120 let the ban wave
            # land first — flow#17).
            _fast_ends.append(time.time())
            _fast_ends = [t for t in _fast_ends if time.time() - t < 60.0]
            if len(_fast_ends) >= 3:
                print_error(f'Worker {uid}: {len(_fast_ends)} session ends within 60s -> stopping worker (permanently rejected account?)')
                try:
                    bot_state.update_status(str(uid), 'ERROR')
                except Exception:
                    pass
                break
            print_warning(f'Session end {uid}, reconnect 8s (churn guard)')
            await asyncio.sleep(8.0)
        except asyncio.CancelledError:
            cur = asyncio.current_task()
            if cur is not None and not _task_cancelling(cur):
                # Leaked CancelledError from an awaited child task — NOT an external
                # cancel of this worker. Re-spawn the session instead of dying.
                print_warning(f'Worker {uid}: leaked child CancelledError -> respawning session')
                traceback.print_exc()
                await asyncio.sleep(0.5)
                continue
            print_warning(f'Worker {uid} stopped')
            cancel_matches_for_uid(uid)
            try:
                bot_state.update_status(str(uid), 'OFFLINE', 0)
            except Exception:
                pass
            break
        except Exception as e:
            print_error(f'Error {uid}: {e}, retry 1.5s')
            await asyncio.sleep(1.5)

async def account_loop_token(token):
    label = token[:10]
    while True:
        try:
            ad = await process_account_token(token)
            if not ad:
                print_error('Login token fail, retry 2s')
                await asyncio.sleep(2)
                continue
            acc_id = str(ad['account_id'])
            await run_account_worker(ad, acc_id)
            await asyncio.sleep(0.15)
        except asyncio.CancelledError:
            print_warning(f'Token {label} stopped')
            break
        except Exception as e:
            print_error(f'Token error: {e}, retry 1.5s')
            await asyncio.sleep(1.5)

def load_accounts():
    accounts = []
    if os.path.exists(ACCOUNTS_FILE):
        try:
            with open(ACCOUNTS_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, list):
                    accounts = data
        except Exception as e:
            print_error(f'load: {e}')
    if not accounts and FALLBACK_UID and FALLBACK_PASSWORD:
        accounts.append({'uid': FALLBACK_UID, 'password': FALLBACK_PASSWORD})
    return accounts

async def main():
    global TEAM_BOTS, USER_GAME_UID, CLAN_ID, AUTO_JOIN_CLAN, GEN_NAME_PREFIX
    print_colored('HAZU BOT CONTROL PANEL')
    loop = asyncio.get_running_loop()

    async def _ask(prompt: str) -> str:
        return (await loop.run_in_executor(None, input, prompt)).strip()
    print_info('1) Mere saath khelo   (3 bots + tum - friend request + invite)')
    print_info('2) Normal             (4 bots aapas mein khelenge)')
    _mode = (await _ask('Option chuno (1/2): ')).lower()
    if _mode.startswith('1') or 'mere' in _mode or 'me' == _mode:
        TEAM_BOTS = 3
        USER_GAME_UID = await _ask('Apna game UID do: ')
        if not USER_GAME_UID.isdigit():
            print_warning('UID sahi nahi - normal mode (4 bots)')
            TEAM_BOTS, USER_GAME_UID = (4, '')
        else:
            print_success(f'[MODE] 3 bots + captain {USER_GAME_UID}')
            print_info('[i] 3 bots ko friend request bhejo - wo auto-accept karenge')
    else:
        TEAM_BOTS = 4
        print_success('[MODE] normal - 4 bots')
    _clan = await _ask('Clan UID (khali = skip): ')
    if _clan.isdigit():
        CLAN_ID, AUTO_JOIN_CLAN = (_clan, True)
        print_success(f'[CLAN] clan {_clan} set - sab bots join karenge')
    print_info(f'Match interval: {START_MATCH_INTERVAL}s | Offline: {NEW_MATCH_DELAY}s')
    print_info('Mode: BATTLE ROYALE ONLY')
    print_info(f'GLORY counter resumed: {GLORY_COUNT}')
    _accs = load_accounts()
    if len(_accs) < TEAM_BOTS:
        _need = TEAM_BOTS - len(_accs)
        _pfx = await _ask('Bot naam prefix (khali = HAZU_): ')
        if _pfx:
            GEN_NAME_PREFIX = _pfx if _pfx.endswith('_') else _pfx + '_'
        print_info(f'[GEN] accounts {len(_accs)}/{TEAM_BOTS} - {_need} naye {GEN_NAME_PREFIX}xxxx accounts ban rahe...')
        try:
            _gen = await auto_generate_accounts(_need)
            print_success(f'[GEN] {_gen}/{_need} accounts save hue')
        except Exception as _ge:
            print_warning(f'[GEN] fail: {_ge}')
    _accs = load_accounts()[:TEAM_BOTS]

    async def on_account_added(data):
        if 'token' in data and data['token']:
            t = str(data['token']).strip()
            task = asyncio.create_task(account_loop_token(t))
            bot_state.account_workers[t[:10]] = task
        elif 'uid' in data and 'password' in data:
            u = str(data['uid']).strip()
            p = str(data['password']).strip()
            task = asyncio.create_task(account_loop_guest(u, p))
            bot_state.account_workers[u] = task

    async def on_refresh_account(uid):
        await refresh_account_profile(uid)
    try:
        bot_state.refresh_callbacks['on_account_added'] = on_account_added
        bot_state.refresh_callbacks['on_refresh_account'] = on_refresh_account
    except Exception:
        pass
    if not _accs:
        print_warning(f'No accounts in {ACCOUNTS_FILE}.')
    for acc in _accs:
        if acc.get('token'):
            t = asyncio.create_task(account_loop_token(acc['token']))
            bot_state.account_workers[acc['token'][:10]] = t
        elif acc.get('uid') and acc.get('password'):
            u = str(acc['uid'])
            t = asyncio.create_task(account_loop_guest(u, acc['password']))
            bot_state.account_workers[u] = t
    try:
        while True:
            await asyncio.sleep(1)
    except (KeyboardInterrupt, asyncio.CancelledError):
        print_warning('Shutting down...')
        for t in list(bot_state.account_workers.values()):
            t.cancel()
        await asyncio.gather(*bot_state.account_workers.values(), return_exceptions=True)
        print_success('Closed.')
if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print_warning('stopped')