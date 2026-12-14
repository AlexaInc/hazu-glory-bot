#!/usr/bin/env python3
"""
CS Ranked state machine — controlled scenario suite (offline, no Garena).

Covers the required scenarios:
  1  Homer equipped successfully
  2  Incorrect character configuration
  3  Active skill available
  4  Active skill on cooldown
  5  Spawn phase completed (spawn -> active transition)
  6  Round transition detected
  7  Skill activation acknowledged
  8  Skill damage event received
  9  Target event processed
 10  Round completed
 11  Next round initialized correctly
plus: no activation during spawn, duplicate-activation prevention,
      movement gating, wire round-trip of CS frames.

Run:  python3 tests/test_cs_state.py
"""
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import br_engine as E                     # noqa: E402
import cs_state as CS                      # noqa: E402
from message_ids import MESSAGE_ID_TO_NAME  # noqa: E402

PASS = FAIL = 0
FAILURES = []


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  [FAIL] {name} {extra}")


def ids():
    """Sanity: the catalog must provide the ids the state machine uses."""
    print("\n[0] message-id wiring")
    check("248 = RUDP_USE_ACTIVE_SKILL", MESSAGE_ID_TO_NAME.get(248) == "RUDP_USE_ACTIVE_SKILL")
    check("250 = RUDP_SYNC_ACTIVE_SKILL_STATE", MESSAGE_ID_TO_NAME.get(250) == "RUDP_SYNC_ACTIVE_SKILL_STATE")
    check("823 = RUDP_USE_ACTIVE_SKILL_FAIL", MESSAGE_ID_TO_NAME.get(823) == "RUDP_USE_ACTIVE_SKILL_FAIL")
    check("1435 = CS spawn points", MESSAGE_ID_TO_NAME.get(1435) == "RUDP_S2C_SYNC_CS_TEAM_SPAWN_POINTS_INDEX")
    check("415 = CS round result", MESSAGE_ID_TO_NAME.get(415) == "RUDP_CS_CURROUND_RESULT")
    check("all CS cmds resolvable", all(v is not None for v in (
        CS.CMD_SPAWN_POINTS, CS.CMD_ROUND_RESULT, CS.CMD_USE_SKILL,
        CS.CMD_SKILL_STATE, CS.CMD_SKILL_FAIL, CS.CMD_TAKE_DAMAGE)))


# The reference burst cadence + position-freshness gates are wired into
# maybe_activate. The scenario suite exercises the OTHER guards, so open the
# burst window wide here; dedicated scenarios below restore the real values.
_REAL_BURST = (CS.BURST_FIRST_OFFSET_S, CS.BURST_DURATION_S,
               CS.BURST_PERIOD_S, CS.BURST_INTERVAL_S, CS.MAX_POSITION_AGE_S)
CS.BURST_FIRST_OFFSET_S = 0.0
CS.BURST_DURATION_S = 1e9
CS.BURST_PERIOD_S = 1e9
CS.BURST_INTERVAL_S = 0.0
CS.MAX_POSITION_AGE_S = 1e9


def fresh(t0=None, equipped=True, skill_id=CS.SKILL_HOMER):
    sm = CS.CSMatchStateMachine(account_id="T1", now=t0)
    sm.configure_skill(skill_id=skill_id, equipped=equipped)
    sm.on_joined(sm._t0)          # startup delivered — anchors the burst clock
    return sm


def start_round(sm, t, round_no):
    """Drive the machine into ACTIVE for the given round."""
    sm.on_frame(CS.CMD_SPAWN_POINTS, b"\x01\x02", now=t)          # spawn phase
    assert sm.state == CS.SPAWN_PHASE, sm.state
    sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 1.0)
    assert sm.state == CS.ACTIVE, sm.state


def scenario_homer_equipped():
    print("\n[1] Homer equipped successfully")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    d = sm.maybe_activate(now=t + 3.0)
    check("activation allowed when Homer configured", d.activate, d.reason)
    check("decision carries the skill id", d.skill_id == CS.SKILL_HOMER)
    sm.on_request_sent(now=t + 3.0)
    check("activation counted once", sm.skill_activations == 1)


