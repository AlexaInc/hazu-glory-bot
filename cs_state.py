"""
CS (Clash Squad) Ranked match state machine.

Dedicated CS lifecycle handling — deliberately NOT reusing BR assumptions.
BR is a single continuous round; CS is a sequence of rounds separated by
spawn/buy phases, with per-round active-skill availability.

Evidence / status markers used by this module
=============================================
Message ids come from the in-repo protocol catalog (message_ids.py):

  JOIN_MATCH_PREPARE   447  - sent by us at match startup (thunder packet)
  JOIN_MATCH_POST      448  - sent by us at match startup (sharma packet)
  JOIN_MATCH_FINISHED  130  - S2C join completion
  CS_TEAM_SPAWN_POINTS_INDEX 1435 - S2C spawn-point assignment (spawn phase)
  CS_CURROUND_RESULT   415  - S2C round result (round end)
  CS_CURROUND_SPECTATOR_RESULT 416 - S2C round result (spectator)
  CSSO_ROUND_RESULT    463  - S2C round result variant
  USE_ACTIVE_SKILL     248  - C2S active-skill activation request
  USE_ACTIVE_SKILL_FAIL 823 - S2C activation rejected
  SYNC_ACTIVE_SKILL_STATE 250 - S2C skill state (active/cooldown) sync
  TAKE_DAMAGE 106 / SHOW_DAMAGE 168 / PLAYER_HURT 2010 - damage events
  EXECUTE_KILL 953 / CSSO_PLAYERKILLINFO 466 / KILLER_UPDATE 641 - kills

Verified (from public Garena/community documentation)
====================================================
- Homer's active skill is "Senses Shockwave": drone toward nearest enemy
  within 100 m frontal, 5 m pulse,25 damage,5 s effect (sources:
  Garena patch notes ff.garena.com, gamingonphone, Liquipedia).
- Cooldown: level6 =90 s originally; Garena Jan-2024 patch changed it to
  60 s (official patch notes). This module uses HOMER_COOLDOWN_S below.
- CS ranked is included in Garena's emulator matchmaking pool (BR+CS ranked).

Assumptions (marked, not verified live yet)
===========================================
- SPAWN_PHASE -> ACTIVE transition: first valid own player-state (2001)
  sync observed after spawn assignment. Configurable via
  `active_markers` so live evidence can add a better marker.
- Round-to-round skill availability: tracked per round; reset on round
  transition (matches CS conventions; refined from live250/823 payloads
  when captured).
- Skill request payload framing lives in br_engine (`build_active_skill_use`);
  this module only DECIDES when activation is legal.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

# --- message ids (resolved from the repo catalog at import) ---------------
from message_ids import MESSAGE_ID_TO_NAME

def _mid(name: str) -> Optional[int]:
    for k, v in MESSAGE_ID_TO_NAME.items():
        if v == name:
            return k
    return None

CMD_JOIN_PREPARE = _mid('RUDP_JOIN_MATCH_PREPARE')          # 447
CMD_JOIN_POST = _mid('RUDP_JOIN_MATCH_POST')                # 448
CMD_JOIN_FINISHED = _mid('RUDP_JOIN_MATCH_FINISHED')        # 130
CMD_SPAWN_POINTS = _mid('RUDP_S2C_SYNC_CS_TEAM_SPAWN_POINTS_INDEX')  # 1435
CMD_ROUND_RESULT = _mid('RUDP_CS_CURROUND_RESULT')          # 415
CMD_ROUND_RESULT_SPEC = _mid('RUDP_CS_CURROUND_SPECTATOR_RESULT')     # 416
CMD_ROUND_RESULT_CSSO = _mid('RUDP_SYNC_CSSO_ROUND_RESULT')          # 463
CMD_USE_SKILL = _mid('RUDP_USE_ACTIVE_SKILL')               # 248
CMD_STOP_SKILL = _mid('RUDP_STOP_ACTIVE_SKILL')             # 249
CMD_SKILL_STATE = _mid('RUDP_SYNC_ACTIVE_SKILL_STATE')      # 250
CMD_SKILL_FAIL = _mid('RUDP_USE_ACTIVE_SKILL_FAIL')         # 823
CMD_TAKE_DAMAGE = _mid('RUDP_TAKE_DAMAGE')                  # 106
CMD_SHOW_DAMAGE = _mid('RUDP_SHOW_DAMAGE')                  # 168
CMD_PLAYER_HURT = _mid('UDP_PLAYER_HURT')                   # 2010
CMD_EXECUTE_KILL = _mid('RUDP_EXECUTE_KILL')                # 953
CMD_KILLINFO = _mid('RUDP_S2C_CSSO_PLAYERKILLINFO')         # 466
CMD_KILLER_UPDATE = _mid('RUDP_S2C_KILLER_UPDATE')          # 641
CMD_OWN_STATE = 2001  # UDP_PLAYER_STATE_SYNC (own player-state)
# Phase variants of the own-state body (server switches when a CS round is
# live). Feeding them keeps last_own_state_at honest and lets ROUND_END ->
# ACTIVE progress on fresh state instead of stalling at round1.
CMD_OWN_STATE_WAITING = _mid('UDP_PLAYER_STATE_SYNC_WAITINGPHASE') or 2038
CMD_OWN_STATE_INLEAGUE = _mid('UDP_PLAYER_STATE_SYNC_InLeague') or 2054
# Reference cs_homer_lifecycle (FFGuildGloryBot) integration:
#   4   = server disconnect  -> close the match (they close on 4 or 103)
#   101 = RUDP_PLAYER_JOIN   -> carries OUR full entity id (uid match)
#   107/139/256 = death states of a subject entity (leading varint)
#   393 = RUDP_NOTIFYREVIVE  -> subject revived
CMD_BYEBYE = _mid('UDP_BYEBYE')                                # 4
CMD_MATCH_END = _mid('RUDP_MATCH_END')                         # 103
CMD_PLAYER_JOIN = _mid('RUDP_PLAYER_JOIN')                     # 101
CMD_PLAYER_DEAD = _mid('RUDP_DEAD')                            # 107
CMD_KNOCK_DOWN = _mid('RUDP_KNOCK_DOWN')                       # 139
CMD_PENDING_REVIVE = _mid('RUDP_PLAYER_Notify_Enter_PENDING_REVIVE')  # 256
CMD_NOTIFY_REVIVE = _mid('RUDP_NOTIFYREVIVE')                  # 393
# Gun play (ref toolsudp ActiveSession / capture "fire 104/105"): the C2S
# cmds that actually DEAL damage. The old build only moved + cast Homer —
# skill bodies deal no bullet damage, so guild avg-damage never moved.
CMD_PICKUP = _mid('RUDP_PICKUP_INVENTORY')                 # 111
CMD_PURCHASE = _mid('RUDP_PURCHASE_CSITEMS')               # 413
CMD_CHANGE_INVENTORY = _mid('RUDP_CHANGE_INVENTORY_ON_HAND')  # 108
CMD_START_FIRE = _mid('RUDP_START_FIRE')                   # 104
CMD_STOP_FIRE = _mid('RUDP_STOP_FIRE')                     # 105
# ref toolsudp/config constants (homer_player/config.py + toolsudp.py)
WEAPON_ITEM_MAX = 200
CLIP_SIZE = 30
FIRE_REACH_DISTANCE = 2500.0
FIRE_INTERVAL_S = 1.0
FIRE_BURST_TICKS = 6
CS_BUY_ITEMS = ((25, 1), (33, 2), (305, 2))  # ref config.Buy_Items
_DEATH_CMDS = frozenset((CMD_PLAYER_DEAD, CMD_KNOCK_DOWN, CMD_PENDING_REVIVE))
_REVIVE_CMDS = frozenset((CMD_NOTIFY_REVIVE,))

# Homer "Senses Shockwave" — verified public values.
HOMER_COOLDOWN_S = 60.0     # lv6 after Garena Jan-2024 patch (was 90 s)
HOMER_EFFECT_S = 5.0        # effect duration (all levels)
SKILL_ACK_TIMEOUT_S = 3.0   # local single-flight guard
SKILL_FAIL_BACKOFF_S = 5.0  # after an explicit server reject
ACTIVE_GRACE_S = 2.0        # min time in ACTIVE before first activation

# Skill ids — verified from the public reference implementation
# (projectgtp/FFGuildGloryBot homer_source.py / homer_auto_equip.py):
SKILL_HOMER = 5506
HOMER_CHARACTER = 102000037

# Burst cadence — from the reference homer_config.py (their observed live
# schedule: attempts every 0.5 s inside a 4 s window opening 5 s after
# join, then a new window every 25 s, max 8 attempts per window).
BURST_FIRST_OFFSET_S = 5.0
BURST_DURATION_S = 4.0
BURST_INTERVAL_S = 0.5
BURST_PERIOD_S = 25.0
BURST_MAX_ATTEMPTS = 8
MAX_POSITION_AGE_S = 5.0    # skill content must use a fresh self position

# Match phase (cmd 1901 GRI sync) — parse spec from the reference
# (ff_udp.get_match_phase, confirmed against a Clash Squad capture):
# field 2 = round number; field 3 = start<<32 | phase<<16 | end (only
# genuine packed values >= 0x10000); phase 1 = PREPARE (buy/spawn),
# 3 = FIGHT, 5 = ROUND_END.
PHASE_PREPARE = 1
PHASE_FIGHT = 3
PHASE_ROUND_END = 5
CMD_GRI_SYNC = 1901


def _uleb(value: int) -> bytes:
    out = bytearray()
    value = int(value)
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value & 0x7F)
    return bytes(out)


def _zigzag(value: int) -> bytes:
    v = int(value)
    return _uleb((v << 1) ^ (v >> 63))


def _death_gate_default() -> bool:
    """HAZU_CS_DEATH_GATE=1 enables the reference self-down skill gate.

    Default OFF: the reference's own status line reports its Homer
    activation as unverified, so the gate ships as an opt-in while our
    own live cast verification ([CS-SKILL]) is still pending. Tracking
    of self-down state always runs (diagnostic events); only the
    maybe_activate enforcement is gated."""
    return os.environ.get('HAZU_CS_DEATH_GATE', '').strip().lower() in (
        '1', 'true', 'yes', 'on')


def _read_varint_strict(buf: bytes, at: int = 0) -> Optional[tuple]:
    """Bounded canonical uint64 — port of reference cs_entity.read_uint."""
    if not isinstance(buf, (bytes, bytearray)):
        return None
    value = start = at
    value = 0
    for shift in range(0, 70, 7):
        if at >= len(buf):
            return None
        byte = buf[at]
        at += 1
        value |= (byte & 127) << shift
        if byte < 128:
            if value >= 1 << 64 or at - start != max(1, (value.bit_length() + 6) // 7):
                return None
            return value, at
    return None


def _subject_entity(content: bytes) -> Optional[int]:
    """Leading entity varint of a death/revive frame (reference subject)."""
    got = _read_varint_strict(content, 0)
    if got is None:
        return None
    value, _ = got
    return value or None


def _join_identity(content: bytes) -> Optional[tuple]:
    """cmd-101 prefix: uid, samo_id, full entity, zigzag name len, name.

    Port of reference cs_entity.join_identity — returns (uid, full)."""
    got = _read_varint_strict(content, 0)
    if got is None:
        return None
    uid, at = got
    got = _read_varint_strict(content, at)
    if got is None:
        return None
    _, at = got
    got = _read_varint_strict(content, at)
    if got is None:
        return None
    full, at = got
    got = _read_varint_strict(content, at)
    if got is None:
        return None
    raw_length, at = got
    length = (raw_length >> 1) ^ -(raw_length & 1)
    if not 0 <= length <= len(content) - at:
        return None
    return uid, full


def build_homer_content(skill_id: int, tick: int, x: int, y: int, z: int,
                        target_uid: int = 0) -> bytes:
    """C2S cmd-248 body — byte-for-byte the reference build_homer_content:
    uleb(skill_id) + uleb(target_uid=0 self-cast) + zigzag(tick, x, y, z).
    Deliberately NO player_id field (a leading player_id makes the server
    drop the packet — reference note)."""
    return (_uleb(skill_id) + _uleb(target_uid)
            + _zigzag(tick) + _zigzag(x) + _zigzag(y) + _zigzag(z))


def _crc16_ccitt(data: bytes) -> int:
    """CRC-16/AUG-CCITT: init 0xFFFF, poly 0x1021, no final xor, MSB-first.
    Trailer algorithm of the working Homer cast body (ref ff_udp)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if (crc & 0x8000) else (crc << 1)
            crc &= 0xFFFF
    return crc


