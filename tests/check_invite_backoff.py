"""Invite-round backoff regression (source markers)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


src = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "br_engine.py"), encoding="utf-8").read()

check("backoff wait computed", "_iv_wait = TEAM_INVITE_CYCLE_WAIT if cycle <= 20 else 2.0" in src)
check("backoff used in wait", "timeout=_iv_wait" in src)
check("invite send site intact", "invite_player_in_team(tuid, current_key, current_iv, region=account_region)" in src)
check("team size gate intact", "if cnt >= TEAM_SIZE:" in src)

# --- anti-storm guards (field log 16:52-17:52: invite ops silently
# dropped after ~96 invites + squad relogin every ~31s for an hour) ---
import br_engine as E

check("invite budget constant", E.TEAM_INVITE_OPS_BUDGET == 12)
check("budget gate in invite loop",
      "if _invite_ops >= TEAM_INVITE_OPS_BUDGET:" in src)
check("budget increments per op", "_invite_ops += 1" in src)
check("budget one-shot log", "_budget_logged" in src)
check("backoff helper exists", callable(getattr(E, "squad_restart_backoff", None)))
check("backoff first failure", E.squad_restart_backoff(0) == E.SQUAD_RESTART_BACKOFF_BASE)
check("backoff doubles", E.squad_restart_backoff(1) == E.SQUAD_RESTART_BACKOFF_BASE * 2)
check("backoff caps", E.squad_restart_backoff(99) == E.SQUAD_RESTART_BACKOFF_MAX)
check("backoff junk input", E.squad_restart_backoff("x") == E.SQUAD_RESTART_BACKOFF_BASE)
check("backoff negative input", E.squad_restart_backoff(-3) == E.SQUAD_RESTART_BACKOFF_BASE)
check("backoff used before rebuild",
      "_bf = squad_restart_backoff(_ff)" in src)
check("rebuild waits the ladder", "_bf_end = time.time() + _bf" in src)
check("failed_forms reset on success", "ts['failed_forms'] = 0" in src)
check("failed_forms bumps on restart",
      "ts['failed_forms'] = int(ts.get('failed_forms', 0) or 0) + 1" in src)
check("late accept rescues form",
      "if await _team_member_count(ts=ts) >= TEAM_SIZE:" in src)
# BR path must never take the CS reuse shortcut
check("br never reuses (pin)",
      E.cs_should_reuse_team(False, True, "0123456789abcdef", 0) is False)

# --- invite-free join-by-code (ref skilluse br_join_team_pkt port) ---
check("join builder exists", callable(getattr(E, "join_team_by_code", None)))
check("member hook in source", "join-by-code" in src)
check("member join attempts capped", "_jc_state['n'] < 6" in src)
check("roster fallback code scan", "1000000 <= _v <= 9999999" in src)
check("team code visibility", "team code acquired from frame" in src)
check("code source instrumented", "_tcsrc" in src)
check("group_id persisted", "group_id acquired from frame" in src)
check("invite-free accept path REMOVED (ref sends no accept)",
      "_sent_j.append('accept')" not in src
      and "join-by-code x3" in src
      and "team_code_ready" in src)

if callable(getattr(E, "join_team_by_code", None)):
    from Crypto.Cipher import AES as _AES
    _k = bytes(range(16))
    _iv = bytes(range(16, 32))
    _code = "7654321"
    _pkt = E.join_team_by_code(_code, _k, _iv, region="NA",
                               game_version="1.132.21")
    check("join frame prefix NA", _pkt[:2] == bytes.fromhex("0507"),
          "prefix=%s" % _pkt[:2].hex())
    _ln = int.from_bytes(_pkt[2:6], "big")
    check("join frame length sane", 32 <= _ln <= 4096 and
          len(_pkt) == 6 + _ln, "ln=%d pkt=%d" % (_ln, len(_pkt)))
    _ct = _pkt[6:6 + _ln]
    _plain = _AES.new(_k, _AES.MODE_CBC, _iv).decrypt(_ct)
    _padn = _plain[-1]
    _plain = _plain[:-_padn] if 1 <= _padn <= 16 else _plain
    _top = E._raw_fields_multi(_plain)
    check("join op is4", _top.get(1) == [4], "top1=%s" % _top.get(1))
    _f2 = _top.get(2)
    _f2b = _f2[0] if isinstance(_f2, list) and _f2 else _f2
    check("join carries code field5",
          isinstance(_f2b, (bytes, bytearray)) and
          E._raw_fields_multi(bytes(_f2b)).get(5) == [_code.encode()],
          "f2=%r" % (_f2b,))
    _f2m = E._raw_fields_multi(bytes(_f2b)) if isinstance(_f2b, (bytes, bytearray)) else {}
    check("join locale en", _f2m.get(13) == [b"en"], "13=%s" % _f2m.get(13))
    # region param reaches the idc list (NA)
    _idc = _f2m.get(11)
    check("join idc present", isinstance(_idc, list) and len(_idc) == 2)
    # SG-only policy: every input shares the official SG line (dump 2026-12-19)
    _pkt_bd = E.join_team_by_code(_code, _k, _iv, region="BD")
    check("join frame prefix BD", _pkt_bd[:2] == bytes.fromhex("0507"),
          "prefix=%s" % _pkt_bd[:2].hex())

print(f"\nRESULT: {PASS}/{PASS + FAIL} checks passed"
      + ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED"))
sys.exit(1 if FAIL else 0)
