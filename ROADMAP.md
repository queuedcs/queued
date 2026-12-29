# Queued roadmap — brainstorm (no fake commitments)

## Now built
- Web app first: `queued.service` on the Linux box, Steam-only sign-in, solo queue + 1-friend Plus lobbies, friends/messages/forum, profiles/badges, NA/EU/ALL ladder, season rewards catalog.
- Play page: "Queue up" — your avatar, region, solo/duo, pointed-end slots, click friend slot → online friends popup, friends-online panel, live server state. Map veto (captains ban to the last two; the next captain picks the final map and starts T side) lives in the match room.
- Map photo library: 10 owner photos (Mirage, Inferno ×2, Nuke, Anubis, Ancient, Train, Dust II, Vertigo, Cache) optimized to web JPEGs, cycling on the home hero and selectable as profile banners.
- Profile: inline .rip headline stats (public page, no key needed), 1–5 star community reputation with tags, badge shelf, accent presets, Plus tenure tier.
- Plus: $3.99/mo, cumulative paid-month tiers preserved across lapses, creator always upgraded, header shows "Upgraded" instead of an Upgrade button for Plus accounts.

## Client / launcher decision (deferred — none right now)
No desktop client, installable app, PWA install flow, app window, or launcher downloads. Queued is browser-only until the web flow is proven with real players and a future client is explicitly scoped.
- If a client is ever revisited, it must be optional and lightweight, with the website always working standalone. Target: opens in seconds, <150 MB installed, near-zero idle CPU/RAM, fully removable.

## Match flow (FACEIT-like, original)
1. Queue up (solo, or duo with 1 accepted friend on Plus).
2. Match found → server assigns captains/map veto from the live pool → final map pick (picker starts T side) → play on the configured server → submit/confirm stats → ELO + badges update.
3. Anti-grief basics first: SteamID64 identity, access-code vouch-chain tracing (creator/staff or readied players vouch; codes live on eligible profiles), friend-only invites, report/block, cooldowns after abandoned matches (owner-configured, logged).

## Incentives (only when real)
- Weekly challenges from real confirmed matches (e.g. first win of the day, ace club) award badges/cosmetics — never invented currency.
- Season skin rewards #1–10: owner-set target values (~$20 → ~$2), real market price checked at award time, transparent skin image shown once owner adds licensed assets.
- Sponsor bonuses (e.g. ranks 11–20, challenge winners) only after signed sponsor agreements exist. No gambling-site bonuses are promised anywhere in-product until then.
- Profile customization is the retention hook: backgrounds (owner map photos), frames, badges, titles — free earnables from play, paid extras via Stripe only.

## Trust / verification
- Checkmark reserved for future ID verification (owner-reviewed, no ID data stored beyond a verified flag + audit entry).
- Diamond ◆ = paid Plus tenure tier (Silver/Gold/Platinum/Diamond/Onyx/Legacy by cumulative paid months).

## Owner inputs needed
- Map photo files + credits → `static/assets/backdrops/`, `owner/backdrops.json`
- Reward skins #4–10 + transparent images → `owner/rewards.json`, `static/assets/rewards/`
- Plus Stripe Payment Link (`STRIPE_PAYMENT_LINK_PLUS`), live game server (`set_server.py`)
- Domain for stable Steam OpenID return URLs