def build_homer_cast_body(player_id: int, skill_id: int, x: int, y: int,
                          z: int, target_id: int) -> bytes:
    """C2S cmd-248 Homer cast body — byte-for-byte the layout the reference
    fires in real matches (ff_udp.build_cs_homer_cast_body, ported from
    skilluse.py HomorSkill.build_packet_body):

        uleb(player_id) + uleb(skill_id)
        + uleb(aim_x) + uleb(aim_y) + uleb(aim_z)  (raw varints, no zigzag)
        + 3 x sint16(0)                             (6 zero bytes)
        + uleb(target_id)                           (enemy full fid)
        + crc16_ccitt(body) big-endian              (2-byte trailer)

    The server silently drops the old css3-style body (uleb skill +
    uleb target + zigzag tick/xyz, build_homer_content) — deep-dive
    2026-12-15: our skill acks were 1/11 with that body, and a correct
    cast is what deals the 25-damage skill hit to one enemy. aim and
    target MUST be the enemy's position and full entity id.
    """
    o = bytearray()
    o += _uleb(int(player_id) & 0xFFFFFFFFFFFFFFFF)
    o += _uleb(int(skill_id) & 0xFFFFFFFFFFFFFFFF)
    o += _uleb(int(x) & 0xFFFFFFFFFFFFFFFF)
    o += _uleb(int(y) & 0xFFFFFFFFFFFFFFFF)
    o += _uleb(int(z) & 0xFFFFFFFFFFFFFFFF)
    o += b"\x00" * 6
    o += _uleb(int(target_id) & 0xFFFFFFFFFFFFFFFF)
    o += _crc16_ccitt(bytes(o)).to_bytes(2, "big")
    return bytes(o)


