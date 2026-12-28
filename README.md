# Queued

Original CS2 solo & duo queue platform. Deep navy + ice-blue tactical identity,
Steam OpenID sign-in, customizable player profiles, full platform match stats,
`.rip` (csst.at) stat intel, NA/EU ranked ladders, cosmetics, and Stripe-gated
membership.

**Real data only.** No seeded players, fake matches, sample stats, mock revenue,
or simulated queues. Zero means zero and says so.

## Structure
- `app.py` — Python stdlib HTTP server, sessions, Steam OpenID callback, JSON API, static pages
- `db.py` — SQLite schema + free cosmetics
- `steam_auth.py` — Steam OpenID 2.0 verification + optional Steam Web API profile fetch
- `stripe_gate.py` — HMAC-verified Stripe webhook handling, dedup, membership & cosmetic unlocks
- `config.py` — loads `owner/queued.env` and `owner/secrets.json` (never source)
- `static/` — blue tactical UI (dark default, saved light toggle, responsive)
- `systemd/queued.service`, `DEPLOY.md`, `owner/`, `tools/check.py`

## Local check
```
python3 tools/check.py
```

## Deploy
See `DEPLOY.md`.
