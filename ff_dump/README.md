# ff_dump — official-client network capture for the emulator

A **passive** Windows DLL that you attach to the Android-emulator process on
your PC. It records every network request the emulator makes (TCP/UDP
payloads in hex, DNS lookups, connection setup/teardown) plus process
activity (process list, new process spawns with full command lines, loaded
modules) into a plain-text log. It **never modifies, delays, or drops
packets** and never touches game memory — it only reads and writes a file.

## Files

| File | What it is |
|---|---|
| `dist/ff_dump64.dll` | dumper for 64-bit processes (most modern emulators) |
| `dist/ff_dump32.dll` | dumper for 32-bit processes |
| `dist/inject64.exe` | injector that loads `ff_dump64.dll` into a process |
| `dist/inject32.exe` | injector for 32-bit processes |

Keep a DLL next to its injector (default), or pass `-dll <path>`.

## Capture procedure

1. **Start the emulator**, leave the game at the login screen.
2. **Find the process that carries the traffic**: open Task Manager →
   *Details* (or *Processes*) → add the *Network* column → start the game
   briefly and see which process's network climbs. Common names:
   `dnplayer.exe` / `LDMultiPlayer.exe` (LDPlayer),
   `MuMuPlayer-12.0.exe` / `NemuPlayer.exe` (MuMu),
   `HD-Player.exe` (BlueStacks), `Nox.exe` (Nox),
   `MEmu.exe` (MEMU). You can also list everything:
   ```
   inject64.exe -l
   ```
3. **Inject** (use `inject64.exe` first; if it says *bitness mismatch* use
   `inject32.exe`):
   ```
   inject64.exe -n dnplayer.exe
   ```
   On success it prints `[OK] pid=… loaded ff_dump`.
4. **Confirm the dump started**: a file named
   `ffdump_<pid>_<date>_<time>.log` appears **in the same folder as the
   DLL**, starting with an `INIT | ff_dump v1` line, then `PROC`, `MOD`
   lines. If nothing appears, Windows Defender may have quarantined the
   DLL — add a folder exclusion and re-inject (injectors are unsigned, so
   SmartScreen/Defender heuristics sometimes fire).
5. **Do the capture run**: create ONE new account, then play ONE complete
   CS Ranked match (queue → match → match end). Keep it to this single
   run so the log stays clean.
6. **Stop**: just close the emulator when the match ends (no uninstall
   needed). Zip the `ffdump_*.log` file(s) and upload them.

## What you get / what it means

- `CONN / SEND / RECV / CLOSE` with `ip:port` and full payload hex —
  endpoints, timing, packet order, protocol framing.
- `DNS` lines — every hostname the client resolves.
- `SPAWN` lines — emulator helper processes and their command lines;
  `PROC tick` — full process list every 30 s.
- **HTTPS content (login/MajorLogin) stays TLS-encrypted** in this dump
  because the TLS runs inside the Android guest — we still get the exact
  hosts (SNI), IPs, sizes and timing. The **game protocol** (gateway,
  matchmaking, match packets) is plain framing + AES blobs on the wire and
  is captured fully, including the plaintext packet prefixes (region line
  bytes) — exactly what we need to verify region/lobby behaviour.
- Payloads are capped at 2048 bytes per call (set env `FF_DUMP_MAX_HEX`
  before injection for more).

## Security note

The log contains live session material (tokens inside TLS blobs stay
encrypted, but account ids, endpoints and game frames are visible).
Treat it as a sensitive file; sharing it here for analysis is fine — it
will be handled as untrusted data and no credentials will be echoed back.

## Rebuilding from source

```
ff_dump/build.sh        # needs zig (see ZIG= in the script)
ff_dump/ff_dump.c       # the DLL
ff_dump/inject.c        # the injector
ff_dump/vendor/         # MinHook 1.3.3 (MIT), the only dependency
```