def build_purchase(item_id: int, quantity: int = 1) -> bytes:
    """C2S cmd-413 body — byte-identical to ref tools.build_purchase
    (plain uleb: field0=0, field2, item, quantity)."""
    return _uleb(0) + _uleb(2) + _uleb(item_id) + _uleb(quantity)


def build_switch_weapon(player_id: int, unique_id: int) -> bytes:
    """C2S cmd-108 body — ref tools.build_switch_weapon."""
    return _uleb(player_id) + _uleb(unique_id)


def build_start_fire(player_id: int, weapon_unique: int, tick: int,
                     state: int = 1) -> bytes:
    """C2S cmd-104 body — ref tools.build_start_fire (4 trailing zeros)."""
    return (_uleb(player_id) + _uleb(weapon_unique) + _uleb(tick)
            + _uleb(state) + bytes(4))


def build_stop_fire(player_id: int, weapon_unique: int, ammo: int,
                    tick: int) -> bytes:
    """C2S cmd-105 body — ref tools.build_stop_fire (4 trailing zeros)."""
    return (_uleb(player_id) + _uleb(weapon_unique) + _uleb(ammo)
            + _uleb(tick) + bytes(4))


def parse_pickup(content: bytes):
    """C2S/S2C cmd-111 body -> (player_id, unique_id, item_id) or None.

    ref tools.parse_pickup: three plain ulebs; None on any truncation."""
    if not content:
        return None
    pos = 0
    vals = []
    for _ in range(3):
        v, pos = _read_varint(content, pos)
        if v is None:
            return None
        vals.append(int(v))
    return vals[0], vals[1], vals[2]


