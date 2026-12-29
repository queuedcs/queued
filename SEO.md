# Queued SEO, social previews and launch plan

Goal: make `queuedcs.com` indexable and shareable (Discord/X/Open Graph previews)
and build the on-page foundation for CS2 search rankings as fast as honestly
possible. **No ranking position is guaranteed.** Top 3 for broad terms like
"cs2 matchmaking" within one month is not realistic for a new domain competing
with FACEIT/Leetify/Valve; top 3 for branded and long-tail queries is achievable
if the site is public, indexed and linked.

## What was wrong before

1. `https://queuedcs.com` (apex) originally served a **Squarespace "Coming Soon" parking
   page** with `robots noindex`; only `https://www.queuedcs.com` reached the app.
2. `www.queuedcs.com` sat behind the optional `PRIVATE_ACCESS_KEY` gate, so
   Discord/X/Google received a 403 "Private for now" page. Link unfurlers do not
   send the access cookie.
3. No Open Graph / Twitter Card tags or share image, no canonical URLs, no
   `robots.txt`, no `sitemap.xml`, no server-rendered profile metadata or content.
4. `http://www.queuedcs.com` returned the app without an HTTPS canonical redirect.
5. Only the home page had a title/description; other pages had no meta description.

## What is implemented now

- **Open Graph + Twitter Cards** on home, `/how-it-works`, `/leaderboard`, `/forum`
  and dynamic `/u/<player>` pages; `og:image` 1200x630 at
  `assets/og-card-v2.jpg` — a compact, centre-safe card with the real site logo
  (`assets/icon-512.png`), QUEUED wordmark in the site display font and the
  subtle line "Solo queue ranked matchmaking system" (regenerate with
  `tools/make_og_image.py`; the old `og-card.jpg` path aliases the same image for
  cached embeds).
- **Dynamic player profiles**: `/u/<id>` returns real server-rendered title,
  description, canonical URL, `og:type=profile` and a basic SSR header (name,
  rank, ELO, region) before the JS app hydrates; unknown profiles return 404
  with `noindex`.
- **`robots.txt` + `sitemap.xml`**: public content pages and every real user
  profile (no fake entries); app pages (`/lobby`, `/match/`, `/friends`, `/account`,
  `/support`, `/shop`, `/upgrade`, `/enter`) are noindex/disallowed.
- **New public content page `/how-it-works`** with original copy covering CS2 solo
  queue matchmaking, access-code vouch chain, map veto, server flow, stats, ELO,
  voice and FAQ (schema.org FAQPage microdata, no inline script/CSP violation).
- **Home page**: keyword-focused title/description, real feature copy for CS2 solo
  queue/matchmaking, visible FAQ with FAQPage microdata, WebSite microdata, and a
  link to `/how-it-works`.
- **Canonicalisation**: `<link rel="canonical">` on public pages; app redirects
  `queuedcs.com` → `https://www.queuedcs.com` and `http://www...` → `https://www...`
  with 301 when the request reaches the app.
- **Verification hooks**: `GOOGLE_SITE_VERIFICATION` and `BING_SITE_VERIFICATION`
  in `owner/queued.env` inject the meta verification tags into served HTML.
- **Live site-wide gate disabled** (owner env backup kept): the site is now public
  for indexing and sign-ups; queueing remains invite-only through Steam sign-in +
  access-code vouch chain. The optional `PRIVATE_ACCESS_KEY` gate code still
  exists for private testing, but must stay unset for SEO.

## Keyword strategy (original content only)

Use natural language; never copy competitor text, logos, testimonials, stats or
brand names into Queued pages. FACEIT/Leetify pages were used only to understand
which *generic feature themes* players search for (solo queue, ELO/rank, map veto,
stats, servers, regions, community).

| Priority | Cluster | Example queries | Where Queued targets it |
|---|---|---|---|
| 1 | Branded | queued, queued cs2, queuedcs, queued rankings | Home title/description, OG, profiles, sitemap |
| 1 | Core product | CS2 solo queue, CS2 matchmaking, CS2 ranking platform, invite-only CS2 matchmaking, CS2 5v5 solo queue | Home H1/sections, `/how-it-works` title+H1, meta descriptions |
| 2 | Ranked/Elo | CS2 ELO, CS2 leaderboard, CS2 ranking system, CS2 ranks, CS2 ladder | Home FAQ, `/leaderboard` title/H1, `/how-it-works` |
| 2 | Match flow | CS2 map veto, CS2 pug, CS2 ranked server, CS2 match server, how to join CS2 match | Home features, `/how-it-works` |
| 2 | Profiles/stats | CS2 stats, CS2 player profile, CS2 K/D, CS2 ADR, CS2 HS%, CS2 KAST | Profile pages/meta, home feature copy |
| 3 | Community/trust | verified Steam CS2 players, CS2 teammate finder (future), CS2 community forum, CS2 strategy forum | `/forum`, `/how-it-works` FAQ, profile trust copy |
| 3 | Regions | CS2 matchmaking NA, CS2 matchmaking EU, CS2 matchmaking Asia | Home copy, `/leaderboard` region filters, `/how-it-works` |

