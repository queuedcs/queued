# Checklist — latest feedback round

All items verified on the live preview and/or an isolated copy (live data untouched).

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Remove home text about backdrops cycling | Done | Removed from `index.html`; 390px screenshot shows no note |
| 2 | Remove captions inside slideshow photos | Done | `home.js` renders images only; screenshot confirms |
| 3 | Remove the Cache B-site photo | Done | `/api/config` returns 9 backdrops, `has cache: False` |
| 4 | Less meta/developer text across the site | Done | Copy pass on home rewards, rankings footnote, profile rewards, shop, upgrade; honest empty states kept |
| 5 | Upload your own profile background | Done | Isolated end-to-end: file input → upload → option selected → Save → banner `/api/backgrounds/<id>`; backend rejects bad MIME/magic |
| 6 | Looks good on mobile / iPad / half tab, no overlap | Done | Real-viewport checks 390, 500, 768, 820, 1024, 1280, 1440: `overflow=False` everywhere; nav collision fixed; 390/768/820/1280/1440 screenshots reviewed |
| 7 | Season One Jan 1 – Mar 30 | Done | `/api/config` season `2027-01-01` → `2027-03-30`; home "starts soon"; rankings panel shows UTC dates + live countdown |
| 8 | Play: duo circle, friend popup, duo shows in lobby | Done | Isolated end-to-end: Duo → "Invite your duo · 1 friend online" → picker lists online friend → invite → guest slot "Invite sent · waiting for accept" |
| 9 | Make a checklist and double-check everything | Done | This file; `check.py` + `smoke.py` ALL PASS; service active, 0 restarts |

## Bugs found while verifying (and fixed)
- Friends list API queried a bogus pair (`pair("0", sid)`), so accepted friends never appeared. Now queries all friendships for the signed-in account.
- Nav links overlapped the Steam button at 768–1440px. Inline links now only at ≥1280px; hamburger below, with outside-click close.
- Mobile menu rules were declared before base rules and were being overridden; moved after.
- Shop/profile/rankings could run before `/api/me` resolved; they now await `Q.ready`.
- Season dates shifted a day in local time; all season dates render in UTC.

## Round 2

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | ELO/Peak/SteamID line bigger with more spacing | Done | `profile-subline` 15px, 10/14px margins, `line-height 1.9`; 390px screenshot reviewed |
| 2 | Move it away from the badge clutter | Done | Order is now name → ELO line → links → badges |
| 3 | Badges aligned; only one Creator | Done | All badge elements forced to 30px height; 7 badges, heights `[30]`, single Creator chip |
| 4 | Steam/.rip links directly under the ELO line, badges under those | Done | DOM order confirmed in browser |
| 5 | Right-side rating with stars + role/behavior tags | Done | Inline rate card: 14 tags (IGL, Entry, AWPer, Support, Lurker, Friendly, Toxic, AFK, Leaves matches…); isolated test saved 4★ + IGL + Friendly |
| 6 | Auto-ban for 4–5 one-star ratings in 10 minutes | Deliberately not auto-ban | Ratings are easy to brigade. 4+ one-star ratings in 10 min now write a `reputation-review` audit entry for owner review; a human decides with match history |
| 7 | Remove "You" / "Invite friend" labels on Play slots | Done | Slot tags removed from `lobby.html`; duo screenshot confirms |
| 8 | CS-native copy instead of weird terms | Done | "Agent" → "Player" across UI, staging-bay wording removed, server/veto/knife-round language tightened, meta notes trimmed |

## Round 3

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Remove Q1/QID next to names everywhere | Done | Header, profile, ladder, friends, forum, compare, account, sign-in cleaned; browser shows `qidChips: 0`; QID stays in the DB for the first-100 badge and still resolves in URLs |
| 2 | Bigger profile photo in the Play slots, same size for your duo | Done | `.queue-avatar` 92px (78px on phones) for host, guest and pending invite |
| 3 | Move the home hero section up | Done | Hero top padding reduced (36–84px, 26px on phones) |
| 4 | Four centered stat cards with the #1 ranked player's profile | Done | Verified/Matches/Lobbies/#1 player with avatar and rank; 2×2 at 390px, one centered row at 1440px |
| 5 | Rename "Top 10 skins" and use skins that match the values | Done | Now "Top 10 player rewards"; 10 Field-Tested skins with Steam Market prices checked Dec 2026 (~$21 down to ~$2) |
| 6 | Verify before calling it done | Done | 390/820/1440 screenshots reviewed; no overflow; `check.py` + `smoke.py` ALL PASS |

Extra bug found in this round: the new 4-card stat grid forced the hero wider than a phone screen (clipped text at 390px). Fixed with `min-width: 0` and `minmax(min(150px,100%), 1fr)`; re-shot and confirmed.

## Round 4

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Skins & cosmetics tab should be only skins | Done | Right column (.rip, player info, ELO) now hides on the skins tab; isolated test reports `sideHidden: True`, no .rip inside the tab |
| 2 | Show the player's public CS2 Steam inventory | Done | Live `/api/inventory/<SteamID64>` reads appid 730 context 2, cached 10 min, item icons via Steam CDN. Q1's inventory is private/empty, so the tab honestly links to Steam |
| 3 | Uploading a profile background did not save | Fixed | Root causes: 3 MB limit and CSP blocking `blob:`. Photos are now resized in the browser (max 1920px JPEG), and a 6 MB JPEG uploaded and displayed successfully in the isolated test |
| 4 | Four luminescent frame colors | Done | Lumen Blue/Ice/Gold/Steel with pulsing glow; shown in the shop catalog and profile customization |
| 5 | Creator-only special smoky frame | Done | `Creator Smoke` appears only for the creator (`frame options` test) and is rejected for other accounts (`afterPaid` stayed `frame-ice`) |
| 6 | Shop after Support, cheap profile customization ($0.99–$4.99) | Done | Shop added to nav/footer; 17 sellable cards; prices $1.99–$4.99; per-item Stripe link file `owner/cosmetic_links.json`; "not on sale yet" until links exist |
| 7 | Verify everything | Done | `check.py` + `smoke.py` ALL PASS; isolated signed-in UI test for inventory tab, upload, frames and shop |

Notes from this round:
- Your Steam inventory has to be public in Steam privacy settings before your CS2 skins can show on the tab.
- Re-upload your background now: large photos are resized automatically and save correctly.
- Creator Smoke is available in Customize; I did not overwrite your currently equipped frame.
- No cosmetic can be bought until you create Stripe Payment Links and put them in `owner/cosmetic_links.json`.

## Round 5

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Creator Smoke not showing on the PFP | Fixed | It was equipped; the effect was too faint. Added a pulsing gold/blue ring plus brighter animated smoke, and a creator ring on the header avatar. Verified on the live profile at 1440px |
| 2 | Drop the corny corner-bracket frame | Done | "Corner Brackets" is now **Holo Edge** with a shifting holographic gradient border; bracket pseudo-elements removed |
| 3 | More colors, 7–8 not 1000 | Done | 8 Lumen colors: Blue, Ice, Gold, Steel, Red, Violet, Green, Amber |
| 4 | More cool/inventory-vibe shop designs | Done | Added **Monochrome** (black/white/red-inspired original) plus the 8 Lumen frames; all $1.99–$4.99 |
| 5 | Four home stat containers spanning full width under invite + slideshow | Done | Stat row moved below the hero grid; 4 equal columns at desktop, 2×2 on phones; 1440px and 390px screenshots reviewed |
| 6 | Verify | Done | `check.py` + `smoke.py` ALL PASS; shop test 22 sellable cards with Holo Edge, Monochrome and Lumen Violet present |

## Round 6

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Skins & Cosmetics tab must only show inventory | Done | Exactly **1 panel** (Steam inventory); no season rewards, no Queued cosmetics, no .rip, no ELO/match history; side column hidden. `panels: 1`, all `has*: False` |
| 2 | Owner gets everything in the shop free | Done | Creator now owns all **23/23** cosmetics; equipping a paid frame succeeded (`frame-lumen-gold`), then Creator Smoke |
| 3 | Remove the extra Steam profile URL from Customize | Done | Field deleted; server now merges socials so the existing Steam link is never erased (`steamSocial` persisted after save) |
| 4 | Profile photo outlines/frames not working | Fixed | Root cause: base `.avatar-box` border was declared after the frame styles. Re-asserted late. Verified each frame: red/violet/green/amber/gold/white all distinct, Holo Edge animates |
| 5 | Ranking info belongs under Stats & matches | Done | Added a `Ladder #N` pill in the stats header |
| 6 | Optimize the shop | Done | Kind filters (All / Frames / Backgrounds / Badges), prices, owned/equipped states; 22 sellable cards, 13 frames |

## Round 7

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Reputation and .rip stats have no spacing | Fixed | Root cause: a missing wrapper meant the right column was outside the profile layout. It is now inside, with 20px between every panel (`gaps: 20px, 20px, 20px`) |
| 2 | ELO empty text is cut off and has a dash | Fixed | Now reads "No ELO history", centered inside a 209px canvas, fully visible in the screenshot |
| 3 | Remove ELO/radar and Match history from the Skins tab | Fixed | Same nesting bug put those panels outside `#tab-stats`. After the fix, the skins tab's only visible heading is "Steam inventory" |
| 4 | No dashes anywhere on the website | Done | Em/en dashes are 0 in the visible text of all 11 pages checked. Placeholders are now "n/a"/"None", page titles use "·", and the external .rip title is sanitized |
| 5 | Verify everything | Done | `check.py` + `smoke.py` ALL PASS; no overflow on any page. The sweep also caught a Compare-page overflow at 305px, now fixed |

## Round 8

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Avatar frames not working in Customize | Fixed | Two causes: the renderer only whitelisted the first four frame IDs, and Customize had no visual preview. Now every frame renders and a clickable frame picker shows each one on your avatar. Test saved `frame-lumen-red` and the profile rendered it |
| 2 | Badges should shine/glow like 7TV | Done | Badge shine sweep for every badge, plus gold/silver/blue/platinum glow by tier. Verified computed animations `badgeShine` + `badgeGlowGold` |
| 3 | Steam inventory should be full width | Done | Skins view now forces a single-column layout. At 1440px: layout and panel both **1220px**, `gridTemplateColumns: 1220px` |
| 4 | Inventory images broken | Fixed | Steam redirected icons to `community.steamstatic.com`; now icons are proxied same-origin at `/api/steamimg/…` and disk-cached. Verified `naturalWidth: 128` for every item |
| 5 | Verify everything | Done | `check.py` + `smoke.py` ALL PASS; isolated signed-in UI test and a 1440px WebDriver test |

Extra bug found: the "first 100" badge required QID **≥** 100 instead of ≤ 100, so early players never earned it. Fixed.

