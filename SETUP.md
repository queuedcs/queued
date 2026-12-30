# Queued launch setup (owner actions + what I can do)

Real costs only. Nothing is purchased or signed into by an agent.

## Decision summary
- **Brand stays "Queued"** with the Q mark. Do not brand it "Queued CS2".
  Counter-Strike 2 belongs in the descriptor, e.g. "Queued · CS2 invite-only solo queue".
  It keeps the brand ownable and avoids looking like an official Valve product.
- **Domain:** `queuedcs.com` is the best pick (shorter than queuedcs2.com, covers CS2 and future CS titles).
  Both .com names are unregistered in the Verisign registry as of this check. Confirm at checkout.
- **Web hosting:** you do not need GoDaddy hosting or any new web host. The site already runs on the
  Linux box (`queued.service` on 127.0.0.1:8798) and is exposed through a Cloudflare tunnel.
- **Game servers** are separate from the website and come later.

## What things cost
| Item | Cost | Needed now |
|---|---|---|
| `.com` domain | ~$10-13/year | Yes (Cloudflare Registrar, Porkbun or Namecheap) |
| Cloudflare DNS + named tunnel | $0 (free plan) | Yes |
| Web hosting | $0 (existing Linux box) | No |
| Stripe | Per-transaction fees only | When you sell Plus |
| CS2 game server | ~$10-30/month or your own hardware | Later, when real players exist |

Avoid GoDaddy for hosting/upsells. Their domain fee is fine but renewals and add-ons are usually higher.

Registrar checkout warning: decline the "$19/month website plan", the "free domain for a year" bundle and Google Workspace.
We already host Queued. Buy the domain by itself (about $10-13/year). If the cart forces a plan, leave it and buy at
Cloudflare Registrar or Porkbun instead. Also prefer `queuedcs.com`: a three-letter `.com` like `qcs.com` is usually
taken or sold at a premium, and the brand is Queued, not QCS.

## Step by step

### 1. Domain (owner) - queuedcs.com is bought at Squarespace
1. In Squarespace Domains, do **not** create a Squarespace website and do not use Squarespace Paylinks.
2. Add `queuedcs.com` to Cloudflare (free plan). Cloudflare gives you two nameservers.
3. In Squarespace Domains -> DNS / Nameservers, replace the four `squarespacedns.com` servers with Cloudflare's.
4. Wait for Cloudflare to show the zone as active, then we create the tunnel CNAME.
5. Professional email is optional and can wait. Set it up only when you actually need it.

### 1b. Private site mode (optional — leave OFF for SEO)
Run `python3 owner/set_access_key.py` on the server. It saves a random key and prints
`/enter#...` in your terminal. The key rides in the URL fragment, so it never reaches
the server logs. With that key set, visitors without the link see a "Private for now"
page; the link sets a 30-day cookie. Delete the `PRIVATE_ACCESS_KEY` line from
`owner/queued.env` and restart to make the site public again. **Keep this unset for
public SEO and Discord/X link previews** — queueing stays invite-only through Steam
sign-in + access code. The live site-wide gate has been disabled for launch.

**Queue trigger (owner only):** nothing can queue until you open it with a live server:
`python3 owner/set_server.py --open` (or `dathost_setup.py`, then `set_server.py --open`)
and close with `--close`. The season banner shows month labels (January 2027 – March 2027)
and never blocks queueing; only your trigger + an online server for the player's region do.

### 2. Stable public URL (owner login, then I can configure)
`https://www.queuedcs.com` serves the app. **Canonical redirects are live:** `https://queuedcs.com` and HTTP requests 301 to `https://www.queuedcs.com` (verified; the app also enforces this when it sees the request). Keep Cloudflare Always Use HTTPS enabled.
1. On the Linux box, run `cloudflared tunnel login` once and pick the domain in the browser.
2. Create a named tunnel for Queued and route `queuedcs.com` plus `www` to `http://127.0.0.1:8798`.
3. Set `PUBLIC_BASE=https://www.queuedcs.com` in `~/queued/owner/queued.env` and restart `queued.service`.
4. Result: Steam OpenID stops breaking on reboot, and the site has a permanent URL and HTTPS.
5. For search engines: add `GOOGLE_SITE_VERIFICATION` / `BING_SITE_VERIFICATION` to
   `owner/queued.env` (optional; DNS verification works too), submit
   `https://www.queuedcs.com/sitemap.xml`, and follow the 30-day plan in `SEO.md`.