Do **not** claim anti-cheat, tournaments, a pro league, player counts or rankings
Queued does not have. Features that do not exist yet (anti-cheat, team finder,
leagues) should only be added to content when they are real.

## Owner-only actions (required — cannot be done from the app)

1. **Apex domain (already fixed for launch).** If `https://queuedcs.com` ever serves
   the Squarespace "Coming Soon" page again, check this in Cloudflare dashboard -> DNS:
   → DNS:
   - Option A (cleanest): delete the root (`@`) `A`/`AAAA` records that point at
     Squarespace and add a proxied `CNAME @` pointing to the same target as the
     existing `www` record (Cloudflare flattens CNAME at apex), or
   - Option B (quickest): create a Cloudflare **Redirect Rule**: when hostname
     equals `queuedcs.com` → 301 to `https://www.queuedcs.com` preserving path
     and query.
   Keep `www` pointed at the Cloudflare Tunnel. Then check both
   `https://queuedcs.com` and `https://www.queuedcs.com` show the site (not the
   parking page).
2. **Cloudflare → SSL/TLS → Edge Certificates:** enable **Always Use HTTPS** so
   http requests redirect at the edge too (the app also 301s www http → https).
3. **Google Search Console** (`https://search.google.com/search-console`): add
   `https://www.queuedcs.com` as a Domain or URL-prefix property. Verify by DNS
   TXT or add the provided HTML tag token to `owner/queued.env` as
   `GOOGLE_SITE_VERIFICATION=...` then restart `queued.service`. Submit
   `https://www.queuedcs.com/sitemap.xml`. Use URL Inspection → Request Indexing
   for `/`, `/how-it-works`, `/leaderboard`.
4. **Bing Webmaster Tools** (`https://www.bing.com/webmasters`): import from
   Google Search Console or verify with `BING_SITE_VERIFICATION=...`; submit the
   same sitemap. Bing feeds ChatGPT/Copilot search too.
5. **Test link unfurls** after apex fix: paste `https://www.queuedcs.com/` in a
   fresh Discord channel (Discord caches old embeds — append `?v=2` if needed),
   X/Twitter composer, and Telegram/Slack. Facebook/WhatsApp debugger:
   `https://developers.facebook.com/tools/debug/?q=https%3A%2F%2Fwww.queuedcs.com%2F`
   (Scrape Again).
6. **Semrush / Ahrefs (optional, owner account, paid):** add `queuedcs.com`,
   run Site Audit, track the clusters above, compare against generic CS2
   matchmaking/ranking queries. Do not copy competitor copy; use it only for
   query discovery, technical audit and rank tracking. Free alternatives:
   Google Search Console Performance, Bing Webmaster, Google Trends.
7. **Backlinks (the main ranking lever):** share the real site (not spam) in
   CS2 communities where self-promotion is allowed — Discord servers, relevant
   subreddits/forums with mod permission, indie/gaming launch directories,
   friends' team sites, social bios. A handful of relevant links beats dozens of
   spam links. Add real social profiles (X, YouTube/TikTok, Discord) when the
   owner creates them; link them from the footer only once real.
8. **Content cadence:** post real forum threads/updates (no fake posts) and
   publish short updates when real features launch; Google needs fresh,
   substantive pages to revisit.

## 30-day plan to 31 January 2027

- **Days 1–3:** owner fixes apex DNS/redirect + Always Use HTTPS; verify
  `https://www.queuedcs.com/` has OG tags and `og-card-v2.jpg` returns 200; submit
  sitemap in GSC/Bing; request indexing for `/`, `/how-it-works`,
  `/leaderboard`. Share the link in 2–3 allowed communities.
- **Days 4–10:** add real user profiles/forum threads as players join; verify
  dynamic `/u/` previews; earn first 5–10 genuine backlinks; check GSC Page
  Indexing and Core Web Vitals.
- **Days 11–20:** publish original content updates (new features, season start,
  replay/stat explainers) on `/how-it-works` or forum; add social profiles and
  community links; review Search Console queries and improve titles/descriptions.
- **Days 21–31:** measure rankings for branded + long-tail terms; fix queries
  with impressions but low CTR; expand internal links from home/FAQ to
  `/how-it-works`, `/leaderboard`, `/forum`; report real positions (never fake).

## Realistic target

- **Achievable by 31 Jan 2027:** indexed home/how-it-works/leaderboard/profiles,
  working Discord/X previews, ranking (often top 3) for branded terms like
  "Queued CS2" and long-tail phrases such as "invite-only CS2 solo queue
  ranking", plus top 10–20 for selected low-competition CS2 query variants once
  backlinks exist.
- **Not guaranteed:** top 3 for "cs2 matchmaking", "cs2 ranking", "cs2 pug",
  "faceit alternative" etc. Those SERPs are dominated by high-authority sites;
  expect 3–6+ months of consistent content and backlinks. Anyone promising
  top 3 in 30 days is guessing.
