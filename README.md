# HAZU Guild Glory Bot — SG demo build

Self-hosted Free Fire **Guild Glory automation** with a web dashboard,
admin panel, E2E test-flow page and FF Intel page. This build is
**SG-first**: Singapore is the default/main region (region is also set
correctly at first MajorLogin — never re-regioned mid-session).

> Independent community tool. Not affiliated with, endorsed by, or
> associated with Garena or Free Fire. Use only with accounts you own,
> on networks where account creation and automation are sanctioned.

---

## Verified in this repo (Dec 14, 2026)

| check | command | result |
|---|---|---|
| unit tests | `python3 -m unittest discover -s tests` | **102/102 OK** (incl. real-log replay, squad-wipe/CS-round gates, squad formation, spawn-marker gate) |
| offline match harness (real `br_engine` vs mock Garena) | `python3 tests/harness_match_flow.py all` | **14 match-founds, 14 armed spawns (own-state), per-bot rooms** |
| script checks (SG integration, login payload, squad, CS, NLE, spawn retransmission, …) | `for f in tests/test_*.py tests/check_*.py; do python3 $f; done` | **33/33 pass** |
| SG integration (region validation, SG packet prefixes, SG login payload, full create pipeline with stubbed network) | `python3 tests/check_sg_region.py` | **38/38** |
| panel boots, all pages serve | see Quickstart | 200s (see below) |

**Not verifiable from the build environment:** a *live* SG login/match
run. SG routing is geo-dependent — from this build host the login
session locks to NA (§24 of the investigation report). On your local
network (connecting to SG data centers) this is expected to work; the
demo checklist below is exactly the sequence to confirm it.

---

## Quickstart (local demo)

```bash
git clone https://github.com/AlexaInc/hazu-glory-bot.git
cd hazu-glory-bot
pip install -r requirements.txt
ADMIN_PASSWORD='<choose-a-strong-password>' python3 app.py
```

Open `http://localhost:20000`:

1. **Register** a panel user (open registration), then log in.
2. **Admin panel** (`/admin-panel`) — password = `ADMIN_PASSWORD` env
   (default `STR` — **change it**).
3. **Dashboard → create/launch** — default region is **SG**; create
   accounts (sequential, Garena429 backoff built in), form a4-bot squad,
   set your guild id, start. Watch glory climb on the dashboard.
4. **Test Flow** (`/test-flow`) — full E2E pipeline with a fresh
   in-game-id ban gate before every stage (never logs in a banned
   account; fails honestly on any shortfall).
5. **Intel** (`/intel`) — ban check via the Garena support checker
   (in-game id only), profile/like clients (optional API keys), and the
   external source-health board.

### Environment variables

| var | default | purpose |
|---|---|---|
| `ADMIN_PASSWORD` | `STR` | admin-panel password — **set your own** |
| `SERVER_PORT` / `PORT` | `20000` | panel port |
| `HAZU_CREATE_ACCOUNTS` | `1` | `0` disables account creation |
| `HAZU_FLOW_REGION` | `SG` | test-flow mode region override |
| `HL_USERUID` / `HL_API_KEY` | — | Intel profile source (hlgamingofficial.com) |
| `RAPIDAPI_KEY` | — | Intel likes source |

### Region model

- `DEFAULT_REGION = "SG"` — creation/launch fallback region.
- Region is recorded per account at creation and enforced at first
  MajorLogin (standing rule: region correct at first login, never
  switched mid-session).
- Supported list still covers all10 regions (BD, IND, ID, ME, PK, VN,
  TH, BR, NA, SG) — SG is simply the default everywhere.

## Security

- `accounts.json`, `users.json`, `devices.json`, `token_cache.json`,
  `teams/`, `backups/`, `*.log` are **gitignored** — credentials and
  runtime state never enter history.
- Never commit tokens or passwords; keep `ADMIN_PASSWORD` in the
  environment, not in files.

## Layout

```
app.py            panel (dashboard, admin, test-flow, intel APIs)
br_engine.py      game engine: login, squad, matchmaking, match loop
guest_generator.py guest-account creation (429 backoff, per-region)
test_flow.py      E2E flow orchestrator (stage gates + ban checks)
ff_intel.py       Intel module (checker/profile/like clients)
templates/        dashboard, admin, login, test-flow, intel pages
tests/            unit tests (discover) + script checks (exit-code)
```
