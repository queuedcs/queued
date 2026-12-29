# Tests

These run against temporary SQLite databases under `/tmp`. They never touch live data.

```bash
python3 tests/test_separation.py   # solo vs duo stats, ladders, veto/ready rules
python3 tests/test_founders.py     # invite gate, staff/founder access, uploads, Discord, checkout
python3 tests/test_stripe.py       # webhook transaction, subscription keying, price/currency guards
python3 tests/test_matchmaking.py  # solo 5v5 matching, regions, accept/decline, veto
python3 tests/test_wave2.py        # duo disable, browser-only sessions, subscription keying, rate limiter
python3 tests/test_wave3.py        # staff naming cleanup, legacy env mapping, client removal audit
python3 tests/test_shared.py       # unguessable streaming share links for large files
python3 tests/test_cs2_plugin.py   # CS2 plugin roster lookup, RCON match push, server key, match_end payload, duplicate report
python3 tests/test_servers.py      # server inventory: rcon_addr migration, capacity reservation, region gating
python3 tests/test_dathost.py      # DatHost pay-as-you-go Match API: setup, duplicate, webhooks, teardown, orphan sweep
python3 tests/test_audit_fixes.py  # audit fixes: presence, lobby lifecycle, timeouts, privacy, voice sessions, DatHost grace/gating
python3 tests/test_seo.py          # SEO/social previews: OG/Twitter tags, OG image, robots, sitemap, dynamic profiles, canonical redirects
python3 tests/test_queue_ux.py     # single Queue up -> QUEUED button, month season labels, owner-trigger + live-server queue gate
python3 tests/test_veto.py         # 10-map pool (Cache/Cobblestone), 8 bans -> final map pick from last two, picker starts T, no knife
python3 tests/test_location.py     # DatHost location catalog, WebSocket ping storage, lowest-average-ping match location, fallback
python3 tests/test_integrations.py # optional integrations: helper secret merge/chmod, Stripe/Discord/SMTP/CSST config flags
python3 tests/test_purchase_flow.py # signed Stripe webhook -> inventory/profile on paid; declined/cancelled/unpaid/wrong amount ignored
python3 tests/test_voice.py        # headset/output routing, lobby friend voice, all-player pre-game lobby, teammate-only in-game voice
python3 tests/test_access.py       # access-code vouch gate, profile codes, queue-up activation, chain redemption
python3 tests/test_webapp.py       # Play status/web-app cards, popup launcher, backend queue-gate + headers audit
python3 tests/test_router_regressions.py # POST router {} bodies, accept/decline, stats privacy, Stripe renewals/refunds, voice hello, free cosmetics
```

The browser-driven checks (voice, veto UI) need Firefox and geckodriver and are run
manually outside this folder.