def scenario_wrong_character():
    print("\n[2] Incorrect character configuration")
    t = time.time()
    sm = fresh(t, equipped=False)
    start_round(sm, t, 1)
    d = sm.maybe_activate(now=t + 3.0)
    check("activation blocked without Homer", not d.activate)
    check("reason is configuration", d.reason == "skill not configured", d.reason)
    sm2 = fresh(t, skill_id=None)
    start_round(sm2, t, 1)
    d2 = sm2.maybe_activate(now=t + 3.0)
    check("activation blocked without skill id", not d2.activate)


def scenario_skill_available():
    print("\n[3] Active skill available")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    d = sm.maybe_activate(now=t + 3.0)
    check("fires once round is active + grace passed", d.activate, d.reason)
    d2 = sm.maybe_activate(now=t + 3.1)
    check("second call blocked (single-flight, anti-duplicate)", not d2.activate, d2.reason)


def scenario_cooldown():
    print("\n[4] Active skill on cooldown")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    d0 = sm.maybe_activate(now=t + 3.0)                           # cast -> pending
    check("first cast fires", d0.activate, d0.reason)
    sm.on_request_sent(now=t + 3.0)
    sm.on_frame(CS.CMD_SKILL_STATE, b"", now=t + 3.2)             # OUR ack -> cooldown starts
    check("own ack recorded", sm.skill_acks == 1, sm.skill_acks)
    d = sm.maybe_activate(now=t + 4.0)
    check("blocked during cooldown", not d.activate and d.reason == "cooldown", d.reason)
    # foreign skill-state spam must NOT refresh our cooldown
    sm.on_frame(CS.CMD_SKILL_STATE, b"", now=t + 5.0)             # no pending -> ignored
    check("foreign250 ignored (no cooldown refresh)",
          sm.cooldown_ready_at <= t + 3.2 + CS.HOMER_COOLDOWN_S + 1e-6,
          sm.cooldown_ready_at - t)
    d2 = sm.maybe_activate(now=t + 3.0 + CS.HOMER_COOLDOWN_S + 1.0)
    check("allowed after cooldown elapsed", d2.activate, d2.reason)


def scenario_spawn_phase():
    print("\n[5] Spawn phase completed")
    t = time.time()
    sm = fresh(t)
    sm.on_frame(CS.CMD_SPAWN_POINTS, b"", now=t)
    check("spawn points -> SPAWN_PHASE", sm.state == CS.SPAWN_PHASE)
    check("movement allowed during spawn (join liveness)", sm.allows_movement(now=t))
    d = sm.maybe_activate(now=t + 10.0)
    check("no activation during spawn phase", not d.activate and "state=" in d.reason, d.reason)
    sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 12.0)
    check("own-state sync -> ACTIVE", sm.state == CS.ACTIVE)
    check("movement allowed when active", sm.allows_movement(now=t + 12.0))
    sm.on_match_end(now=t + 13.0)
    check("movement gated at MATCH_END", not sm.allows_movement(now=t + 13.0))


def scenario_joining_own_state_active():
    """Live path (2026-12-11): cmd-1435 never arrives; the server's
    own-state echo while JOINING is the verified round-active signal."""
    print("\n[5b] JOINING + own-state -> ACTIVE (no spawn-points sent)")
    t = time.time()
    sm = fresh(t)
    sm.on_frame(CS.CMD_JOIN_FINISHED, b"\x01", now=t + 0.5)
    check("join finished -> JOINING", sm.state == CS.JOINING, sm.state)
    sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 3.0)
    check("own-state -> ACTIVE without 1435", sm.state == CS.ACTIVE, sm.state)
    check("round seeded to 1", sm.round_no == 1, sm.round_no)
    check("transition reason recorded",
          any(len(t) >= 4 and "own-state" in str(t[3]) for t in sm.transitions),
          str(sm.transitions[-1:] ))
    # round-end -> next round on sustained own-state (assumption path)
    sm.on_frame(CS.CMD_ROUND_RESULT, b"\x01", now=t + 60.0)
    check("round result -> ROUND_END", sm.state == CS.ROUND_END, sm.state)
    sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 63.0)
    check("post-result own-state -> round 2 ACTIVE",
          sm.state == CS.ACTIVE and sm.round_no == 2, f"{sm.state}/{sm.round_no}")