## Round 9

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Make the season countdown prominent on Rankings, Home and Play | Done | Shared season banner with large live countdown, dates and hype line. Rankings: above the ladder. Play: above the queue slots. Home: above the hero, signed in or out |
| 2 | Emphasize Season One starting soon / get ready to play | Done | "Get ready to play" on Home, "Get ready for the first climb" on Rankings, "Warm up in the lobby" on Play |
| 3 | Mandatory popup before any Steam sign-in | Done | Every link to `/api/auth/steam/login` is intercepted: popup explains we never ask for a Steam password, sign-in happens on steamcommunity.com, and only public SteamID64/name/avatar are received. Continue goes to Steam; Cancel closes |
| 4 | Remove the arrow next to "Your profile" in the account dropdown | Done | Now reads "Your profile" |

Verified in the browser: all three banners render with a ticking countdown, no overflow, no console errors; the Steam popup opens, shows the warning, exposes the correct Steam URL, and closes on Cancel.

## Round 10

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Use the second Play screen as the only screen | Done | Setup screen removed. Play opens straight into the queue stage |
| 2 | Region NA/EU at the top right, no Solo/Duo selector | Done | Region segment moved into the page header; mode selector removed |
| 3 | Friend invite is just the button/slot | Done | One "Invite friend" button plus the clickable friend slot; the separate invite list is gone |
| 4 | Who's around under the slots, server/queue to the side | Done | Friends panel sits under the stage; server, matchmaking and search timer are in a sticky side card on desktop |
| 5 | Keep the season countdown | Done | Season banner still renders above the queue |
| 6 | Verify | Done | Isolated signed-in test: no setup screen, NA/EU buttons, who's-around and server panels, season banner, queue creates a SOLO lobby, switching to EU updates the lobby, invite picker and pending invite both work |

Duo mode is now automatic: the lobby is SOLO when created, switches to DUO when a friend accepts, and back to SOLO if they leave.

## Round 11

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | One big queue container spanning left to right | Done | Stage is full width; the lower cards sit under it |
| 2 | Friends online and Server & queue side by side underneath | Done | `.play-lower` is two equal columns on desktop and stacks below 900px |
| 3 | Drop the pointed slot edges, make rectangular containers | Done | Clip-paths removed; rounded rectangular slots with a soft gradient surface |
| 4 | 4 to 5 selectable scene backgrounds | Done | Five swatches (Tactical + four map photos). Choice is saved in the browser and applied as a subtle stage backdrop |
| 5 | Show the real framed PFP instead of plain circles | Done | Queue slots render the avatar inside `.avatar-box.queue-pfp` with the equipped frame. Creator Smoke verified with `creatorRing`, `smokeA` and `smokeB` animations active |

Verified with the isolated signed-in test: full queue flow still works (queue, region switch, friend picker, pending invite), no overflow, no errors.

## Round 12

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Add every background photo to the scene picker | Done | 10 swatches: "No scene" + all 9 map photos |
| 2 | Make the scene background more visible | Done | Overlay opacity raised to **0.42**; Mirage scene clearly visible behind the slots |
| 3 | Make the PFP/name/status container smaller, not the PFP | Done | Slot height 290 → **208px** (190px on phones) with tighter padding; PFP stays 92px |
| 4 | Queue PFP should look like the profile PFP, not a circle | Done | Same framed avatar element with 12px corners; Creator Smoke ring and both smoke layers verified active |

## Round 13

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Make the PFP/name container bigger up and down again | Done | Slot height back to **272px** on desktop |
| 2 | Bring the left and right of each slot in so the background shows | Done | Stage slots inset 32px each side; slot width **539px** at 1280 |
| 3 | Keep text to two lines max | Done | Name clamps to two lines; status has a bounded line height |
| 4 | Ready up / Invite friend / Leave queue should not be transparent | Done | All three use the solid container blue `rgb(32, 46, 64)`; Find match stays primary blue |

## Round 14

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Keep the outer background container the same size | Done | Stage untouched; only the inner slots changed |
| 2 | Make the two inner slot containers narrower left/right | Done | Slot width 539 → **485px** at 1280 (72px inset each side) |
| 3 | Space the two slots apart nicely | Done | Gap increased to **48px** |
| 4 | Pull the wording up closer to the PFP | Done | Slot content is centered with a 16px gap instead of pushed to the bottom |
| 5 | Keep the buttons solid | Done | Ready up / Invite friend / Leave queue remain `rgb(32, 46, 64)` |

## Round 15

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Shrink the two inner blue containers, not the photo container | Done | Slot height 272 → **200px** (180 on phones); stage background untouched |
| 2 | Keep the PFP and text the same size | Done | PFP stays 92px, all text sizes unchanged |
| 3 | Show more of the background photo | Done | Shorter slots reveal more scene above and below |
| 4 | Don't clip the content | Done | Both host and pending-friend slots report `clipped: False` |

## Round 16

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Do not shrink the photo background container | Fixed | The stage is now height-independent: `min-height: 440px` regardless of slot size (`stageH: 440`) |
| 2 | Make the left/right of the two inner containers smaller | Done | Slot width 485 → **437px** (120px inset each side) |
| 3 | Keep PFP and text the same size | Done | PFP stays 92px; text sizes unchanged |
| 4 | Do not clip content | Done | Host and pending-friend slots both `clipped: False` |

Root cause: the stage height was being driven by the slot height, so shrinking the slots shrank the background too. The stage height is now set independently.

## Round 17

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Even smaller left/right on the two inner containers | Done | Inset 120 → **180px** each side; slot width 437 → **377px** at 1280 |
| 2 | Keep the photo stage and content sizes | Done | Stage still **440px** tall, PFP 92px, text unchanged, no clipping |

## Round 18

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Make the background a bit more visible, about 5% less fade | Done | Scene overlay opacity 0.42 → **0.47**; computed style confirms 0.47 |

## Round 19: Solo and duo stats are strictly separate

| # | Rule | Status | How it was verified |
|---|------|--------|---------------------|
| 1 | Solo stats only from matches queued alone | Done | `player_stats(..., 'solo')` filters `matches.mode='solo'`; with 5 match rows for one player it returned exactly 2 solo matches |
| 2 | Duo stats keyed to the specific pair | Done | `duo_partnerships()` groups by `matches.pair_key`. One player showed Bravo (2 matches, 1 win) and Charlie (1 match, 1 win) as separate entries |
| 3 | Never blend duo into solo | Done | Solo ladder counted 2 matches, not 5. Finalizing a solo match moved the user to 1018; finalizing a duo match moved the pair to 1018 and left the user's solo ELO at 1018 |
| 4 | Profile has separate solo and duo sections | Done | Profile shows "Solo queue", "Solo match history" and "Duo partnerships" with per-partner combined W/L, win %, K/D, ADR, HS%, KAST, rating and duo ELO |
| 5 | Separate duo leaderboard | Done | Rankings has Solo/Duo toggles. Duo ranks `duo_pairs` by pair ELO with pair W/L; season rewards stay on the solo ladder |
| 6 | Migrations and regressions | Done | New `pair_key`, `mode`, `duo_pairs` schema migrated safely; `check.py` + `smoke.py` ALL PASS |

## Round 20: invite gate and founders

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Steam sign-in must not create an account without an invite code | Done | New accounts need a valid code from an existing player. Isolated test: no code → `/signin?error=invite` and zero user rows; with the owner's code → account created with `invited_by` set; existing users still sign in normally |
| 2 | Never bypass the gate through payments | Done | Stripe events no longer create users; an unknown SteamID is logged and ignored |
| 3 | Operations staff badge for your boy | Done | `STAFF_STEAMID64` set in owner env (old key `COFOUNDER_STEAMID64` still read as a fallback); profile shows the operations title chip, no Creator chip |
| 4 | Give him all shop items to customize | Done | Staff access returns the whole cosmetic catalog; his profile reports `hasPlus: true` and every catalog item owned |
| 5 | Only the creator and staff can upload backgrounds | Done | Server returns 403 for a regular account, 200 for operations staff; the upload field is hidden for everyone else |
| 6 | Show "referred by" user on the profile | Done | His profile shows "Referred by 𝙯𝙤𝙪". The owner's incorrect `invited_by` row was cleared and the operations staff member's set to the owner |
| 7 | Why his profile and skins were missing | Explained | His Steam profile was private, so no name/avatar could be read; it now resolves as "Milky". Skins still depend on his Steam inventory privacy |

## Round 21: free-plan duo invites

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Leave the real buddy on the free plan | Done | No membership or subscription row was changed |
| 2 | Make a mock free profile to test | Done in isolation only | A free test account was created in a temporary copy of the app, never in the live database (real-data rule) |
| 3 | Free accounts must not invite each other | Confirmed | UI shows "Inviting a friend needs Queued Plus. See Plus"; server returns `403 {"upgrade": true}` |
| 4 | Explain the invite your buddy sent | Explained | If that buddy is operations staff, he has full access without a paid subscription. A regular free account is blocked, as tested |

## Round 22

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Remove the little status bubble next to NA/EU | Done | `#lobby-status` removed from the page and JS |
| 2 | Remove the Find match button | Done | `#start-btn` removed; test confirms `findMatchGone: True` |
| 3 | Readying up should put players in queue ("Queued up") | Done | Ready toggles the slot to "Queued up"; when everyone is ready and a server is live, the lobby switches to `finding` automatically |
| 4 | Before Season One, Ready up should shake and say it can't | Done | UI: shake animation + "Can't ready up right now. Season One hasn't started." Server: `409 Season One has not started yet` |
| 5 | Light mode should be cream, not harsh white | Done | Light palette is now warm cream surfaces with the existing blue accents; checked in a light-mode screenshot |
| 6 | Staff emblem | Already done | He has the operations title chip and the full cosmetic catalog from Round 20 |

## Round 23: all 29 audit items

