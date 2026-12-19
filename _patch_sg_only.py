#!/usr/bin/env python3
"""SG-only policy patch (user order 2026-12-19): Singapore is the bot's
ONLY region, permanently. Validates every exact-text count BEFORE writing
(patch-script lesson), applies, then ast-parses each touched file."""
import ast
import sys

EDITS = []  # (path, old, new, expected_count)


def E(path, old, new, n=1):
    EDITS.append((path, old, new, n))


# ============================== br_engine.py ==============================
B = "br_engine.py"

E(B,
  "REGION_LANG = {'ME': 'ar', 'IND': 'hi', 'ID': 'id', 'VN': 'vi', 'TH': 'th', 'BD': 'bn', 'PK': 'ur', 'TW': 'zh', 'RU': 'ru', 'SAC': 'es', 'BR': 'pt', 'NA': 'pt', 'SG': 'en', 'US': 'pt'}",
  "REGION_LANG = {'SG': 'en'}  # SG-only policy (user order 2026-12-19)")

E(B,
  "REGION_ROTATION_LIST = ['ID', 'SG', 'TH', 'MY', 'VN', 'PH']",
  "REGION_ROTATION_LIST = ['SG']  # SG-only policy: Singapore is the only region")

E(B,
  """        return str(d.get('lock_region') or d.get('note_region')
                   or d.get('noti_region') or '').upper()""",
  """        r = str(d.get('lock_region') or d.get('note_region')
                or d.get('noti_region') or '').upper()
        # SG-only policy: a server binding only counts when it is SG;
        # every other region (IND/NA/BD/...) = NO binding.
        return r if r == 'SG' else ''""")

E(B,
  "def _build_real_login_fields(access_token, open_id, platform, client_version, dev=None, lang_code='en', region='BD') -> Dict[int, Any]:",
  "def _build_real_login_fields(access_token, open_id, platform, client_version, dev=None, lang_code='en', region='SG') -> Dict[int, Any]:")

E(B,
  """    reg = str(region or 'BD').upper()
    f = dict(_REAL_CLIENT_PROFILE)""",
  """    reg = 'SG'  # SG-only policy: field26 always Singapore
    f = dict(_REAL_CLIENT_PROFILE)""")

E(B,
  "        eff_region = mresp.region or region_hint or get_proto_field(None, 3, 'ID')",
  "        eff_region = 'SG'  # SG-only policy: server/hint regions ignored")

E(B,
  "        region = _lock or mresp.region or get_proto_field(dd, 3, 'ID')",
  "        region = 'SG'  # SG-only policy")

E(B,
  "        region = _jwt_lock_region(mresp.token) or mresp.region or get_proto_field(dd, 3, 'ID')",
  "        region = 'SG'  # SG-only policy")

E(B,
  "region=cached.get('region', 'BD'), level=",
  "region='SG', level=")

E(B,
  "region=cached.get('region', 'ID'), level=",
  "region='SG', level=")

E(B,
  "                'region': str(cached.get('region') or '').upper(),",
  "                'region': 'SG',  # SG-only policy")

E(B,
  """    enc_len = f'{len(enc) // 2:08x}'
    reg = str(region).upper() if region else 'BD'
    # OB56 gateway envelope""",
  """    enc_len = f'{len(enc) // 2:08x}'
    reg = 'SG'  # SG-only policy
    # OB56 gateway envelope""")

E(B,
  """async def send_keep_alive(region='BD'):
    try:
        reg = str(region).upper() if region else 'BD'
        return bytes.fromhex('0219' if reg in ('ID', 'BD') else '0214' if reg == 'IND' else '0215')
    except Exception:
        return bytes.fromhex('0219')""",
  """async def send_keep_alive(region='BD'):
    try:
        return bytes.fromhex('0215')  # SG-only policy: SG keepalive line
    except Exception:
        return bytes.fromhex('0215')""")