def scenario_round_transition():
    print("\n[6] Round transition detected")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    check("round 1 active", sm.round_no == 1 and sm.state == CS.ACTIVE)
    sm.on_frame(CS.CMD_ROUND_RESULT, b"\x01", now=t + 60.0)
    check("round result -> ROUND_END", sm.state == CS.ROUND_END)
    check("movement allowed at round end (reference moves always)", sm.allows_movement(now=t + 61.0))
    sm.on_frame(CS.CMD_SPAWN_POINTS, b"", now=t + 70.0)
    check("next spawn -> round 2 SPAWN_PHASE", sm.round_no == 2 and sm.state == CS.SPAWN_PHASE)


def scenario_ack():
    print("\n[7] Skill activation acknowledged")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    sm.maybe_activate(now=t + 3.0)
    sm.on_request_sent(now=t + 3.0)
    sm.on_frame(CS.CMD_SKILL_STATE, b"", now=t + 3.2)             # server ack
    check("ack recorded", sm.skill_acks == 1)
    check("ack clears pending", sm.maybe_activate(now=t + 4.0).reason in ("cooldown", "effect active", "used this round"))
    check("ack starts cooldown", sm.cooldown_ready_at >= t + 3.2 + CS.HOMER_COOLDOWN_S - 0.01)
    check("ack starts effect window", sm.skill_active_until >= t + 3.2 + CS.HOMER_EFFECT_S - 0.01)


def scenario_fail():
    print("\n[7b] Skill activation rejected (fail path)")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    sm.maybe_activate(now=t + 3.0)
    sm.on_request_sent(now=t + 3.0)
    sm.on_frame(CS.CMD_SKILL_FAIL, b"", now=t + 3.1)
    check("fail recorded", sm.skill_fails == 1)
    d = sm.maybe_activate(now=t + 3.5)
    check("fail applies backoff (no duplicate spam)", not d.activate, d.reason)


def scenario_damage():
    print("\n[8] Skill damage event received")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    sm.on_frame(CS.CMD_TAKE_DAMAGE, b"\x08\x01", now=t + 5.0)
    sm.on_frame(CS.CMD_SHOW_DAMAGE, b"\x08\x02", now=t + 5.1)
    sm.on_frame(CS.CMD_PLAYER_HURT, b"\x08\x03", now=t + 5.2)
    check("damage events processed", sm.damage_events == 3, sm.damage_events)
    kinds = [e.kind for e in sm.events]
    check("damage events recorded", kinds.count("damage") == 3)


def scenario_target_event():
    print("\n[9] Target event processed")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    # controlled target event: kill info from the skill (payload carries ids;
    # the state machine must consume it without desync)
    sm.on_frame(CS.CMD_KILLINFO, b"\x08\x99\x01\x10\x01", now=t + 6.0)
    sm.on_frame(CS.CMD_KILLER_UPDATE, b"\x08\x9a\x01", now=t + 6.1)
    check("target/kill events processed", sm.kill_events == 2, sm.kill_events)
    check("state unaffected by target events", sm.state == CS.ACTIVE)


def scenario_round_completed():
    print("\n[10] Round completed")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    sm.on_frame(CS.CMD_ROUND_RESULT_SPEC, b"", now=t + 90.0)
    check("spectator result also ends the round", sm.state == CS.ROUND_END)
    sm2 = fresh(t)
    start_round(sm2, t, 1)
    sm2.on_frame(CS.CMD_ROUND_RESULT_CSSO, b"", now=t + 90.0)
    check("CSSO result also ends the round", sm2.state == CS.ROUND_END)


def scenario_next_round_init():
    print("\n[11] Next round initialized correctly")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    sm.maybe_activate(now=t + 3.0)
    sm.on_request_sent(now=t + 3.0)
    sm.on_frame(CS.CMD_SKILL_STATE, b"", now=t + 3.2)             # used in round 1
    sm.on_frame(CS.CMD_ROUND_RESULT, b"", now=t + 60.0)
    sm.on_frame(CS.CMD_SPAWN_POINTS, b"", now=t + 70.0)           # round 2 spawn
    sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 72.0)
    check("round 2 active", sm.round_no == 2 and sm.state == CS.ACTIVE)
    # round-2 spawn grace: own-state at t+72 -> grace until t+74
    d = sm.maybe_activate(now=t + 73.0)
    check("round 2 blocked during spawn grace", (not d.activate) and d.reason == "spawn grace", d.reason)
    # round-1 ack at t+3.2 started a60s cooldown -> expires t+63.2, before now
    d2 = sm.maybe_activate(now=t + 74.5)
    check("fires again in round 2 after cooldown", d2.activate and d2.round_no == 2, d2.reason)