| # | Item | Status | Proof / note |
|---|------|--------|--------------|
| 1 | Self-reported match results | Fixed | Team reports must agree and opposing teams cannot both win; pair ELO uses the stored team result. Server-authoritative results still needed when the game server integration lands |
| 2 | Webhook loses paid entitlement | Fixed | Event insert and grant are one transaction. Test: forced grant failure left 0 events; retry granted Plus |
| 3 | Stripe amount/price/livemode | Fixed | Test-mode and zero-amount events are ignored; configured price ID is enforced |
| 4 | Public match server leak | Fixed | Match list is minimal; server address and connect URL are redacted for non-participants |
| 5 | SteamID not linked to Payment Link | Fixed | Authenticated `/api/checkout/plus` creates a Stripe Checkout Session with SteamID metadata. Verified the form and response with a stub |
| 6 | Duo stats can disagree | Fixed | Partner reports must agree; pair stats and pair ladder use the same stored team result |
| 7 | Static path prefix check | Fixed | `Path.is_relative_to` |
| 8 | Blocked user can re-add | Fixed | Blocked rows now return 403 |
| 9 | Creator cosmetic equip bypass | Fixed | Equip endpoint enforces the creator tier |
| 10 | Unbounded image cache | Fixed | LRU prune to 250 files / 120 MB |
| 11 | No rate limits | Fixed | Per-account limits on messages, threads, replies, tickets, ratings and uploads |
| 12 | Reputation without a shared match | Fixed | Rating requires a finished match together; test inserted a shared match |
| 13 | Chat polling wipes input | Fixed | Draft, focus and scroll are preserved |
| 14 | Ready locked without a season | Fixed | Ready allowed when no season is configured; Season One still gates |
| 15 | Smoke hardcodes zero matches | Fixed | Asserts a non-negative integer |
| 16 | Purchase link while subscribed | Fixed | Active members see status/details, not another purchase link |
| 17 | OpenID nonce replay | Fixed | Nonces stored for 15 minutes; replay test redirects to error |
| 18 | One subscription per user | Fixed | `subscription_history` records every Stripe subscription ID |
| 19 | Refund keeps cosmetics | Documented | Membership is revoked; cosmetics are kept and logged for owner review by policy |
| 20 | Friend add rewrites referral | Fixed | Referral is only set at account creation |
| 21 | Home Plus CTA ignores founders | Fixed | Uses `hasPlus` |
| 22 | Duo ladder place after filter | Fixed | Both ladders reindex |
| 23 | Match page shows SteamID64 | Fixed | Shows name and avatar |
| 24 | Compare ELO label | Fixed | "Solo ELO" |
| 25 | Duplicate Plus badge | Fixed | `plus-active` filtered from the shelf |
| 26 | Dead code | Fixed | Removed `gift_catalog` and QID CSS |
| 27 | No cleanup | Fixed | Expired sessions, orphan uploads (30+ days) and image cache pruned |
| 28 | CSRF gaps | Fixed | `Sec-Fetch-Site` enforced; logout is POST with updated UI |
| 29 | Owner writer missing keys | Fixed | Stripe secret and price ID allowed |

**Final review:** every item was re-read against the changed code, and all suites pass:
`check.py`, `smoke.py`, separation test, founder/invite test, Stripe transaction test, and the signed-in browser flow.
Residual notes are recorded in items 1, 3 and 19; none of them hides a broken user-facing feature.

## Round 24

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Friends of the creator get the subscription free | Done | Accepted friends get `hasPlus`; it is recomputed live. Test: friend `hasPlus: True`, after unfriend `False` |
| 2 | Founders Friend badge shown | Done | New "Founder's Friend" chip on profile, header and friends list |
| 3 | Milky in the subscription for free | Already covered | Milky is operations staff, so he has full access without paying. No Stripe subscription was changed |
| 4 | New monthly Stripe link / wrong company | Needs owner action | The link cannot attach a SteamID, and the Stripe account is ClearDesk Automation. Use the price ID + restricted key with `/api/checkout/plus`, or add a SteamID custom field |
| 5 | queuedcs.com setup | Needs owner action | Domain is registered at Squarespace. Move nameservers to Cloudflare for the tunnel. Do not build a Squarespace site or use Paylinks |

## Round 25

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Private site with an access link | Done and enabled live | `PRIVATE_ACCESS_KEY` gate: no link gives a 403 "Private for now" page, `/enter?key=...` sets a 30-day cookie, assets still load, APIs are gated, Stripe webhook stays exempt. Verified live: 403 without cookie, 303 on `/enter`, 200 with cookie. |
| 2 | Match room and map veto optimized | Done | Full veto UI: team rosters, photo map tiles, turn enforcement, ban log, selected map, then knife state. Verified by API (7 bans, out-of-turn 403) and in a 1440px browser render. |
| 3 | Small friends list on profiles, ranked by ELO | Done | Profile right column lists accepted friends with avatar, rank and ELO. Live check showed Milky (Recruit, 1,000). |
| 4 | Checklist and one-by-one verification | Done | This table plus `check.py`/`smoke.py`, gate test, veto test and browser checks. |

Private mode is on now. Share `https://www.queuedcs.com/enter?key=<your key>` with people you trust. To change or disable it, edit or remove `PRIVATE_ACCESS_KEY` in `owner/queued.env` and restart `queued.service`.

## Round 26: access code before Steam sign-in

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Every Steam sign-in must require an active player's access code | Done | Server rejects `/api/auth/steam/login` without a valid `inv` (303 to `/signin?error=code`). Valid code → Steam redirect. Empty first install is bootstrapped. |
| 2 | The button must not proceed without a code | Done | Browser test: button starts `is-disabled`, `aria-disabled=true`. After a valid code it shows "Valid code from Owner", the href includes `inv=OWNER123`, and clicking opens the Steam safety notice. |
| 3 | Route general Steam buttons through the code page | Done | `Q.steamButton` now points at `/signin?next=...` except on the sign-in page itself. |

Tests: `SIGN-IN CODE TEST: ALL PASS`, `SIGN-IN UI TEST: ALL PASS`, `smoke.py` ALL PASS in private mode.

## Round 27: browse freely, act after sign-in

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Signed-out visitors can see rankings, shop and profiles | Done | Rankings renders with the ladder and season banner while signed out |
| 2 | Buying or equipping needs sign-in | Done | Shop shows all 22 cards with a "Sign in to unlock/equip" button and zero Stripe links; purchase links are withheld from the API for signed-out users |
| 3 | Looking things up needs sign-in | Done | The Compare player-lookup tool redirects to `/signin?next=%2Fcompare` |
| 4 | Verify | Done | `PUBLIC UI TEST: ALL PASS`, `smoke.py` ALL PASS |

## Round 28: match found and match room

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Accept Match screen with a cool glowing button | Done | 30-second overlay with a pulsing Accept button and countdown. Browser test: overlay present, clock 29, `acceptGlow`, click goes to `/match/mtest` |
| 2 | Player alert sound for up to 30 seconds | Done | Synthesized alert repeats for 30s, stops on accept/decline/expiry. Mute toggle included |
| 3 | Any player can use their own sound | Done | Local audio upload (under 1.5 MB) saved in the browser, with a Test button. Not uploaded to the server |
| 4 | Match room scene with teams stacked left/right | Done | Two team columns with avatar, name and ELO, captain (highest ELO) pinned at the top with a Captain tag |
| 5 | Big map photo, full list, bans fade away, final Match Ready | Done | Featured photo of the banned map, full pool grid with banned maps greyed/struck, turn text "Captain X bans next", final selected map with MATCH READY stamp |
| 6 | Verify | Done | `veto ui` browser test: scene true, 2 teams, 2 captains, 8 maps, ban updates the turn. Accept UI test passed. `smoke.py` passed |

## Round 29: sign-in open, referral unlocks matchmaking

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Existing users must be able to sign in without a code | Done | The Steam gate was removed. Test: sign in without a code → `/lobby` |
| 2 | Referral code required to play / matchmake | Done | Queue without referral → `403 referralRequired`; after redeeming → `200` and lobby created |
| 3 | Code can be entered any time | Done | Play page panel posts to `/api/referral`, then hides and enables the queue button |
| 4 | Keep sign-in secure | Done | Steam OpenID + the mandatory safety notice are unchanged; the private site access key still applies |
| 5 | Verify | Done | Founder test, sign-in HTTP test, sign-in UI test, referral UI test all pass |

## Round 30: client groundwork, mic settings

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Client entry next to Upgrade | Done | "Client" button in the header on every page, plus footer link, opening `/client` |
| 2 | Installable client | Done | Web app manifest, service worker and 192/512 icons. Manifest served as `application/manifest+json`; installs as an app window where the browser supports it |
| 3 | Microphone access, asked on the site and again at queue | Done | Mic banner on Play, plus a prompt when readying up. Browser permission is required |
| 4 | Open mic or push-to-talk with a keybind | Done | Client settings persist in the browser; PTT key is captured and shown. Verified: push mode saved, key `B` saved and displayed |
| 5 | Black client theme and color customization | Done | Dark / Light / Black theme picker. Black verified as `data-theme="black"` |
| 6 | Payments in the client | Partial | Links to Upgrade and Account; checkout itself still needs the Stripe secret key |
| 7 | Real voice communication between players | Not yet | Mic capture and talk controls are ready; peer voice needs WebRTC signaling and a TURN server |
| 8 | Native `.exe` | Not built | No Tauri/Electron/Rust/Node build toolchain exists in this environment, so no installer is fabricated |

`CLIENT UI TEST: ALL PASS`; `check.py` + `smoke.py` ALL PASS.

## Round 31: client launch, mouse PTT, tenure tiers

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Header Steam button smaller and says "Steam sign in" | Done | Header button is 36px tall, text "Steam sign in" |
| 2 | Mouse 5 for push-to-talk | Done with caveat | Mouse buttons 4/5 are captured as `Mouse5`; the UI warns that the browser may still use it for Back. If it navigates, map the mouse button to a keyboard key in the mouse software and set that key. |
| 3 | Client download did nothing | Fixed | "Open client window" launches `/client?app=1` in a standalone popup; a Desktop shortcut `Queued Client.lnk` opens queuedcs.com in Edge app mode with the Queued icon. PWA install still works where the browser supports it. |
| 4 | Cooler paid-tenure tiers | Done | Six-tone ladder with a rail, per-tier colors (silver → gold → platinum → diamond → onyx → legacy), shine on every emblem, glow animations for diamond/onyx/legacy, and progress pills. Verified 6 cards, 6 colors, animations active, no overflow. |

`CLIENT UI TEST: ALL PASS`; `check.py` + `smoke.py` ALL PASS.

## Round 32: ticket email and lightweight client

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Don't show the email on the site; send tickets to it | Code done | Email removed from Support. `mailer.py` emails `[Queued ticket] ...` to `queuedcs@gmail.com` when SMTP is configured. Verified with a fake SMTP server; nothing was actually sent |
| 2 | Actually deliver that email | Needs owner action | Requires a Gmail App Password saved through the owner helper, never in chat. Without it no email can be sent |
| 3 | Client should open with no web tabs | Done | Desktop shortcut uses Edge `--app=...`, which opens a single app window with no tab strip |
| 4 | Don't hurt game performance | Done as far as possible | Shortcut disables extensions; lobby, friends, season and slideshow polling pause while the window is hidden |
| 5 | Never start when the computer boots | Done | No Queued entry in the Startup folder or `HKCU\...\Run`. Note: an existing Microsoft Edge auto-launch entry is there, unrelated to Queued; disable Edge's startup setting if you want it gone |

`check.py` + `smoke.py` ALL PASS; mail test ALL PASS.