E(B,
  """def _sq_prefix(base, region='BD'):
    reg = str(region).upper() if region else 'BD'
    if reg in ('ID', 'BD'):
        return base + '19'
    if reg == 'IND':
        return base + '14'
    return base + '15'""",
  """def _sq_prefix(base, region='BD'):
    return base + '15'  # SG-only policy: Singapore line""")

E(B,
  """    region = str(region).upper() if region else 'BD'
    cmd = _sq_prefix('05', region)""",
  """    region = 'SG'  # SG-only policy
    cmd = _sq_prefix('05', region)""")

E(B,
  """def _jxe_br_prefix(region='BD'):
    reg = str(region).upper() if region else 'BD'
    if reg == 'IND':
        return '0514'
    if reg == 'BD':
        return '0519'
    return '0515'""",
  """def _jxe_br_prefix(region='BD'):
    return '0515'  # SG-only policy: Singapore line""")

E(B,
  """    reg = str(region or 'BD').upper()
    fields = {1: 4, 2: {1: int(account_id), 3: int(account_id),""",
  """    reg = 'SG'  # SG-only policy
    fields = {1: 4, 2: {1: int(account_id), 3: int(account_id),""")

E(B,
  """    reg = str(region or 'BD').upper()
    rbyte = 0x14 if reg == 'IND' else (0x19 if reg == 'BD' else 0x15)""",
  """    rbyte = 0x15  # SG-only policy: Singapore region byte""")

E(B,
  """async def functional_battle_royale(addrs, starter_packet, account_region, client_version, key, iv, account_id='', account_data=None, account_level=2, max_reconnects=10, group_id=None, mode=None, player_env=None):
    ts = _get_team_state(group_id)""",
  """async def functional_battle_royale(addrs, starter_packet, account_region, client_version, key, iv, account_id='', account_data=None, account_level=2, max_reconnects=10, group_id=None, mode=None, player_env=None):
    account_region = 'SG'  # SG-only policy: gateway wire is always Singapore
    ts = _get_team_state(group_id)""")

E(B,
  """async def informational(addrs, starter_packet, key, iv, region='ID', max_reconnects=3):
    reconnects = 0""",
  """async def informational(addrs, starter_packet, key, iv, region='ID', max_reconnects=3):
    region = 'SG'  # SG-only policy
    reconnects = 0""")

E(B,
  """        region = (str(region_hint or '').strip() or _get_region_from_jwt(jwt_token)).upper()""",
  """        region = 'SG'  # SG-only policy: hint/jwt region ignored""")

# ================================ app.py =================================
A = "app.py"

E(A,
  """SUPPORTED_REGIONS = [
    "BD",   # Bangladesh
    "IND",  # India
    "ID",   # Indonesia
    "ME",   # Middle East
    "PK",   # Pakistan
    "VN",   # Vietnam
    "TH",   # Thailand
    "BR",   # Brazil
    "NA",   # North America
    "SG",   # Singapore   <-- added
]""",
  """SUPPORTED_REGIONS = [
    "SG",   # Singapore (SG-only policy: all other regions removed permanently)
]""")

E(A,
  """REGION_LANG = {
    "ME": "ar", "IND": "hi", "ID": "id", "VN": "vi", "TH": "th", "BD": "bn",
    "PK": "ur", "TW": "zh", "RU": "ru", "SAC": "es", "BR": "pt", "NA": "en",
    "SG": "en", "US": "en"
}""",
  """REGION_LANG = {
    "SG": "en"  # SG-only policy
}""")

E(A,
  """    reg = str(region).upper() if region else "BD"
    if typ == "OnLine":
        pfx = "7219" if reg in ("BD", "ID") else ("7214" if reg == "IND" else "7215")
        return f"{pfx}{uid_hex}{ts_hex}00000000{enc_len}{enc}"
    pfx = "9219" if reg in ("BD", "ID") else ("9214" if reg == "IND" else "9215")
    return f"{pfx}{uid_hex}{ts_hex}{enc_len}{enc}\"""",
  """    line = "15"  # SG-only policy: Singapore line
    nonce = f"{random.randint(101, 149):02x}"
    if typ == "OnLine":
        ts2_hex = f"{int(time.time()):08x}"
        return f"{nonce}{line}{uid_hex}{ts_hex}00000000{ts2_hex}{enc_len}{enc}"
    return f"{nonce}{line}{uid_hex}{ts_hex}{enc_len}{enc}\"""")

