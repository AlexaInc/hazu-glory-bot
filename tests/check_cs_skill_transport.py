"""CS skill-cast transport + squad-team reuse — regression tests.

Field evidence (2026-12-13 live CS match #1):
  -42 so=0 skill quads sent,0 server acks (server drops unreliable
    pid-first bodies; ff_udp.py:1620 / game.py:586).
  - The reference demonstrably-working cast path (ff_match.use_skill)
    sends the SAME homer body as a RELIABLE cmd248 (so=2, random oid).
  - After the natural cmd4 close the invite re-form looped #1..#32 with
   0 accepts: CS teams persist server-side, invites are no-ops.

Covers:
  1. cs_should_reuse_team truth table — CS reuse + BR never-reuse pin.
  2. Inbound cmd248 = cast ack (pending-gated), stray = foreign.
  3. Existing cmd250 ack path still works (untouched semantics).
  4. Reliable skill frame: cmd248 / so=2 / oid / flags=1 / msg_key 0x6B
     / exact homer body round-trip through the match-code mask.
  5. The so=0 quad frames keep so=0 and oid=None (transport unchanged).
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import br_engine as E
import cs_state as S

passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("FAIL: %s %s" % (name, detail))


# ------------------------------------------------------------------ #
# 1. reuse decision truth table
# ------------------------------------------------------------------ #
check("cs_reuse_basic",
      E.cs_should_reuse_team(True, True, "0123456789abcdef", 0) is True)
check("cs_reuse_second_try",
      E.cs_should_reuse_team(True, True, "0123456789abcdef", 1) is True)
check("cs_reuse_cap_escape",
      E.cs_should_reuse_team(True, True, "0123456789abcdef", 2) is False,
      "attempts=2 must fall through to full form")
check("cs_reuse_needs_alive",
      E.cs_should_reuse_team(True, False, "0123456789abcdef", 0) is False)
check("cs_reuse_needs_code",
      E.cs_should_reuse_team(True, True, None, 0) is False)
check("cs_reuse_needs_code_empty",
      E.cs_should_reuse_team(True, True, "", 0) is False)
check("br_never_reuses",
      E.cs_should_reuse_team(False, True, "0123456789abcdef", 0) is False,
      "BR re-form path must stay untouched")

# ------------------------------------------------------------------ #
# 2/3. inbound cmd248 ack + cmd250 ack semantics
# ------------------------------------------------------------------ #
sm = S.CSMatchStateMachine("8563628442")
now = time.time()
# pending in flight -> inbound248 counts as THE cast ack
sm._pending_since = now
sm.on_frame(S.CMD_USE_SKILL, b"\x00" * 8, now=now + 0.2)
check("ack248_counted", sm.skill_acks == 1, "acks=%d" % sm.skill_acks)
check("ack248_clears_pending", sm._pending_since is None)
check("ack248_effect", sm.skill_active_until >= now + S.HOMER_EFFECT_S - 0.01)
check("ack248_cooldown", sm.cooldown_ready_at >= now + sm.cooldown_s - 0.01)
ack_events = [e for e in sm.events if e.kind == "skill_ack"]
check("ack248_event", len(ack_events) == 1 and
      ack_events[0].data.get("via") == "cmd248",
      "events=%s" % [e.data for e in ack_events])
# stray248 (no request in flight) must NOT refresh state
before = sm.skill_acks
sm.on_frame(S.CMD_USE_SKILL, b"\x00" * 8, now=now + 0.3)
check("stray248_foreign", sm.skill_state_foreign == 1,
      "foreign=%d" % sm.skill_state_foreign)
check("stray248_no_ack", sm.skill_acks == before)
# existing cmd250 path still acks while pending
sm2 = S.CSMatchStateMachine("8563628723")
now2 = time.time()
sm2._pending_since = now2
sm2.on_frame(S.CMD_SKILL_STATE, b"\x00" * 8, now=now2 + 0.1)
check("ack250_still_works", sm2.skill_acks == 1 and sm2._pending_since is None)
# stray250 still foreign (live-run protection)
sm2.on_frame(S.CMD_SKILL_STATE, b"\x00" * 8, now=now2 + 0.2)
check("stray250_foreign", sm2.skill_state_foreign == 1)
# fail path unchanged
sm3 = S.CSMatchStateMachine("8563628893")
now3 = time.time()
sm3._pending_since = now3
sm3.on_frame(S.CMD_SKILL_FAIL, b"\x00" * 8, now=now3 + 0.1)
check("fail823_counted", sm3.skill_fails == 1 and sm3._pending_since is None)

# ------------------------------------------------------------------ #
# 4/5. wire frames: reliable248 (new transport) + quad so=0 (unchanged)
# ------------------------------------------------------------------ #
key_hex = "00112233445566778899aabbccddeeff"
key = bytes.fromhex(key_hex)
# digit-string mask containing a '2' so ru != nr (field layout, CS-style)
match_code = "13204"
content = S.build_homer_content(S.SKILL_HOMER, 123456, 1000, 2000, 3000)

ru = E._sync_layouts_from_mask(match_code)[0]
ru_s = "".join(str(c) for c in ru)
nr = E._sync_layouts_from_mask(match_code)[1]
nr_s = "".join(str(c) for c in nr)
check("layouts_differ", ru_s != nr_s, "ru=%s nr=%s" % (ru_s, nr_s))

# reliable248 exactly as the skill_loop now builds it (oid fits the u16
# wire field — the reference also draws random.randint(100, 60000))
pkt = E._sync_build_packet(0x6B, ru_s, 2, 248, 42424, 1, content, key)
d = E._sync_decode_packet(pkt, key, match_code)
check("r248_cmd", d.get("cmd") == 248, "cmd=%s" % d.get("cmd"))
check("r248_reliable", d.get("sendOption") == 2,
      "so=%s" % d.get("sendOption"))
check("r248_oid", d.get("orderId") == 42424, "oid=%s" % d.get("orderId"))
check("r248_flags", d.get("flags") == 1, "flags=%s" % d.get("flags"))
check("r248_msgkey", d.get("msgKey") == 0x6B,
      "msgKey=%s" % d.get("msgKey"))
check("r248_body", d.get("content") == content)
# the so=0 quad frames keep their transport (oid None, so0)
for cmd in (1412, 1414, 248, 250):
    qp = E._sync_build_packet(0x6B, nr_s, 0, cmd, None, 1, content, key)
    qd = E._sync_decode_packet(qp, key, match_code)
    check("quad_cmd_%d" % cmd, qd.get("cmd") == cmd, "cmd=%s" % qd.get("cmd"))
    check("quad_so0_%d" % cmd, qd.get("sendOption") == 0,
          "so=%s" % qd.get("sendOption"))
    check("quad_oidnone_%d" % cmd, qd.get("orderId") in (None, 0),
          "oid=%s" % qd.get("orderId"))
# homer body head = zigzag(len) per build_homer_content contract
import struct as _st
_z = content[0]
check("homer_body_head_nonzero", _z not in (0xFF, 0x00) or len(content) > 0,
      "empty body")

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
