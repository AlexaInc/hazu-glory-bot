#!/usr/bin/env python3
"""Offline reproduction + fix-proof for the stuck-join2/4 spawn failure
(2026-12-14 task 2). Run directly:  python3 tests/check_spawn_retransmission.py

Reproduces the two historical failure modes from the real SG logs (cs19):
  Mode A — join completes (player-join frames flow) but the cmd0x65 session
           auth is lost -> the server never arms the session -> no own-state,
           no spawn ('never armed').
  Mode B — the447/448 startup join is lost -> the room never initializes
           the player at all (histogram cmds[1x13,2x3] only).

The mock now models the real server's arming rule (own-state only for
authed AND joined clients) and can drop the first auth/join datagram of
the first N clients (loss quotas). Four real E.play_game clients run
against it; with the retransmission fix ALL FOUR must:
  * print an honest 'own-state acquired ... uid= -> spawned' marker
  * print auth/startup retransmit lines for the lost datagrams
  * finish the match with movement counted by the server

Offline harness evidence only — live proof still comes from a real
4-player match run (never claimed from mocks alone).
"""
import asyncio
import contextlib
import io
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import br_engine as E                                    # noqa: E402
from tests.mock_garena import MockGarena                  # noqa: E402
from test_flow import spawned_uids_from_lines             # noqa: E402

TOKEN = "T" * 900
KEY = "2f3a4b5c6d7e8f901122334455667788"
CODE = "0122234"
UIDS = [19431000771, 19431000772, 19431000773, 19431000774]


async def _main() -> int:
    mock = MockGarena()
    mock.auth_loss_quota = 2        # first2 clients lose their first auth
    mock.join_loss_quota = 2        # first2 clients lose their first join
    mock.end_match_after = 16.0     # allow the4s join retransmit + spawn
    await mock.start()

    squad = [str(u) for u in UIDS]
    shared_ts = {"t": None}
    server = f"127.0.0.1:{mock.udp_port}"

    async def _one(uid: int) -> str:
        thunder, sharma = await E.build_match_startup_packets(
            TOKEN, KEY, CODE, uid, block_val=0, server_ip=server,
            region="SG", client_version="1.132.21")
        return await E.play_game(
            server, thunder, sharma, KEY, CODE,
            account_id=uid, player_region="SG", client_version="1.132.21",
            key=b"\x00" * 16, iv=b"\x00" * 16, match_index=1,
            bot_uid=str(uid), auth_token=TOKEN,
            squad_uids=squad, team_state=shared_ts)

    buf = io.StringIO()
    t0 = time.time()
    print("[check] launching4 clients...", file=sys.stderr, flush=True)
    with contextlib.redirect_stdout(buf):
        try:
            results = await asyncio.wait_for(
                asyncio.gather(*[_one(u) for u in UIDS]), timeout=100)
        except (asyncio.TimeoutError, TimeoutError):
            print("[check] GATHER TIMEOUT100s", file=sys.stderr, flush=True)
            for ln in buf.getvalue().splitlines()[-60:]:
                print(ln, file=sys.stderr, flush=True)
            await mock.stop()
            return 2
    elapsed = time.time() - t0
    print(f"[check] gather done in {elapsed:.1f}s", file=sys.stderr, flush=True)
    out = buf.getvalue()
    lines = out.splitlines()

    failures = []

    def check(cond: bool, msg: str):
        if not cond:
            failures.append(msg)

    #1. every client finished the match
    check(len(results) == 4, f"expected4 results, got {len(results)}")
    for r in results:
        check("finished" in str(r), f"client did not finish: {r!r}")

    #2. honest spawn evidence: distinct own-state markers for all4 uids
    spawned = spawned_uids_from_lines(lines)
    missing = [u for u in squad if u not in spawned]
    check(not missing, f"spawn markers missing for uids {missing} "
                       f"(spawned={sorted(spawned)})")

    #3. retransmissions actually happened for the lost datagrams
    auth_re = out.count("auth retransmit")
    join_re = out.count("startup retransmit")
    check(auth_re >= 2, f"expected >=2 auth retransmits, got {auth_re}")
    check(join_re >= 2, f"expected >=2 startup retransmits, got {join_re}")

    #3b. squad formation input path exercised: the mock broadcasts a
    # cmd2012 other-player snapshot once all4 are armed — every client
    # must log formation activation (nearest-teammate slot follow).
    form_re = out.count("formation: slot")
    check(form_re >= 4, f"expected >=4 formation activations, got {form_re}")

    #4. the mock's view: losses happened AND all4 clients armed+spawned
    dropped_auth = len(mock.udp_events("udp_auth_dropped"))
    dropped_join = len(mock.udp_events("udp_join_dropped"))
    own_states = mock.udp_events("udp_send_own_state")
    check(dropped_auth == 2, f"expected2 auth drops, got {dropped_auth}")
    check(dropped_join == 2, f"expected2 join drops, got {dropped_join}")
    check(len(own_states) == 4,
          f"server armed4 own-states, got {len(own_states)}")
    moved = [a for a, cl in mock._udp_clients.items() if cl.get("moves", 0) > 0]
    check(len(moved) == 4, f"expected4 clients moving, got {len(moved)}")

    # ---- report -------------------------------------------------------
    print("=== check_spawn_retransmission ===")
    print(f"elapsed {elapsed:.1f}s | results: "
          f"{[('finished' if 'finished' in str(r) else r) for r in results]}")
    print(f"spawn markers: {len(squad) - len(missing)}/{len(squad)} "
          f"uids={sorted(spawned)}")
    print(f"retransmits: auth={auth_re} startup={join_re} | mock: "
          f"auth_dropped={dropped_auth} join_dropped={dropped_join} "
          f"armed={len(own_states)} moving={len(moved)}/4 | "
          f"formation activations={form_re}")
    if failures:
        print("FAILURES:")
        for f in failures:
            print(f"  - {f}")
        # keep the captured engine log tail for debugging
        print("--- engine log tail ---")
        for ln in lines[-40:]:
            print(ln)
        await mock.stop()
        return 1
    print("PASS: all4 clients spawned (own-state markers) and finished "
          "despite injected auth/join datagram loss")
    await mock.stop()
    return 0


if __name__ == "__main__":
    rc = asyncio.run(_main())
    sys.exit(rc)