E(A,
  """async def send_keep_alive(region="BD") -> bytes:
    try:
        reg = str(region).upper() if region else "BD"
        return bytes.fromhex("0219" if reg in ("BD", "ID") else ("0214" if reg == "IND" else "0215"))
    except Exception:
        return bytes.fromhex("0219")""",
  """async def send_keep_alive(region="BD") -> bytes:
    try:
        return bytes.fromhex("0215")  # SG-only policy
    except Exception:
        return bytes.fromhex("0215")""")

E(A,
  '    region = (region_override or account_data.get("region") or DEFAULT_REGION).upper()',
  '    region = "SG"  # SG-only policy')

E(A,
  """def _JXE_br_prefix(region="BD") -> str:
    reg = str(region or DEFAULT_REGION).upper()
    if reg == "IND":
        return "0514"
    if reg == "BD":
        return "0519"
    return "0515\"""",
  """def _JXE_br_prefix(region="BD") -> str:
    return "0515"  # SG-only policy""")

# =========================== guest_generator.py ==========================
G = "guest_generator.py"

E(G,
  """    REGION_LANG = {
        "BD": "bn", "IND": "hi", "PK": "ur", "SG": "en", "ID": "id",
        "ME": "ar", "CIS": "ru", "TH": "th", "EU": "en", "US": "en",
        "SAC": "es", "LK": "en", "VN": "vi", "BR": "pt", "NA": "en"
    }""",
  """    REGION_LANG = {"SG": "en"}  # SG-only policy""")

E(G,
  """REGIONAL_IPS = {
    "BD": ["103.145.210.140", "103.191.178.178", "103.191.179.228", "103.205.180.12", "103.108.144.50"],
    "IND": ["103.212.144.10", "49.36.128.45", "106.51.72.18", "117.211.89.20"],
    "ME": ["178.130.120.15", "82.167.12.33", "212.100.220.14"],
    # Geo-verified SG exits (ip-api 2026-12-12): M1, Singtel, Alibaba SG,
    # DigitalOcean SG, Tencent SG. Old list mixed in AU/MY/VPN entries and
    # every SG create attempt fell back to the connection-IP region (NA).
    "SG": ["118.189.15.22", "128.106.221.10", "8.219.97.248", "128.199.202.122", "43.156.236.238"],
    "ID": ["103.10.66.12", "180.252.88.19", "114.124.200.55"],
    "PK": ["110.37.224.15", "182.185.120.25"],
}""",
  """REGIONAL_IPS = {
    # Geo-verified SG exits (ip-api 2026-12-12): M1, Singtel, Alibaba SG,
    # DigitalOcean SG, Tencent SG. SG-only policy (user order 2026-12-19):
    # Singapore is the bot's ONLY region — all other pools removed.
    "SG": ["118.189.15.22", "128.106.221.10", "8.219.97.248", "128.199.202.122", "43.156.236.238"],
}""")

E(G,
  """# India-specific IP pool (proven generator uses these for IND creates)
INDIA_IPS = ["27.59.76.116", "27.59.76.15", "27.59.76.100", "27.59.76.200"]

""", "")

E(G,
  "    reg_upper = region.upper()",
  "    region = \"SG\"  # SG-only policy (user order 2026-12-19)\n    reg_upper = region.upper()")

E(G,
  """    if not client_ip or client_ip == "direct":
        if reg_upper == "IND":
            client_ip = random.choice(INDIA_IPS)
        else:
            client_ip = random.choice(
                REGIONAL_IPS.get(reg_upper, REGIONAL_IPS["BD"]))""",
  """    if not client_ip or client_ip == "direct" or client_ip not in REGIONAL_IPS["SG"]:
        # SG-only policy: field20 is always a geo-verified Singapore pool
        # IP; any other value (echo, datacenter, other region) is ignored.
        client_ip = random.choice(REGIONAL_IPS["SG"])""")

