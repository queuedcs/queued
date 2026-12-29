# Tests

These run against temporary SQLite databases under `/tmp`. They never touch live data.

```bash
python3 tests/test_separation.py   # solo vs duo stats, ladders, veto/ready rules
python3 tests/test_founders.py     # invite gate, staff/founder access, uploads, Discord, checkout
python3 tests/test_stripe.py       # webhook transaction, subscription keying, price/currency guards
python3 tests/test_matchmaking.py  # solo 5v5 matching, regions, accept/decline, veto
python3 tests/test_wave2.py        # duo disable, signed client marker, device-code handoff, rate limiter
python3 tests/test_wave3.py        # staff naming cleanup, legacy env mapping, exe removal audit
python3 tests/test_shared.py       # unguessable streaming share links for large files
python3 tests/test_cs2_plugin.py   # CS2 plugin roster lookup, RCON match push, server key, match_end payload, duplicate report
python3 tests/test_voice.py        # headset/output routing, friend-only lobby voice, teammate-only match voice
python3 tests/test_app_window.py   # browser app window, launchers, PWA manifest, install flow
```

The browser-driven checks (voice, veto UI, client UI) need Firefox and geckodriver and are run
manually outside this folder.