def _read_varint(buf: bytes, pos: int):
    r = s = 0
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        r |= (b & 0x7F) << s
        if not (b & 0x80):
            return r, pos
        s += 7
    return None, pos


def parse_gri_phase(body: bytes):
    """Parse a cmd-1901 GRI block -> (phase, round_no) or None.

    Layout (reference parse_gri_block, confirmed on a CS capture):
    u16 blockLen, then runs of u8 fieldId + varint value. Field 2 = round,
    field 3 = packed(start<<32 | phase<<16 | end); only values >= 0x10000
    are genuine phases (the first GRI of a match carries a plain small
    number in field 3 and must be ignored).
    """
    if body is None or len(body) < 4:
        return None
    import struct as _st
    block_len = _st.unpack_from('<H', body, 0)[0]
    pos = 2  # skip u16 blockLen
    fields = {}
    n = min(2 + block_len, len(body))  # reference: end = min(2 + bl, len)
    while pos < n:
        fid = body[pos]
        pos += 1
        val, pos = _read_varint(body, pos)
        if val is None:
            break
        fields[fid] = val
    if 3 not in fields:
        return None
    packed = fields[3]
    if packed < 0x10000:
        return None
    phase = (packed >> 16) & 0xFFFF
    return phase, fields.get(2)

# States
LOBBY = 'LOBBY'
JOINING = 'JOINING'
SPAWN_PHASE = 'SPAWN_PHASE'
ACTIVE = 'ACTIVE'
ROUND_END = 'ROUND_END'
MATCH_END = 'MATCH_END'


@dataclass
class SkillDecision:
    """What the state machine says to do about the active skill now."""
    activate: bool = False
    reason: str = ''
    round_no: int = 0
    skill_id: Optional[int] = None


@dataclass
class CSEvent:
    kind: str          # 'transition' | 'skill_ack' | 'skill_fail' | 'damage' | 'kill' | 'round_result'
    data: Dict[str, Any] = field(default_factory=dict)
    t: float = 0.0


