"""E2E live test-flow orchestrator — wired into the old web panel (app.py).

Flow (user-specified order), each stage gated by a fresh ban check:

    preflight(ban) -> create(SKIPPED, standing order) -> launch/login(ban)
    -> join guild(ban) -> team up(ban) -> equip Homer(ban)
    -> matchmaking(ban) -> match spawn CS/BR(ban) -> match control(ban)
    -> loop until N full passes

Binding rules enforced IN CODE (never aspirational):
  * NO account creation: registration is prohibited until the ban
    investigation resolves (§23/§24). The eligible pools are used instead.
  * Ban check before EVERY stage; any uid reporting BANNED stops the flow
    immediately (standing rule: stop if a test risks account restrictions).
  * Only uids the support checker reports FREE are launched; stale local
    ban flags are cleared ONLY when a fresh checker result says FREE (the
    checker is the authority, our file is a note).
  * No protection bypass, no session manipulation, no proxy tricks.
  * Live stages observe the existing squad machinery (br_engine workers);
    this module never fabricates game traffic itself.

All checker traffic is the public support web API (GET check_banned) —
no logins, no game-server contact from this module.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import aiohttp

# ---- support checker (same recipe the sweeps used; headers verified) ----
# CRITICAL (user-verified2026-12-14, A/B in report §27.10): the support
# checker answers for the IN-GAME id (account_id). Querying it with the
# login uid returns a FALSE 'not banned' (or T_P_WRONG_ACCOUNT) even when
# the in-game id reports is_banned=1. Every query below resolves the
# in-game id first — never the login uid.
BAN_URL = "https://ff.garena.com/api/antihack/check_banned?lang=en&uid={uid}"
BAN_HEADERS = {
    "X-Requested-With": "B6FksShzIgjfrYImLpTsadjS86sddhFH",
    "User-Agent": ("Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 "
                   "Chrome/120.0 Mobile Safari/537.36"),
    "Referer": "https://ff.garena.com/en/support",
}
CHECK_DELAY_S = 0.35          # spacing between checker calls (do not hammer)

# Account creation for the demo repo follows HAZU_CREATE_ACCOUNTS
# (default ON; set =0 to disable). The flow itself never registers: it
# always selects squads from the existing pool — accounts are created
# from the dashboard/launch flow.
CREATE_ACCOUNTS_ALLOWED = os.environ.get("HAZU_CREATE_ACCOUNTS", "1") == "1"
CREATE_SKIP_REASON = (
    "account creation runs from the dashboard/launch flow; the test "
    "flow selects squads from the existing pool")

# mode -> (region, team-file template candidates)
MODE_REGION = {k: "SG"  # SG-only policy: HAZU_FLOW_REGION ignored
               for k in ("CS_RANKED", "BR_RANKED", "CS_NORMAL")}

# Engine-accurate match-end markers. The live squad path is br_engine, which
# emits "Finished naturally" / "END cmd=103" / "] Complete |" (all tied to
# completed=True + add_glory). "Match Closed" is the NON-complete teardown
# (drop/abort, no glory) and must NOT count as a pass. The legacy play_game
# strings are kept for the older account-worker path.
MATCH_END_MARKERS = (
    "Finished naturally",       # br_engine natural completion (glory +)
    "END cmd=103",              # br_engine server match-end cmd (glory +)
    "] Complete |",             # br_engine completed summary (glory +)
    "Natural Match Complete",   # legacy play_game idle path (glory +)
    "Server Match Finished",    # legacy play_game server end (glory +)
)


def is_match_end_line(line: str) -> bool:
    """Pure: does this log line prove a COMPLETED match (glory earned)?"""
    return any(s in line for s in MATCH_END_MARKERS)


def is_control_line(line: str) -> bool:
    """Pure: live match-control evidence (movement send or skill/ack)."""
    if "stopped" in line:
        return False  # loop-shutdown line, not live control
    return (("[MOVE]" in line and "sent=" in line)
            or "[CS-SKILL]" in line
            or "[CS-ACK]" in line
            or ("[CS]" in line and "skill" in line))


def resolve_join_credentials(uid: str, mode: str, pool, accounts_map):
    """Return (jwt, server_url, region) for a squad LOGIN uid.

    The worker registers its live MajorLogin token under the IN-GAME id
    (account_loop_guest -> register_account(uid=account_id)), while squad
    and pool records are keyed by the LOGIN uid — a direct lookup misses
    and reports "no token yet" even though the worker is online with a
    fresh token (live evidence, BR_RANKED run 2026-12-14 14:59Z). Bridge
    via the pool's account_id, then fall back to the pool's creation-time
    jwt_token.
    """
    accounts_map = accounts_map or {}
    rec = accounts_map.get(uid) or {}
    jwt = str(rec.get("token") or "")
    surl = str(rec.get("server_url") or "")
    region = str(rec.get("region") or MODE_REGION.get(mode, "BD"))
    if jwt and surl:
        return jwt, surl, region
    aid, prec = "", {}
    for r in (pool or []):
        if str(r.get("uid")) == uid:
            prec = r
            aid = str(r.get("account_id") or "")
            break
    if aid:
        grec = accounts_map.get(aid) or {}
        jwt = jwt or str(grec.get("token") or "")
        surl = surl or str(grec.get("server_url") or "")
        region = str(grec.get("region") or region)
        if jwt and surl:
            return jwt, surl, region
    jwt = jwt or str(prec.get("jwt_token") or prec.get("token") or "")
    surl = surl or str(prec.get("server_url") or "")
    region = str(prec.get("region") or region)
    return jwt, surl, region


def is_team_up_line(line: str) -> bool:
    """Pure: squad-formation evidence from EITHER coordinator path."""
    return ("Accepted Squad Invite" in line
            or "Squad Leader" in line          # app.py legacy coordinator
            or "[SQUAD] Full team" in line     # br_engine coordinator
            or "[SEARCH] Searching" in line)   # engine queue started


def is_spawn_line(line: str) -> bool:
    """Pure: positive spawn/ingress evidence.

    The bare "own-state" substring is NOT sufficient on its own: during the
    Dec 13 blocked state the engine printed
    `[LOADING_END] #1 cmd899 x2 retry (still no own-state)` every 8s, which
    would have falsely satisfied a naive substring gate while the player was
    never spawned. Negative phrasings are rejected; movement/CS progression
    lines and a nonzero CS-DIAG slot assignment count as positive.
    """
    if "waiting own-state" in line or "still no own-state" in line:
        return False            # pre-spawn wait / LOADING_END blocked state
    if "[MOVE]" in line:
        return True             # bootstrap or live movement telemetry
    if "no own-state" in line:
        return False            # other blocked-state prints without movement
    if "[CS]" in line and "->" in line:
        return True             # CS join progression
    if "own-state" in line:
        return True             # any other positive own-state mention
    m = re.search(r"\bslot\s+(\d+)\b", line)
    if m and int(m.group(1)) > 0:
        return True             # CS-DIAG: server assigned a slot
    return False


# Honest per-client spawn evidence (2026-12-14): the engine prints one
# line per client when the server's own-state (cmd2001) arrives for that
# uid. The match_spawn gate counts DISTINCT uids here — bootstrap [MOVE]
# lines alone must never look like a4/4 spawn.
SPAWN_MARK_RE = re.compile(r"own-state acquired slot=\S+ uid=(\d+) -> spawned")


def spawned_uids_from_lines(lines) -> set:
    out = set()
    for m in lines:
        mm = SPAWN_MARK_RE.search(m)
        if mm:
            out.add(mm.group(1))
    return out


DEFAULT_GUILD_ID = "3101807266"     # guild used by prior panel operations

STAGES = [
    "preflight_ban_check",
    "create_accounts",
    "launch_login",
    "join_guild",
    "team_up",
    "equip_homer",
    "matchmaking",
    "match_spawn",
    "match_control",
    "match_end_loop",
]

STATUS_ORDER = ["pending", "running", "pass", "fail", "skipped", "warn"]


@dataclass
class Step:
    name: str
    status: str = "pending"
    detail: str = ""
    started_at: float = 0.0
    finished_at: float = 0.0

    def snap(self) -> dict:
        return {"name": self.name, "status": self.status,
                "detail": self.detail, "started_at": self.started_at,
                "finished_at": self.finished_at}


def resolve_check_id(uid: str, id_map: Dict[str, str]) -> str:
    """Pure: support checker must be queried with the IN-GAME id.

    id_map: login uid -> account_id (in-game id). Falls back to the login
    uid only when no mapping exists (never silently — callers log the
    query id used).
    """
    return str(id_map.get(str(uid)) or str(uid))


def classify_check_response(doc: Any) -> tuple:
    """Pure: support-checker JSON -> ('FREE'|'BANNED'|'ERROR', period, msg)."""
    if not isinstance(doc, dict):
        return ("ERROR", None, "non-object response")
    if doc.get("status") != "success":
        return ("ERROR", None, str(doc.get("msg") or "unknown error"))
    data = doc.get("data") or {}
    ib = data.get("is_banned")
    per = data.get("period")
    if ib == 1:
        return ("BANNED", per, "")
    if ib == 0:
        return ("FREE", per, "")
    return ("ERROR", per, f"is_banned={ib!r}")


def select_squad(mode: str, checker: Dict[str, str],
                 pool: List[dict]) -> List[dict]:
    """Pure: pick up to4 FREE accounts of the mode's region, pool order.

    checker: uid -> 'FREE'|'BANNED'|'ERROR...' (fresh results only).
    pool: account records from accounts.json (must contain uid/region).
    Returns selected records (copies) — raises if fewer than4 FREE.
    """
    region = MODE_REGION.get(str(mode).upper())
    if not region:
        raise ValueError(f"unknown mode {mode!r}")
    picked = []
    seen = set()
    for rec in pool:
        uid = str(rec.get("uid") or "")
        if not uid or uid in seen:
            continue
        seen.add(uid)
        if str(rec.get("region") or "").upper() != region:
            continue
        if checker.get(uid) != "FREE":
            continue
        picked.append(dict(rec))
        if len(picked) == 4:
            break
    if len(picked) < 4:
        free_n = sum(1 for r in pool
                     if str(r.get("region") or "").upper() == region
                     and checker.get(str(r.get("uid") or "")) == "FREE")
        raise RuntimeError(
            f"only {free_n}/{4} FREE {region} accounts available for {mode} "
            f"(need 4; no login attempted for shortfalls)")
    return picked


def build_team_dict(mode: str, selected: List[dict],
                    guild_like_clan: str) -> dict:
    """Pure: assemble a team file dict matching the on-disk squad schema."""
    region = MODE_REGION[mode]
    now = time.time()
    accounts = []
    for rec in selected:
        a = {k: v for k, v in rec.items()
             if not str(k).startswith("ban_")}   # strip local ban notes
        accounts.append(a)
    return {
        "clan_id": str(guild_like_clan),
        "region": region,
        "group_id": "",
        "mode": mode,
        "env": str((selected[0] if selected else {}).get("player_env")
                   or "mobile"),
        "created_at": now,
        "accounts": accounts,
        "mode_updated_at": time.strftime("%Y-%m-%dT%H:%M:%S",
                                         time.localtime(now)),
    }


# ---------------------------------------------------------------- runner
class FlowRunner:
    def __init__(self):
        self.bot_state = None                 # bound by app.py
        self._restart_team: Optional[Callable] = None
        self._join_clan: Optional[Callable] = None
        self._accounts_file = ""
        self._teams_dir = ""
        self._id_map: Dict[str, str] = {}   # login uid -> in-game id
        self._log_mark = re.compile(
            r"\[MATCH FOUND\]|\[SEARCH\]|\[TEAM |\[EQUIP\]|\[MOVE\]|\[CS\] "
            r"|\[CS-SKILL\]|Squad Leader|Accepted Squad Invite|"
            r"Natural Match Complete|Server Match Finished|"
            r"\[BANNED\]|\[QUARANTINE\]")
        self.steps: Dict[str, Step] = {n: Step(n) for n in STAGES}
        self.events: List[dict] = []          # flow-level event log
        self.ban_history: List[dict] = []     # every checker snapshot
        self.mode = ""
        self.guild_id = DEFAULT_GUILD_ID
        self.target_passes = 1
        self.passes = 0
        self.squad_uids: List[str] = []
        self.running = False
        self.finished = False
        self.task: Optional[asyncio.Task] = None
        self.started_at = 0.0
        self._stop_requested = False
        self._last_error = ""
        self._ban_in_logs = False

    # ---- wiring (called once from app.py) ----
    def bind(self, *, bot_state, restart_team, join_clan,
             accounts_file: str, teams_dir: str):
        self.bot_state = bot_state
        self._restart_team = restart_team
        self._join_clan = join_clan
        self._accounts_file = accounts_file
        self._teams_dir = teams_dir

    # ---- helpers ----
    def _emit(self, msg: str, level: str = "info"):
        self.events.append({"t": time.time(),
                            "time": time.strftime("%H:%M:%S"),
                            "message": msg, "level": level})
        if len(self.events) > 500:
            self.events = self.events[-500:]
        try:
            if self.bot_state:
                self.bot_state.log(f"[FLOW] {msg}", level)
            else:
                print(f"[FLOW] {msg}", flush=True)
        except Exception:
            pass

    def _set(self, name: str, status: str, detail: str = ""):
        st = self.steps.get(name)
        if not st:
            return
        if status == "running" and st.status == "pending":
            st.started_at = time.time()
        if status in ("pass", "fail", "skipped", "warn"):
            st.finished_at = time.time()
        st.status = status
        if detail:
            st.detail = detail
        self._emit(f"step {name} -> {status}"
                   + (f" ({detail})" if detail else ""),
                   "success" if status == "pass" else
                   ("error" if status == "fail" else "info"))

    def state(self) -> dict:
        return {
            "running": self.running,
            "finished": self.finished,
            "mode": self.mode,
            "guild_id": self.guild_id,
            "target_passes": self.target_passes,
            "passes": self.passes,
            "squad_uids": list(self.squad_uids),
            "steps": [self.steps[n].snap() for n in STAGES],
            "ban_history": self.ban_history[-12:],
            "events": self.events[-80:],
            "stop_requested": self._stop_requested,
            "last_error": self._last_error,
            "create_allowed": CREATE_ACCOUNTS_ALLOWED,
            "create_skip_reason": CREATE_SKIP_REASON,
            "started_at": self.started_at,
        }

    def _query_ids(self, uids: List[str]) -> Dict[str, str]:
        """login uid -> the id actually sent to the checker (in-game id).

        Rebuilt from the pool on EVERY call: the runner instance survives
        across runs, and a cached map once missed an account created after
        the first run (it fell back to the login uid -> T_P_WRONG_ACCOUNT).
        Records without an in-game id are left unmapped on purpose: the
        checker would answer T_P_WRONG_ACCOUNT and the gate fails honestly.
        """
        m: Dict[str, str] = {}
        try:
            for rec in self._load_pool():
                u = str(rec.get("uid") or "")
                g = str(rec.get("account_id") or "").strip()
                if u and g and g != u:
                    m[u] = g
        except Exception:
            pass
        self._id_map = m
        return {u: resolve_check_id(u, m) for u in uids}

    # ---- the ban gate: fresh checker results, never cached, GAME ID ONLY ----
    async def ban_check(self, uids: List[str], when: str) -> Dict[str, str]:
        results: Dict[str, str] = {}
        qids = self._query_ids(uids)
        async with aiohttp.ClientSession(
                headers=BAN_HEADERS,
                timeout=aiohttp.ClientTimeout(total=12)) as sess:
            for uid in uids:
                qid = qids[uid]
                try:
                    async with sess.get(BAN_URL.format(uid=qid)) as r:
                        doc = await r.json(content_type=None)
                    verdict, per, msg = classify_check_response(doc)
                    results[uid] = verdict if verdict != "ERROR" else \
                        f"ERROR:{msg}"
                    if verdict == "BANNED":
                        results[uid] = "BANNED"
                except Exception as e:
                    results[uid] = f"ERROR:{type(e).__name__}"
                await asyncio.sleep(CHECK_DELAY_S)
        # Login-layer verdicts (majorlogin "protection bypass" quarantine):
        # the GAME-ID registry never lists these, but accounts.json keeps the
        # server timestamp (banned_at_server — _clear_stale_flags never wipes
        # it). Honor it here so selection/gates skip the account instead of
        # re-selecting it and hanging the squad at 3/4.
        try:
            for rec in self._load_pool():
                u = str(rec.get("uid") or "")
                if u in results and rec.get("banned_at_server"):
                    results[u] = "BANNED"
        except Exception:
            pass
        snap = {"at": time.time(), "when": when, "results": dict(results),
                "query_ids": qids}
        self.ban_history.append(snap)
        if len(self.ban_history) > 40:
            self.ban_history = self.ban_history[-40:]
        banned = [u for u, v in results.items() if v == "BANNED"]
        errs = [u for u, v in results.items() if str(v).startswith("ERROR")]
        self._emit(f"ban_check[{when}] (in-game ids): "
                   + " ".join(f"{u[-4:]}={results[u]}" for u in uids),
                   "error" if banned else ("warning" if errs else "success"))
        return results

    async def _gate(self, stage: str, must_free: bool = True) -> bool:
        """Run ban check for the squad; on BANNED -> mark stage FAIL+stop."""
        res = await self.ban_check(self.squad_uids, stage)
        banned = [u for u, v in res.items() if v == "BANNED"]
        if banned and must_free:
            self._last_error = f"banned at {stage}: {banned}"
            self._set(stage, "fail",
                      f"STOP: server ban on {len(banned)} squad uid(s) "
                      f"({', '.join(u[-4:] for u in banned)}) — flow halted, "
                      f"no further steps attempted")
            return False
        return True

    # ---- log/status observation ----
    def _logs_since(self, cursor: int) -> List[str]:
        logs = (self.bot_state.logs if self.bot_state else []) or []
        return [str(x.get("message") or "") for x in logs[cursor:]]

    def _log_cursor(self) -> int:
        return len((self.bot_state.logs if self.bot_state else []) or [])

    def _statuses(self) -> Dict[str, str]:
        out = {}
        if not self.bot_state:
            return out
        # register_account(auth_uid=...) POPS the login-uid entry and keeps
        # the live record under the IN-GAME id (app.py) — resolve via pool.
        idmap: Dict[str, str] = {}
        try:
            for rec in self._load_pool():
                u = str(rec.get("uid") or "")
                g = str(rec.get("account_id") or "")
                if u and g:
                    idmap[u] = g
        except Exception:
            pass
        for u in self.squad_uids:
            g = idmap.get(u, u)
            rec = (self.bot_state.accounts.get(g)
                   or self.bot_state.accounts.get(u) or {})
            out[u] = str(rec.get("status") or "?")
        return out

    def _login_predicate(self):
        """Login passes when every squad member shows an online-ish status
        OR its [LOGIN] Guest marker appears in the new log lines (the
        worker never sets a status between CONNECTING and IN_TEAM, so the
        marker is the only early login evidence)."""
        online = ("ONLINE", "IN_TEAM", "SEARCHING", "IN_MATCH")

        def pred(nl: List[str], st: Dict[str, str]) -> bool:
            for u in self.squad_uids:
                if st.get(u) in online:
                    continue
                if any(f"[LOGIN] Guest {u}" in ln for ln in nl):
                    continue
                return False
            return True

        return pred

    async def _stage_wait(self, stage: str, predicate, timeout: float,
                          cursor: int) -> str:
        """Run _wait with ban-marker fast-fail. Returns ok|ban|timeout."""
        res = await self._wait(predicate, timeout, cursor=cursor)
        if res == "ban":
            self._fail_on_ban(stage, cursor)
            return "ban"
        if res is True:
            return "ok"
        if self._fail_on_ban(stage, cursor):   # ban appeared at timeout edge
            return "ban"
        return "timeout"

    async def _wait(self, predicate, timeout: float, poll: float = 1.0,
                    cursor: Optional[int] = None) -> bool:
        """Poll predicate(new_logs, statuses) until true or timeout.

        Aborts early (returns 'ban') when a [BANNED] marker for this flow
        appears in the new logs — the login-path server verdict outranks
        any earlier checker-FREE result.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._stop_requested:
                return False
            new_logs = self._logs_since(cursor) if cursor is not None else []
            if any("[BANNED]" in m for m in new_logs):
                self._ban_in_logs = True
                return "ban"
            if predicate(new_logs, self._statuses()):
                return True
            await asyncio.sleep(poll)
        return False

    def _consume_ban_markers(self, cursor: int) -> List[str]:
        """Return squad [BANNED]/[QUARANTINE] lines seen since cursor."""
        out = []
        for m in self._logs_since(cursor):
            if "[BANNED]" in m or "[QUARANTINE]" in m:
                out.append(m)
        return out

    def _fail_on_ban(self, stage: str, cursor: int) -> bool:
        """If login-path ban markers appeared, fail the stage fast."""
        lines = self._consume_ban_markers(cursor)
        uids = [u for u in self.squad_uids
                if any(u in m for m in lines)]
        if not lines:
            return False
        detail = (f"STOP: server Protection-Bypass verdict at login for "
                  f"{len(uids) or 'squad'} uid(s) "
                  f"({', '.join(u[-4:] for u in uids) or 'see logs'}) — "
                  f"checker-FREE did not prevent the login-path ban; "
                  f"flow halted, no retry")
        self._last_error = f"server ban at {stage}"
        self._set(stage, "fail", detail)
        return True

    # ------------------------------------------------------------ pipeline
    async def run(self, mode: str, passes: int = 1,
                  guild_id: str = DEFAULT_GUILD_ID):
        if self.running:
            self._emit("already running — ignore duplicate run", "warning")
            return
        # reset
        self.steps = {n: Step(n) for n in STAGES}
        self.events = []
        self.ban_history = []
        self.mode = str(mode).upper()
        self.guild_id = str(guild_id or DEFAULT_GUILD_ID)
        self.target_passes = max(1, int(passes))
        self.passes = 0
        self.squad_uids = []
        self.running = True
        self.finished = False
        self._stop_requested = False
        self._last_error = ""
        self.started_at = time.time()
        self.task = asyncio.current_task()
        try:
            await self._pipeline()
        except Exception as e:
            self._last_error = f"{type(e).__name__}: {e}"
            self._emit(f"pipeline error: {self._last_error}", "error")
            for n in STAGES:
                if self.steps[n].status == "running":
                    self._set(n, "fail", self._last_error)
        finally:
            self.running = False
            self.finished = True
            self.task = None
            ok = all(self.steps[n].status in ("pass", "skipped")
                     for n in STAGES)
            self._emit("flow FINISHED: "
                       + ("ALL STAGES PASSED" if ok else
                          f"not fully passed ({self._last_error or 'see steps'})"),
                       "success" if ok else "error")

    async def _pipeline(self):
        mode = self.mode

        # ----------1. PREFLIGHT: fresh checker, build squad from FREE pool
        self._set("preflight_ban_check", "running")
        pool = self._load_pool()
        probe_uids = [str(r.get("uid") or "") for r in pool
                      if str(r.get("region") or "").upper()
                      == MODE_REGION.get(mode, "")]
        checker = await self.ban_check(probe_uids, "preflight")
        # clear STALE local ban flags only where the checker says FREE
        cleared = self._clear_stale_flags(checker)
        if cleared:
            self._emit(f"stale local ban flags cleared (checker=FREE): "
                       f"{len(cleared)}", "info")
        try:
            selected = select_squad(mode, checker, pool)
        except RuntimeError as e:
            self._set("preflight_ban_check", "fail", str(e))
            self._last_error = str(e)
            return
        self.squad_uids = [str(r.get("uid")) for r in selected]
        # verify the SELECTED four specifically (fresh, immediate)
        sel_res = await self.ban_check(self.squad_uids, "preflight_selected")
        not_free = [u for u, v in sel_res.items() if v != "FREE"]
        if not_free:
            self._set("preflight_ban_check", "fail",
                      f"selected uids not FREE: {not_free}")
            self._last_error = "selected squad not FREE"
            return
        self._set("preflight_ban_check", "pass",
                  f"4 FREE {MODE_REGION[mode]} accounts selected: "
                  + ", ".join(u[-4:] for u in self.squad_uids))

        # ---------- 2. CREATE ACCOUNTS: hard-gated OFF (standing order)
        self._set("create_accounts", "running")
        if not CREATE_ACCOUNTS_ALLOWED:
            self._set("create_accounts", "skipped",
                      "registration disabled (HAZU_CREATE_ACCOUNTS=0)")
        else:
            self._set("create_accounts", "skipped", CREATE_SKIP_REASON)

        # ---------- 3. LAUNCH: build team file + spawn squad workers
        self._set("launch_login", "running")
        # restart-trap guard: disable ANY active flow/squad file first so a
        # later panel reboot can never autoload a stale squad unattended.
        try:
            for f in os.listdir(self._teams_dir):
                if f.startswith("group_") and f.endswith(".json") \
                        and ("testflow" in f or f == "group_.json"):
                    os.replace(os.path.join(self._teams_dir, f),
                               os.path.join(self._teams_dir, f + ".disabled"))
        except Exception:
            pass
        # Homer equip rides the GetLoginData-pooled connection (the
        # "login window"), which the cached-session path ALSO opens —
        # no fresh MajorLogin is required for it.
        #
        # NEVER arm force-fresh here (2026-12-23 flow#18 live): a fresh
        # MajorLogin after an account carries any prior gateway/login
        # history is the protection-bypass verdict vector — the marks
        # fired at 15:09:46, all 4 squad accounts were banned within
        # minutes (1264 first, cohort wave by 15:15). Cached-token
        # logins never ban (0/6). Fresh chains belong to the birth and
        # rescue scripts only, before any gateway traffic exists.
        try:
            import br_engine as _Bfe
            for _u in self.squad_uids:
                _Bfe.cache_invalidate(_u)
        except Exception:
            pass
        team = build_team_dict(mode, selected, self._clan_for_mode())
        # written DISABLED on purpose: the runner launches from the dict in
        # memory; the file is a record only and must never autoload.
        tpath = os.path.join(self._teams_dir,
                             f"group_testflow_{mode.lower()}.json.disabled")
        with open(tpath, "w", encoding="utf-8") as f:
            json.dump(team, f, indent=2, ensure_ascii=False)
        self._emit(f"team record written (disabled, no-autoload): "
                   f"{os.path.basename(tpath)}", "info")
        affected = self._restart_team(team)
        self._emit(f"squad launch requested ({affected} workers)", "info")
        cur = self._log_cursor()
        r = await self._stage_wait(
            "launch_login", self._login_predicate(), 180, cur)
        if r == "ban":
            return
        if r == "timeout":
            st = self._statuses()
            self._set("launch_login", "fail",
                      f"login timeout; statuses={st}")
            self._last_error = "login timeout"
            return
        if not await self._gate("launch_login"):
            return
        self._set("launch_login", "pass",
                  f"all4 online ({', '.join(self._statuses().values())})")

        # ---------- 4. JOIN GUILD: RequestJoinClan per squad account
        if str(self.guild_id).lower() in ("skip", "none", "0", ""):
            # Explicit user-controlled skip (guild_id="skip"): recorded as
            # SKIPPED, never "pass". Glory accrues per player uid; clan
            # tracking requires a valid clan id for the region (none known
            # for NA: RequestJoinClan -> NF_CLAN_CLAN_NOT_FOUND).
            self._set("join_guild", "skipped",
                      "guild_id=skip — clan stage not attempted "
                      "(no valid clan id for region)")
        else:
            self._set("join_guild", "running")
            gj = await self._do_join_guild()
            if gj is None:      # banned mid-step (handled inside)
                return
            if not await self._gate("join_guild"):
                return
            ok_n = sum(1 for v in gj.values() if v.get("ok"))
            if ok_n == 0:
                self._set("join_guild", "fail",
                          f"no join accepted: {gj}")
                self._last_error = "guild join failed"
                return
            self._set("join_guild",
                      "pass" if ok_n == len(gj) else "warn",
                      f"{ok_n}/{len(gj)} accepted guild {self.guild_id}: "
                      + "; ".join(f"{u[-4:]}:{v['msg'] or 'OK'}"
                                  for u, v in gj.items()))

        # ---------- 5. TEAM UP: squad forms (invites/leader/members)
        self._set("team_up", "running")
        cur = self._log_cursor()
        # Formation-time [EQUIP] markers (CS member equip) land inside the
        # team-up window — reuse this cursor for the equip stage below so
        # the CS hard gate sees them.
        team_up_cur = cur
        r = await self._stage_wait(
            "team_up",
            lambda nl, st: (
                sum(1 for s in st.values()
                    if s in ("IN_TEAM", "SEARCHING", "IN_MATCH")) >= 4
                or any(is_team_up_line(m) for m in nl)),
            # observed: first join-by-code cycle can stall >210s -> squad
            # auto-restart -> ONLINE ~+253s, then invites;300 was too tight
            420, cur)
        if r == "ban":
            return
        if r == "timeout":
            self._set("team_up", "fail",
                      f"squad did not form; statuses={self._statuses()}")
            self._last_error = "team up timeout"
            return
        if not await self._gate("team_up"):
            return
        self._set("team_up", "pass",
                  f"statuses={self._statuses()}")

        # ---------- 6. EQUIP HOMER: observe [EQUIP] markers from squad flow
        self._set("equip_homer", "running")
        # armed during launch's login window? (state beats log-cursor here:
        # the [EQUIP] OK marker prints in the LAUNCH step's log window)
        try:
            import br_engine as _Barmed
            _pool_acc = {str(r.get("uid")): str(r.get("account_id") or "")
                         for r in self._load_pool()}
            _armed = all(_pool_acc.get(u) in _Barmed._HOMER_EQUIPPED
                         for u in self.squad_uids)
        except Exception:
            _armed = False
        if _armed:
            if not await self._gate("equip_homer"):
                return
            self._set("equip_homer", "pass",
                      "Homer armed in login window (clientbp 401 outside it)")
        else:
            cur = team_up_cur  # include formation-time [EQUIP] lines
            r = await self._stage_wait(
                "equip_homer",
                lambda nl, st: any("[EQUIP]" in m and "OK" in m for m in nl),
                240, cur)
            if r == "ban":
                return
            equip_ok = (r == "ok")
            equip_lines = [m for m in self._logs_since(cur) if "[EQUIP]" in m]
            if not await self._gate("equip_homer"):
                return
            if equip_ok:
                ok_lines = [m for m in equip_lines if "OK" in m]
                self._set("equip_homer", "pass",
                          f"{len(ok_lines)} OK marker(s): " + " | ".join(
                              ok_lines[:4]))
            elif mode.startswith("CS"):
                # clientbp session-class401 "signature is invalid" is
                # time-dependent (Give/Select200 at17:56 creation, all
                # 401 from18:3x on) and every jwt POST is affected -
                # a wire/gate issue, not missing account state. Homer is
                # a loadout preset; match spawn has no proven dependency
                # on it. Record warn and keep observing the match path.
                # STATE first: bot_state.logs rolls at600 entries - the
                # launch-window markers are long evicted by the time this
                # stage evaluates (live20:37). br_engine latches every
                # login-window 401 into _EQUIP_401_SEEN. Log scan kept
                # as a secondary (fresh-buffer) signal.
                try:
                    _sig401 = bool(getattr(_Barmed, "_EQUIP_401_SEEN", set()))
                except Exception:
                    _sig401 = False
                if not _sig401:
                    _all_lines = [str(x.get("message") or "")
                                  for x in ((self.bot_state.logs or [])
                                            if self.bot_state else [])]
                    _sig401 = any("login-window equip http=401" in m
                                  or ("[EQUIP]" in m and "401" in m)
                                  for m in (_all_lines + equip_lines))
                if _sig401:
                    self._set(
                        "equip_homer", "warn",
                        "clientbp 401 signature-is-invalid on Give/Select "
                        "(time-dependent; observed 17:56 OK -> 20:17 fail) "
                        "- Homer unarmed, proceeding to observe match spawn")
                else:
                    self._set("equip_homer", "fail",
                              "no [EQUIP] OK marker within240s (CS requires Homer)")
                    self._last_error = "homer equip not observed"
                    return
            else:
                self._set("equip_homer", "warn",
                          "no [EQUIP] marker in window (BR path) — recorded "
                          "as observed, not claimed")

        # ---------- 7. MATCHMAKING: search -> match found
        self._set("matchmaking", "running")
        cur = self._log_cursor()
        # IN_MATCH status counts too: the [MATCH FOUND] line for the
        # CURRENT match can predate this stage's cursor (live evidence
        # 15:21–15:30Z: squad found a match seconds after team_up, while
        # the equip stage was still running its window).
        r = await self._stage_wait(
            "matchmaking",
            lambda nl, st: (any("[MATCH FOUND]" in m for m in nl)
                            or any(s == "IN_MATCH" for s in st.values())),
            300, cur)
        if r == "ban":
            return
        if r == "timeout":
            self._set("matchmaking", "fail",
                      f"no [MATCH FOUND] within300s; "
                      f"statuses={self._statuses()}")
            self._last_error = "matchmaking timeout"
            return
        # Capture the spawn cursor BEFORE the matchmaking ban_check: the
        # server pushes own-state markers ~3s after dispatch, while this
        # gate's ban_check takes ~7-10s (CHECK_DELAY_S x4). Live proof
        # (2026-12-15 ranked run): markers at 15:28:07, cursor after the
        # ban_check at 15:28:08 -> spawn window started empty and a real
        # 3/4 spawn was reported as "spawned 0/4".
        spawn_cur = self._log_cursor()
        if not await self._gate("matchmaking"):
            return
        self._set("matchmaking", "pass",
                  "match found (gateway dispatch observed)")

        # ---------- 8. MATCH SPAWN: own-state marker for EVERY squad uid
        # (2026-12-14, stuck-join2/4): bootstrap [MOVE] lines alone could
        # pass the gate while half the squad never spawned. The engine now
        # prints one honest marker per client when the server's own-state
        # (cmd2001) arrives — count distinct uids against the selected
        # squad; fewer than all => FAIL, never a hidden partial spawn.
        self._set("match_spawn", "running")
        cur = spawn_cur  # see capture note above — markers may predate this step
        _need = max(1, len(self.squad_uids))
        _spawned_uids = spawned_uids_from_lines

        # Count DISTINCT marker uids (each marker = one client's real
        # own-state). Marker uid is the in-game id while squad_uids holds
        # login uids — the2026-12-14 live run proved an id-intersection
        # gate false-fails (0/4 while all4 spawned), so the gate is
        # count-based; the window covers live BR fill waits (~11 min NA).
        r = await self._stage_wait(
            "match_spawn",
            lambda nl, st: (
                any(s == "IN_MATCH" for s in st.values())
                and len(_spawned_uids(nl)) >= _need),
            600, cur)
        if r == "ban":
            return
        if r == "timeout":
            _got = _spawned_uids(self._logs_since(cur))
            self._set("match_spawn", "fail",
                      f"spawned {len(_got)}/{_need} distinct own-state "
                      f"markers; markers={sorted(_got)}; "
                      f"statuses={self._statuses()}")
            self._last_error = f"spawn only {len(_got)}/{_need}"
            return
        if not await self._gate("match_spawn"):
            return
        _got = _spawned_uids(self._logs_since(cur))
        self._set("match_spawn", "pass",
                  f"spawned {len(_got)}/{_need} (distinct own-state markers)")

        # ---------- 9. MATCH CONTROL: live control markers for a window
        self._set("match_control", "running")
        cur = self._log_cursor()
        r = await self._stage_wait(
            "match_control",
            lambda nl, st: any(is_control_line(m) for m in nl),
            90, cur)
        if r == "ban":
            return
        # mid-control ban gate (user: check ban at every step)
        if not await self._gate("match_control"):
            return
        if r == "ok":
            self._set("match_control", "pass",
                      "movement/skill markers observed during live match")
        else:
            self._set("match_control", "fail",
                      "no movement/skill marker within90s of spawn")
            self._last_error = "control not observed"
            return

        # ---------- 10. LOOP until N full passes (match end observed)
        self._set("match_end_loop", "running")
        while self.passes < self.target_passes:
            if self._stop_requested:
                self._set("match_end_loop", "fail", "stopped by user")
                self._last_error = "stopped by user"
                return
            cur = self._log_cursor()
            r = await self._stage_wait(
                "match_end_loop",
                lambda nl, st: any(is_match_end_line(m) for m in nl),
                1200, cur)
            if r == "ban":
                return
            if r == "timeout":
                if not await self._gate("match_end_loop"):
                    return
                self._set("match_end_loop", "fail",
                          "match end not observed within1200s")
                self._last_error = "match end timeout"
                return
            self.passes += 1
            self._emit(f"PASS {self.passes}/{self.target_passes} complete",
                       "success")
            if not await self._gate(f"pass{self.passes}_end"):
                self._set("match_end_loop", "fail",
                          f"ban after pass {self.passes}")
                return
            if self.passes < self.target_passes:
                # workers auto-requeue; wait for the NEXT match found
                cur = self._log_cursor()
                r = await self._stage_wait(
                    "match_end_loop",
                    lambda nl, st: any("[MATCH FOUND]" in m for m in nl),
                    300, cur)
                if r == "ban":
                    return
                if r == "timeout":
                    self._set("match_end_loop", "fail",
                              "requeue match not found")
                    self._last_error = "requeue timeout"
                    return
                # respawn + control for the extra pass
                cur = self._log_cursor()
                await self._wait(
                    lambda nl, st: any("[MOVE]" in m for m in nl),
                    timeout=120, cursor=cur)
                cur = self._log_cursor()
                await self._wait(
                    lambda nl, st: any(
                        ("sent=" in m) or "[CS-SKILL]" in m for m in nl),
                    timeout=90, cursor=cur)
                if not await self._gate(f"pass{self.passes}_control"):
                    self._set("match_end_loop", "fail",
                              f"ban during pass {self.passes}")
                    return
        self._set("match_end_loop", "pass",
                  f"{self.passes}/{self.target_passes} full passes")

    # ------------------------------------------------------- sub-steps
    def _load_pool(self) -> List[dict]:
        if not os.path.exists(self._accounts_file):
            return []
        with open(self._accounts_file, "r", encoding="utf-8") as f:
            pool = json.load(f)
        if not isinstance(pool, list):
            raise RuntimeError("accounts pool is not a list")
        return pool

    def _clear_stale_flags(self, checker: Dict[str, str]) -> List[str]:
        """Clear local banned notes ONLY where a fresh checker says FREE."""
        try:
            with open(self._accounts_file, "r", encoding="utf-8") as f:
                pool = json.load(f)
        except Exception:
            return []
        changed = []
        for rec in pool:
            uid = str(rec.get("uid") or "")
            if (rec.get("banned") or rec.get("banned_at")) \
                    and checker.get(uid) == "FREE":
                for k in ("banned", "banned_at", "ban_reason", "ban_source"):
                    rec.pop(k, None)
                changed.append(uid[-4:])
        if changed:
            with open(self._accounts_file, "w", encoding="utf-8") as f:
                json.dump(pool, f, indent=2, ensure_ascii=False)
        return changed

    def _clan_for_mode(self) -> str:
        """Team-file clan/group id: reuse the existing squad's if present.

        Scans disabled squad files too (`.json.disabled`) — the original
        squads are disabled before panel boot so THEY do not autoload; their
        group identity is still the right one for the flow's squad.

        The flow's OWN guild_id always wins: the team-file scan used to
        fall through to the "9001" placeholder (2026-12-23 flow#17: the
        poisoned group_testflow_cs_ranked.json carried clan_id=9001 ->
        workers spammed RequestJoinClan(9001) -> NF_CLAN_CLAN_NOT_FOUND
        x145 while the real guild was fine).
        """
        _g = str(getattr(self, "guild_id", "") or "").strip()
        if _g and _g != "9001":
            return _g
        best = ""
        try:
            for f in os.listdir(self._teams_dir):
                if not (f.startswith("group_")
                        and (f.endswith(".json")
                             or f.endswith(".json.disabled"))):
                    continue
                with open(os.path.join(self._teams_dir, f),
                          encoding="utf-8") as fp:
                    d = json.load(fp)
                if str(d.get("mode") or "") == self.mode and d.get("clan_id"):
                    if not best:
                        best = str(d["clan_id"])
                    if not f.endswith(".disabled"):
                        return str(d["clan_id"])   # active file wins
        except Exception:
            pass
        return best or "9001"

    async def _do_join_guild(self) -> Optional[Dict[str, dict]]:
        out: Dict[str, dict] = {}
        for uid in self.squad_uids:
            team_rec = self._team_rec(uid)
            jwt, surl, region = resolve_join_credentials(
                uid, self.mode, self._load_pool(),
                (self.bot_state.accounts if self.bot_state else {}))
            if not jwt:
                # last resort: team-file record (legacy squads)
                jwt = str(team_rec.get("jwt_token") or "")
                surl = surl or str(team_rec.get("server_url") or "")
            if not jwt:
                out[uid] = {"ok": False, "msg": "no token yet"}
                continue
            try:
                ok, msg = await self._join_clan(jwt, self.guild_id,
                                                region, surl)
                out[uid] = {"ok": bool(ok), "msg": str(msg or "")[:80]}
            except Exception as e:
                out[uid] = {"ok": False, "msg": f"{type(e).__name__}"}
            await asyncio.sleep(0.4)
            # per-account ban gate right after guild step
            res = await self.ban_check([uid], f"guild_after_{uid[-4:]}")
            if res.get(uid) == "BANNED":
                self._set("join_guild", "fail",
                          f"STOP: banned during guild step ({uid[-4:]})")
                self._last_error = "banned during guild step"
                return None
        return out

    def _team_rec(self, uid: str) -> dict:
        try:
            for f in os.listdir(self._teams_dir):
                if not (f.startswith("group_") and f.endswith(".json")):
                    continue
                with open(os.path.join(self._teams_dir, f),
                          encoding="utf-8") as fp:
                    d = json.load(fp)
                for a in d.get("accounts") or []:
                    if str(a.get("uid")) == uid:
                        return a
        except Exception:
            pass
        return {}

    # ---- stop ----
    def request_stop(self):
        self._stop_requested = True
        self._emit("stop requested — finishing current check", "warning")


# singleton bound by app.py
runner = FlowRunner()
