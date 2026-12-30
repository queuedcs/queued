# Queued

Invite-only Counter-Strike 2 solo queue ranking platform. Muted tactical blue
identity with a cream light theme, a dark tactical theme, Steam OpenID sign-in, and
ONE unified ELO leaderboard: solo and duo-queued matches both move the same player
ELO (duo queue is live through the Queued Plus friend slot; per-partner duo records
stay on profiles).

**Real data only.** No seeded players, fake matches, sample stats, mock revenue or
simulated queues. Zero means zero and says so.

## Features
- Steam OpenID sign-in for anyone; queueing needs an access code from the creator, staff, or a player who has already queued up (code is on eligible profiles; queueing up once activates your own code); queueing itself is gated by the owner's matchmaking trigger and a live server in your region
- Solo 5v5 queue and a one-friend Plus duo lobby (both players click Queue up; the pair stays on the same team with duo ELO rules), NA/EU/Asia regions, match room with captain map veto (ban to last two, next captain picks final map and starts T side) and per-match lowest-average-ping DatHost location selection
- ONE unified ELO leaderboard — every confirmed match moves the player's own ELO: solo-queued players get flat +35 win / −35 loss, players queued as a duo get +20 win / −50 loss on the same ELO; accounts start at 1,000 ELO (100 floor); queue only matches players within 1,000 ELO of each other; 8 rank designs advance every 1,000 ELO up to 8,000; a 3+ game win or loss streak shows on the profile with the streak's ELO total; profiles show a Duo queue % stat and most-played duo partners (per-partner records stay user-specific)
- Pre-match ELO registration (`match_elo.py`): at match creation every player is locked as solo or duo-queued with their win/loss deltas on `match_players` (`queue_mode`, `pair_key`, `elo_win`, `elo_loss`) and verified before finalization. Each player's delta applies only to their own `users.elo` (duo +20 / −50, solo +35 / −35); no separate duo ladder is ranked
- Player profiles with badges, reputation, friends list, `.rip` stats and public CS2 inventory
- Friends, direct messages, forum, support tickets with screenshots
- Cosmetics (free and paid), paid-tenure tiers and Stripe Payment Links for Plus; optional server-side Stripe Checkout when a restricted key is set
- Browser-only app with microphone check, open mic or push-to-talk, headset/output selection, saved mic/headset volumes (0-200%), saved per-player mutes, black speaking mic icon on a talking player's avatar (hidden when silent; your own icon also shows while talking queued solo in Play) and auto-connected voice: 1:1 with your Play lobby friend, all 10 players together in the pre-game/veto match lobby, then teammates only once the game starts (STUN-only; a TURN relay is not configured)
- Play voice gate: hitting Play opens a microphone + headset + PTT/connection check before the Play tab is visible, including a live decibel meter (-60 to -6 dBFS) with a "We hear you" confirmation so you can verify your microphone is picking up your voice; microphone, headset/output, PTT key/mode and volumes save to signed-in accounts
- Web app popup on Play: works in any modern browser and opens the same `/lobby` in its own window with no EXE/install; identical session and access-code gate enforced on the backend

## Structure
- `app.py` - Python stdlib HTTP server, routes, API, Steam callback, Stripe webhook
- `db.py` - SQLite schema and migrations
- `steam_auth.py` - Steam OpenID verification and public profile lookup
- `stripe_gate.py` - signed Stripe webhook handling, memberships, tenure
- `dathost.py` - DatHost pay-as-you-go CS2 Match API: per-match template duplicates, webhooks, stats/ELO, teardown
- `badges.py` - achievement and tenure logic
- `mailer.py` - optional support-ticket email
- `config.py` - owner env/secrets loading
- `static/` - pages, JS and CSS
- `systemd/` - user services
- `tools/` - static checks and live smoke test

## Checks
```
python3 tools/check.py
python3 tools/smoke.py
```

## Launch controls
- The site is publicly readable (no site-wide access key). Queueing is invite-only through Steam sign-in + access-code vouch chain.
- **Owner queue trigger:** queueing only opens when `matchmaking_open=1` AND a live server is ready for the player's region. Use `python3 owner/set_server.py --open` / `--close` (or `dathost_setup.py` / `set_server.py` after server config). The season banner is month-level (January 2027 / March 2027); season dates never block queueing.

## Testing
- Run `python3 tests/test_router_regressions.py` and the other suites listed in `tests/README.md`; they use temporary `/tmp` databases and never touch live data.
- Manual/self-hosted fallback: `QueuedReporter` maps all ten pool maps, enforces teams, and makes the final-map picker start T side.

## Docs
- `SEO.md` - social previews, SEO keywords, apex DNS/Cloudflare, Search Console and launch plan
- `SETUP.md` - domain, Stripe, email and launch steps
- `DEPLOY.md` - deployment
- `CHECKLIST.md` - completed work log
- `ROADMAP.md` - direction
