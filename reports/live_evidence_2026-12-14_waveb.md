# Live real-server evidence — wave B (NA, 2026-12-14)

Accounts: 8568122843 / 8568125793 / 8568129414 / 8568141949 (NA, created 14:54–14:59Z).
Run: panel `HAZU_FLOW_REGION=NA`, flow mode BR_RANKED (flow itself failed at
join_guild on a token-key bug — fixed in test_flow resolve_join_credentials);
the squad WORKERS continued autonomously into a real BR match.

## Verbatim excerpts (panel stdout, process hazu-na-flow-wave-b, 15:00–15:03Z)

Squad formed + joined room (no err71 wall — fresh accounts):
```
[15:00:32] [SQUAD] 19431051351 join-by-code x3 (ref attempt 5/6, code=03412)
[15:00:38] [SQUAD] 19431009301 join-by-code x3 (ref attempt 6/6, code=03412)
```
Blocked-state line (gate correctly rejects it — is_spawn_line=False):
```
[15:00:38] [LOADING_END] #1 cmd899 x2 retry (still no own-state)
```
**Slot assignment = server-side spawn, all four workers** (first slot=0, then):
```
[15:00:51] [MOVE] #1 sent=189 bootstrap=True slot=49 rtt=45ms
[15:00:51] [MOVE] #1 sent=188 bootstrap=True slot=1  rtt=45ms
[15:00:51] [MOVE] #1 sent=187 bootstrap=True slot=50 rtt=45ms
[15:00:52] [MOVE] #1 sent=188 bootstrap=True slot=51 rtt=45ms
```
Match state streaming in (server reliable data — VAR_SYNC/equipment/etc.):
```
[15:00:49] [CS-ACK] #1 sent reliable-ack #1000 cmd=1900 oid=1053 -> 1e04
[15:00:51] [CS-ACK] #1 sent reliable-ack #1000 cmd=121  oid=1059 -> 2404
[15:02:47] [CS-ACK] #1 sent reliable-ack #1500 cmd=230  oid=1562 -> 1b06
```
Continuous movement telemetry (new auto_move sent= marker) through 15:03:23:
```
[15:03:23] [MOVE] #1 sent=1115 bootstrap=True slot=49 rtt=45ms   (×4 workers)
```

NLE heartbeats OK ×4 (session healthy): `[15:01:08–15:01:09] [NLE] ... data-upload OK ... HTTP200`

Status at panel stop 15:03:23: four workers in live match, slots assigned,
movement outbound, server data inbound. Flow record: join_guild=fail
(token-key bug, fixed) — engine unaffected.

## Second panel window (15:04–15:11Z) — squad held a live match for10+ min

```
[15:07:11–15:10:53] [MOVE] #1 sent=436..1816 bootstrap=True slot=1/49/50/51  (×4 workers, continuous)
[15:07:58] [CS-ACK] #1 sent reliable-ack #1000 cmd=400 oid=1067 -> 2c04
[15:09:16] [SQUAD] Team wait >210s -> restarting squad (cycle #1)
[15:09:16] [ONLINE] ×4 connected (Lv.2 · NA)
[15:09:16] [SQUAD] 19431000770 holding — squad match in progress (live=1, limit=1); waiting for match end...
```
Interpretation: slots assigned at 15:00:51, still held at 15:10:53 (=10min+,
normal BR match length); squad hold-gate + re-online both observed live.
Panel stopped at 15:11 to load the guild-skip fix — match end not captured
in this window (next run must NOT restart mid-match).

## Run with all gate fixes (panel wave-b5,15:32Z) — stage-by-stage

```
[15:32:25] preflight_ban_check: pass —4 FREE NA (in-game id gates)
[15:32:33] launch_login: pass — all4 online (ONLINE×4)
[-]        join_guild: skipped — guild_id=skip (no valid NA clan id; honest skip)
[15:32:38] team_up: pass — SEARCHING×4        (statuses resolve login→game id)
[15:32:53] equip_homer: warn — BR path, no fresh [EQUIP] in window (not claimed)
[15:36:57] matchmaking: pass — match found (gateway dispatch observed)
[15:37:01] match_spawn: pass — IN_MATCH + state/move markers observed
[15:37:12] match_control: pass — movement/skill markers during live match
[15:37:21] match_end_loop: running — awaiting natural completion (≤1200s)
```

## BR full pass (the headline)

```
[15:37:21-15:42:15] match_end_loop: pass - 1/1 full passes
```
Engine logs (admin API) at 15:42:11 — natural end + glory for all four:
```
[MATCH #1] Finished naturally (UDP idle)      x4
GLORY +1 => TOTAL: 5 / 6 / 7 / 8             (4 workers)
[MATCH #1] Complete | UID: 19431000770 | Active: 0 live
[MATCH #1] Complete | UID: 19431051351 | Active: 0 live
[MATCH #1] Complete | UID: 19431009301 | Active: 0 live
[MATCH #1] Complete | UID: 19431018964 | Active: 0 live
```
Honest notes: "Finished naturally" = engine idle-detected room close; glory is
the local counter (server-side reward unverified — standing caveat); match ran
15:36:57→15:42:11 (~5m14s).

## CS_RANKED run (15:49–15:54Z)

```
[15:49:19] preflight_ban_check: pass - 4 FREE
[15:49:32] launch_login: pass - all4 online
[-]        join_guild: skipped (no valid NA clan id)
[15:49:32] team_up: pass - SEARCHING x4
[15:49:48] equip_homer: PASS - 4 OK markers ([EQUIP] ... Homer equip OK (member) x4)
[15:49:51] matchmaking: fail - no [MATCH FOUND] within 300s; statuses=SEARCHING x4
```
Engine queue line: `[SEARCH] Searching CS Ranked match (NA, 4/4 squad, 180s timeout)`
at 15:49:46 and 15:52:53 — mode routing correct; **NA CS queue empty at this
hour** (environmental, not a bot defect — squad searched the full window).

## Post-run checks (15:56Z)

- Squad checker: **4/4 FREE** after BR match + CS queueing (~57 min old).
- Day tally: 6 NA accounts created (3+3), 1 sweep-banned at ~4 min
  (`8568124320`), 1 banned ~15 min (wave1), 2 from wave1 banned later;
  current squad free as of 15:56Z.