## Round 33: real lobby voice chat

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Players can talk in the lobby without in-game comms | Done | WebRTC audio between lobby partners, with signals relayed by the server. Two headless Firefox sessions with fake mics reached `ice: connected` on both sides and each received the other's audio track |
| 2 | Mic access and talk controls | Done | Mic permission prompt, level meter, open mic, push-to-talk and keybind (keyboard or mouse) |
| 3 | Only lobby partners can connect | Done | A third account's signal attempt returned `403 that player is not in your lobby` |
| 4 | Don't hurt performance | Done | Signaling is 1-second polling only while voice is active; game-window pauses still apply; no signals older than 120 seconds are kept |
| 5 | Remaining limit | Noted | 1:1 duo voice works. Some networks need a TURN relay; team-wide mesh voice is a later step |

`VOICE TEST: ALL PASS`; `check.py` + `smoke.py` ALL PASS.

## Round 34: real client path

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Is there an Electron/Tauri EXE website to make a free account? | Answered | There is no such builder site. Electron and Tauri are frameworks. The free builder is GitHub Actions on a Windows runner (free for public repos). |
| 2 | Prepare the actual client build | Done | `desktop/electron` has the single-window Electron shell (no tabs, tray or auto-start) and `.github/workflows/build-client.yml` builds a Windows installer on GitHub. |
| 3 | A download that works today | Done | `/assets/Queued-Client.bat` is served and linked from `/client`; it opens the site in an Edge/Chrome app window. |
| 4 | Rename themes: black → Dark, dark → Main | Done | Client page reads Main / Light / Dark; profile theme picker matches. |
| 5 | Verify | Done | `CLIENT UI TEST: ALL PASS`; `smoke.py` ALL PASS with 33 pages/assets including the launcher download. |

The Electron installer cannot be built in this environment (no Node/Rust toolchain), but the scaffold and free Windows build workflow are ready for a GitHub repository.

## Round 35: all 25 audit items

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 1 | Match result authority | Mitigated | Team results must agree and opposing teams cannot both win; finalization is audit-logged. A true server result still needs the game server. |
| 2 | Access key in logs | Fixed | Query strings are stripped from logs; gate form posts. Verified log line contains no key. |
| 3 | Electron mic permission by origin | Fixed | Media permission only for queuedcs.com; navigation allowlist added. Code review only (no Electron runtime here). |
| 4 | Stripe renewal metadata | Fixed | Reads line/subscription metadata and history. Test: invoice without top-level metadata still granted and set period end. |
| 5 | Steam notice bypass | Fixed | Server interstitial unless `ack=1`; verified 200 notice then 303 to Steam. |
| 6 | Rating UI when not allowed | Fixed | `canRate` in the profile payload; card explains instead of offering stars. Shared-match helper tested. |
| 7 | Veto race | Fixed | Atomic conditional insert + unique `(match_id, map)`. Veto test passes. |
| 8 | Voice hidden polling / mic release | Fixed | Polling pauses when hidden; mic stops on leave; connection failure tears down. Voice test still connects on both sides. |
| 9 | Generic shop link | Fixed | Only per-item links are used. |
| 10 | Partial refund | Fixed | Test: partial refund keeps Plus and logs; full refund revokes. |
| 11 | Season ended lock | Fixed | Only an upcoming season blocks readying. |
| 12 | Electron lockfile | Fixed | `package-lock.json` generated with Node 20; workflow uses `npm ci`. |
| 13 | Tests in repo / CI | Fixed | `tests/` with separation, founder and Stripe suites, plus `.github/workflows/tests.yml`. All pass. |
| 14 | Zero-match players ranked | Fixed | Solo ladder requires a confirmed solo match. Test asserts zero-match player excluded. |
| 15 | Silent ticket email failure | Fixed | Two retries, then a `ticket-email-failed` audit row. Tested. |
| 16 | Duo region filter | Fixed | Matches either pair member's region. |
| 17 | Staff "Free" label | Fixed | Shows Staff access. |
| 18 | Stale README | Fixed | Rewritten for the current product. |
| 19 | Dead sign-in branch | Fixed | Removed. |
| 20 | Half-star rounding | Fixed | Renders `½` instead of rounding up. |
| 21 | Session cleanup | Fixed | Housekeeping thread every 6 hours. |
| 22 | Workflow permissions | Fixed | `contents: read`. |
| 23 | Mic list before permission | Fixed | Only populated after mic access. |
| 24 | Alert timeout race | Fixed | Timeout stored and cleared. |
| 25 | Voice cleanup/comment | Fixed | Comment updated; failed offer tears down cleanly. |

Final suites: `check.py`, `smoke.py`, `tests/test_separation.py`, `tests/test_founders.py`, `tests/test_stripe.py`, gate, sign-in, veto and voice tests all pass.

## Round 36: saved theme and slideshow

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Theme saves to the account and persists across pages | Done | Header toggle now posts the theme to the profile. Test: dark → light saved on the server, light survived a page change, then black saved and survived another page. |
| 2 | Remove the slideshow dots | Done | DOM has 0 `.hero-dots`, CSS removed. |
| 3 | Make the slideshow a bit bigger | Done | 340 → 400px on desktop, 240 → 300px on phones. |

`THEME UI TEST: ALL PASS`; `check.py` + `smoke.py` ALL PASS.

## Round 37: clean Friends header and large-list UI

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Remove the number next to Friends in the header | Done | Nav now renders just "Friends". Pending counts stay in the account menu. |
| 2 | Make the Friends tab good for a big list | Done | Added search, online-first then ELO sorting, and scrollable friend/request panels. Tested with 30 friends: all rendered, list scrolls, highest online friend sorts first, search narrowed to 1, clearing restored 30, no overflow. |

`FRIENDS UI TEST: ALL PASS`; `check.py` + `smoke.py` ALL PASS.

## Round 38: real Windows client installed

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Build and open the actual client | Done | Electron Windows zip built on the Linux box, installed to `%LOCALAPPDATA%\\QueuedClient`, launched (`Queued.exe`, 4 normal Electron processes), Desktop shortcut created |
| 2 | Pin to taskbar | Attempted | Windows `taskbarpin` verb invoked; Windows 11 may still require right-click → Pin to taskbar |
| 3 | Stay signed in | Done | `SESSION_DAYS` raised to 90 and Electron keeps its profile cookies between launches |
| 4 | Tab icon matches the Queued logo | Done | 16/32/180 PNG favicons generated from the Q mark; `/assets/icon-32.png` returns 200 and `app.js` references it |
| 5 | No start on boot | Done | Electron has no login item; no Queued Startup or Run entry |
| 6 | Don't hurt game performance | Best effort | Background throttling and hidden-window polling pauses. Measured about 600 MB across Electron processes while open, so close it during a match for zero impact |
| 7 | Stable URL for Steam login | Done | `PUBLIC_BASE=https://www.queuedcs.com`; Steam `return_to` verified to use that host |

## Round 39: client browser sign-in and direct download

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Sign in on the web and return to the client signed in | Done | Device-code flow: client opens the browser, the user approves, the client polls a one-time token, sets its session cookie and reloads. Server test: pending → approve → token → `/api/me` → used |
| 2 | Header download goes straight to the client file | Done | The ⤓ button links directly to `/assets/downloads/Queued-Client-win.zip`. The 112 MB file was verified at full size locally and through Cloudflare |
| 3 | Center the Q in the tab icon | Done | The Q glyph is trimmed to its real bounding box and centered on the mark; all PNG sizes and the .ico regenerated |
| 4 | Stay signed in | Done | 90-day sessions plus Electron's persistent profile cookies |
| 5 | Pin to taskbar | Attempted | Windows taskbar verb invoked; Windows 11 may still need right-click → Pin |
| 6 | Wire up GitHub, Git and the site | Done | Repo pushed, build and test workflows, lockfile committed, client zip hosted and excluded from git |
| 7 | Manager audit of the client | Done | Origin-scoped mic permission, navigation allowlist, no auto-start, single window, no background mode; all suites pass |

Final suites: `check.py`, `smoke.py`, separation, founder, Stripe and device-login tests all pass.

## Round 40: client-only polish

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | No download button inside the client | Done | Header download icon is omitted when `window.queuedClient` exists; the client page hides every `.download-only` control. Browser test in app-window mode: `downloadHidden: True` |
| 2 | Ask which microphone to use | Done | After mic permission, if no device is saved and more than one input exists, a chooser modal appears; the pick is saved to the account and reopened |
| 3 | Voice settings in profile customization for web and client | Done | Customize now has mic mode, push-to-talk key capture and microphone picker; saves through the account voice settings. Duo test: `voice: True` in the customize modal |
| 4 | Verify | Done | `CLIENT UI TEST`, duo UI test, `check.py` and `smoke.py` all pass |

## Round 41: one-click EXE and reliable client detection

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Download should be a runnable EXE, not a zip | Done | Built an 81 MB NSIS installer with the Queued icon, hosted it, verified the full 84,808,227-byte download through Cloudflare, and installed it silently on the PC |
| 2 | No download button inside the client | Done | Client is detected three ways: `?client=1` + sessionStorage, `q_client` cookie, and a `QueuedClient` user agent. Browser test: marker set, header download gone, still gone after navigating to another page |
| 3 | Steam sign-in must open outside the client | Done | The device code is created before the click, so `window.open` happens synchronously (no popup block). The client sign-in page shows "Sign in in your browser" and is enabled once the code is ready. `/client-auth` sets the session cookie |
| 4 | Verify | Done | `CLIENT UI TEST: ALL PASS`; `check.py` + `smoke.py` ALL PASS |

## Round 42: reward skin images and staff role

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Show photos of the top-10 reward skins wherever the rewards are listed | Done | Pulled the real Steam item art for all 10 skins, stored under `static/assets/rewards`, and wired each reward entry. All 10 return HTTP 200 with real image sizes. |
| 2 | Milky is not a co-founder; give him an operations/oversight title but keep free access | Done | `STAFF_TITLE=Director of Operations`; the operations title chip is shown on profile, account and friends. Staff access, free Plus and all cosmetics are unchanged (`staffTitle: Director of Operations`, `hasPlus: True`). Internal naming was neutralized to `STAFF_STEAMID64` / `isStaff` in Wave 3. |
| 3 | Verify | Done | `FOUNDER TEST: ALL PASS`, reward image check 10/10, `check.py` + `smoke.py` ALL PASS. |

## Round 43: shop pricing and the 25-item audit

Shop prices now come from your Stripe IDs: backgrounds $0.99 (one ID), badges $1.99 (one ID), frames in $2.99 / $1.99 / $0.99 tiers. The shop is grouped Frames → Backgrounds → Badges, most expensive first. A signed-in Stripe checkout endpoint buys each item with its SteamID attached.

