# HAZU BOT — SG region tests

Two harnesses proving the Singapore region works end-to-end **without any
outbound Garena traffic** (no accounts are registered, no matches are run).

```bash
python3 tests/test_sg_region.py   # 38 checks — region table, validation,
                                  # packet prefixes, login payload, guest-gen
                                  # geography, full create_four_accounts() pipeline
python3 tests/test_sg_http.py     # 16 checks — real aiohttp round trip:
                                  # login -> POST /api/user/start_guild {region: SG}
                                  # -> credits deducted -> team file written ->
                                  # /api/teams reports SG
```

What is stubbed: `AccountGenerator.generate_batch` (Garena registration) and
`account_loop_guest` (the bot/match worker). Everything else is the real code.