def scenario_no_duplicate_across_ticks():
    print("\n[12] Duplicate activation requests prevented")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    first = sm.maybe_activate(now=t + 3.0)
    sm.on_request_sent(now=t + 3.0)
    results = [sm.maybe_activate(now=t + 3.0 + i * 0.1) for i in range(20)]
    check("exactly one activation decision", first.activate and not any(r.activate for r in results))
    # ack timeout: pending older than SKILL_ACK_TIMEOUT allows a retry
    late = sm.maybe_activate(now=t + 3.0 + CS.SKILL_ACK_TIMEOUT_S + 0.5)
    check("stale pending can retry after ack timeout", late.activate, late.reason)


def wire_roundtrip():
    print("\n[13] Wire round-trip of a CS frame (mock server bytes)")
    key = b"0" * 16
    mask = "01234"                       # match-code digits == header layout
    _, nr = E._sync_layouts_from_mask(mask)
    # server -> client spawn-points frame, as the mock would emit it
    # (msg_key is the separate first wire byte; cmd carries the full id)
    pkt = E._sync_build_packet(CS.CMD_SPAWN_POINTS & 0xFF, nr, 0, CS.CMD_SPAWN_POINTS, None, 1,
                               b"\x08\x01\x10\x02", key)
    f = E._sync_decode_packet(pkt, key, mask=mask, needed_cmds=E._UDP_NEEDED_CMDS)
    check("frame decodes", bool(f), str(f))
    check("cmd preserved", f and f["cmd"] == CS.CMD_SPAWN_POINTS)
    check("content preserved", f and f["content"] == b"\x08\x01\x10\x02")
    sm = fresh()
    sm.on_frame(f["cmd"], f["content"], now=time.time())
    check("state machine consumed decoded frame", sm.state == CS.SPAWN_PHASE and sm.round_no == 1)
    # non-needed cmd still returns a stub with empty content (no crash)
    g = E._sync_decode_packet(
        E._sync_build_packet(3001 & 0xFF, nr, 0, 3001, None, 1, b"\x01\x02", key),
        key, mask=mask, needed_cmds=E._UDP_NEEDED_CMDS)
    check("unknown cmd tolerated", g is None or g["cmd"] == 3001)


def wire_roundtrip_lifecycle_cmds():
    """cmd 4 / 103 / 101 / 107 / 393 through the REAL codec -> cs_sm.

    Offline mock-server bytes only — not a live-server test."""
    print("\n[13b] Wire round-trip: lifecycle cmds (4/103/101/107/393)")
    key = b"0" * 16
    mask = "01234"
    _, nr = E._sync_layouts_from_mask(mask)
    t = time.time()

    def wire(cmd, content):
        pkt = E._sync_build_packet(cmd & 0xFF, nr, 0, cmd, None, 1, content, key)
        return E._sync_decode_packet(pkt, key, mask=mask,
                                     needed_cmds=E._UDP_NEEDED_CMDS)

    # server disconnect (4) through the codec
    sm = fresh(t)
    start_round(sm, t, 1)
    f = wire(CS.CMD_BYEBYE, b"")
    check("cmd4 decodes on the wire", f and f["cmd"] == CS.CMD_BYEBYE, str(f))
    sm.on_frame(f["cmd"], f["content"], now=t + 5.0)
    check("cmd4 wire -> MATCH_END", sm.state == CS.MATCH_END, sm.state)

    # server match end (103)
    sm = fresh(t)
    start_round(sm, t, 1)
    f = wire(CS.CMD_MATCH_END, b"\x01")
    check("cmd103 decodes on the wire", f and f["cmd"] == CS.CMD_MATCH_END, str(f))
    sm.on_frame(f["cmd"], f["content"], now=t + 5.0)
    check("cmd103 wire -> MATCH_END", sm.state == CS.MATCH_END, sm.state)

    # identity capture (101) + own death (107) + revive (393), gate on
    sm = CS.CSMatchStateMachine(account_id="19398454470", now=t,
                                death_gate=True)
    sm.configure_skill(skill_id=CS.SKILL_HOMER, equipped=True)
    sm.on_joined(sm._t0)
    f = wire(CS.CMD_PLAYER_JOIN, _join101(19398454470, 0xABCDEF))
    check("cmd101 decodes on the wire", f and f["cmd"] == CS.CMD_PLAYER_JOIN, str(f))
    sm.on_frame(f["cmd"], f["content"], now=t + 0.2)
    check("identity captured via wire101", sm.self_full_id == 0xABCDEF,
          sm.self_full_id)
    start_round(sm, t, 1)
    f = wire(CS.CMD_PLAYER_DEAD, _tu(0xABCDEF))
    check("cmd107 decodes on the wire", f and f["cmd"] == CS.CMD_PLAYER_DEAD, str(f))
    sm.on_frame(f["cmd"], f["content"], now=t + 5.0)
    check("self_down via wire107", sm.self_down)
    d = sm.maybe_activate(now=t + 5.5)
    check("gate blocks via wire", not d.activate and d.reason == "self down",
          d.reason)
    f = wire(CS.CMD_NOTIFY_REVIVE, _tu(0xABCDEF))
    check("cmd393 decodes on the wire", f and f["cmd"] == CS.CMD_NOTIFY_REVIVE, str(f))
    sm.on_frame(f["cmd"], f["content"], now=t + 8.0)
    check("revive via wire393", not sm.self_down)
    check("counters wired", sm.self_down_events == 1 and sm.self_revive_events == 1,
          (sm.self_down_events, sm.self_revive_events))