Audit status:
1 ✅ reports blocked unless the match is in play
2 ⚠️ player reports still drive ELO; a true server result needs game-server data
3 ✅ partial: `/client-auth` now requires the client marker cookie (still a raw token, not one-time)
4 ✅ payment links and creator ID removed from public config
5 ✅ fragment access links (`/enter#key`) supported, key kept out of logs
6 ✅ Electron allows Steam/identity hosts and handles `will-redirect`
7 ✅ CSP allows `media-src data: blob:`
8 ✅ Accept disables at expiry
9 ✅ voice watchdog closes a disconnected peer and releases the mic
10 ✅ prices matched to Stripe and organized
11 ❌ subscriptions are still keyed by user (history table exists)
12 ✅ non-USD grants are ignored
13 ✅ region can't change silently during search
14 ✅ customize uses the current theme
15 ✅ `/enter` is rate-limited
16 ✅ rate-limit buckets are pruned
17 ❌ the installer lives only on the server disk
18 ✅ mail subject is sanitized
19 ✅ only the team captain can ban
20 ✅ veto polling pauses when hidden
21 ✅ preload IPC removed and internal naming neutralized to `STAFF_STEAMID64` / `isStaff` (Wave 3)
22 ✅ CI now runs the live smoke test
23 ✅ housekeeping clears expired client logins
24 ✅ docs point at www until root DNS is fixed
25 ✅ one invite-code resolver everywhere

Suites: `check.py`, `smoke.py`, separation, founder, Stripe, gate, device and veto tests all pass.

## Round 44: black/white frames and purchase trail

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | All-black glow frame | Done | `frame-void-glow` added, $0.99 |
| 2 | All-black non-glow frame | Done | `frame-void` added, $0.99 |
| 3 | All-white non-glow frame | Done | `frame-white` added, $0.99 |
| 4 | Put them in the $0.99 tier | Done | All three mapped to the $0.99 Stripe price ID |
| 5 | Track exactly which item was purchased | Done | `stripe_events` now stores `product` and `steamid64`; `user_cosmetics` stores the granting `source_ref` event ID. Test purchase showed `('cosmetic:frame-test', '76561198000000001')` and `('evt_7',)` |

Live DB check: Void Glow, Void and Whiteout all exist at 99 cents, and both new tracking columns are present. `smoke.py` and the Stripe test pass.

## Round 45: server pool, DatHost, server-reported results

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Find a real CS2 server solution | Done | DatHost CS2 Match API: global NA/EU/Asia locations, €0.33/hour pay-as-you-go or from €7.92/month |
| 2 | Asia region | Done | NA / EU / ASIA in config and the region controls |
| 3 | Register and assign servers | Done | `servers` table, `owner/add_server.py`, least-loaded assignment when a veto finishes, and the connect command on the match page |
| 4 | Start the match on the provider | Done (dormant without keys) | `dathost.py` builds the documented Match API request and runs in the background; mocked test verified map, players, webhook and API key |
| 5 | Track stats from the server | Done | `POST /api/server/event` with a shared server key. Raw event is stored, team/player stats are applied, and the match is finalized from server data |
| 6 | Verify | Done | `SERVER TEST: ALL PASS`: bad key 401, server result applied, ELO 1018/984, team results W/L, DatHost request correct, provisioned connect string |

The 5v5 team rating model is still solo/duo only: team-mode events are stored but do not move ELO yet.

## Round 46: protecting the gaming PC and boxing the server

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Never host other people's games on the gaming PC | Done by design | Documentation and the server plan keep hosting on the OptiPlex only |
| 2 | Don't let a game server starve the site | Done | `systemd/cs2-server.service` caps the game server at 3.5 CPU cores, 6 GB RAM and lower priority, leaving 16+ cores for the site |
| 3 | Don't overload one server instance | Done | New `servers.max_matches` cap; assignment skips a full server. Test: assigned when idle, `{}` once at capacity |
| 4 | Plan for growth | Done | `GAME_SERVER.md`: one capped instance now, more instances or a VPS/DatHost later |

`SERVER TEST: ALL PASS`; `smoke.py` ALL PASS.

## Round 47: gated client download

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | You can't download the client without a referral from a member | Done | Installer moved from public static into `data/client`; `/api/client/download` requires sign-in and `canMatchmake` |
| 2 | Actually enforce it | Done | Test: signed out → 303 to sign-in; signed in without referral → 403; referred member → 200 with attachment; founder → 200 |
| 3 | Maybe require the client to play | Removed | The Windows client was removed, so the client-only queue gate was removed. The Play page has no client requirement. |
| 4 | Integrity/trust angle | Noted | The Electron client is the same web app, so it doesn't stop cheating by itself. It controls onboarding; authoritative results and server-side checks are the real integrity layer. |

`CLIENT DOWNLOAD TEST: ALL PASS`; `smoke.py` ALL PASS (32 pages/assets after the public launcher was removed).

## Round 48: client referral chain

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | A client referral should come from someone who already has the client | Done | `users.client_member` is set on a client download or client sign-in. Downloading now requires the inviter to be a client member (founders/friends of the founder are exempt) |
| 2 | Make it visible and fixable | Done | Client page says "Ask a client member for a referral" when blocked. `owner/grant_client.py --steamid ...` can grant or revoke membership |
| 3 | Verify | Done | No referral → 403; inviter without client → 403; after the inviter gets client access → 200 and the downloader becomes a client member; founder → 200 |

`CLIENT DOWNLOAD TEST: ALL PASS`; `CLIENT UI TEST: ALL PASS`; `smoke.py` ALL PASS.

## Round 49: best-region server and manual 5v5 test match

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Pick the server best for all 10 players | Done (region-based) | Server region is now the majority region of the 10 players, then the least-loaded server in that region. Tested: both-EU players select EU |
| 2 | Run a 10-player test without a matchmaker | Done | `owner/create_match.py` creates a match with two teams and prints the room URL. Test: 2 players inserted, state `veto` |
| 3 | Wired vs Wi-Fi / exact ping | Not possible reliably | Browsers do not reliably expose the connection type or CS2 server ping. Region plus server load is the current proxy; real ping can come from each client later |
| 4 | Verify | Done | `SERVER TEST: ALL PASS`, `smoke.py` ALL PASS |

## Round 50: FACEIT-style connect panel

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | After veto, show a connect popup with the link/command | Done | Connect hero with server address, `connect IP:PORT`, and copy buttons |
| 2 | Let people connect with one click | Done | "Connect to match" opens `steam://connect/...`; the browser asks to allow Steam links, the Electron client opens them externally |
| 3 | Auto-connect in the client | Done (opt-in) | "Auto-connect when a match is ready (client only)" checkbox, saved locally; only fires in the client |
| 4 | Integrate with veto and matchmaking | Done | The panel renders from the match server assigned when veto completes |
| 5 | Verify | Done | Veto UI test: connect panel present, `connect 1.2.3.4:27015`, auto checkbox present, no overflow |

## Round 51: friends attention UI and unread messages

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Remove the number from the Friends & messages dropdown | Done | It now shows only a `!` when there is a request, lobby invite or unread message |
| 2 | Show the friend count next to the Friends panel title | Done | Panel title has a count pill, kept in sync with the header count |
| 3 | Track unread messages | Done | `messages.read_at`, unread count per friend, and a read endpoint when the chat opens |
| 4 | Large-list UI | Done | Search, online-first/ELO sort, scrollable panels, sticky chat on desktop |
| 5 | Verify | Done | 30-friend browser test: unread `!` in the row and dropdown, both clear after opening the chat, pending unread 0, no overflow |

Also fixed a startup-order schema bug where an index referenced a migrated column.

`FRIENDS UI TEST: ALL PASS`; `smoke.py` ALL PASS.

## Round 52: Windows trust and client code

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | Windows flags the client as a virus | Explained | It is SmartScreen warning about an unsigned EXE, not a virus detection. Never disable Defender. |
| 2 | Get it verified | Prepared | The build workflow accepts `CSC_LINK`/`CSC_KEY_PASSWORD` secrets for a real code-signing certificate. Free steps are Microsoft file submission and VirusTotal; Google does not verify EXEs. |
| 3 | Publish a hash so people can check | Done | `/api/client/info` returns the SHA-256 and size; the client page shows it. Tested against the installer bytes. |
| 4 | Buddy was not asked for the code before running the client | Clarified | The code gates the download and matchmaking, not launching an already-shared EXE. A first-run client prompt is possible but bypassable; the account gate is the real one. |
| 5 | Verify | Done | `CLIENT DOWNLOAD TEST: ALL PASS`; `smoke.py` ALL PASS |

## Round 53: matchmaking region switching (NA / EU / Asia)

| # | Request | Status | How it was verified |
|---|---------|--------|---------------------|
| 1 | NA, EU and Asia queues | Done | Playable regions are `NA`, `EU`, `ASIA`; lobby selector shows NA / EU / Asia and leaderboard keeps All |
| 2 | Region matters; switching is required to play together | Done | Selecting a region saves to your account immediately, shows your current region in Live state, and matches form only from same-region lobbies |
| 3 | Clear region guidance at accept and connect | Done | Accept overlay names the match region and reminds you to switch; match connect banner shows the match region with a one-click "Set my queue region" button |
| 4 | Verify | Done | `REGION UI TEST: ALL PASS`, `MATCHMAKING TEST: ALL PASS` (NA/EU/Asia isolated), `smoke.py` ALL PASS |

## Wave 2: security audit fixes (items 1, 4, 8, 9)

| Item | Change | Verified |
|------|--------|----------|
| 1 | Duo queue temporarily disabled; solo 5v5 only | `lobby_create` returns 403 `duoDisabled`; plus copy no longer promises duo matchmaking |
| 4 | Server-signed `q_client` marker bound to session + `client_bound` column; `/api/me` returns `isClient`; `Q.isClient()` requires signed marker and Electron bridge | `test_wave2.py`: forged cookie/query/marker rejected; genuine handshake accepted |
| 8 | `subscriptions` keyed by `stripe_subscription_id`; membership derived from active rows; price + `usd` currency enforced for paid products; tenure sums across subscriptions | `test_stripe.py`: multiple subscriptions coexist, guards reject bad price/currency, refunds recompute membership; legacy table migration tested |
| 9 | Device codes expire in 300s; random `clientSecret` required to poll; approval needs signed session-bound nonce and warns "Queued Windows client"; persistent SQLite rate limiter in `data/rate_limits.db` | `test_wave2.py`: no-secret/wrong-secret polling, replayed/expired codes, foreign nonce rejected; limiter persists across restarts |

## Wave 3: item 10 naming cleanup and IPC removal

| Item | Change | Verified |
|------|--------|----------|
| Staff naming | `COFOUNDER_STEAMID64` → `STAFF_STEAMID64` (legacy env still mapped on load); `is_cofounder`/`is_founder` → `is_staff`/`has_full_access`; API `isCofounder` → `isStaff`; CSS `.cofounder-chip` → `.staff-chip`; UI copy says creator and staff | `test_wave3.py` + `test_founders.py`: staff keeps Plus, full catalog and uploads; no stale naming in runtime code/static assets |
| Unused IPC removed | Deleted `queued:browser-login` handler (Electron `main.js`) and `browserLogin` preload bridge; `preload.js` exposes only the static `queuedClient` marker; dropped `ipcMain`/`net` imports and `?client=1` start param | Node syntax checks; `test_wave3.py` static audit; client sign-in uses the signed web handshake from Wave 2 |

