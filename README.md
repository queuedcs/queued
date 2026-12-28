# Queued

Invite-only Counter-Strike 2 solo queue ranking platform. Muted tactical blue
identity with a cream light theme, a black client theme, Steam OpenID sign-in, and
strictly separated solo and per-partner duo ladders.

**Real data only.** No seeded players, fake matches, sample stats, mock revenue or
simulated queues. Zero means zero and says so.

## Features
- Steam OpenID sign-in, optional private site access link, referral code to unlock matchmaking
- Solo queue and one-friend duo lobby, NA/EU regions, 5v5 match room with map veto
- Solo ELO plus separate duo-pair ELO, records and leaderboards
- Player profiles with badges, reputation, friends list, `.rip` stats and public CS2 inventory
- Friends, direct messages, forum, support tickets with screenshots
- Cosmetics, paid-tenure tiers and Stripe-hosted Plus checkout
- Installable web client with microphone check, open mic or push-to-talk, and 1:1 lobby voice

## Structure
- `app.py` - Python stdlib HTTP server, routes, API, Steam callback, Stripe webhook
- `db.py` - SQLite schema and migrations
- `steam_auth.py` - Steam OpenID verification and public profile lookup
- `stripe_gate.py` - signed Stripe webhook handling, memberships, tenure
- `badges.py` - achievement and tenure logic
- `mailer.py` - optional support-ticket email
- `config.py` - owner env/secrets loading
- `static/` - pages, JS and CSS
- `desktop/electron/` - desktop client shell and build docs
- `systemd/` - user services
- `tools/` - static checks and live smoke test

## Checks
```
python3 tools/check.py
python3 tools/smoke.py
```

## Docs
- `SETUP.md` - domain, Stripe, email and launch steps
- `DEPLOY.md` - deployment
- `CHECKLIST.md` - completed work log
- `ROADMAP.md` - direction