E(G,
  '    lang_code: str = "en", region: str = "BD", client_ip: Optional[str] = None,',
  '    lang_code: str = "en", region: str = "SG", client_ip: Optional[str] = None,')

E(G, '    26: "IND",', '    26: "SG",', 2)

E(G,
  """                if region.upper() == "IND":
                    client_ip = random.choice(INDIA_IPS)
                else:
                    client_ip = random.choice(REGIONAL_IPS.get(region.upper(), REGIONAL_IPS["BD"]))""",
  """                # SG-only policy: field20 always a Singapore pool IP.
                client_ip = random.choice(REGIONAL_IPS["SG"])""")

E(G,
  """        region: str = "BD",
        prefix: str = "HZU",""",
  """        region: str = "SG",
        prefix: str = "HZU",""", 2)

E(G,
  """        api = GarenaClient(session)
        env = str(player_env or DEFAULT_ENV).strip().lower()""",
  """        region = "SG"  # SG-only policy (user order 2026-12-19)
        api = GarenaClient(session)
        env = str(player_env or DEFAULT_ENV).strip().lower()""")

E(G,
  '    res = AccountGenerator.generate_batch(count=4, region="BD", prefix="HZU", callback=_print_cb)',
  '    res = AccountGenerator.generate_batch(count=4, region="SG", prefix="HZU", callback=_print_cb)')

E(G,
  """                        region = _bind
                        if callback:
                            callback(f"[WARN] region move refused -> "
                                     f"accepting server region {region}")""",
  """                        if _bind == "SG":
                            region = _bind
                            if callback:
                                callback(f"[WARN] region move refused -> "
                                         f"accepting server region {region}")
                        elif callback:
                            callback(f"[WARN] server region {_bind} ignored "
                                     f"(SG-only policy)")""")

# ============================= test_flow.py ==============================
E("test_flow.py",
  """MODE_REGION = {k: os.environ.get("HAZU_FLOW_REGION", "SG")
               for k in ("CS_RANKED", "BR_RANKED", "CS_NORMAL")}""",
  """MODE_REGION = {k: "SG"  # SG-only policy: HAZU_FLOW_REGION ignored
               for k in ("CS_RANKED", "BR_RANKED", "CS_NORMAL")}""")

# ============================= home_create.py ============================
E("home_create.py",
  """    python3 home_create.py            # region BD (the proven stack —
                                      # third-party script defaults BD too)
    HOME_REGION=NA python3 home_create.py   # override""",
  """    python3 home_create.py            # region SG (SG-only policy —
                                      # Singapore is the only region)""")

E("home_create.py",
  'REGION = os.environ.get("HOME_REGION", "BD")',
  'REGION = "SG"  # SG-only policy (HOME_REGION ignored)')

# ==================== tests: flip to SG-only contracts ===================
C = "tests/test_login_payload_conformance.py"

E(C,
  """check('na_field20_caller_ip_wins',
      _fget(mf, '20') == '10.0.0.9', _fget(mf, '20'))""",
  """# SG-only policy (2026-12-19): non-SG caller IP is overridden to the pool.
check('sg_field20_forced_sg_pool',
      _fget(mf, '20') in G.REGIONAL_IPS['SG'], _fget(mf, '20'))""")

E(C,
  "check('na_field26_region', _fget(mf, '26') == 'NA', _fget(mf, '26'))",
  "check('sg_field26_region', _fget(mf, '26') == 'SG', _fget(mf, '26'))")

E(C,
  """check('bd_field20_from_pool',
      _fget(mbf, '20') in G.REGIONAL_IPS['BD'], _fget(mbf, '20'))""",
  """check('bd_input_field20_sg_pool',
      _fget(mbf, '20') in G.REGIONAL_IPS['SG'], _fget(mbf, '20'))""")

E(C,
  """check('cold_explicit_ip_kept',
      _fget(pcf, '20') == '203.0.113.7', _fget(pcf, '20'))""",
  """check('cold_nonsg_ip_overridden',
      _fget(pcf, '20') in G.REGIONAL_IPS['SG'], _fget(pcf, '20'))""")