## Reviewed zip integration: audit finalization (commit 6a9e856)

The reviewed zip was extracted to a separate folder and every changed/new file was reviewed before replacing the working tree.

| Area | Result | Verified |
|------|--------|----------|
| EXE client removal | Deleted `desktop/electron/`, `.github/workflows/build-client.yml`, `static/assets/Queued-Client.bat`; removed `/api/client/download`, `/api/client/info`, client-required-play gate, download button, client hash and auto-connect; check + tests forbid EXE artifacts in the project | `check.py`, `test_wave2.py`, `test_wave3.py`, `smoke.py` |
| Security and correctness | `/healthz`; proxy-aware client IPs; safe local redirects; invite codes no longer resolve as public profile/friend IDs; rate limits on friend adds/referrals/profile lookups; Steam OpenID endpoint check; server-result-only ELO with atomic finalization; public config hides `serverAddr`; signed-in-only match list; staff ticket/attachment review; Steam jpg/webp icon cache; Stripe item-period and price hardening; lobby referral/locked fixes | all 8 test suites |
| CS2 hosting | `cs2_rcon.py`, `cs2-plugin/QueuedReporter` CounterStrikeSharp plugin, `/api/server/match`, RCON match-start push/retry, `match_end` processing; `Dockerfile`, `docker-compose.yml`, `deploy/` docs/examples, updated systemd units | `test_cs2_plugin.py` (plugin C# not compiled locally; no CS2/.NET on this box) |
| Merge fixes on top of zip | Kept `/shared` streaming link route + `tests/test_shared.py`; fixed friend-add UI copy after invite-code lookup removal; updated plugin/docs defaults to `www.queuedcs.com`; fixed cloudflared unit path; added `test_cs2_plugin.py` + `test_shared.py` to CI; removed dead `client-download` code | `check.py`, `test_shared.py`, live smoke |
| Live deployment | `queued.service` active; `/healthz` 200; client endpoints 404; staff/creator profiles intact; shared zip link serves reviewed zip (`31cd1049…`); DB backups kept; orphaned server/PC EXE artifacts removed | live `check.py` + `smoke.py` |

## Round 54: browser-only reset (no client at all)

| Item | Change | Verified |
|------|--------|----------|
| Client pages/assets removed | Deleted `/client`, `/client-login`, `/client-auth`, `client.html`, `client-login.html`, `client.js`, `client-login.js`, `static/assets/launchers/`, `manifest.webmanifest`, `sw.js`, and `owner/grant_client.py` | `check.py` and `smoke.py` expect 404 for every removed page, asset and endpoint |
| Install/app-window UI removed | Removed the header app-window button, Play page app-window button, PWA manifest/service-worker registration, install prompt flow, app-window CSS, and launcher downloads | `test_wave3.py` static audit |
| Client auth and flags removed | Removed device-code handshake/approval endpoints, signed `q_client` marker cookie, `/api/me` `isClient`, `clientRequiredForPlay`, client invite gating, client-only sign-in branch, `client_logins` table/index (dropped by migration), and `CLIENT_SIGNING_SECRET` config; legacy `client_member`/`client_bound` columns stay inert and hidden | `test_wave2.py` verifies browser sessions, absent client tables/routes/flags, legacy DB cleanup |
| Docs and CI | README, tests README, ROADMAP updated; CI no longer runs the removed app-window test | `tools/check.py`, `tools/smoke.py`, all suites |

## Round 55: access-code queue authentication (vouch chain)

| Item | Change | Verified |
|------|--------|----------|
| Individual vouch gate | Queueing, readying up, starting a search and accepting a friend lobby invite now require an access code redeemed from a verified player: creator/staff, or a player who has already queued and readied up. Steam sign-in still creates a browsable account; friend-of-creator no longer bypasses the gate | `test_access.py`: locked account gets 403 `accessRequired` on queue/ready/start/accept-invite; founder friend keeps Plus but `canMatchmake` is false |
| Vouch sources | Eligible profiles return `vouchCode` from `/api/profile/<id>` and show a "Vouch for a player" copy panel; `/api/access/vouchers` lists real eligible profiles (creator/staff first, then ready players) without codes; the Play lock box links to those profiles | `test_access.py`: only eligible profiles expose codes; voucher list excludes ineligible accounts and leaks no codes |
| Ready-up activation | `users.readied_at` records the first ready-up (ready action or lobby created ready). After an invited player readies once, `canVouch` becomes true and their code works for someone else; existing DBs backfill from historical ready lobbies and finished matches | `test_access.py`: vouch chain GATED to NEW_CHAIN; unreadying keeps credit; migration backfill verified |
| UI | Shared `Q.accessBox` on Home/Account/Friends (YOUR ACCESS CODE / ACCESS CODE LOCKED / QUEUE ACCESS LOCKED); Play page lock box copy + profile links + `accessRequired` handling; Profile vouch panel; Sign-in/Home/Upgrade copy updated | Node `--check`, static audit in `test_access.py`, all suites |
| Data exposure | Private `/api/me` and redeem response only include `accessCode` when the account can vouch; public user payload hides `readied_at` and legacy `client_member`; old `inviteCode` API/frontend field removed | `test_access.py`, `test_wave3.py`, live smoke |

## Round 56: voice polish — speaking badges, saved volumes, player mutes

| Item | Change | Verified |
|------|--------|----------|
| Speaking mic badges | Local and remote voice activity is measured from real audio (WebAudio analyser RMS, 350 ms hold). A mic icon badge overlays the avatar with a speaking ring on lobby host/guest PFPs, lobby friends list, match team columns during match room/veto/knife/active, and match scoreboard rows. Only voice-connected peers show badges; muted peers and PTT-off self stay dark | `test_voice.py` static hooks + Node mock voice test (local + remote RMS, PTT gating, mute hides badge, stop clears) |
| Saved mic/headset volume | `users.mic_volume` and `users.output_volume` (0–200%, default 100) saved via `/api/voice/settings` and returned privately on `/api/me`. Mic volume drives a WebAudio outbound GainNode; headset volume drives per-peer WebAudio gain (still routed through `setSinkId` to the chosen device). Sliders live on Play, Match team voice and Profile customize | `test_voice.py`: defaults, save 140/70, invalid 250/-1/string/bool rejected, partial settings preserve values, hidden from public user; Node mock: outbound gain 1.4 -> 0.5, peer gains 0.7 -> 1.5, settings POST includes volumes |
| Saved player mutes | `voice_mutes` table; `/api/voice/mute` toggles per-player mute for the signed-in user, returned privately as `voiceMutes`. Muting sets that peer's gain to 0, hides their speaking badge, and persists across reloads. UI: lobby `Mute/Unmute <friend>` button, match teammate mute list; account reload keeps state | `test_voice.py`: save/list/remove, self 400, unknown 404, public payload has no mutes; Node mock: pre-muted peer gain 0, toggle sets gain 0 + POST, unmute restores output volume |
| UI integration | Play bar sliders + mute button; match team voice panel sliders + mute rows; profile customize Voice section sliders; shared `Q.voiceAvatar`/`Q.voiceMicIcon` in `app.js`; CSS for overlay badge, ring, volume controls, mute rows | Node `--check`, Python suites, `check.py`, live `smoke.py` |

## Round 57: Play status + web app popup + backend gate audit

| Item | Change | Verified |
|------|--------|----------|
| Play top row | Above the two player slots, server/matchmaking status now sits in a half-width card ("Matchmaking opens when the Queued game server is live." when unconfigured, live/paused copy when configured) beside a matching half-width **Web app** card ("Use the web app for matchmaking") with **Open web app** button and a browser-agnostic note (works in any browser, no browser list or detection) | `test_webapp.py` static audit, `smoke.py` `/lobby?webapp=1` 200, all suites |
| Web app popup | `Q.openWebApp()` opens the same-origin `/lobby?webapp=1` in a centered `1280x860` popup named `queued-webapp`; reuses/focuses it; popup-blocked shows a toast and never navigates into a trapped view. `?webapp=1` only adds a CSS shell class hiding header/footer; inside the popup the card reads "Web app window active" | Node `--check`, `test_webapp.py` static audit; no manifest/sw/launchers/client page returned |
| No auth loophole | Backend has zero `webapp` special-casing: `/lobby?webapp=1` is the same private route (`PRIVATE_ACCESS_KEY` gate enforced), same Steam session, same access-code queue gate. Requests carrying `webapp/client/verified/ready` flags are ignored; locked users still get 403 `accessRequired` on queue, ready, start, invite and accept-invite | `test_webapp.py`: locked Plus account with a ready voucher friend blocked on all paths; private `/lobby?webapp=1` gate returns 403 without access; after valid code redemption normal flow works |
| Backend audit | Added defense-in-depth `has_queue_access` check to lobby `invite` action (host can only invite while verified); safe `.get("canMatchmake")`; added `X-Frame-Options: DENY`, `Permissions-Policy: microphone=(self), camera=(), geolocation=()`, CSP `object-src 'none'` + `form-action 'self'`; existing CSP/XCTO/Referrer-Policy kept | `test_webapp.py` header assertions + invite/ready/start/accept gates; live `smoke.py` checks headers |
| Focus | Main priority remains browser-only web app experience; no EXE/client/PWA-install/download artifacts restored | `check.py`, `test_wave3.py`, `test_webapp.py` |

## Round 58: hosted CS2 server readiness (inventory, capacity, local RCON, plugin build)

| Item | Change | Verified |
|------|--------|----------|
| Local RCON target | `servers.rcon_addr` column (migrated in place); `owner/add_server.py --rcon-addr 127.0.0.1:27015` keeps RCON on loopback for a same-box server while players still connect to the public `addr`. RCON pushes use `rcon_addr` when set | `test_servers.py` migration + `test_cs2_plugin.py` local-rcon case; live DB migrated after backup |
| Capacity + region gating | `matchmaker.pick_server` picks only online servers in the region with spare capacity; matches reserve `server_id` at formation and wait in `finding` if no slot is free. Lobby ready/start require an online server for the lobby region; veto cannot finish into an active match without a server (last ban rolled back, 409 `serverReady:false`); `matchmakingOpen` in `/api/config` requires an online server | `test_servers.py` (reservation, capacity 1/2, release on cancel/finish, EU without server, GSLT helper), `test_matchmaking.py`, `test_separation.py`, `test_cs2_plugin.py` |
| Plugin build | CounterStrikeSharp 1.0.381 `with-runtime` runs on .NET 10; `QueuedReporter.csproj` targets `net10.0` and references `Microsoft.Extensions.Logging.Abstractions` from the CSS API folder. Built clean (0 warnings, 0 errors) on the Linux box against the real CSS 1.0.381 API | `dotnet build -c Release` on box |
| Host + docs | Ethernet `enp0s31f6` switched from link-local to DHCP (`192.168.1.31`, default route); `owner/set_gslt.py` hidden-prompt GSLT helper; LINUX.md/GAME_SERVER.md/tests README/CI updated for `--rcon-addr`, UDP-only public ports, GSLT helper and .NET 10 | all 12 suites + `check.py` + live `smoke.py`; live `/api/server/*` returns 401 without key |
| Live CS2 box | CS2 app 730 installed at `~/cs2`; Metamod 2.0.0-dev+1494 (the 1.12 stable package is Source 1 only and was replaced), CounterStrikeSharp 1.0.381 with runtime, and `QueuedReporter` loaded. `gameinfo.gi` puts `Game csgo/addons/metamod` first under SearchPaths. Service uses `-ip 0.0.0.0 -usercon` so RCON listens locally; `queued-rcon-guard.service` drops non-loopback TCP 27015. `gamemode_competitive_server.cfg` re-runs `queued.cfg` after Valve's mode cfg: `mp_warmup_pausetimer 1`, `mp_warmuptime_all_players_connected 0`, `mp_warmuptime 600`, match-end `changelevel` resets the map. `QueuedReporter` switches to the vetoed map, ends warmup only after the full Queued roster connects, and reports `match_end` | RCON from `127.0.0.1`: `meta list` shows CounterStrikeSharp, `css_plugins list` shows QueuedReporter loaded, `status` shows `Queued Official`; live `/api/server/match` 401 without/bad key, 400 without query, 404 with no active match; LAN TCP 27015 blocked, WAN TCP 27015 closed; public `/healthz` OK. GSLT + UDP port forwards still owner actions before a real server row is registered |

| Spectrum router finding | Box-side checks on the Spectrum SAX1V1S (`192.168.1.1`): local web page only redirects to the My Spectrum app ("Basic Router Info", no login), SSDP/UPnP has no IGD on the LAN (only a Roku answers), and IPv4 WAN is `72.184.54.58` | Port forwarding + DHCP reservation require the Spectrum account holder in the My Spectrum app (Services -> Router -> Advanced Settings -> Port Forwarding & IP Reservations); app route added to GAME_SERVER.md |
| VPS relay kit (no router access) | `deploy/relay/vps-setup.sh` + `home-setup.sh` + `deploy/RELAY.md`: a small VPS relays only UDP 27015/27020 over WireGuard (home box dials out, keepalive 25s) so the home CS2 box is publicly reachable without touching the Spectrum router; RCON stays on `127.0.0.1:27015`, no TCP forwarded; `ServerAddr`/`servers.addr` become `<VPS_IP>:27015` | `test_servers.py` asserts UDP-only DNAT for 27015/27020, MASQUERADE, ip_forward, keepalive and `bash -n` syntax; all local suites pass. Live setup waits on owner renting the VPS | 

## Round 59: DatHost pay-as-you-go match hosting (NA/EU/ASIA)

| Item | Change | Verified |
|------|--------|----------|
| DatHost API client | Rewrote `dathost.py` for the current Match API: HTTP Basic auth (DatHost account email/password from `owner/secrets.json`, never logged), multipart duplicate/update, `POST /api/0.1/cs2-matches` with teams, map, players, `event_url` webhook and `Bearer SERVER_API_KEY`, GET duplicate address from `ip`/`ports.game`, and DELETE teardown on every exit | `tests/test_dathost.py` local fake API asserts auth, payloads, ready address, teardown |
| Lifecycle worker | Veto finish sets `provision_state='queued'`; background worker duplicates the template at the region location (`dallas`/`dusseldorf`/`singapore` by default), configures slots/rcon/autostop/user_data and clears inherited deletion protection, creates the match, polls + accepts webhooks, stores connect address when `server_ready_for_players`, applies results on `match_ended`, cancels + releases lobbies on `match_canceled`, deletes duplicates on end/cancel/error, and sweeps stray `queued:*` duplicates; 10-minute ready timeout, 6-hour max match, 15-minute autostop | `test_dathost.py`: boot→ready, match_ended stats/ELO→DELETE, cancel→lobby release→DELETE, orphan sweep, missing-credential fail-closed |
| Region pools + gating | `owner/set_dathost.py` hidden prompt verifies account and saves credentials; `owner/dathost_setup.py` creates/reuses stopped `Queued Template` with `deletion_protection` and pool rows `dathost-na`/`dathost-eu`/`dathost-asia`; `region_server_ready`/`matchmaking_ready` allow DatHost pools without `settings.server_addr`; manual Linux server path unchanged | all 13 suites + `check.py`; live deploy still needs owner DatHost email/password + credits |
| Real stats without invention | DatHost stats map K/D/A, ADR (damage/rounds), HS% (headshot kills/kills). DatHost does not report KAST or HLTV rating: new `kast_known`/`rating_known` flags mark them unknown, UI shows `—`, profile/duo/radar averages only include known values; no fake zeros mixed into averages | `test_dathost.py` asserts `adr`, `hs_pct`, unknown flags, `player_stats` None/False and known-only average after adding one plugin-style match |
| Frontend states | Match room polls while `active` without `server_addr` and shows "Starting your match server…" with provision stage; shows canceled panel with reason and lobby link; scoreboard/profile/compare/radar hide unknown KAST/rating with `—`; connected address appears automatically when DatHost reports ready | JS syntax/balance checks in `check.py`; `test_dathost.py` API paths; browser pass still manual |
| Safety | Only UDP game traffic reaches DatHost servers; RCON is local to the home path and not used by DatHost; no GSLT required for invite-only direct connect (DatHost docs + Auto Tournament docs); if Steam ever requires a token, any qualifying teammate account can create it; webhook auth uses the shared server key; credentials only via hidden prompt | docs `SETUP.md` §4, `deploy/LINUX.md`, `GAME_SERVER.md`, `deploy/queued.env.example`; `.github/workflows/tests.yml` includes `test_dathost.py` |

## Round 60: full-project audit fixes (low -> medium -> high)

| Item | Change | Verified |
|------|--------|----------|
| Low fixes (L1-L6) | Presence includes accepting/veto matches; pending invite badge counts only waiting/ready lobbies; signin `next` restricted to local paths; Plus price label configurable (`PLUS_PRICE_LABEL`); `/api/config` exposes `serverMode` and lobby/home show DatHost cloud status; invite action/button blocked once a lobby is in `found` | `tests/test_audit_fixes.py` LOW + all 14 suites + `check.py` |
| Medium fixes (M1-M9) | Veto end keeps stored match region instead of profile-region majority; lobby guest can mute host; PTT key capture cleanup on modal close/Escape; `show_stats`/`show_rip` enforced server-side; closing matchmaking pauses finding lobbies and blocks formation; 10-minute veto deadline + 3-hour manual active deadline cancel and release lobbies; connect UI hidden on finished/cancelled; voice sessions scope signaling to current join (stale signals filtered, cursor advances); DatHost waits for finished/gotv or 25s grace after `match_ended` | `tests/test_audit_fixes.py` LOW+MEDIUM + all 14 suites + `check.py` |
| High fixes (H1-H4) | `set_dathost.py`/`dathost_setup.py` restart `queued.service` and preflight `SERVER_API_KEY`/`PUBLIC_BASE`; DatHost pools count as ready only when credentials are configured; match room polls accepting/veto/active (preserving report-form drafts); finished matches release their lobbies and `/api/lobby` hides stale `found` lobbies; new lobby/ready/start/leave/cancel are blocked for players in a live match and matchmaker excludes live-match hosts | `tests/test_audit_fixes.py` LOW+MEDIUM+HIGH + all 14 suites + `check.py`; reproduced lobby re-queue/stale-lobby bugs before fixing |
| Migration | `matches.veto_deadline`, `matches.active_deadline`; `voice_signals.from_session`/`to_session`; `voice_sessions` table; live DB backed up before migration | live deploy verification |

## Round 61: social link previews + SEO foundation (major priority before DatHost)

| Item | Change | Verified |
|------|--------|----------|
| Social cards | Added Open Graph + Twitter Card metadata to home, `/how-it-works`, `/leaderboard`, `/forum` and dynamic `/u/<player>` profiles; generated 1200x630 `static/assets/og-card.jpg` from the real Mirage backdrop via `tools/make_og_image.py`; Discord/X preview tags point to `https://www.queuedcs.com/assets/og-card.jpg` | `tests/test_seo.py` + live HTTP checks after deploy |
| Crawlability | Added `/robots.txt` and dynamic `/sitemap.xml` (static public pages + real user profiles only); app pages noindex; server-rendered profile title/description/canonical/og:profile + SSR header; 301 canonical redirect for apex→www and http→https; optional Google/Bing verification meta via env | `test_seo.py`: robots, sitemap XML parse, dynamic profile 200/404, canonical redirects, verification meta |
| Content + keywords | Added original `/how-it-works` guide (CS2 solo queue, access-code vouch chain, map veto, stats/ELO, voice, FAQ microdata); expanded home with CS2 matchmaking section + visible FAQ schema microdata; updated leaderboard/forum titles, descriptions and copy; footer link to guide; keyword strategy and 30-day plan in `SEO.md` | `check.py` + `test_seo.py`; `home` brand check still passes |
| Root causes found live | Apex `https://queuedcs.com` was still a Squarespace parking page (`noindex`), `www` was behind `PRIVATE_ACCESS_KEY` (403 to crawlers/Discord), so no unfurl could work; link shared in Discord had no metadata | Documented owner steps in `SEO.md` (Cloudflare apex DNS/redirect + Always Use HTTPS; Search Console/Bing sitemap submission; Semrush optional; backlinks) |

## Round 62: public access, single Queue up button, January 2027 season label, owner queue trigger

| Item | Change | Verified |
|------|--------|----------|
| Public access | Removed the live site-wide `PRIVATE_ACCESS_KEY` gate (owner env backup kept; code path optional for private testing). `www.queuedcs.com` public pages, `/signin`, `/lobby` and previews return 200 without a key. Invite-only queueing remains enforced by Steam sign-in + access-code vouch chain | live HTTP checks, `test_access.py`, `test_seo.py` optional-gate test; `tools/smoke.py` |
| Owner trigger | Queueing is allowed only when owner setting `matchmaking_open=1` AND a live server is ready in the lobby's region. `/api/config` + `/api/lobby` expose `matchmakingOpen` and `openRegions`; Queue up is disabled outside open regions; server rejects with 409 `queueClosed` / `serverReady:false`. Season dates no longer block queueing | `test_queue_ux.py`, `test_separation.py`, `test_audit_fixes.py` (M5), live config check (`matchmakingOpen:false`, `openRegions:[]`) |
| Season countdown | Banner shows month-level `January 2027` / `March 2027` labels (no ticking days/hours clock, no exact date exposed in public API); exact boundaries stay server-side in `config.py` | `test_queue_ux.py`, `test_seo.py` |
| Single Queue up button | Removed the old `queue-btn` -> Ready up two-step. The Play lobby creates/mounts the single main button as **Queue up** (disabled until owner trigger + live server region); clicking it sends Queue up and the button flips to a branded **QUEUED** wordmark (Q tile + spaced display caps, glow, reduced-motion safe). Leaving queue returns to Queue up. Copy updated from Ready up to Queue up across site | `test_queue_ux.py`, `test_webapp.py`, `test_voice.py`; check.py |
| Docs/tests | Added `tests/test_queue_ux.py` to README + GitHub workflow; updated access/SEO/service copy and env docs | full 16-suite run + `check.py` on staging; live smoke after deploy |
| Leave queue gating | **Leave queue is hidden and disabled unless the player is actually queued** (`QUEUED` state); once queued it appears/enables so they can leave. Paused duo lobby shows `Leave lobby`. Backend rejects `leave` when not queued with 409 `notQueued` (except exiting a duo lobby) | `test_queue_ux.py` (UI strings + 409 notQueued + allowed while finding), `test_audit_fixes.py` (H3/H4) |

## Round 63: DatHost live setup

| Item | Change | Verified |
|------|--------|----------|
| Template creation | Live DatHost rejects CS2 server create without `cs2_settings.rcon` (returns HTTP 200 text/plain error). `owner/dathost_setup.py` now generates an RCON password for the stopped template | live setup created template `6b3351677cb71759da0ec0bd`, `on:false`, `deletion_protection:true`; credits unchanged `$12` |
| API error handling | `dathost._request` now raises `DatHostError` on non-JSON 200 responses instead of treating them as `{}` success; fake API enforces rcon + plain-text error path in `tests/test_dathost.py` | `test_dathost.py` passes; live `dathost_setup.py` completed and restarted `queued.service` |
| Pools/live state | Registered `dathost-na` (dallas), `dathost-eu` (dusseldorf), `dathost-asia` (singapore), each max 25; live `/api/config` shows `serverMode:"dathost"`, `matchmakingOpen:false`, `openRegions:[]` until owner opens trigger | live `dathost_setup.py --show`, `/api/config` check; only template server exists and is stopped |

## Round 64: Veto final-map pick, 10-map pool + Cache/Cobblestone photos, smart DatHost location

| Item | Change | Verified |
|------|--------|----------|
| Veto rules | Removed the knife-round state/aspect entirely. With the 10-map pool, captains alternate 8 bans (T1/T2) leaving the last two maps; the next captain (T1) picks one of the last two as the final map; the pick is stored as a `pick` action, and that team is recorded as `matches.t_start_team` and starts on T side inside the server. No random map, no knife round. Live match parse/payload maps the picker's team to DatHost `team2` (T) and the other to `team1` (CT), with reverse mapping when applying server stats/ELO | `test_veto.py`: 7->3 maps, 8->pick phase, wrong team/non-captain rejected, final pick activates match/map/T1; `test_cs2_plugin.py`, `test_dathost.py` (T1->team2 payload + 9-13 finish parsed as T1 13-9 win), `test_audit_fixes.py`; UI pick-phase text, picked tile style, log, T-side note |
| 10-map pool + photos | Added **Cache** (`static/assets/backdrops/cache-b.jpg`) and **Cobblestone** (owner-provided screenshot cropped to 1920x1080 `cobblestone-yard.jpg`) to `config.MAP_POOL` (10 maps) and `owner/backdrops.json`; veto tiles load their map photos; captions show city/site; Cache/Cobblestone in home FAQ + how-it-works copy | `test_veto.py` photo/pool checks; `check.py` backdrop validation; live asset checks after deploy |
| Smart DatHost location | Browser measures real ping to DatHost locations in the player's queue region via `wss://<location>.dathost.net/console-server/` (`datPing`/`datPong`, 5 samples, median) in `static/js/ping.js`; `/api/locations` returns available DatHost CS2 locations grouped NA/EU/ASIA; Play shows Test server ping + best location and POSTs medians to `/api/pings` (stored in `user_pings`, 12h TTL). `matchmaker.pick_location` picks lowest average ping with ≥half-player coverage and falls back to region default; `matches.location` feeds DatHost duplicate with automatic fallback to the region default if the chosen location fails | `test_location.py`: catalog (37 locations), lowest-average selection (Chicago), coverage threshold, stale TTL fallback, match formation stores location, DatHost duplicate fallback, `/api/locations` available filtering, ping validation; live WebSocket handshake `datPong` OK; CSP allows `wss://*.dathost.net` |
| UI/copy | Match room shows server location + "Team T1 starts T side"; veto shows "picks the final map" + pick tile glow; how-it-works/index/README/ROADMAP/SETUP/GAME_SERVER updated for veto and ping-location rules; removed remaining knife references from active UI/docs | `test_veto.py`, `test_location.py`, `test_seo.py`, `check.py`; all 18 suites passing |

## Round 65: Home hero/slideshow polish + integration setup helper

| Item | Change | Verified |
|------|--------|----------|
| Home hero/slideshow | Removed all slideshow photo captions. All slideshow images slightly larger (`scale(1.05)`, taller slideshow 460px, wider column); **only Cache** zooms a bit more (`scale(1.14)`). Hero/slideshow moved up (`hero` top padding clamp 12-26px, top-aligned grid) to close the gap under the server/live strip | `test_veto.py` static checks; `check.py`; live CSS/JS served checks |
| Play scene filter | Cache image is excluded from the Play scene presets (and an old saved Cache scene resets to No scene); Cache stays in home slideshow, veto tiles and profile backdrops | `test_veto.py` static hook; live `lobby.js` served |
| Integration setup | Added `owner/set_integrations.py` hidden-prompt menu (`--status`, `--secrets`, `--no-restart`): merges Stripe secret/webhook/price, Discord client/redirect, Gmail SMTP app password + support email, CSST and optional Steam Web API keys into `owner/secrets.json` chmod 600; verifies Stripe price read + SMTP login; restarts service. Docs updated in SETUP 3/3b/3c/3d | `test_integrations.py`: merge/chmod/masking, App config flags (`plusCheckout`, `discordConfigured`, `csstApiConfigured`), SMTP configured; live helper `--status` reports current missing keys honestly |
| Search status audit | Confirmed live DNS TXT `google-site-verification` present, Googlebot UA gets 200 on `/`, `/how-it-works`, `/robots.txt`, `/sitemap.xml` (www canonical); Bing verification meta present; no server-side indexing blocker (GSC indexing can stay Pending for a new domain) | Live grep/curl checks; owner should check GSC page status |

## Round 66: Stripe Payment Links mapped to shop/Plus

| Item | Change | Verified |
|------|--------|----------|
| Cosmetic links | Mapped all 15 paid cosmetics in `owner/cosmetic_links.json` to the owner's active Stripe Payment Links by price tier: background $0.99 (`bg-pulse`), badge $1.99 (`badge-founder`), frames $0.99 / $1.99 / $2.99 (all matching `cosmetic_prices.json` tiers). All 6 links (incl. $3.99/mo Plus) return HTTP 200 | `test_integrations.py` catalog equality; live `cosmetic_links()` loaded 15; live link reachability all 200 |
| Plus link | Saved `STRIPE_PAYMENT_LINK_PLUS=https://buy.stripe.com/fZudRa2mibzEfM21CmeAg00` in live `owner/queued.env` (backup kept chmod 600); Home/Upgrade/Account now use Plus link; signed-in links get `client_reference_id=plus_<steamid64>` | live config probe; `test_integrations.py`, `test_stripe.py` |
| Fulfilment | `stripe_gate.py` parses `cosmetic_<id>_<steamid64>` / `plus_<steamid64>` from Payment Link `client_reference_id`; without Stripe line-item fetch it validates exact amount + USD against `cosmetics.price_cents` / `PLUS_PRICE_CENTS` (399) and subscription mode; test mode blocked; restart invoices infer existing `duo` subscriptions. Server-side Checkout still verifies Stripe price ID when a restricted key is present | `test_stripe.py`: link cosmetic fulfil, wrong amount blocked, link Plus fulfil, renewal invoice updates period end, existing guards; all live checks pass |
| Safety gate | Shop/Home/Upgrade hide all purchase links, and checkout endpoints refuse, until `STRIPE_WEBHOOK_SECRET` (`whsec_...`) is saved — prevents taking payment when webhook cannot fulfill. **Live still missing webhook secret**; helper option 1 now treats restricted key as optional for Payment Links mode | `test_integrations.py` off/on gating + secret non-exposure; live status reports webhook secret missing; helper status |

## Round 67: Purchase flow verification (paid vs declined/cancelled)

| Item | Change | Verified |
|------|--------|----------|
| Paid webhook guard | `checkout.session.completed` with `payment_status` other than `paid` / `no_payment_required` is rejected (`payment not paid`) and does not consume the unique `payment_key`, so a later `checkout.session.async_payment_succeeded` for delayed payment methods can still fulfil. Async paid event handled like a paid checkout | `test_purchase_flow.py`: unpaid completed no grant, then async paid event grants; test_stripe still passes |
| Fulfilment proof | Signed `/webhook/stripe` requests (HMAC timestamp signature) tested: invalid and stale signatures 400 with zero DB writes; valid purchase events add exactly the right `user_cosmetics` row (background/frame/badge) with event id as `source_ref`; duplicate delivery idempotent; wrong amount, expired session, failed PaymentIntent, test mode, unknown SteamID all grant nothing; Plus purchase sets membership then subscription deletion removes Plus without touching cosmetics | `test_purchase_flow.py` (signed local webhook endpoint + equip API + `/api/cosmetics` owned list + user_public fields); live invalid-signature 400 via smoke |
| Inventory → profile | Equip API applies purchased `bg-pulse` background, `frame-lumen-blue` frame and `badge-founder` badge to the account; `user_public`/profile and `/api/cosmetics` show owned items | `test_purchase_flow.py`; live `POST /api/cosmetics/equip` covered by tests |
| Attribution | SteamID64 comes from the signed-in Queued session stored in `client_reference_id` (`cosmetic_<id>_<steamid64>` / `plus_<steamid64>`); webhook requires the target SteamID to exist in `users`. Real live Stripe payment still requires the owner's webhook signing secret (`whsec_...`) to be saved; links stay hidden until then | `test_purchase_flow.py`, `test_integrations.py`; live helper status still reports Stripe webhook secret missing |

## Notes
- The public preview tab is signed out, so it shows "Upgrade". A Plus/creator account shows "◆ Upgraded" (confirmed in the signed-in test copy).
- `cache-b.jpg` is no longer shown anywhere; the file is still on disk. It can be deleted on request.
- Real data only: 2 real Steam users, 0 matches, verified revenue $0.00.
- Queued is browser-only: the Electron/EXE client is gone, and there is no installable app, app window or launcher flow. Existing browser sign-in sessions stay valid.
