# OB56 Reversal Notes

## §30 Gateway init handshake — wire format DECODED (2026-12-17 evening session)

> Prior §29 notes were lost with the file; this file restarts the log.
> Session date confusion: system prompt says 12-16, container clock says 12-17
> (ps/file times). Times below are container-local.

### ★★★ Correct gateway init packet (verified: account recognition + aid echo)

```
[cmd u8 ∈101..149][region u8=0x19 BD]
[account_id u64 BE]          ; = MajorLoginRes tag1
[server_time u32 BE]         ; = MajorLoginRes tag21 — MUST equal issued value exactly
[watermark/pad u32 BE]       ; value ignored by server (0 / CRC / anything → same reply)
[len u32 BE]
[AES-CBC-PKCS7(aes_ak, iv_i, jwt) as raw bytes]   ; data MUST be encrypted — this is
                                                   ; how the server extracts account_id
```

- Equivalent to the engine's `build_tcp_startup_packet` (its hex-string form is
  converted with bytes.fromhex → binary on the wire). Engine format was RIGHT.
- Watermark (CRC32(ip‖port‖UTF8(key27))) NOT required: tag26 absent in OB55
  responses; pad value provably ignored.
- cmd/region: swept 0..255 / 101..149 — no effect on outcome.
- server_time MUST match the login-issued tag21 (st=now → unrecognized 9B).
- Session-store TTL: recognized at ≥11 min, dead by ~23 h.

### Response taxonomy (frame = [cmd u8][len u32 BE][pb] — Unserialize format)

| trigger | bytes | pb |
|---|---|---|
| unparseable / unknown account / bad st / raw jwt | 9 B `0b00000004100b200b` | {2:11, 4:11} |
| valid (aid,st) + encrypted token | 15 B `0b0000000a08<aid varint>100b2002` | {1:aid, 2:11, 4:2} + FIN |

- Interpreted as INITFAIL-style notify: field2=11 = Proto_INITFAIL_NTF under
  value__ convention (NONE=0), field4 = sub-reason (2). Client-side reason
  enums (GCommon.DisconnectedReason: [2]=MultiLogin, [11]=DeactiveDisconnect;
  .Proto family [2]=Proto_MULTILOGIN_NTF) are candidates but NOT confirmed.
- 4:11 = cannot identify account; 4:2 = identified but rejected. Stable for
  EVERY identified attempt (fresh single-login account at age 8 s included).

### Timeline / root-cause narrowing

- 12-15 15:53:58 — flow run4 FULL PASS (gateway worked) — pool jwts are ALL
  release_version=OB55 (92/92) ⇒ gateway accepted OB55 claims then.
- 12-16 ~19:37 flow #1 finished (HTTP steps only need jwt); ~19:41
  guest_generator/br_engine OB55-pins committed-to-worktree (uncommitted);
  19:44:12 "5 session ends ×4" — storm begins. No code commits between.
- version config rolled: 1.135.3 → **1.135.4 (OB56)** during this window
  (live ver.php now: remote_version=1.135.4, latest_release=OB56,
  gop_url EMPTY, garena_login=False, is_firewall_open=False,
  login_failed_count=2, client_ip=136.67.3.206).
- ⇒ server-side change (1.135.4 rollout) between 12-15 15:53 and 12-16 19:44
  tightened gateway acceptance. Our packet format/claims unchanged since.

### OB56 MajorLogin route (=500) — new characterization

- Response = **65 B, body-INDEPENDENT, deterministic F(X-GA-SV)** (identical
  for identical X-GA-SV even with different/empty/long bodies; varies per
  second). Ends `05 0a`. ⇒ handler fails BEFORE reading body ⇒ header/route
  level, not schema.
- Same 65 B via httpx / requests / curl(HTTP/2) ⇒ not TLS-ALPN-gated.
- Decrypt attempts on saved sample (ob56_65b.bin, SV=1797541234): AES
  CBC/ECB/CTR/GCM × {Config key/iv, ref MAIN_KEY/IV, vercfg_sign-derived,
  SV-derived, md5(ip)} — ZERO hits.
- OB55 control with full real payload → 200/1232 B (route alive).

### Bans & probe discipline (learned the hard way)

