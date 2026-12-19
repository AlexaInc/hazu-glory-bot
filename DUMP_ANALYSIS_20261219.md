# Official-client dump analysis — ffdump_1708_20261219_222057

Source: user capture with our `ff_dump64.dll` (hooks 14/14 OK) inside BlueStacks x64,
pid 1708. Window 22:20:57.648 → 22:29:20.153 (~8.4 min), 62,716 lines.
Stated scope: create a new account → play one CS match → back to lobby.
Raw log: `/home/user/ffdump_x/ffdump_1708_20261219_222057.log` (188,348,684 B).
This document = findings + the wire deltas they imply for the bot.

## 1. Flow timeline (from the dump)

| time | event |
|---|---|
| 22:20:57 | inject; hooks live (procs predate inject → SPAWN 0) |
| 22:21:04 | first HTTPS bursts (Garena platform + Akamai + AWS) |
| 22:21:26–31 | login burst (Garena SG hosts) |
| 22:21:27.973 | gateway connect `148.222.67.73:39698` + info `202.81.99.208:39800` |
| 22:21:45 | search/start frame on gateway (`0307…`, 1382 B) |
| 22:23:15.886 | match begins: game UDP `124.108.140.148:10012` opens |
| 22:23:16.574–.742 | dispatch TCP `148.222.66.211:6674` (1 exchange) |
| 22:23:16.8+ | pb signaling `148.222.66.205:8006` + heartbeat UDP `:8008` + probes UDP `202.81.118.36:8001` |
| 22:23:17.658 | **room roster broadcast — 4/4 players, 1 s after start** |
| 22:23:15–22:29:07 | match plays: game UDP steady 20–35 pkt/s recv (~5 m 50 s) |
| 22:28:54–22:29:04 | player-leave events (pb f1{37}) |
| 22:29:07 | game sockets close; 22:29:08 result message; back-to-lobby HTTPS |

## 2. Endpoint map (ip-api batch geo)

| addr | role | geo |
|---|---|---|
| `148.222.67.73:39698` | **gateway** (session/cmd frames, whole session) | SG — Garena Online Pte |
| `202.81.99.208:39800` | info/addrs-style TCP (whole session) | SG — Garena |
| `148.222.66.211:6674` | **match dispatch** (pb, one exchange) | SG — Garena |
| `148.222.66.205:8006` | **match signaling** (plaintext pb, whole match) | SG — Garena |
| `148.222.66.205:8008` | signaling heartbeat (UDP, 16 B / 5 s both ways) | SG — Garena |
| `124.108.140.148:10012` | **game server** (UDP, encrypted frames) | **Taiwan** (TW node, server-placed) |
| `202.81.118.36:8001` | device/client registration probes (5 one-shots) | SG — Garena |
| `202.81.96.8`, `202.81.123.2`, `148.222.66.19`, `148.222.71.21` :443 | login/platform HTTPS | SG — Garena |
| `34.104.32.54:443` (95.9 MB down), `108.156.144.72`, `13.202.40.139`, `65.8.76.21` | asset/CDN downloads | GCP / AWS SG / AWS Mumbai / Akamai |
| `222.165.164.65` | user's home egress seen in traffic | **Sri Lanka Telecom, Colombo** |

DNS is hidden (DoT `8.8.8.8:853`, only `cloud.bluestacks.com` in DNS lines);
TLS contents not decryptable (session keys inside login responses). SNI parse
attempted — ClientHellos exist but extension walk is unreliable on this capture;
hostnames above are inferred from IP geo + port behavior.

## 3. Gateway wire (plaintext — fully readable)

Frame layout (all commands): `[cmd 1][line 1][00][u24 len][body…]`;
OnLine adds the known `[nonce][line][uid8][ts4][pad4][ts2][u32 len][AES]`.

- **KA = `02 07`** — 58 times, every ~8 s, for the whole session (incl. during match).
- **OnLine = `82 07 …`** — structure byte-identical to our builder; **line byte = 0x07**.
- search `03 07 0000 0560 …`, cmd `1d 07`, cmd `28 07` — line 0x07 on every frame.

**Δ vs our bot: we send line `0x15` for SG everywhere on this channel;
the official client sends `0x07`.** BD `0x19` / IND `0x14` (our proven mapping)
are untouched — only the SG line was wrong (it was never capture-verified).