class CSMatchStateMachine:
    """Round/phase/skill tracking for one CS match session.

    Feed every decoded UDP frame via on_frame(); ask maybe_activate() once
    per loop tick for the skill decision; read allows_movement() to gate
    auto-movement during the spawn/buy phase.
    """

    def __init__(self, account_id: str = '', now: Optional[float] = None,
                 log: Optional[Callable[[str], None]] = None,
                 death_gate: Optional[bool] = None):
        self.account_id = str(account_id)
        self.state = LOBBY
        self.round_no = 0
        self.spawn_points_seen = False
        self.active_since: Optional[float] = None
        self.round_active_at: Optional[float] = None
        self.round_end_at: Optional[float] = None
        self.match_end_at: Optional[float] = None
        self.events: List[CSEvent] = []
        self.transitions: List[tuple] = []
        self.damage_events = 0
        self.kill_events = 0
        self.skill_acks = 0
        self.skill_fails = 0
        self.skill_activations = 0
        self.skill_state_foreign = 0   # cmd-250 broadcasts with no request in flight
        self.self_down_events = 0      # own death attributed (ref death gate)
        self.self_revive_events = 0    # own revive attributed (393 / round change)
        self.last_own_state_at: Optional[float] = None
        # gun-play bookkeeping (ref toolsudp ActiveSession)
        self.gri_phase: Optional[int] = None   # raw GRI: 1 prepare/3 fight/5 end
        self.weapon_unique: Optional[int] = None  # first own weapon pickup <=200
        self.own_pickups = 0
        self.fire_bursts = 0
        # uid -> full entity id for EVERY join broadcast (enemy fid for the
        # skill cast body's target field; ref skilluse rec["fid"]).
        self.player_full_by_uid: Dict[str, int] = {}
        # death-gate bookkeeping (reference cs_homer_lifecycle CSHomerLife)
        self.death_gate = _death_gate_default() if death_gate is None else bool(death_gate)
        self.self_down = False
        self.self_full_id: Optional[int] = None
        self._revive_pos_at: Optional[float] = None
        # skill bookkeeping
        self.skill_equipped = True          # set False for wrong-character tests
        self.skill_id: Optional[int] = None  # set by configure_skill()
        self.mode_label = ''                 # set by configure_skill() (CS_RANKED / CS_NORMAL)
        self.cooldown_s = HOMER_COOLDOWN_S
        self.cooldown_ready_at = 0.0
        self.skill_active_until = 0.0
        self._pending_since: Optional[float] = None
        # join/burst bookkeeping (reference cadence, see module constants)
        self.joined_at: Optional[float] = None
        self._burst_window = -1
        self._burst_attempts = 0
        self._last_attempt_at: Optional[float] = None
        self._log = log or (lambda s: None)
        self._t0 = now if now is not None else time.time()

    # ------------------------------------------------------------------ #
    def configure_skill(self, skill_id: Optional[int], equipped: bool = True,
                        cooldown_s: float = HOMER_COOLDOWN_S,
                        mode_label: str = '') -> None:
        self.skill_id = skill_id
        self.skill_equipped = bool(equipped)
        self.cooldown_s = float(cooldown_s)
        # Queue tag for evidence: per-match instances keep CS Ranked and
        # Normal CS state isolated even though the class is shared.
        self.mode_label = str(mode_label or '')

    def _set_state(self, new_state: str, now: float, why: str) -> None:
        if new_state == self.state:
            return
        self.transitions.append((now, self.state, new_state, why))
        old = self.state
        self.state = new_state
        self._log(f'[CS] {self.account_id}: {old} -> {new_state} ({why})')
        self.events.append(CSEvent('transition', {'from': old, 'to': new_state, 'why': why}, now))
        if new_state == ACTIVE:
            self.active_since = now
            self.round_active_at = now
        elif new_state == SPAWN_PHASE:
            self.spawn_points_seen = True
            self.active_since = None
        elif new_state == ROUND_END:
            self.round_end_at = now
        elif new_state == MATCH_END:
            self.match_end_at = now

    # ------------------------------------------------------------------ #
    def on_frame(self, cmd: int, content: bytes, now: Optional[float] = None) -> None:
        now = now if now is not None else time.time()
        if cmd == CMD_BYEBYE:
            # Reference cs_homer_lifecycle.observe_frame: command 4 is a
            # server disconnect and closes the match (alongside cmd 103).
            # Movement/skill gates then behave exactly as at MATCH_END.
            self.events.append(CSEvent('server_disconnect4',
                                       {'round': self.round_no}, now))
            self._set_state(MATCH_END, now, 'server_disconnect4')
            return
        if cmd == CMD_MATCH_END:
            # Server-ended match (the reference closes on 103 too). The
            # br_engine dispatch tears the socket down right after this;
            # transitioning here keeps the state machine + summary honest.
            self.events.append(CSEvent('server_end103',
                                       {'round': self.round_no}, now))
            self._set_state(MATCH_END, now, 'server_end103')
            return
        if cmd == CMD_PLAYER_JOIN:
            # Capture OUR full entity id from the join broadcast so death
            # frames can be attributed (reference join_identity). A uid we
            # cannot parse against this account leaves the id unknown and
            # the death attribution fail-open, never fail-closed.
            try:
                ident = _join_identity(content)
                if ident is not None:
                    uid, full = ident
                    self.player_full_by_uid[str(uid)] = int(full)
                    if str(uid) == self.account_id:
                        self.self_full_id = int(full)
            except Exception:
                pass
            return
        if cmd == CMD_PICKUP:
            # ref ActiveSession.on_pickup: track OUR weapon instance so the
            # combat loop can fire with it. Item ids <= WEAPON_ITEM_MAX are
            # weapons (ref); everything else is logged for id-structure
            # evidence (first 6 own pickups).
            try:
                parsed = parse_pickup(content)
            except Exception:
                parsed = None
            if parsed is not None:
                pid, unique_id, item_id = parsed
                if self.self_full_id is not None and pid == self.self_full_id:
                    self.own_pickups += 1
                    if item_id <= WEAPON_ITEM_MAX and self.weapon_unique is None:
                        self.weapon_unique = int(unique_id)
                        self._log(f'[CS] {self.account_id}: weapon unique='
                                  f'{unique_id} item={item_id} (pickup)')
                    elif self.own_pickups <= 6:
                        self._log(f'[CS] {self.account_id}: pickup unique='
                                  f'{unique_id} item={item_id}')
            return
        if cmd in _DEATH_CMDS or cmd in _REVIVE_CMDS:
            # Reference CSHomerLife: a death/revive frame whose leading
            # entity varint is OUR full id toggles self_down; only an
            # explicit 393 or a NEW numbered round (PREPARE/FIGHT) revives,
            # and only a fresh own-state then re-opens the skill.
            # Tracking always runs (diagnostic events); enforcement in
            # maybe_activate is opt-in via HAZU_CS_DEATH_GATE.
            subject = _subject_entity(content)
            if (subject is not None and self.self_full_id is not None
                    and subject == self.self_full_id):
                if cmd in _REVIVE_CMDS:
                    if self.self_down:
                        self.self_down = False
                        self._revive_pos_at = now
                        self.self_revive_events += 1
                        self.events.append(CSEvent(
                            'self_revive', {'round': self.round_no}, now))
                elif not self.self_down:
                    self.self_down = True
                    self._revive_pos_at = None
                    self.self_down_events += 1
                    self.events.append(CSEvent(
                        'self_down', {'cmd': cmd, 'round': self.round_no}, now))
            return
        if cmd in (CMD_OWN_STATE, CMD_OWN_STATE_WAITING, CMD_OWN_STATE_INLEAGUE):
            self.last_own_state_at = now
            # spawn -> active: the server started simulating our player
            if self.state == SPAWN_PHASE and self.round_no >= 1:
                self._set_state(ACTIVE, now, 'own-state sync flowing')
                return
            # Live-verified path (2026-12-11): cmd-1435 spawn-points are
            # NEVER sent to our client — the reference bot does not even
            # decode them — so waiting for SPAWN_PHASE deadlocks forever.
            # The server's own-state echo (2001 with an assigned slot,
            # pos flowing) is the verified "server is simulating us"
            # signal and matches the reference's joined_at gating.
            if self.state == JOINING:
                if self.round_no < 1:
                    self.round_no = 1
                self._set_state(ACTIVE, now, 'own-state flowing (join complete)')
                return
            if self.state == ROUND_END and self.round_no >= 1:
                # Assumption (marked): between rounds the own-state keeps
                # flowing; after a round result the next sustained flow is
                # taken as the next round becoming active.
                self.round_no += 1
                self._set_state(ACTIVE, now, f'round {self.round_no} active (own-state)')
                return
            return
        if cmd in (CMD_JOIN_PREPARE, CMD_JOIN_POST) and self.state == LOBBY:
            self._set_state(JOINING, now, 'startup join sent')
            return
        if cmd == CMD_JOIN_FINISHED and self.state in (LOBBY, JOINING):
            self._set_state(JOINING, now, 'server join finished')
            return
        if cmd == CMD_SPAWN_POINTS:
            # entering (or re-entering) a round's spawn/buy phase
            self.round_no += 1
            self._set_state(SPAWN_PHASE, now, f'spawn points for round {self.round_no}')
            return
        if cmd in (CMD_ROUND_RESULT, CMD_ROUND_RESULT_SPEC, CMD_ROUND_RESULT_CSSO):
            self.events.append(CSEvent('round_result', {'round': self.round_no}, now))
            self._set_state(ROUND_END, now, 'round result')
            return
        if cmd == CMD_SKILL_STATE:
            # The server streams OTHER players' skill-state frames too —
            # live runs saw 145x cmd-250 with zero casts of ours. Treating
            # those as our ack refreshed cooldown/effect forever and
            # blocked activation completely. Only a frame arriving while
            # OUR request is in flight is an ack.
            if self._pending_since is None:
                self.skill_state_foreign += 1
                self.events.append(CSEvent('skill_state_foreign', {'round': self.round_no}, now))
                return
            # server confirms our skill is running (or reports its state)
            self.skill_acks += 1
            self.skill_active_until = now + HOMER_EFFECT_S
            self.cooldown_ready_at = now + self.cooldown_s
            self._pending_since = None
            self.events.append(CSEvent('skill_ack', {'round': self.round_no}, now))
            self._log(f'[CS] {self.account_id}: skill ACK (round {self.round_no})')
            return
        if cmd == CMD_SKILL_FAIL:
            if self._pending_since is None:
                # foreign skill-fail broadcast — not ours, ignore
                return
            self.skill_fails += 1
            self._pending_since = None
            # do not re-attempt immediately; server rejected this window
            self.cooldown_ready_at = max(self.cooldown_ready_at, now + SKILL_FAIL_BACKOFF_S)
            self.events.append(CSEvent('skill_fail', {'round': self.round_no}, now))
            self._log(f'[CS] {self.account_id}: skill FAIL (round {self.round_no})')
            return
        if cmd == CMD_USE_SKILL:
            # Server CAST ACK (reference ff skilluse.py: inbound cmd248 ->
            # mark_accepted): our reliable cmd248 cast came back. Only
            # counts while OUR request is in flight — like CMD_SKILL_STATE
            # above, a stray248 must not refresh state.
            if self._pending_since is None:
                self.skill_state_foreign += 1
                self.events.append(CSEvent('skill_state_foreign', {'round': self.round_no}, now))
                return
            self.skill_acks += 1
            self.skill_active_until = now + HOMER_EFFECT_S
            self.cooldown_ready_at = now + self.cooldown_s
            self._pending_since = None
            self.events.append(CSEvent('skill_ack', {'round': self.round_no, 'via': 'cmd248'}, now))
            self._log(f'[CS] {self.account_id}: skill ACK via cmd248 (round {self.round_no})')
            return
        if cmd in (CMD_TAKE_DAMAGE, CMD_SHOW_DAMAGE, CMD_PLAYER_HURT):
            self.damage_events += 1
            self.events.append(CSEvent('damage', {'cmd': cmd}, now))
            return
        if cmd in (CMD_EXECUTE_KILL, CMD_KILLINFO, CMD_KILLER_UPDATE):
            self.kill_events += 1
            self.events.append(CSEvent('kill', {'cmd': cmd}, now))
            return

    # ------------------------------------------------------------------ #
    def allows_movement(self, now: Optional[float] = None) -> bool:
        """Movement is held only after MATCH_END.

        Evidence-driven change (live CS runs,2026-12-11): after
        cmd-130 JOIN_MATCH_FINISHED the server pushes the match data dump
        and then waits for OUR cmd-2001 position traffic — it never sends
        the own-state echo (slot + server_pos) until we do. With an
        ACTIVE-only gate the bot deadlocks in LOBBY forever (observed:
        no S2C 2001 in any pre-fix session, all matches idle-dying).
        The reference CS bot runs its movement loop from connection time
        ungated ("movement active (INSIDE + orbit + skill)"), while
        actions/skills keep their own phase guards. Skill activation
        remains strictly gated by maybe_activate()."""
        return self.state != MATCH_END

    def on_match_end(self, now: Optional[float] = None) -> None:
        self._set_state(MATCH_END, now if now is not None else time.time(), 'udp match end')

    def on_joined(self, now: Optional[float] = None) -> None:
        """Startup delivered — anchors the skill burst schedule."""
        if self.joined_at is None:
            self.joined_at = now if now is not None else time.time()

    def observe_phase(self, phase: int, round_no: Optional[int],
                      now: Optional[float] = None) -> None:
        """cmd-1901 GRI phase — the authoritative CS round lifecycle.

        PREPARE(1) = spawn/buy (movement + skill blocked), FIGHT(3) =
        round active, ROUND_END(5) = between rounds. A new numbered round
        always re-enters the spawn phase.
        """
        now = now if now is not None else time.time()
        self.gri_phase = int(phase)
        if round_no is not None and round_no > 0 and round_no != self.round_no:
            # numbered round change: re-arm for the new round
            self.round_no = int(round_no)
            # Reference CSHomerLife: a NEW numbered round re-opens a
            # self-down player — but only in PREPARE/FIGHT, and only a
            # fresh own-state then re-opens the skill (_revive_pos_at).
            if self.self_down and phase in (PHASE_PREPARE, PHASE_FIGHT):
                self.self_down = False
                self._revive_pos_at = now
            if phase == PHASE_FIGHT:
                self._set_state(ACTIVE, now, f'gri FIGHT round {self.round_no}')
                return
            self._set_state(SPAWN_PHASE, now, f'gri new round {self.round_no}')
            return
        if phase == PHASE_PREPARE:
            if self.round_no < 1:
                self.round_no = max(self.round_no, 1)
            self._set_state(SPAWN_PHASE, now, 'gri PREPARE (buy/spawn)')
        elif phase == PHASE_FIGHT:
            if self.round_no < 1:
                self.round_no = max(self.round_no, 1)
            self._set_state(ACTIVE, now, 'gri FIGHT')
        elif phase == PHASE_ROUND_END:
            self._set_state(ROUND_END, now, 'gri ROUND_END')

    # ------------------------------------------------------------------ #
    def maybe_activate(self, now: Optional[float] = None) -> SkillDecision:
        """Decide, once, whether to send the active-skill request now.

        Guards (all required):
          - character/skill configuration is valid (Homer equipped)
          - round is ACTIVE (never during spawn/buy or round end)
          - past the post-spawn grace window
          - cooldown elapsed and effect not still running
          - no request already in flight (single-flight, anti-duplicate)
          - not already used this round (unless the server re-armed us,
            which resets round_skill_used via ACK/round transition)
        """
        now = now if now is not None else time.time()
        if not self.skill_equipped or self.skill_id is None:
            return SkillDecision(False, 'skill not configured', self.round_no)
        if self.state != ACTIVE:
            return SkillDecision(False, f'state={self.state}', self.round_no)
        # reference self-down gate (opt-in, HAZU_CS_DEATH_GATE): never cast
        # while dead, and after a revive/round-reopen wait for one FRESH
        # own-state observation before casting again.
        if self.death_gate and self.self_down:
            return SkillDecision(False, 'self down', self.round_no)
        if (self.death_gate and self._revive_pos_at is not None
                and (self.last_own_state_at is None
                     or self.last_own_state_at < self._revive_pos_at)):
            return SkillDecision(False, 'awaiting fresh self state', self.round_no)
        if self.round_active_at is None or now - self.round_active_at < ACTIVE_GRACE_S:
            return SkillDecision(False, 'spawn grace', self.round_no)
        if self._pending_since is not None and now - self._pending_since < SKILL_ACK_TIMEOUT_S:
            return SkillDecision(False, 'awaiting ack', self.round_no)
        if now < self.cooldown_ready_at:
            return SkillDecision(False, 'cooldown', self.round_no)
        if now < self.skill_active_until:
            return SkillDecision(False, 'effect active', self.round_no)
        # join anchor + burst cadence (reference homer_config schedule)
        if self.joined_at is None:
            return SkillDecision(False, 'not joined', self.round_no)
        since_join = now - self.joined_at
        if since_join < BURST_FIRST_OFFSET_S:
            return SkillDecision(False, 'pre-burst', self.round_no)
        window = int((since_join - BURST_FIRST_OFFSET_S) // BURST_PERIOD_S)
        in_window = (since_join - BURST_FIRST_OFFSET_S) % BURST_PERIOD_S
        if in_window >= BURST_DURATION_S:
            return SkillDecision(False, 'burst closed', self.round_no)
        if window != self._burst_window:
            self._burst_window = window
            self._burst_attempts = 0
        if self._burst_attempts >= BURST_MAX_ATTEMPTS:
            return SkillDecision(False, 'burst budget', self.round_no)
        if (self._last_attempt_at is not None
                and now - self._last_attempt_at < BURST_INTERVAL_S):
            return SkillDecision(False, 'burst spacing', self.round_no)
        # content must be built from a fresh server-observed self position
        if (self.last_own_state_at is None
                or now - self.last_own_state_at > MAX_POSITION_AGE_S):
            return SkillDecision(False, 'stale position', self.round_no)
        # NOTE: no per-round hard block — the server-side cooldown (from the
        # last ack/fail) is authoritative; within a long round a second cast
        # after cooldown is legal and the server answers250/823 either way.
        self._pending_since = now
        self._burst_attempts += 1
        self._last_attempt_at = now
        self.skill_activations += 1
        return SkillDecision(True, 'fire', self.round_no, self.skill_id)

    def on_request_sent(self, now: Optional[float] = None) -> None:
        """Called by the wire layer after the248 request actually goes out."""
        self._pending_since = now if now is not None else time.time()

    def on_fire_sent(self, now: Optional[float] = None) -> None:
        """Called by the combat loop after a start+stop fire burst goes out."""
        self.fire_bursts += 1

    # ------------------------------------------------------------------ #
    def summary(self) -> Dict[str, Any]:
        return {
            'mode': self.mode_label,
            'state': self.state,
            'round': self.round_no,
            'damage_events': self.damage_events,
            'kill_events': self.kill_events,
            'skill_activations': self.skill_activations,
            'skill_acks': self.skill_acks,
            'skill_fails': self.skill_fails,
            'skill_state_foreign': self.skill_state_foreign,
            'self_down_events': self.self_down_events,
            'self_revive_events': self.self_revive_events,
            'death_gate': self.death_gate,
            'gri_phase': self.gri_phase,
            'weapon_unique': self.weapon_unique,
            'own_pickups': self.own_pickups,
            'known_fids': len(self.player_full_by_uid),
            'fire_bursts': self.fire_bursts,
            'transitions': [(round(t - self._t0, 1), a, b, w) for t, a, b, w in self.transitions],
        }