- **Init probes with valid decryptable tokens are toxic in bulk**: account
  8581872739 (dozens of probes) → BANNED "Protection Bypass" (real: MajorLogin
  answers 200/97 B containing literal `Protection Bypass` pb {4:"Protection
  Bypass"}). ≤3 probes:8581969241 / 8581979642 stay FREE.
- Banned today: 8578444486, 8578446996 (force_fresh relogin, flow-history),
  8581872739 (probe spam), 8578442600, 8578445687, 8578393723 (flow+probes).
- Ban check: `GET /api/intel/ban?uid=<account_id>` with panel Bearer token
  (guest-uid lookups unreliable — T_P_WRONG_ACCOUNT). Use GAME account_id.
- Login guard: force_fresh on 23h-old flow-used accounts → protection bypass
  even with NLE OK. Fresh-today accounts relogin OK (once).
- pkill -f "python3 app.py" self-matches — never use.

### Environment / infra state

- Egress IP 136.67.3.206 (datacenter). WARP wireproxy running:
  SOCKS5 127.0.0.1:25344 / HTTP 25345, pid 445486 (process warp-proxy-0f8e0601).
  Gateway reject IDENTICAL via WARP (104.28.237.252) ⇒ not our-IP-specific.
- Fresh single-login accounts FREE: 8581969241 (aid 19464374403),
  8581979642 (aid 19464401830) — each has valid OB55 jwt (exp ~04:00 next day).
- ml_raw.bin = full MajorLoginRes capture (offset 64): tags 1,2,3,4,5,8,9,10,
  15,16,21,22,23,24,25,27 — **tag27 = watermark key string present, tag26 ABSENT**.
  server_time (tag21) differs from record when record is from an older login.

### Open questions

1. Exact meaning of {2:11,4:2} (INITFAIL reason 2?) — enums not confirmed;
   localization BE_KICKED_OFF_KEY_{0}_{1} text lives in game data (XAPK assets,
   not grepped yet — needs targeted asset-bundle search, full-tree grep times out).
2. What the gateway now requires post-1.135.4 (new session field? new login
   backend?). OB56 route is the only path to a current-format session but
   answers 500 header-level for every request we send.
3. Whether the official client currently logs in (user device) — would prove
   whether OB56 route is globally broken mid-rollout or client-specific.

## §31 — Init-gate forensics (12-17 evening segment)

### What was proven this segment
1. **The engine's real starter packet = the same K-frame** (`build_tcp_startup_packet` L2576 → `7219`+aid+st+pad0+len+AES(jwt), sent with `0219` ka by `_open_account_tcp`). cmd/ka are irrelevant: fresh-session probes cmd101/cmd114, with/without ka → all **15B `{1:aid,2:11,4:2}`** (control A/B/C on 8582144714).
2. **Failures are cumulative per account (~3 strikes)**: after ~3 failed inits an account's *next* session gets 9B `{2:11,4:11}` on its FIRST probe (8582119126 4th session). Matches the "cap ~3 gateway probes" ban heuristic. Probing accounts: 8582144714 (3 used), 8582158348 (2 used), 8582119126 (poisoned).
3. **ChooseRegion is not the missing binding**: fresh jwt + ChooseRegion → `400 BR_ACCOUNT_UPDATE_REGION_FAILED` (region lock BD, benign) and init still {4:2}.
4. **Ping is not the binding**: `send_ping` (loginbp/Ping, OB55) → HTTP 200, init still {4:2}.
5. **No alternate MajorLogin host**: all ver.php URL fields probed with the OB56 gg payload (gin/core/dl/cdn/loginbp…) — only loginbp answers,500/65B.
6. **Init token source = MajorLogin tag8 exclusively**: `UpdateTokenInfo` has ONE caller (`ProcessMiddleLoginRes`); `GetLoginDataRes` has no token field (only nickname/functional/informational addrs).
7. **jwt claims old-vs-new identical structure** (both `release_version=OB55`, svr=1, HS256, same claim keys) — but NO working-era jwt survives (8h exp; pre-break pair from 8578399612 expired → 9B).
8. **12-16 19:44 break = same init reject**: `[ONLINE] connected` prints on WRITE SUCCESS only (never reads a response); the "connected→closed→reconnect" flap = the server FINing after the {4:2} frame; `5 session ends` kill = accumulated rejects. The break was the init gate appearing, not a client/pool issue.
9. **OB56 65B head = MAC'd error blob** (64B high-entropy + `0x0a`), needs native 0xf3 — no readable reason code.
10. **Client's custom header set (metadata literals)**: `ReleaseVersion`, `X-GA`, `X-GA-RV`, `X-GA-SV`, `Bearer ` — exactly what we send (we omit X-GA-RV; prior X-GA-RV probe ×4 → 500 anyway). Client has explicit High-RV fallback logic (`ForceUseOldReleaseVersion`, `OldReleaseVersion`, `High ReleaseVersion Login`) → the official client likely falls back to OB55 too ⇒ its jwt may be OB55-claims ⇒ **the {4:2} gate may be session/provenance, not claims** — undecidable without a live official capture.
11. Header assembly = `CreateRequest` → `HttpManager.ProcessCustomHeaders` @0x82c07e8 (7 static string slots, runtime-materialized via IFix loader @0xa2f5e50 — not plaintext in .data).

### Dead this segment (do not retest)
- cmd101 vs114, ka presence, ChooseRegion pre-init, Ping pre-init, alternate MajorLogin hosts, GetLoginData-as-token-source, pre-break jwt (expired), OB5665B-head decode (needs 0xf3).

### Open (ranked)
1. **Official-client live capture** (mitm on user's phone: MajorLogin request + first gateway frames) — the only decisive datum; ask user (home_probe.py also still pending on their side).
2. OB56 request difference (headers/body) — RE blocked by string encryption; header NAMES now known = no extras beyond X-GA-RV.
3. native 0xf3 port (config.arm64_v8a.apk) to read OB56 error blob.
4. Session/provenance factors (IP ruled out; what binds a session to the gateway remains unknown).

## §32 — Revised diagnosis 2026-12-18: route-level map after the "503 window"
(User correction: official client logged in successfully ~12:07–12:15 while
our probes were uniformly 503/500 — global-outage conclusion RETRACTED.)

### Route/gateway map (zero-state probes, all safe)
- Gateway ALIVE on every address: loginbp (10 IPs: 148.222.66.x +
  202.81.97.x) and clientbp (20+1 IPs) — identical behavior per pool,
  same wildcard cert, direct AND WARP egress, python+curl stacks.
  It dispatches by the ReleaseVersion header:
  - **RV=OB55 -> legacy auth pool -> `503 No server is available`**
    (Apache balancer, ZERO healthy members; body-independent:
    empty/64B/512B/form-shaped all identical). Pool served our bot
    through 2026-12-17 21:29 (account created); dead by 12-18 11:27.
  - **RV=OB56 -> gate -> app**:
    - X-GA-SV all-digit (unix ts, version code) -> `500` + 64B MAC
      envelope (gate reject; body-independent).
    - X-GA-SV containing ANY non-digit (vercfg_sign, 1.135.4, 1.8.1,
      hotfix hash, "OB56", "garbage123") -> gate PASSES ->
      app -> `400 SignError1` for EVERY public-config value, with
      empty / random / AES-structured (f107=vercfg_sign) bodies,
      with or without X-GA-RV. The sign check precedes body parsing;
      the valid X-GA-SV is NOT any public config constant -> derived/
      protected material (constraint 6: will not reconstruct).
- NLE bdnetwork.ggpolarbear.com: same 503 no-backend (separate host).
- Alive throughout: ver.php (200; bot-params and official-channel
  params 3rd_party/thirdparty/1.7.0 return IDENTICAL config), Garena
  SSO (register+token:grant succeeded 11:27), ffmconnect.
- global-metadata.dat contains `ver.php` -> official client uses the
  same config source; server_url=loginbp... confirmed for both.

### Timeline vs user's official-client login
- OB55 pool: UP through 12-17 21:29; DOWN (no-backend) 12-18 11:27
  -> still 12:20 (poller, every 45s).
- User's official-client full login: ~12:07–12:15 ("just now") ->
  simultaneous with our 503/500/SignError1 -> official client
  traverses the OB56 gated route successfully; discrimination is
  per-request material, NOT global availability.

### Contract deltas found (bot vs official)
1. X-GA-SV: bot sends unix timestamp (digit-only -> gate-rejected on
   OB56); official sends a non-digit sign whose value is protected.
2. ReleaseVersion: bot pins OB55 (legacy pool — now drained); official
   sends OB56 (config latest) through gate+sign.
3. X-GA-RV header: official header set includes it; bot omits (only
   meaningful after a valid X-GA-SV — untestable at this layer).
No endpoint/version mismatch: endpoints and versions selected by the
bot equal the official config (loginbp, OB56, 1.135.4, 1.ca0297f5195a4bdf).

### Classification
Remaining blocker = **server-side restriction**:
(a) legacy OB55 auth pool drained (route availability — body-independent,
    all nodes); (b) sole remaining OB56 route behind sign validation
    requiring official-client material we may not derive (constraint 6).
Endpoint selection: correct. Version config: current. Field contract:
capture-verified. Not fixable client-side; live login claim withheld
until a legitimate live test passes (constraint 9).

### §32.1 — Final protocol/contract map (post-`fix it` sweep, 12-18 13:4x)
- All region configs (BD/IND/ME/SG/ID/PK/EU/US/TH/VN/NA/LK) return the
  SAME server_url (loginbp.ppmainecoonghj.com) — no regional alternate.
- All live auth frontends identical: loginbp/clientbp.ppmainecoonghj,
  clientbp.freefireind.in, client.us.freefiremobile.com
  (OB55=503 no-backend, OB56=gate500). ggpolarbear/freefiremobile
  loginbp variants = DNS-FAIL. Unified gateway everywhere.
- Protocol edge (all -> 503): HTTP/2 (nghttp2 ALPN ver=2), HTTP/1.0,
  HTTP/1.1; port80 = empty reply; no AAAA (IPv4 only).
- OB56 app contract by endpoint (SV=non-digit):
  * MajorLogin/MajorRegister/ChooseNewbieChoice -> SignError1 (or 500/\n
    for register/newbie) — credential-issuing endpoints sign-walled;
    value-independent of X-GA (v1 1 / v1<sign> / sign / version) and
    X-GA-RV (1 / OB55 / OB56), body-independent (empty/random/AES/
    f107-structured).
  * GetLoginData/ChooseRegion -> **401 missing Authorization** — normal
    session contract, NO sign needed (only a Bearer jwt; all pool jwts
    expired).
  * Gate rejection (digit SV) advertises response header
    `x-ga-rv: 1` — informational only; sending X-GA-RV:1 changes nothing.
- Sign source exhausted OFFICIALLY: ver.php fields (all), SSO responses
  (grant_full.json keys: uid/open_id/access_token/refresh_token/
  platform/expiry/scope — no sign field), response headers (none but
  x-ga-rv:1), public constants (vercfg_sign full/hex,1.135.4,1.8.1,
  hotfix hash, OB56, garbage). Valid X-GA-SV = derived/protected
  client material — reconstruction barred by constraint 6.
- Conclusion unchanged: server-side restriction (OB55 pool drained +
  OB56 credential endpoints sign-walled). No client-side fix remains
  inside the constraints; OB55 restoration => existing code works.

### §32.2 — Complete endpoint map ("find new endpoints" sweep, 12-18 14:2x)
Zero-state classification of every candidate. Classes:
- **Sign-walled (credential)**: /MajorLogin, /Login — SignError1 from
  X-GA-SV header ALONE (body-independent incl. f18/f10/f2/f3 garbage,
  GET=POST, all public SV values, all5 frontends). Digit SV -> gate500.
- **App-500 (no header sign, needs valid payload)**: /MajorRegister,
  /ChooseNewbieChoice (500 on empty body).
- **Session-class (401 missing Authorization, sign-free, need game jwt)**:
  /GetLoginData, /ChooseRegion, /GiveAccountNewbieRoles,
  /SelectPresetLoadout, /GetPlayerPersonalShow, /Logout.
- **Public**: /Ping -> 200.
- **404 (router)**: all V2/new/refresh/token/bootstrap/sign guesses,
  trailing-slash + case variants (Go '404 page not found').
Hosts: loginbp/clientbp.ppmainecoonghj + clientbp.freefireind.in +
client.us.freefiremobile.com + login.advance.freefiremobile.com = SAME
unified sign-walled gateway. testconnect.garena.com = JSON SSO test env
(no game auth). authinternal/gop/castle/web.*.api = connection-refused.
ppmainecoonghj DNS brute (15 names) + CT logs: no hidden auth hosts.
Conclusion: no credential path exists outside the X-GA-SV sign wall;
the bot already targets the complete correct endpoint set.