## 4. Match dispatch + pb signaling channel (NEW — our bot has none of this)

Dispatch `6674` (4 B BE length + protobuf):
- client → `{f1: room_id "FFD58FB4…97SG_2134331226080575488", f2: identity{android "9",
  model "SM-S908E", abil "armeabi-v7a", uuid "84eea5ca-…", client hash "FFD58FB4…97",
  tag "voice", brand "samsung", soc "qcom"}, …}`
- server → `{f1: "148.222.66.205", f2: 8006, f3: 0}` — **hands out the pb endpoint**.

TCP `8006` message catalog (plaintext pb, 4 B BE length prefix):

| dir | shape | meaning |
|---|---|---|
| C→S | identity + room + `f4=5 f5=1 f6=1104 f11=self_uid` | join (self uid **19484459340**) |
| S→C | `f1{7} f2=8008 f3=3831 f4=10 f5=8020 …` | channel config (heartbeat port, voice 8020?) |
| S→C | `f1{25} f2="<uid>" f3/n …` | per-player join/state events (**= our cmd101 equivalent**) |
| S→C | `f1{36} f2=[4 uids] f3=room …` | **full roster broadcast** (4/4 at +2 s) |
| C→S | identity-only pings, `f3=self_uid` state msgs, roster ACKs | client keep-in-sync |
| S→C | `f1{37} f2=room f3{uid,f2=2}` ×3 | player left at match end |
| C→S | `f1=room f3=3831` | leave-room |

UDP `8008`: fixed 16 B header (`710fcced…` / ASCII-time variant) + 5 s echo,
RECV appends 32 B challenge. UDP `8001` probes carry ASCII uuid + client hash
(device registration to Garena SG, 4 sub-commands `ea/eb/ed/ee`, +1 at end).

**Implication:** post-OB56 the roster / own-state / round flow is driven by this
pb layer. Our bot opens only gateway + game UDP and waits for cmd101/own-state
that now arrive (if at all) on channels we never connect → matches the observed
run-#2 failure (lobby never fills, round 0, own-state never sent, spawn 0/4).

## 5. Region verdict

- Room id prefix **`SG_`** + all control-plane on Garena SG → **queue region = Singapore**
  (user's SL = FF Global → SG position confirmed by the official client itself).
- Game node in Taiwan = server-side placement inside the SG pool; nothing to configure.
- Official func/info addrs observed `148.222.67.73:39698` / `202.81.99.208:39800`
  vs our hardcoded `202.81.106.94:39699` / `202.81.106.13:39801` — ours still
  connect (run #2 gateway sessions lived) but the values are stale; prefer
  server-provided addrs from the login response when we parse it.

## 6. Bot changes

**Done in this round (line byte, evidence = §3):**
- gateway line for SG `15 → 07`: OnLine builder, KA `0215→0207`, search pfx
  `031500→030700`, squad `_sq_prefix`, `_jxe_br_prefix`, app mirrors, REGION_LINES["SG"].
- tests/mocks updated to 07 (`check_sg_region`, `test_sg_only`, `check_invite_backoff`
  stale BD-routing check fixed → 35/35, `harness_match_flow`, `mock_garena`).
- **kept** match-auth `rbyte = 0x15` (phone-capture proven 2026-12-09; the dump's
  game-UDP framing is obfuscated — no direct evidence either way).

**Next (the big one):** implement the pb match-signaling layer —
1. after StartMatch/dispatch, open TCP to the dispatch-provided `{ip,8006}`;
2. send the join message (identity + room_id); parse config → open UDP 8008 heartbeat;
3. treat `f1{36}` roster / `f1{25}` events as the player list (replaces cmd101 wait);
4. map loading/leave to `f4=5`-style state messages; keep game UDP as-is;
5. live A/B: verify `0207` KA accepted + roster arrives + own-state/spawn fires.

Open/uncertain: game-UDP framing (obfuscated header — first pkt `61772918…`,
14 B heartbeats), whether cmd0x65 match-auth exists in the official flow,
`region_list[2] = "EUROPE"` junk in our StartMatch (official list is encrypted —
room id says SG, worth setting to SG), TLS-side fields (jwt lock, GetLoginData addrs).