E(C,
  """# NA has no dedicated IP pool (REGIONAL_IPS: BD/IND/ME/SG/ID/PK) ->
# builder's documented legacy fallback = BD pool (no invented NA values).
check('cold_na_pool_fallback_ip',
      _fget(pdf, '20') in G.REGIONAL_IPS['BD'], _fget(pdf, '20'))""",
  """# SG-only policy: every region input falls back to the SG pool.
check('cold_na_pool_fallback_ip',
      _fget(pdf, '20') in G.REGIONAL_IPS['SG'], _fget(pdf, '20'))""")

O = "tests/test_ob56_login_compat.py"

E(O,
  """            # section 33.2: pool IP, config client_ip is ignored
            self.assertIn(str(_fget(fields, 20)), G.REGIONAL_IPS["BD"])
            self.assertEqual(str(_fget(fields, 26)), "BD")""",
  """            # SG-only policy: pool IP + field26 always Singapore
            self.assertIn(str(_fget(fields, 20)), G.REGIONAL_IPS["SG"])
            self.assertEqual(str(_fget(fields, 26)), "SG")""")

M = "tests/test_match_auth.py"

E(M,
  """    check("BD region byte == 0x19",
          br.build_match_auth_datagram(jwt, aid, "BD", ts)[1] == 0x19)
    check("IND region byte == 0x14",
          br.build_match_auth_datagram(jwt, aid, "IND", ts)[1] == 0x14)""",
  """    check("SG-only: BD input byte == 0x15",
          br.build_match_auth_datagram(jwt, aid, "BD", ts)[1] == 0x15)
    check("SG-only: IND input byte == 0x15",
          br.build_match_auth_datagram(jwt, aid, "IND", ts)[1] == 0x15)""")

S = "tests/check_sg_region.py"

E(S,
  """check("BD uses 19-line", pfx["BD"].endswith("19"), pfx["BD"])
check("IND uses 14-line", pfx["IND"].endswith("14"), pfx["IND"])
check("SG uses 15-line (SEA)", pfx["SG"].endswith("15"), pfx["SG"])
check("TH shares SG's 15-line", pfx["TH"].endswith("15"), pfx["TH"])
check("SG differs from BD", pfx["SG"] != pfx["BD"])""",
  """check("SG-only: BD input -> 15-line", pfx["BD"].endswith("15"), pfx["BD"])
check("SG-only: IND input -> 15-line", pfx["IND"].endswith("15"), pfx["IND"])
check("SG uses 15-line (SEA)", pfx["SG"].endswith("15"), pfx["SG"])
check("SG-only: TH input -> 15-line", pfx["TH"].endswith("15"), pfx["TH"])
check("SG-only: every input shares the SG line",
      len({pfx[r] for r in ("BD", "IND", "SG", "TH")}) == 1, pfx)""")

E(S,
  '''check("SG payload differs from BD payload", f_sg.get(26) != f_bd.get(26), f"{f_sg.get(26)} vs {f_bd.get(26)}")''',
  '''check("SG-only: BD input normalizes field26 to SG", f_bd.get(26) == "SG", repr(f_bd.get(26)))''')


# ------------------------------------------------------------------ apply
def main():
    contents = {}
    # PASS 1: validate every count before any write
    for path, old, new, n in EDITS:
        if path not in contents:
            with open(path, encoding="utf-8") as fh:
                contents[path] = fh.read()
        c = contents[path].count(old)
        if c != n:
            print(f"COUNT MISMATCH {path}: expected {n}, found {c}\n---\n{old[:200]}\n---")
            sys.exit(1)
    # PASS 2: apply
    for path, old, new, n in EDITS:
        contents[path] = contents[path].replace(old, new)
    # PASS 3: write + ast.parse
    for path, text in contents.items():
        ast.parse(text)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"ok: {path} ({len(EDITS)} edits total, {sum(1 for e in EDITS if e[0] == path)} in this file)")


if __name__ == "__main__":
    main()