def cs_cmds_in_needed_set():
    print("\n[14] CS messages are decoded by the UDP layer")
    for c in (248, 249, 250, 823, 415, 416, 463, 1435, 106, 168, 2010, 953, 466,
              130, 447, 448, 1901, 4, 101, 103, 107, 139, 256, 393):
        check(f"cmd {c} ({MESSAGE_ID_TO_NAME.get(c, '?')}) in _UDP_NEEDED_CMDS", c in E._UDP_NEEDED_CMDS)


def movement_and_death():
    print("\n[15] Movement gating + match end")
    t = time.time()
    sm = fresh(t)
    check("movement allowed pre-round (join liveness)", sm.allows_movement(now=t))
    start_round(sm, t, 1)
    check("movement in active round", sm.allows_movement(now=t + 2))
    sm.on_frame(CS.CMD_ROUND_RESULT, b"", now=t + 30)
    check("movement allowed after round result", sm.allows_movement(now=t + 31))
    sm.on_match_end(now=t + 120)
    check("match end recorded", sm.state == CS.MATCH_END)
    s = sm.summary()
    check("summary carries transitions", len(s["transitions"]) >= 3, s)


def burst_cadence():
    print("\n[16] Burst cadence (reference homer_config schedule)")
    (CS.BURST_FIRST_OFFSET_S, CS.BURST_DURATION_S, CS.BURST_PERIOD_S,
     CS.BURST_INTERVAL_S, CS.MAX_POSITION_AGE_S) = _REAL_BURST
    try:
        t = time.time()
        sm = fresh(t)
        start_round(sm, t, 1)
        sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 1.0)
        d0 = sm.maybe_activate(now=t + 3.0)
        check("pre-burst blocked", not d0.activate and d0.reason == "pre-burst", d0.reason)
        d1 = sm.maybe_activate(now=t + CS.BURST_FIRST_OFFSET_S)
        check("first burst window fires", d1.activate, d1.reason)
        sm.on_request_sent(now=t + CS.BURST_FIRST_OFFSET_S)
        d2 = sm.maybe_activate(now=t + CS.BURST_FIRST_OFFSET_S + 0.2)
        check("burst spacing blocks rapid retry", not d2.activate and d2.reason in ("burst spacing", "awaiting ack"), d2.reason)
        d3 = sm.maybe_activate(now=t + CS.BURST_FIRST_OFFSET_S + CS.BURST_DURATION_S + 1.0)
        check("closed window blocks", not d3.activate and d3.reason in ("burst closed", "awaiting ack", "cooldown", "effect active"), d3.reason)
    finally:
        (CS.BURST_FIRST_OFFSET_S, CS.BURST_DURATION_S, CS.BURST_PERIOD_S,
         CS.BURST_INTERVAL_S, CS.MAX_POSITION_AGE_S) = _REAL_BURST


