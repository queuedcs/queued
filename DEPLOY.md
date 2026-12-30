# Queued — deployment & owner setup

Queued is an original invite-only solo queue ranking platform. It lives **separately** from ClearDesk
and shares nothing except the Linux box. Real data only: zero players, zero matches,
zero revenue until real Steam sign-ins, real matches, and signed Stripe webhooks.

## Linux deployment path

See `deploy/LINUX.md` for the prepared Linux path:
- `Dockerfile` + `docker-compose.yml` for the web app with a named database volume and health checks.
- `systemd/queued.service` and `systemd/cs2-server.service` for the non-Docker path.
- `deploy/queued.env.example`, `deploy/nginx/queued.conf`, `deploy/cloudflared/config.yml.example`,
  and `deploy/cs2/queued.cfg.example`.
- `GET /healthz` for Docker, systemd, proxy and uptime health checks.

## 1. Copy to the Linux box (once SSH is reachable)
From this Windows folder:
```
scp -r queued agentbox:~/
```
Then on the box:
```
cd ~/queued
python3 tools/check.py
cp systemd/queued.service ~/.config/systemd/user/queued.service
systemctl --user daemon-reload
systemctl --user enable --now queued.service
systemctl --user status queued.service --no-pager
```
This matches the existing user services on the box (`Linger=yes` is already on).
The service binds `127.0.0.1:8798` by default — expose it only through a tunnel or
reverse proxy, never directly to the internet.

## 2. Owner secrets (encrypted vault, chmod 600)
No secrets in source, chat, or public web root. On the Linux host owner secrets live in
`owner/secrets.cred`, encrypted with `systemd-creds encrypt --user --with-key=host+tpm2
--name=queued-secrets` (bound to this user + host, TPM2 where available).
`systemd/queued.service` delivers the decrypted JSON only to the service through
`LoadCredentialEncrypted=queued-secrets:%h/queued/owner/secrets.cred`
(`$CREDENTIALS_DIRECTORY/queued-secrets`); `config.py` reads it from there.
Owner tools (`owner/set_integrations.py`, `owner/set_dathost.py`,
`owner/write_queued_config.py`) read and re-encrypt the vault directly, so the plaintext
never sits on disk. Plaintext `owner/secrets.json` is only a legacy/dev fallback.
The ciphertext cannot be decrypted on another machine/user, or after the TPM is cleared;
re-issue keys with the owner helpers in that case. Never commit the vault.

Create/update the vault on the box (or migrate a legacy plaintext file once):
```
python3 ~/queued/owner/write_queued_config.py
```
Paste a single JSON object and press Ctrl+D, e.g. keys (`STEAM_API_KEY`,
`CSST_API_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PAYMENT_LINK_PLUS`, `STRIPE_PAYMENT_LINK_DUO`,
`STRIPE_PAYMENT_LINK_COSMETICS`). Only key names are printed back.
To migrate: encrypt `owner/secrets.json` into `owner/secrets.cred` with `secretstore.save()`,
add the `LoadCredentialEncrypted=` line to the live unit, `daemon-reload`, restart
`queued.service`, verify, and only then delete the plaintext file.

Also set `PUBLIC_BASE` in `~/queued/owner/queued.env` to the exact public HTTPS URL
(e.g. `https://queued.<your-domain>`), then `systemctl --user restart queued.service`.

- `STEAM_API_KEY`: optional enrichment from Steam Web API (country + profile URL).
  Public Steam profile XML already provides the real display name and avatar with no key.
- `CREATOR_STEAMID64`: creator's real SteamID64 for the gold Creator badge only.
- `STAFF_STEAMID64`: comma-separated SteamID64s for operations staff (free Plus, full cosmetic catalog, background uploads). `STAFF_TITLE` sets their public title (for example `Director of Operations`, shown as `DOO` with the full title on hover). Older deployments using `COFOUNDER_STEAMID64` still load it as `STAFF_STEAMID64`.
- `owner/cosmetic_links.json` (optional): per-item Stripe Payment Links, for example
  `{"frame-lumen-blue": "https://buy.stripe.com/..."}`. Without a link the shop shows
  the price and "not on sale yet". Nothing can be bought until the owner creates the links.
- Public Steam inventory: the Skins & cosmetics tab reads the player's CS2 inventory from
  Steam. It only shows items if that player's Steam inventory privacy is public.