I can write the tunnel config and systemd unit, and run the commands after the owner login exists.
The owner must do the login and the registrar/Cloudflare dashboard clicks.

### 3. Stripe Plus (owner dashboard, then I can wire it)
The current Stripe account is **ClearDesk Automation**. Checkout and receipts will show that name.
Either create a separate Stripe account for Queued or accept the shared business name. Do not delete
the existing account: ClearDesk has payment history and webhook setup there.
**Current mode: Payment Links.** The app appends `client_reference_id=plus_<steamid64>` (or `cosmetic_<id>_<steamid64>`) to the owner-created links and validates the signed webhook's exact amount/currency before fulfilling. A restricted Stripe secret key is optional and only needed for server-side Checkout.
Do **not** reuse the ClearDesk `$149 every 6 months` Payment Link or product.
1. In the existing Stripe account, create a product **Queued Plus** with a **$3.99/month recurring** price.
2. Payment Links mode: create the $3.99/mo Plus Payment Link and save it as `STRIPE_PAYMENT_LINK_PLUS` (helper option 1 handles this). Links stay hidden from signed-in buyers until a webhook signing secret exists.
   Optional server-side Checkout: add a restricted Stripe secret key and recurring price ID (`STRIPE_PRICE_PLUS`) via the helper; `/api/checkout/plus` then creates Checkout Sessions with SteamID metadata.
3. Add a webhook destination at `https://www.queuedcs.com/webhook/stripe` with events:
   `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `payment_intent.succeeded`, `invoice.paid`,
   `customer.subscription.updated`, `customer.subscription.deleted`, `charge.refunded`.
4. Save secrets with the owner integration helper (hidden prompts):
   `ssh -t agentbox "python3 ~/queued/owner/set_integrations.py"` -> option **1**. A webhook signing secret (`whsec_...`) is required; restricted key/price are optional for Payment Links.
5. The app already records signed events, membership, and cumulative paid months for tenure tiers.
6. Check status any time without printing secrets:
   `ssh agentbox "python3 ~/queued/owner/set_integrations.py --status"`

Owner secrets are stored in the encrypted vault `owner/secrets.cred` (systemd-creds, bound
to this user + host; `queued.service` receives it via `LoadCredentialEncrypted`). The helper
reads and re-encrypts the vault directly; no plaintext `owner/secrets.json` is kept on disk.

**Payment Links mode (current):** the 15 paid cosmetics are mapped by price tier in
`owner/cosmetic_links.json` and the $3.99/mo Plus Payment Link is saved as
`STRIPE_PAYMENT_LINK_PLUS`. Shop/Upgrade links append
`client_reference_id=cosmetic_<id>_<steamid64>` or `plus_<steamid64>` so webhooks can
attribute the purchase; fulfilment validates the signed event's amount/currency against
the catalog (restricted key optional). **Purchase links stay hidden and webhooks fail
until the Stripe webhook signing secret (`whsec_...`) is saved** for endpoint
`https://www.queuedcs.com/webhook/stripe` (events: `checkout.session.completed`,
`checkout.session.async_payment_succeeded`, `payment_intent.succeeded`, `invoice.paid`,
`customer.subscription.updated`, `customer.subscription.deleted`, `charge.refunded`).
Save it with helper option 1 (leave the optional restricted key blank; press Enter to keep the existing price ID).

### 3b. Ticket email (optional)
Gmail needs 2-Step Verification and an App Password. Use the same helper -> option **3**:
`ssh -t agentbox "python3 ~/queued/owner/set_integrations.py"` (enter SMTP user
`queuedcs@gmail.com` and the Gmail App Password at the hidden prompt; helper tests SMTP login).
Without it, tickets are still stored in the app but no email is sent.

### 3c. Discord OAuth (optional)
1. Create an application at https://discord.com/developers/applications.
2. OAuth2 -> Redirects: add `https://www.queuedcs.com/api/auth/discord/callback`.
3. Copy the Client ID and Client Secret, then run the helper -> option **2**
   (`ssh -t agentbox "python3 ~/queued/owner/set_integrations.py"`).