def position_freshness():
    print("\n[17] Position freshness gate for skill content")
    CS.MAX_POSITION_AGE_S = _REAL_BURST[4]      # real5 s
    CS.BURST_FIRST_OFFSET_S = 0.0
    CS.BURST_DURATION_S = 1e9
    CS.BURST_PERIOD_S = 1e9
    CS.BURST_INTERVAL_S = 0.0
    try:
        t = time.time()
        sm = fresh(t)
        start_round(sm, t, 1)
        # own-state seen at t+1 only; attempt at t+10 -> position is9 s old
        d = sm.maybe_activate(now=t + 10.0)
        check("stale position blocks cast", not d.activate and d.reason == "stale position", d.reason)
        sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 9.9)
        d2 = sm.maybe_activate(now=t + 10.0)
        check("fresh position allows cast", d2.activate, d2.reason)
    finally:
        CS.MAX_POSITION_AGE_S = _REAL_BURST[4]
        CS.BURST_FIRST_OFFSET_S = 0.0
        CS.BURST_DURATION_S = 1e9
        CS.BURST_PERIOD_S = 1e9
        CS.BURST_INTERVAL_S = 0.0


def gri_phase_lifecycle():
    print("\n[18] cmd-1901 GRI phase lifecycle")
    import struct as _s

    def gri(round_no, phase, start=8, end=27):
        packed = (start << 32) | (phase << 16) | end
        body = bytearray()
        fields = bytes([2]) + CS._uleb(round_no) + bytes([3]) + CS._uleb(packed)
        body += _s.pack("<H", len(fields)) + fields
        return bytes(body)

    # genuine packed phase decodes; a small plain field3 does not
    p = CS.parse_gri_phase(gri(1, CS.PHASE_PREPARE))
    check("gri parses PREPARE", p == (CS.PHASE_PREPARE, 1), str(p))
    bad = bytearray(gri(1, 0))
    # rebuild field3 as plain small number (11) -> no phase
    fields = bytes([2]) + CS._uleb(1) + bytes([3]) + CS._uleb(11)
    bad = _s.pack("<H", len(fields)) + fields
    check("plain field3 ignored", CS.parse_gri_phase(bytes(bad)) is None)

    t = time.time()
    sm = fresh(t)
    sm.observe_phase(CS.PHASE_PREPARE, 1, now=t)
    check("PREPARE -> SPAWN_PHASE", sm.state == CS.SPAWN_PHASE and sm.round_no == 1)
    check("movement allowed in PREPARE (reference moves always)", sm.allows_movement(now=t))
    sm.observe_phase(CS.PHASE_FIGHT, 1, now=t + 24.0)
    check("FIGHT -> ACTIVE", sm.state == CS.ACTIVE)
    check("movement allowed in FIGHT", sm.allows_movement(now=t + 24.0))
    sm.observe_phase(CS.PHASE_ROUND_END, 1, now=t + 70.0)
    check("ROUND_END phase -> ROUND_END", sm.state == CS.ROUND_END)
    sm.observe_phase(CS.PHASE_PREPARE, 2, now=t + 80.0)
    check("new numbered round re-enters spawn", sm.state == CS.SPAWN_PHASE and sm.round_no == 2)
    sm.observe_phase(CS.PHASE_FIGHT, 2, now=t + 104.0)
    check("round 2 FIGHT re-activates", sm.state == CS.ACTIVE and sm.round_no == 2)
    # feeding through the wire path (decode -> on_frame) must not crash on 1901
    key = b"0" * 16
    mask = "01234"
    _, nr = E._sync_layouts_from_mask(mask)
    pkt = E._sync_build_packet(1901 & 0xFF, nr, 0, 1901, None, 1, gri(3, CS.PHASE_PREPARE), key)
    f = E._sync_decode_packet(pkt, key, mask=mask, needed_cmds=E._UDP_NEEDED_CMDS)
    check("1901 in needed set + decodes", bool(f) and f["cmd"] == 1901, str(f and f["cmd"]))
    ph = CS.parse_gri_phase(f["content"])
    check("decoded 1901 content parses", ph == (CS.PHASE_PREPARE, 3), str(ph))