- `CSST_API_KEY`: from `https://csst.at/api` (the `.com` → `.rip` stats site;
  small projects can apply for free access). Without it, profile .rip panels link
  directly to `https://csst.at/profile/<SteamID64>` and do not fabricate stats.
- `STRIPE_WEBHOOK_SECRET`: `whsec_...` from a Stripe webhook endpoint pointed at
  `https://<your-queued-url>/webhook/stripe` with events
  `checkout.session.completed, checkout.session.async_payment_succeeded, invoice.paid, payment_intent.succeeded,
   customer.subscription.updated, customer.subscription.deleted, charge.refunded`,
  plus dispute events `charge.dispute.created, charge.dispute.funds_withdrawn,
   charge.dispute.updated, charge.dispute.closed, charge.dispute.funds_reinstated`.
  Checkout metadata must include `steamid64` and `product` (`duo` or `cosmetic:<id>`).
  Refund, partial-refund and chargeback policy is documented in `docs/payment_policy.md`.
- `STRIPE_PAYMENT_LINK_PLUS` / `STRIPE_PAYMENT_LINK_DUO` / `STRIPE_PAYMENT_LINK_COSMETICS`: public Stripe Payment Link URLs created by the owner in Stripe Dashboard.

- `owner/rewards.json` (optional): edit the season reward catalog, e.g.
  `[{"place":1,"skin":"AWP | Printstream"},{"place":2,"skin":"AK-47 | Wild Lotus"},{"place":3,"skin":"AWP | Asiimov"}]`.
  Rewards are catalog targets, never shown as owned until earned by confirmed matches.

## 3. Stable public URL & Steam OpenID
Steam OpenID validates `openid.return_to` against `openid.realm`. Random quick-tunnel
URLs change on reboot and can break Steam sign-in. Once the domain is purchased:
- Point DNS at Cloudflare (free) and create a Cloudflare named tunnel to
  `http://127.0.0.1:8798` (adapt `~/agent-office/CLOUDFLARE_NAMED_TUNNEL.md`).
- Set `PUBLIC_BASE=https://queued.<domain>` and restart `queued.service` with `systemctl --user restart queued.service`.

## 4. Game server (only when real players show up)
Queueing is disabled until the owner configures a real CS2 server (DatHost pools or a manual server row/template) and sets `settings.matchmaking_open=1`. `/api/config` exposes `matchmakingOpen` and `openRegions`; the Play button only enables for open regions. No fake queues or bots.

## 5. Feature map
- `/` home with real counts and ladder preview
- `/signin` Steam OpenID sign-in (no passwords, no Google)
- `/lobby` solo queue lobby with Queue up, friend slot (Plus; duo matchmaking paused), live ping test and server state
- `/friends` friend requests, live presence, direct messages; your access code appears on your profile once eligible
- `/forum` community discussions and replies posted by signed-in agents
- `/u/<QID-or-vanity-or-steamid64>` full profile: QID, Creator badge if applicable,
  all platform match stats, ELO graph, stat radar, match history, .rip intel,
  Skins & cosmetics tab, season reward previews, socials, customization
- `/leaderboard` NA / EU / ALL real ranked ladder + season rank reward catalog
- `/shop` backgrounds, frames, badges; equip owned, unlock paid only via Stripe
- `/match/<id>` scoreboard, server connect link, match stat confirmation & ELO
- `/account` Steam identity, QID, access code + Stripe membership status
- `/support` real ticket storage with optional photo/screenshot attachments

## Database backups (owner-only, mode 600)
Before every deploy or manual schema change, take a consistent backup:
```
python3 ~/queued/tools/backup_db.py            # keeps newest 14, or --keep N
```
The helper uses SQLite's online backup API, writes `data/queued.db.bak-YYYYmmdd-HHMMSS`
with mode 600, prunes older dated backups, and keeps `data/` at mode 700.
The live host runs a daily user timer (`queued-backup.timer`, 04:15 local, `Persistent=true`)
that executes the same helper; units live in `~/.config/systemd/user/queued-backup.{service,timer}`
(enable with `systemctl --user enable --now queued-backup.timer`).
Host directories `data/`, `data/attachments/`, `data/backgrounds/`, `data/avatars/`
and `owner/` are owner-only (700), and their files (queues DB/WAL/SHM, backups,
rate-limit DB, uploads, helper scripts, env/secrets/config JSON) are mode 600.

## Rules
No auto-login, no auto-sending, no auto-posting, no auto-payments. Owner performs all
Steam/Stripe/Cloudflare sign-ins, 2FA, dashboard clicks, and purchases.