4. Account page then shows Connect Discord; `/api/config` reports `discordConfigured: true`.

### 3d. CSST API key / Steam Web API key (optional)
- CSST `.rip` per-source detail: helper option **4** (`CSST_API_KEY`).
- Steam profile enrichment (country/profile URL): helper option **5** (`STEAM_API_KEY`, https://steamcommunity.com/dev/apikey). Steam OpenID sign-in works without it.

### 4. Game servers
Recommended: **DatHost pay-as-you-go** (CS2 Match API), with NA, EU and Asia locations.
Per-match servers are billed only while running and deleted automatically after each
match, cancel or failure. The template stays stopped (no cost).

1. Create a DatHost account with **email + password** (not Google/Steam social login,
   because the API uses HTTP Basic auth with those credentials). Verify the email.
2. Add a small amount of credits on DatHost's Add Credits page (for example $5-10).
   Owner pays on DatHost directly; never paste card details or passwords in chat.
3. Save the API credentials with the hidden prompt:
   `ssh -t agentbox "python3 ~/queued/owner/set_dathost.py"`
4. Create the stopped, protected template and the NA/EU/ASIA pool rows:
   `ssh -t agentbox "python3 ~/queued/owner/dathost_setup.py"`
   This prints the account balance, creates/reuses `Queued Template`, syncs its files
   and registers `dathost-na`, `dathost-eu`, `dathost-asia` in `servers`. Both
   helpers restart `queued.service` (`--no-restart` to skip) so the running app loads
   the new credentials; setup also refuses to enable pools if `SERVER_API_KEY` or
   `PUBLIC_BASE` is missing.
5. Open matchmaking: `python3 owner/set_server.py --open`.

Players' browsers test ping to available DatHost locations in their queue region; when a
match forms, the app chooses the location with the lowest average ping across the 10
players (using only recent real measurements, with the region default as fallback).
The map veto uses a 10-map pool: alternating bans leave the last two maps, the next
captain picks the final map, and that team starts on the T side.
When the final pick finishes, the app queues the match, the worker duplicates the
template at the chosen location (falling back to `DATHOST_LOCATION_NA`/`EU`/`ASIA`
defaults `dallas`/`dusseldorf`/`singapore`), configures it, creates the DatHost match
with the 10 players (picker mapped to DatHost T side, the other team CT) and an event
webhook, waits for `server_ready_for_players`, then fills the `connect IP:PORT` shown
to players. On `match_ended` it stores the
server stats, applies ELO and deletes the duplicate. Cancellations, setup failures
and orphans are deleted too; `autostop` (15 min) is a safety net. The worker also polls
DatHost every few seconds, so a lost webhook cannot strand a running server.

DatHost's Match API reports kills, deaths, assists, headshot kills, damage and rounds.
The app computes **ADR** (damage / rounds) and **HS%** (headshot kills / kills) from
those. DatHost does **not** report KAST or an HLTV-style rating: those cells show `—`
for DatHost matches and profile averages only use matches that actually reported them.
No GSLT is required for invite-only direct connect (DatHost's own docs say a GSLT is
only needed for public server-browser listing); if that ever changes, any qualifying
Steam account can create a token, not necessarily the owner's.

The old manual/VPS-relay path still works for a self-hosted Linux server:
`owner/add_server.py --region NA --addr IP:PORT --rcon-addr 127.0.0.1:27015 ...`.
Manual CS2 plugin results post to `POST /api/server/event` with
`{"matchId":"...","event":"match_end","teams":{"T1":13,"T2":9},"players":[{"steamid64":"...","team":"T1","kills":20,...}]}`.
Raw events are stored before processing, and the match is finalized from server data.

### 5. Invite-only launch
1. Test Steam sign-in and a real match on the configured server.
2. Share your access code (on eligible profiles) with trusted players.
3. Keep spending at $0 until the domain and Stripe steps are actually needed.

## Division of work
- **Owner:** all sign-ins, 2FA, domain purchase, Cloudflare/Stripe dashboard clicks, payments.
- **Me:** code, deployment on the Linux box over SSH, tunnel/systemd config files, Stripe integration
  code, documentation, and verification. I never take your passwords or payment details.