def homer_content_bytes():
    print("\n[19] cmd-248 content builder (reference byte layout)")
    c = CS.build_homer_content(CS.SKILL_HOMER, 1000, -5, 6, -7)
    # uleb(5506) + uleb(0) + zigzag(1000,-5,6,-7) — NO player_id prefix
    def _u(n):
        o = bytearray()
        while n >= 0x80:
            o.append((n & 0x7F) | 0x80)
            n >>= 7
        o.append(n)
        return bytes(o)

    def _z(n):
        return _u((n << 1) ^ (n >> 63))
    expected = _u(5506) + _u(0) + _z(1000) + _z(-5) + _z(6) + _z(-7)
    check("content byte-exact vs reference layout", c == expected, c.hex())
    check("starts with skill id, not player id", c[:2] == _u(5506))
    c0 = CS.build_homer_content(CS.SKILL_HOMER, 0, 0, 0, 0, target_uid=0)
    check("self-cast target 0 present", c0[2:3] == b"\x00")


# --------------------------------------------------------------------- #
# Reference integration (FFGuildGloryBot cs_homer_lifecycle): server
# disconnect close + opt-in self-down gate.
def _tu(n):
    """Test-side unsigned varint."""
    o = bytearray()
    n = int(n)
    while n >= 0x80:
        o.append((n & 0x7F) | 0x80)
        n >>= 7
    o.append(n)
    return bytes(o)


def _join101(uid, full, name=b"BOT"):
    """cmd-101 body: uid, samo_id, full entity, zigzag(name len), name."""
    return _tu(uid) + _tu(7) + _tu(full) + _tu(len(name) * 2) + name


def _widen_burst():
    # These scenarios run after burst_cadence() restored the real cadence;
    # open the window wide so the gate assertions are the only blockers.
    (CS.BURST_FIRST_OFFSET_S, CS.BURST_DURATION_S, CS.BURST_PERIOD_S,
     CS.BURST_INTERVAL_S, CS.MAX_POSITION_AGE_S) = (0.0, 1e9, 1e9, 0.0, 1e9)


def scenario_server_byebye():
    print("\n[20] Server disconnect (cmd 4) closes the match")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    check("active round before byebye", sm.state == CS.ACTIVE, sm.state)
    sm.on_frame(CS.CMD_BYEBYE, b"", now=t + 5.0)
    check("cmd4 -> MATCH_END", sm.state == CS.MATCH_END, sm.state)
    check("movement gated after byebye", not sm.allows_movement(now=t + 6.0))
    check("byebye event recorded",
          any(e.kind == "server_disconnect4" for e in sm.events))
    d = sm.maybe_activate(now=t + 7.0)
    check("no activation after byebye", not d.activate and "state=" in d.reason,
          d.reason)
    # reference closes regardless of the current state
    sm2 = fresh(t)
    sm2.on_frame(CS.CMD_BYEBYE, b"", now=t + 1.0)
    check("byebye from LOBBY also closes", sm2.state == CS.MATCH_END, sm2.state)


def scenario_match_end_103():
    print("\n[20b] Server match-end (cmd 103) closes the state machine")
    t = time.time()
    sm = fresh(t)
    start_round(sm, t, 1)
    check("active round before end", sm.state == CS.ACTIVE, sm.state)
    sm.on_frame(CS.CMD_MATCH_END, b"\x01\x02", now=t + 30.0)
    check("cmd103 -> MATCH_END", sm.state == CS.MATCH_END, sm.state)
    check("end event recorded",
          any(e.kind == "server_end103" for e in sm.events))
    check("movement gated after end", not sm.allows_movement(now=t + 31.0))
    d = sm.maybe_activate(now=t + 31.5)
    check("no activation after end", not d.activate and "state=" in d.reason,
          d.reason)
    check("103 in decode set", CS.CMD_MATCH_END in E._UDP_NEEDED_CMDS)


def scenario_death_gate():
    print("\n[21] Reference self-down gate (HAZU_CS_DEATH_GATE=1)")
    _widen_burst()
    t = time.time()
    sm = CS.CSMatchStateMachine(account_id="19398454470", now=t,
                                death_gate=True)
    sm.configure_skill(skill_id=CS.SKILL_HOMER, equipped=True)
    sm.on_joined(sm._t0)
    check("gate enabled", sm.death_gate is True)
    sm.on_frame(CS.CMD_PLAYER_JOIN, _join101(19398454470, 0x12345),
                now=t + 0.2)
    check("self full id captured from cmd101",
          sm.self_full_id == 0x12345, sm.self_full_id)
    start_round(sm, t, 1)
    d0 = sm.maybe_activate(now=t + 3.0)
    check("fires while alive", d0.activate, d0.reason)
    # another player's death must not block us
    sm.on_frame(CS.CMD_PLAYER_DEAD, _tu(0x99999), now=t + 4.0)
    check("other death ignored", not sm.self_down)
    d1 = sm.maybe_activate(now=t + 6.5)
    check("still fires after other death", d1.activate, d1.reason)
    # our own death blocks casting
    sm.on_frame(CS.CMD_PLAYER_DEAD, _tu(0x12345), now=t + 7.0)
    check("self down tracked", sm.self_down)
    d2 = sm.maybe_activate(now=t + 7.5)
    check("blocked while self down",
          not d2.activate and d2.reason == "self down", d2.reason)
    # explicit revive reopens, but only after a fresh own-state
    sm.on_frame(CS.CMD_NOTIFY_REVIVE, _tu(0x12345), now=t + 8.0)
    check("revive clears self_down", not sm.self_down)
    d3 = sm.maybe_activate(now=t + 8.5)
    check("awaiting fresh self state",
          not d3.activate and d3.reason == "awaiting fresh self state",
          d3.reason)
    sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 9.0)
    d4 = sm.maybe_activate(now=t + 10.0)
    check("fires after fresh own-state", d4.activate, d4.reason)
    # a NEW numbered round (FIGHT) re-opens a self-down player too
    sm.on_frame(CS.CMD_PLAYER_DEAD, _tu(0x12345), now=t + 11.0)
    check("self down again", sm.self_down)
    sm.observe_phase(CS.PHASE_FIGHT, 2, now=t + 12.0)
    check("round change reopens (FIGHT)", not sm.self_down)
    d5 = sm.maybe_activate(now=t + 12.5)
    check("round reopen still awaits fresh state",
          not d5.activate and d5.reason == "awaiting fresh self state",
          d5.reason)
    sm.on_frame(CS.CMD_OWN_STATE, b"\x00\x02" + b"\x00" * 20, now=t + 13.0)
    d6 = sm.maybe_activate(now=t + 14.0)
    check("fires after round-reopen + fresh state", d6.activate, d6.reason)


def scenario_death_gate_off():
    print("\n[22] Death gate default OFF (tracking only, no enforcement)")
    _widen_burst()
    t = time.time()
    sm = CS.CSMatchStateMachine(account_id="19398454470", now=t)
    sm.configure_skill(skill_id=CS.SKILL_HOMER, equipped=True)
    sm.on_joined(sm._t0)
    check("gate off by default", sm.death_gate is False)
    sm.on_frame(CS.CMD_PLAYER_JOIN, _join101(19398454470, 0x12345),
                now=t + 0.2)
    start_round(sm, t, 1)
    sm.on_frame(CS.CMD_PLAYER_DEAD, _tu(0x12345), now=t + 4.0)
    check("self_down still tracked when gate off", sm.self_down)
    check("self-down event recorded",
          any(e.kind == "self_down" for e in sm.events))
    d = sm.maybe_activate(now=t + 5.0)
    check("gate off: still fires while self_down", d.activate, d.reason)


if __name__ == "__main__":
    ids()
    scenario_homer_equipped()
    scenario_wrong_character()
    scenario_skill_available()
    scenario_cooldown()
    scenario_spawn_phase()
    scenario_joining_own_state_active()
    scenario_round_transition()
    scenario_ack()
    scenario_fail()
    scenario_damage()
    scenario_target_event()
    scenario_round_completed()
    scenario_next_round_init()
    scenario_no_duplicate_across_ticks()
    wire_roundtrip()
    wire_roundtrip_lifecycle_cmds()
    cs_cmds_in_needed_set()
    movement_and_death()
    burst_cadence()
    scenario_server_byebye()
    scenario_match_end_103()
    scenario_death_gate()
    scenario_death_gate_off()
    position_freshness()
    gri_phase_lifecycle()
    homer_content_bytes()
    print(f"\n RESULT: {PASS}/{PASS + FAIL} checks passed" +
          ("   ✅ ALL GREEN" if FAIL == 0 else f"   ❌ {FAIL} FAILED: {FAILURES}"))
    sys.exit(0 if FAIL == 0 else 1)
