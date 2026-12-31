"""SEO + social link-preview integration: Open Graph/Twitter tags, OG image, robots,
sitemap, dynamic profile meta/SSR, canonical host redirects and verification meta."""
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402

TMP = Path("/tmp/qseotest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

SID = "76561198000070001"
NAME = "SEO Tester"
now = db.now()

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,elo,peak_elo) "
        "VALUES (?,?,?,?,?,?, 'NA',1180,1180)",
        (SID, 1, "SEOTEST1", NAME, now, now),
    )
    conn.commit()


def handler(path="/", headers=None):
    h = object.__new__(app.Handler)
    h.path = path
    h.headers = headers or {"Host": "127.0.0.1:8798"}
    h.client_address = ("127.0.0.1", 12345)
    cap = {}
    h.send_bytes = lambda body, status=200, ctype="text/html", extra=None: cap.update(
        body=body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body),
        status=status, ctype=ctype, headers=extra or {},
    )
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status, headers=headers or {})
    h.send_gate = lambda status=403, wrong=False, next_path="/": cap.update(gate=status)
    h.send_redirect = lambda loc, hdrs=None, status=303: cap.update(
        redirect=loc, redirect_status=status, headers=hdrs or {}
    )
    return h, cap


# 1. Static home metadata, FAQ structured data and the simple branded share card.
home = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
for needle in (
    'property="og:title" content="Queued — CS2 Solo Queue Ranked Matchmaking and Free CS2 Skins"',
    'property="og:description" content="CS2 solo queue ranked matchmaking with verified Steam accounts, real 5v5 matches, real ELO, and free CS2 skins for top ladder players."',
    'name="twitter:title" content="Queued — CS2 Solo Queue Ranked Matchmaking and Free CS2 Skins"',
    '<title>Queued · CS2 Solo Queue Ranked Matchmaking and Free CS2 Skins</title>',
    '<meta name="keywords" content="Queued, CS2 solo queue, Counter-Strike 2 ranked matchmaking, free CS2 skins,',
    'property="og:image" content="https://www.queuedcs.com/assets/og-card-v2.jpg"',
    'name="twitter:image" content="https://www.queuedcs.com/assets/og-card-v2.jpg"',
    'property="og:image:type" content="image/jpeg"',
    'property="og:image:width" content="1200"', 'property="og:image:height" content="630"',
    'property="og:image:alt" content="Queued — solo queue ranked matchmaking system"',
    'name="twitter:image:alt" content="Queued — solo queue ranked matchmaking system"',
    'property="og:url" content="https://www.queuedcs.com/"',
    'name="twitter:card" content="summary_large_image"',
    'rel="canonical" href="https://www.queuedcs.com/"',
    'itemtype="https://schema.org/FAQPage"', "CS2 solo queue", "Queued matchmaking",
):
    assert needle in home, "index.html missing " + needle
og = ROOT / "static" / "assets" / "og-card-v2.jpg"
assert og.is_file() and 15000 < og.stat().st_size < 120000, ("og-card-v2.jpg size", og.stat().st_size)
raw = og.read_bytes()
assert raw[:2] == b"\xff\xd8" and b"JFIF" in raw[:32], "og-card-v2.jpg is not a JPEG"
assert (ROOT / "static" / "assets" / "og-card.jpg").read_bytes() == raw, "legacy og-card.jpg should alias v2"
og_script = ROOT / "tools" / "make_og_image.py"
script_text = og_script.read_text(encoding="utf-8")
assert og_script.is_file() and all(s in script_text for s in ("og-card-v2.jpg", "icon-512.png", "Solo queue ranked matchmaking system"))


def jpeg_size(data: bytes):
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return None


assert jpeg_size(raw) == (1200, 630), ("og-card-v2.jpg dimensions", jpeg_size(raw))
for name in ("index.html", "how-it-works.html", "leaderboard.html", "forum.html", "profile.html"):
    page = (ROOT / "static" / name).read_text(encoding="utf-8")
    assert 'property="og:image" content="https://www.queuedcs.com/assets/og-card-v2.jpg"' in page, name + " missing new og:image"
    assert 'name="twitter:image" content="https://www.queuedcs.com/assets/og-card-v2.jpg"' in page, name + " missing new twitter:image"
    assert 'property="og:image:alt" content="Queued — solo queue ranked matchmaking system"' in page, name + " missing og:image:alt"
    assert 'name="twitter:image:alt" content="Queued — solo queue ranked matchmaking system"' in page, name + " missing twitter:image:alt"
    assert 'property="og:image:width" content="1200"' in page and 'property="og:image:height" content="630"' in page, name + " missing image dimensions"
    assert "og-card.jpg" not in page.replace("og-card-v2.jpg", ""), name + " still references old og-card.jpg"
print("home OG/Twitter/FAQ + simple share card: ok", og.stat().st_size)

# Home stat cards: three containers (Verified players, Matches played, Ranked #1);
# the Active lobbies card is gone (the top live strip still shows the lobby count),
# and Ranked #1 is the exclusive gold champion card.
home_cards = home[home.index('id="live-counts"'):home.index('</section>', home.index('id="live-counts"'))]
assert home_cards.count('class="stat') == 3, "home should have 3 stat containers"
assert '<div class="k">Verified players</div><div class="v" data-count="verifiedPlayers">0</div>' in home_cards, "Verified players container should read the steam-verified account count"
assert "Active lobbies" not in home_cards, "Active lobbies stat card must be removed"
for needle in ('id="top-stat"', 'id="top-player"', 'id="top-sub"', 'class="top-medal"', 'class="top-tag"', "Ranked #1"):
    assert needle in home_cards, "home top-stat missing " + needle
for gone in ('id="live-strip"', "Server state:", "Online now:", "Active lobbies:"):
    assert gone not in home, "home live state strip should be removed: " + gone
assert 'data-count="lobbies"' not in home, "removed home live strip should not keep lobby counter"
home_js = (ROOT / "static" / "js" / "home.js").read_text(encoding="utf-8")
assert "topCard" in home_js and "classList.add('has-player')" in home_js and "classList.remove('has-player')" in home_js
# Home: Top players table section removed; rewards section renamed and carries the Full rankings button.
assert 'id="home-ladder"' not in home and "home-ladder" not in home_js, "old home Top players table/ladder section should be removed"
assert ">Live ladder</div>" not in home and "Top players</h2>" not in home, "old Live ladder / Top players section heading still present"
assert "<h2>Top players &amp; rewards</h2>" in home, "rewards section heading should be 'Top players & rewards'"
assert "Top 10 player rewards" not in home and "Awarded by real ladder position" not in home, "old rewards heading/pill still present"
rew_head = home[home.index("<h2>Top players &amp; rewards</h2>"):]
rew_head = rew_head[:rew_head.index("</div>", rew_head.index("</div>") + 1)]
assert '<a class="btn btn-sm btn-ghost" href="/leaderboard">Full rankings →</a>' in rew_head, "Full rankings button should replace the pill next to Top players & rewards"
assert "Q.rewardHolder(r)" in home_js and "/api/leaderboard?region=ALL" in home_js
home_css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
for needle in (
    "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.55fr);",
    "#live-counts .stat.top-stat", "#live-counts .top-medal", "#live-counts .top-tag",
    "@keyframes topRankSheen", "@keyframes topMedalGlow", "top-stat:not(.has-player) .v",
    "top-stat.has-player .v", "grid-column: 1 / -1",
):
    assert needle in home_css, "app.css missing top-rank champion card style " + needle
wm_block = home_css[home_css.index('#live-counts .stat.top-stat::after'):]
wm_block = wm_block[:wm_block.index('}')]
assert 'color: var(--gold);' in wm_block and '-webkit-text-stroke' not in wm_block, "top-rank #1 watermark should be filled gold in every theme"
print("home 3 stat cards + exclusive top-rank champion card: ok")

# Home + Play + Leaderboard Season One banner restyle is scoped to the season containers and keeps the base size metrics.
sel = ":is(#season-strip, #season-play, #season-panel)"
for needle in (
    sel + " .season-banner {", sel + " .season-banner::before", sel + " .season-banner::after",
    "@keyframes seasonDrift", "@keyframes seasonSheen", "@keyframes seasonDot",
    sel + " .season-copy::before", sel + " .season-kicker::before", sel + " .season-count",
    '[data-theme="light"] ' + sel + " .season-banner",
):
    assert needle in home_css, "app.css missing season banner style " + needle
assert ".season-banner {\n  display: flex; align-items: center; justify-content: space-between; gap: 18px; flex-wrap: wrap;\n  padding: 16px 22px; margin-bottom: 20px;" in home_css
assert "#season-play .season-banner { flex: 1; margin-bottom: 0; }" in home_css
# The home banner sits still (no sheen swipe / drift / dot pulse); Play keeps its motion.
for needle in (
    "#season-strip .season-banner::after { display: none; animation: none; }",
    "#season-strip .season-banner::before { animation: none; }",
    "#season-strip .season-kicker::before { animation: none; }",
):
    assert needle in home_css, "home season banner should sit still: missing " + needle
# Leaderboard banner matches the home look but keeps only the sheen swipe moving.
for needle in (
    "#season-panel .season-banner::before { animation: none; }",
    "#season-panel .season-kicker::before { animation: none; }",
    "#season-panel .season-banner::after { display: block; animation: seasonSheen 6.8s ease-in-out infinite; }",
):
    assert needle in home_css, "leaderboard season banner should only swipe: missing " + needle
# Home + Leaderboard "Starts" label: bigger and gold-gradient like the date below it.
label_start = home_css.index(":is(#season-strip, #season-panel) .season-clock-label {")
label_block = home_css[label_start:home_css.index("}", label_start)]
for needle in ("font-size: clamp(16px, 1.55vw, 21px)", "font-weight: 700", "letter-spacing: .12em", "line-height: 1.1"):
    assert needle in label_block, "app.css missing bigger Starts label style " + needle
for needle in (
    "@supports ((-webkit-background-clip: text) or (background-clip: text)) {\n  :is(#season-strip, #season-panel) .season-clock-label {",
    '[data-theme="light"] :is(#season-strip, #season-panel) .season-clock-label { filter: none; }',
    '[data-theme="light"] :is(#season-strip, #season-panel) .season-clock-label {\n    background-image: linear-gradient(180deg, #9a7728 0%, #7a5c17 55%, #6b4f12 100%);',
):
    assert needle in home_css, "app.css missing Starts label gold gradient style: " + needle
print("home + Play + Leaderboard Season One banner styles (home static, leaderboard swipe only) + bigger Starts label: ok")

# Home hero lead: keyword-rich phrasing with solo queue ranking, Steam sign-in,
# access code from a verified player's profile and the one-match queue code reward.
# (Brand check in tools/check.py keeps the hero brand-first: no literal "CS2" there.)
hero_lead = home[home.index('class="hero-lead"'):home.index('</p>', home.index('class="hero-lead"'))]
for needle in (
    "Invite only solo queue ranking platform.",
    "Sign in with Steam and unlock queueing",
    "access code from a verified player's profile",
    "(never share your code with strangers).",
    "Queue up one match to earn your own access code to share with friends.",
):
    assert needle in hero_lead, "home hero lead missing " + needle
assert "Invite-only solo queue ranking platform." not in hero_lead
assert "cs2" not in hero_lead.lower(), "hero lead should stay brand-first (no CS2)"
assert "<h2>Frequently Asked Questions</h2>" in home and "CS2 solo queue questions" not in home
print("home hero lead copy + FAQ title: ok")

# Nav labels: singular "Leaderboard" tab and "Players" tab (plus footer links follow).
app_js = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
for needle in (
    "['/leaderboard', 'Leaderboard']", "['/compare', 'Players']",
    '<a href="/leaderboard">Leaderboard</a>', '<a href="/compare">Players</a>',
):
    assert needle in app_js, "app.js missing updated nav/footer label " + needle
assert "['/leaderboard', 'Rankings']" not in app_js and "['/compare', 'Compare']" not in app_js
assert "['/leaderboard', 'Leaderboards']" not in app_js and ">Leaderboards</a>" not in app_js, "Leaderboards plural still in nav/footer"
print("Leaderboard + Players tab labels: ok")

# Global footer tagline uses "ranked matchmaking platform" and carries the free CS2 skins phrase.
assert "Invite only, solo queue ranked matchmaking platform. Verified Steam identities, real matches, real rewards, and free CS2 skins for top players at the end of each season.</div>" in app_js, "footer tagline missing free CS2 skins phrase"
assert "real matches, real stats." not in app_js and "Invite-only solo queue ranking platform." not in app_js, "old footer tagline still present"
footer_css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
assert ".footer-row { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px; text-align: center; }" in footer_css, "footer row should be centered"
assert ".footer-links { display: flex; flex-wrap: wrap; gap: 16px; justify-content: center; }" in footer_css, "footer links should be centered"
for needle in (
    '<a href="https://www.youtube.com/@queuedcs" target="_blank" rel="noopener noreferrer">YouTube</a>',
    '<a href="https://x.com/Queuedcs" target="_blank" rel="noopener noreferrer">X</a>',
    '<a href="https://discord.gg/Wc38gUtye" target="_blank" rel="noopener noreferrer">Discord</a>',
):
    assert needle in app_js, "footer missing social link: " + needle
for rel in ("static/index.html", "static/beta.html", "static/leaderboard.html", "static/forum.html"):
    page_html = (ROOT / rel).read_text(encoding="utf-8")
    assert '<meta name="twitter:site" content="@Queuedcs">' in page_html and '<meta name="twitter:creator" content="@Queuedcs">' in page_html, rel + " missing X / Twitter meta"
assert '<meta name="twitter:site" content="@Queuedcs">' in (ROOT / "app.py").read_text(encoding="utf-8")
account_js = (ROOT / "static" / "js" / "account.js").read_text(encoding="utf-8")
assert 'https://discord.gg/Wc38gUtye' in account_js and "Join Queued Discord" in account_js, "account page missing Discord community link"
print("footer tagline: ranked matchmaking + real rewards, centered + social links: ok")

# Friends is account-scoped: not a header tab, lives in the signed-in account dropdown
# between "Your profile" and "Account & access code".
assert "['/friends', 'Friends']" not in app_js, "Friends must not be a header nav item"
nav_items_block = app_js[app_js.index("const items = ["):app_js.index("];", app_js.index("const items = ["))]
assert "/friends" not in nav_items_block and "'Friends'" not in nav_items_block, "Friends still listed in header nav items"
dd_start = app_js.index('class="account-dropdown"')
dd_block = app_js[dd_start:app_js.index("'<a href=\"/shop\">Profile cosmetics</a>'", dd_start)]
i_profile = dd_block.index(">Your profile</a>")
i_friends = dd_block.index(">Friends &amp; messages")
i_account = dd_block.index(">Account &amp; access code</a>")
assert i_profile < i_friends < i_account, "account dropdown order must be Your profile, Friends & messages, Account & access code"
assert 'id="q-friends-badge"' in dd_block, "friends attention badge should stay in the account dropdown"
print("Friends moved from header nav into account dropdown: ok")

# Home copy edits: community-first How it works heading styled to fit,
# and card kickers without number prefixes.
assert "Solo first. Community always." not in home
assert '<div class="eyebrow">How it works</div><h2 class="how-title">Community First. Trust, Honesty, Clarity</h2>' in home
assert "No 5-stacks required" not in home
assert '<div class="eyebrow">STEAM VERIFIED • GIFTED ACCESS • EARN SKINS</div>' in home
assert "STEAM VERIFICATION • ACCESS CODE NEEDED" not in home
assert "SOLO QUEUE RANKED • REWARDS" not in home
assert "SOLO QUEUE RANKED • FREE SKINS" not in home
assert "Invite-only · Verified Steam · Solo queue" not in home
for label in ("SOLO", "VOUCH CHAIN", "PROFILE", "VERIFIED", "5V5", "DATA"):
    assert '<div class="num">' + label + '</div>' in home, "home card kicker missing " + label
for bad in ("01 / ", "02 / ", "03 / "):
    assert bad not in home, "home card titles should not have number prefixes: " + bad
assert ".section-head .how-title { font-size: clamp(23px, 2.6vw, 34px);" in home_css
print("home heading copy + unnumbered container titles: ok")

# Home sections audit (only How it works, CS2 solo queue, Membership and FAQ):
# copy must match the live product rules and the audited How It Works guide.
how_solo = home[home.index('<div class="eyebrow">How it works</div>'):home.index('<div class="eyebrow">Season rewards</div>')]
for needle in (
    "one unified ladder with NA, EU and Asia.",
    "enter an access code from the creator, staff, or a verified player",
    "Server-reported match stats",
    "seasonal skin rewards for the top 10 of the leaderboard",
    "Every account signs in through Steam. Queue will only open after a Queued verified player grants them their access code for matchmaking.",
    "Ten players in the same region form a match",
    "locks to your best-ping region (NA, EU or Asia) and ELO",
    "lowest average ping from recent player measurements",
    "The game server confirms results and stats",
    "ten map pool until two remain",
    "starts on the T side",
):
    assert needle in how_solo, "home How it works / CS2 solo queue missing verified rule: " + needle
for old in (
    "Full match stats",
    "leaderboard views",
    "seasonal skin rewards for the top 10 of the ladder",
    "top 10 of the ladder",
    "Every account signs in through Steam OpenID",
    "Ten solo players in the same region",
    "accept within 30 seconds",
    "picks the lowest average ping DatHost location for each match",
    "Queued supports NA, EU and Asia queue regions with one account and ELO",
):
    assert old not in how_solo, "home How it works / CS2 solo queue still has outdated copy: " + old

membership = home[home.index('<div class="eyebrow">Membership</div>'):home.index('<div class="eyebrow">FAQ</div>')]
for needle in (
    "top-10 seasonal skin rewards",
    "invite-friend slot in your lobby with lobby voice",
    "paid-tenure tier badge on your profile and the ladder",
    "5v5 matchmaking is being finalized",
    "a paid subscription for Duo queue is live if you want to queue with a friend",
    "billing runs through Stripe and we never see or store your card details",
):
    assert needle in membership, "home Membership missing verified copy: " + needle
for old in (
    "full match stats",
    "seasonal rewards, and .rip stat links",
    "Duo queue is temporarily disabled",
    "Duo queue is currently paused",
    "accepted-friend slot",
    "When Plus is on sale",
    "Paid through Stripe; we never see or store your card details.",
):
    assert old not in membership, "home Membership still has outdated copy: " + old

faq_sec = home[home.index('<div class="eyebrow">FAQ</div>'):home.index('</section>', home.index('<div class="eyebrow">FAQ</div>'))]
assert faq_sec.count('itemprop="mainEntity"') == 6, "home FAQ should keep 6 schema questions"
for needle in (
    "ranked matchmaking platform",
    "stats and ELO confirmed by game servers",
    "locks your queue region to your best-ping region (NA, EU or Asia)",
    "that region (all within 1,000 ELO of one another) are queued",
    "everyone has 30 seconds to accept",
    "ten-map pool until two maps remain",
    "starts T side",
    "adds an invite-friend slot in your lobby with lobby voice, duo queue and a paid-tenure tier badge",
    "billing runs through Stripe and Queued never sees or stores your card details",
    'three queue regions <strong class="faq-region-hi">(NA, EU and Asia)</strong> and locks you to your best-ping region',
    "The map pool is Mirage, Inferno, Nuke, Ancient, Anubis, Dust II, Train, Overpass, Cache and Cobblestone",
    "ELO never drops below 100",
    "draws are 0 ELO",
    "everyone starts at 3,500 ELO (Level 3)",
    "from Level 1 at 1,000 to Level 8 at 8,000",
    "Matchmaking pairs players within 1,000 ELO of one another",
    "8 levels from 1,000 Level 1 to 8,000 Level 8, one per 1,000 ELO",
    "8 levels · every 1,000 ELO",
    "Matched within 1,000 ELO",
    "Queued as duo",
    "ELO floor 100",
    "kernel client or separate anti-cheat",
    "Steam, Counter-Strike 2 and a browser",
):
    assert needle in faq_sec, "home FAQ missing verified copy: " + needle
for old in (
    "that region — all within 1,000 ELO of one another — are queued",
    "within 3,000 ELO",
    "15 tiers",
    "15,000",
    "Supreme",
    "three queue regions — NA, EU and Asia — and locks you to your best-ping region",
    "duo queue is currently paused",
    "same ELO · paused",
    "pick NA, EU or Asia as your queue region",
    "Optional Queued Plus is available through Stripe",
    "Card details are handled by Stripe and never stored by Queued.",
    "no EXE, installer or separate client",
    "The solo map pool includes",
):
    assert old not in faq_sec, "home FAQ still has outdated copy: " + old
assert faq_sec.count('title="Level ') == 8, "home ELO chart should keep all 8 levels"
print("home sections audit (How it works, CS2 solo queue, Membership, FAQ): ok")

# 2. Public content pages have their own metadata; app pages are noindex.
hiw = (ROOT / "static" / "how-it-works.html").read_text(encoding="utf-8")
assert 'rel="canonical" href="https://www.queuedcs.com/how-it-works"' in hiw
assert 'property="og:image" content="https://www.queuedcs.com/assets/og-card-v2.jpg"' in hiw
assert "CS2 solo queue" in hiw and "FAQPage" in hiw
# How it works content audit: ping-locked region (not manual pick first), real server
# confirmation, team balance, veto and the 1,000 ELO window match the live code.
for needle in (
    "locks your queue region to the best-ping region",
    "ten solo players in that region",
    "within 1,000 ELO of one another",
    "snake draft",
    "at least half the match must have samples",
    "not screenshots",
    "only update after the server confirms them",
    "Solo and duo queue are both live",
    "matchmaking places the pair together on the same team",
    "ELO never drops below 100",
    "Everyone starts at 3,500 ELO (Level 3)",
    "everyone starts at 3,500 ELO (Level 3)",
):
    assert needle in hiw, "how-it-works missing verified rule: " + needle
for bad_start in ("everyone starts at 1,000", "You start at 1,000", "everyone starts at 1,000 ELO"):
    assert bad_start not in hiw and bad_start not in (ROOT / "static" / "index.html").read_text(encoding="utf-8"), "old 1,000 starting ELO copy still present: " + bad_start
for bad in ("01 / ", "02 / ", "03 / ", "04 / ", "05 / ", "06 / "):
    assert bad not in hiw, "how-it-works card titles should not have number prefixes: " + bad
for old in (
    "duo queue is currently paused",
    "Duo queue · Paused",
    "Pick NA, EU or Asia as your queue region and click Queue up",
    "Players choose NA, EU or Asia as their queue region.",
    "Results and player stats are accepted from the game server, not from screenshots.",
    "returns players to the queue",
):
    assert old not in hiw, "how-it-works still has outdated/confusing copy: " + old
# CS2 matchmaking FAQ has visual blocks inside the schema FAQ cards.
faq_html = hiw[hiw.index("CS2 matchmaking FAQ"):hiw.index("</main>")]
assert faq_html.count('itemprop="mainEntity"') == 6, "FAQ should keep 6 schema questions"
for needle in ("faq-quick-grid", "faq-regions", "elo-chart", "faq-voice-flow", "faq-status-row"):
    assert needle in faq_html, "FAQ missing visual block: " + needle
assert faq_html.count('title="Level ') == 8 and "Matched within 1,000 ELO" in faq_html and "ELO floor 100" in faq_html
assert "within 3,000 ELO" not in faq_html and "15,000" not in faq_html and "Tier 9 ·" not in faq_html
assert "Dallas" in faq_html and "Frankfurt" in faq_html and "Singapore" in faq_html
assert "All 10 players can talk" in faq_html and "Teammates only — enemies can't connect" in faq_html
assert "Solo 5v5 · Active" in faq_html and "Duo queue · Active" in faq_html and "Browser-only" in faq_html
for needle in (".faq-item {", ".faq-quick-grid {", ".faq-regions {", ".faq-status.on i {", ".faq-voice-flow {", "@media (max-width: 640px) { .faq-regions { grid-template-columns: 1fr; }"):
    assert needle in home_css, "app.css missing how-it-works FAQ visual style " + needle
lb = (ROOT / "static" / "leaderboard.html").read_text(encoding="utf-8")
assert 'rel="canonical" href="https://www.queuedcs.com/leaderboard"' in lb and "CS2 Leaderboard" in lb
assert ">Leaderboard</h1>" in lb and "CS2 Rankings" not in lb
lb_js = (ROOT / "static" / "js" / "leaderboard.js").read_text(encoding="utf-8")
assert "hype: 'Get ready to play'" in lb_js and "first climb" not in lb_js
fo = (ROOT / "static" / "forum.html").read_text(encoding="utf-8")
assert 'rel="canonical" href="https://www.queuedcs.com/forum"' in fo and 'name="robots" content="index,follow"' in fo
assert "#forum-auth .empty { margin-bottom: 20px; }" in home_css, "signed-out forum auth box needs space before Discussions"
for name in ("signin.html", "lobby.html", "match.html", "account.html", "friends.html", "support.html", "shop.html", "upgrade.html", "compare.html"):
    html = (ROOT / "static" / name).read_text(encoding="utf-8")
    assert 'name="robots" content="noindex,nofollow"' in html, name + " should be noindex"
print("content page metadata + app noindex: ok")

# Free CS2 skin SEO: keywords on every page, public descriptions and visible copy carry the phrases.
SKIN_KWS = ("free CS2 skins", "free Counter-Strike 2 skins", "free Counter-Strike skins",
            "free counterstrike skins", "free skins", "CS2 skin rewards", "Counter-Strike 2 skins")
for page_path in sorted((ROOT / "static").glob("*.html")):
    page_text = page_path.read_text(encoding="utf-8")
    head = page_text.split("</head>", 1)[0]
    kw_match = re.search(r'<meta name="keywords" content="([^"]*)">', head)
    assert kw_match, page_path.name + " missing meta keywords"
    for kw in SKIN_KWS:
        assert kw in kw_match.group(1), page_path.name + " keywords missing " + kw
for name in ("index.html", "how-it-works.html", "leaderboard.html", "forum.html", "profile.html"):
    page_text = (ROOT / "static" / name).read_text(encoding="utf-8")
    desc_match = re.search(r'<meta name="description" content="([^"]*)">', page_text)
    assert desc_match and "free CS2 skins" in desc_match.group(1), name + " description missing free CS2 skins"
    assert 'rel="canonical" href="https://www.queuedcs.com/' in page_text
assert "At season end, the top 10 ladder players earn free CS2 skins as seasonal Counter-Strike 2 skin rewards." in home
assert "The top 10 ladder players earn free CS2 skins as seasonal Counter-Strike 2 skin rewards." in hiw
assert "Grind Matchmaking to climb the ELO ladder across NA, EU and Asia. Top 10 players at the end of each season receive free skin rewards!" in lb
assert "Climb the CS2 ranked ELO ladder across NA, EU and Asia." not in lb
assert "Talk free CS2 skins, Counter-Strike 2 skin rewards and everything else with the community." not in fo
print("free CS2 skins SEO copy + keywords across pages: ok")

# Front-end content audit (final copy pass).
assert "Frames and backgrounds change how your profile looks" not in (ROOT / "static" / "shop.html").read_text(encoding="utf-8")
# Shop: two gold/yellow background cosmetics + centered cosmetic cards.
db_src = (ROOT / "db.py").read_text(encoding="utf-8")
for needle in ('"bg-gilded", "Gilded Grid", "background"', '"bg-amber", "Amber Forge", "background"',
               '"bg-pulse", "Pulse Grid", "background", "free", 0',
               '"bg-nebula", "Nebula Drift", "background", "paid", 99',
               '"bg-gold-pulse", "Gold Pulse", "background", "free", 0'):
    assert needle in db_src, "db.py missing background cosmetic " + needle
shop_css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
for needle in (".bg-gilded {", ".bg-amber {", ".bg-nebula {", ".bg-gold-pulse {",
               "@keyframes bgNebulaDrift", "@keyframes bgGoldPulse",
               ".bg-nebula, .bg-gold-pulse { animation: none; }",
               "linear-gradient(rgba(213, 179, 108, .38) 1px, transparent 1px) 0 0 / 32px 32px",
               ".cos-body { padding: 16px 14px; display: flex; flex-direction: column; align-items: center; text-align: center; }"):
    assert needle in shop_css, "app.css missing shop/background style " + needle
assert ".bg-neon" not in shop_css and "bgNeonBreathe" not in shop_css and '"Neon Horizon"' not in db_src
profile_src = (ROOT / "static" / "js" / "profile.js").read_text(encoding="utf-8")
assert "'bg-nebula', 'bg-gold-pulse'" in profile_src, "profile.js background whitelist missing backgrounds"
assert "'bg-gilded', 'bg-amber'" in profile_src, "profile.js background whitelist missing gold backgrounds"
assert "Creator and staff only" not in profile_src, "upload copy must not restrict backgrounds to staff"
assert "Upload your own background" in profile_src and 'id="bg-file"' in profile_src
app_src_bg = (ROOT / "app.py").read_text(encoding="utf-8")
assert "Background uploads are limited to the creator and staff" not in app_src_bg
assert "grant_free_backgrounds(conn, steamid)" in app_src_bg
shop_links = json.loads((ROOT / "owner" / "cosmetic_links.json").read_text(encoding="utf-8"))
shop_prices = json.loads((ROOT / "owner" / "cosmetic_prices.json").read_text(encoding="utf-8"))
assert shop_links.get("bg-nebula", "").startswith("https://buy.stripe.com/")
assert shop_prices.get("bg-nebula", "").startswith("price_")
for free_bg in ("bg-pulse", "bg-gold-pulse"):
    assert free_bg not in shop_links and free_bg not in shop_prices, "free background still has purchase config: " + free_bg
print("free backgrounds + paid Nebula Drift only: catalog + links + prices: ok")
forum_html = (ROOT / "static" / "forum.html").read_text(encoding="utf-8")
assert "Discuss queue system, matchmaking, ranked ladder, map veto system and Queued future ideas." in forum_html
assert ">Discuss queue system, matchmaking, ranked ladder, map veto system and Queued future ideas.</p>" in forum_html
assert "Discuss CS2 solo queue matchmaking, ranked ladder climbs, map veto strategy" not in forum_html
compare_html = (ROOT / "static" / "compare.html").read_text(encoding="utf-8")
assert 'id="player-count-pill"' not in compare_html and 'id="player-count"' not in compare_html, "account count pills should be removed from Players"
assert 'id="player-count-pill"' not in (ROOT / "static" / "js" / "compare.js").read_text(encoding="utf-8")
assert 'id="player-count"' not in (ROOT / "static" / "js" / "compare.js").read_text(encoding="utf-8")
assert "Search all players" in compare_html and ">All players</h2>" not in compare_html and "Search player database" not in compare_html
lobby_html_audit = (ROOT / "static" / "lobby.html").read_text(encoding="utf-8")
assert "No download or EXE — opens in its own window in any browser.</p>" in lobby_html_audit
assert "access-code gate" not in lobby_html_audit
assert 'id="server-addr"' not in lobby_html_audit and "<span>Game server</span>" not in lobby_html_audit
lobby_js_audit = (ROOT / "static" / "js" / "lobby.js").read_text(encoding="utf-8")
assert "Closed by host" in lobby_js_audit and "Closed by owner" not in lobby_js_audit
assert "Duo queue paused" not in lobby_js_audit and "Waiting for friend" in lobby_js_audit
assert "server-addr" not in lobby_js_audit and "DatHost cloud (NA/EU/ASIA)" not in lobby_js_audit
assert "access-code gate" not in lobby_js_audit
assert "CS2 rankings use confirmed Queued matches only" not in lb
assert "Top 10 overall on the unified ladder hold these rewards" not in lb_js
assert "ELO starts at " in lb_js and "; if duo queued you receive +" in lb_js
assert ". Queued matches players within " in lb_js and " ELO.</p>" in lb_js
assert "Players start at " not in lb_js and "players who queue with a duo receive +" not in lb_js
assert "1,000 → 8,000</span>" in lb_js and "1,000 → 8,000 · every 1,000 ELO" not in lb_js
assert "Rank badges glow from Tier 8" not in lb_js and "Win or loss streaks of" not in lb_js
assert ".scene-bar { display: flex; align-items: center; justify-content: center;" in home_css
assert ".lobby-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: center;" in home_css
assert "<h2>Queued matchmaking</h2>" in home and "CS2 matchmaking with real server results" not in home
assert '<span class="season-awards-text">Season awards are gifted at end of season</span>' in home
assert "Season awards are gifted at end of season.</span>" not in home
assert "season-awards-icon" in home and ".season-awards-note { display: flex; align-items: center; justify-content: center;" in home_css
assert "Season One · awards are gifted at end of season." not in home
lb_js_rewards = (ROOT / "static" / "js" / "leaderboard.js").read_text(encoding="utf-8")
assert '<div class="panel-head panel-head-rewards"><h3>Season rank rewards</h3>' in lb_js_rewards
assert '<div class="season-awards-note"><span class="season-awards-icon" aria-hidden="true">' in lb_js_rewards
assert '<span class="season-awards-text">Season awards are gifted at end of season</span></div>' in lb_js_rewards
assert "Season awards are gifted at end of season.</span>" not in lb_js_rewards
assert "' · Top 10</span></div>'" in lb_js_rewards
assert "panel-title-sub" not in lb_js_rewards and "panel-title-sub" not in home_css
assert ".panel-head-rewards { display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 12px; }" in home_css
assert ".panel-head-rewards h3 { margin: 0; justify-self: start; }" in home_css
assert ".panel-head-rewards .season-awards-note { margin: 0; }" in home_css
assert "awarded at season end by ladder position" not in home and "No skin is shown as owned" not in home
assert 'class="btn btn-sm ping-test-btn" id="ping-test"' in lobby_html_audit
assert ".ping-test-btn { display: block; margin: 8px auto 0; }" in home_css
# Home CS2 solo queue cards: compact visuals under the VERIFIED + DATA text (fit inside the existing row height).
assert '<div class="card card-visual"><div class="num">VERIFIED</div>' in home
assert '<div class="card card-visual"><div class="num">DATA</div>' in home
assert 'class="card-figure steam-figure" aria-hidden="true"' in home and '/assets/steam.svg' in home
assert 'class="card-figure data-figure" aria-hidden="true"' in home and 'class="df-radar"' in home and 'class="df-elo"' in home and '+35 ELO' in home
assert home.count('class="card card-visual"') == 2, "only VERIFIED and DATA cards get the compact figures"
assert '.card-figure { margin-top: auto; padding-top: 9px; }' in home_css
assert '.sf-steam {' in home_css and '.sf-chain {' in home_css and '.df-radar {' in home_css and '.df-stat u {' in home_css
# Signed-in Membership cards: status pills centered; "Signed in as ..." also nudged down.
assert "free.classList.add('home-cta-centered', 'home-cta-lowered', 'home-cta-user')" in home_js
assert "plus.classList.add('home-cta-centered')" in home_js
assert home_js.count("plus.classList.add('home-cta-centered')") == 2
assert "plus.classList.add('home-cta-centered', 'home-cta-member');" in home_js
assert "#free-cta.home-cta-user .pill, #plus-cta.home-cta-member .pill { max-width: 100%; padding: 9px 16px; font-size: 15px; line-height: 1.1; letter-spacing: .1em; }" in home_css
assert '<div id="free-cta" class="home-cta-centered home-cta-lowered"><a class="btn btn-ghost" href="/signin?next=/lobby">Sign in with Steam</a></div>' in home
assert ".home-cta-centered { display: flex; justify-content: center; text-align: center; }" in home_css
assert ".home-cta-lowered { padding-top: 10px; }" in home_css
assert "#free-cta.home-cta-user { padding-top: 26px; }" in home_css
assert ".home-access-wrap { width: fit-content; max-width: 100%; margin-left: 0; margin-right: auto; }" in home_css
assert "invite.classList.add('home-invite-preview');" in home_js and "invite.classList.remove('home-invite-preview');" in home_js
assert "@media (min-width: 501px) { #home-invite.home-invite-preview { min-height: 116.6px; } }" in home_css
assert "#live-counts { position: relative; top: -15px; margin-top: 26px;" in home_css
assert ".home-signed-in #live-counts { top: -5px; }" in home_css
assert ".home-signed-in .hero { padding-bottom: 32px; }" in home_css
assert "document.body.classList.toggle('home-queue-locked', !s.user.canMatchmake);" in home_js
assert ".home-queue-locked #live-counts { top: -15px; }" in home_css
assert ".home-queue-locked .hero { padding-bottom: 37px; }" in home_css
assert ".home-access-notice { display: flex; flex-direction: column; align-items: center; justify-content: center;" in home_css
assert "@media (min-width: 501px) { .home-access-notice { min-height: 116.6px; } }" in home_css
assert ".home-access-copy a { color: var(--accent); font-weight: 600; text-decoration: underline; text-underline-offset: 2px; white-space: nowrap; }" in home_css
assert ".home-access-head { display: inline-flex; align-items: center; justify-content: center; gap: 8px; }" in home_css
assert ".home-lock-badge { flex: none; display: inline-grid; place-items: center; width: 28px; height: 28px;" in home_css
assert "document.body.classList.add('home-signed-in');" in home_js
assert "@media (min-width: 961px) { .hero-grid .hero-slides { margin-left: -38px; width: calc(100% + 38px); } }" in home_css
assert "min-height:475px;" in home_css and ".hero-slides { min-height: 335px; }" in home_css
assert "#home-invite.home-invite-preview .access-preview { top: 22px; }" in home_css
assert "#home-invite.home-invite-preview .access-preview .tiny { max-width: 100%; font-size: 16px; }" in home_css
assert "#home-invite.home-invite-preview .access-preview .access-voucher-note { max-width: 100%; font-size: 24px; }" in home_css
assert ".access-box-label { font-family: var(--font-display); font-size: 14px; font-weight: 700;" in home_css
# Mobile / thin header: logo left, menu button right, actions on their own evenly spread row.
assert ".nav-toggle { margin-left: auto; }" in home_css
assert ".nav-actions { order: 3; width: 100%; justify-content: flex-end; flex-wrap: nowrap; gap: 8px; }" in home_css
assert "@media (max-width: 460px) {\n  .nav-actions { justify-content: space-between; }" in home_css
assert ".nav-actions .account-menu { flex: 0 1 auto; min-width: 0; }" in home_css
assert "@media (max-width: 380px) {" in home_css and ".nav-actions .btn-steam { padding: 6px 9px; gap: 6px; font-size: 12px; }" in home_css
assert "@media (max-width: 300px) {" in home_css and ".nav-actions .btn-steam { padding: 5px 7px; gap: 5px; font-size: 11px; }" in home_css
# Masked access codes: eye toggle + copy; raw code never rendered in the page markup.
assert ".code-reveal { position: relative; display: inline-flex; align-items: center; }" in home_css
assert ".code-eye[aria-pressed=\"true\"] .eye-closed { display: block; }" in home_css
assert "@media (max-width: 480px) { .home-access-box { gap: 8px; } .home-access-box .btn { flex: 1 0 100%; } }" in home_css
# "What is Queued?" FAQ: approved human copy (no hyphens or dashes), no origin tiles.
origin_p1 = "Queued is a CS2 solo queue ranked matchmaking platform that runs on invite access codes. Players sign in with Steam, unlock queueing with a verified players access code, and play ranked 5v5 matches with stats and ELO confirmed by game servers."
origin_p2 = "Queued is a small group project. We are people who care about the game and the community around it. Queuedcs is creating better experiences for players: matches that feel fair, honest transparency, a place to connect with similar players, gain rewards grinding and gaining ELO."
assert origin_p1 in home and origin_p2 in home
assert "-" not in origin_p1 and "-" not in origin_p2
assert "faq-origin" not in home and "faq-origin" not in home_css
assert "Paid out of pocket" not in home and "Better matches and real connections" not in home
# Big blue answer lead-ins: YES! on the free FAQ, highlighted regions in the regions answer.
assert '<strong class="faq-yes">YES!</strong> Solo queue, the ranking ladder, match stats and profiles are free.' in home
assert '<strong class="faq-region-hi">(NA, EU and Asia)</strong>' in home
assert ".faq-no, .faq-yes, .faq-region-hi { font-family: var(--font-display); font-weight: 700; font-size: 28px;" in home_css
print("front-end content audit (shop/forum/players/leaderboard/lobby): ok")

# 3. robots.txt and sitemap.xml (including real user profiles only).
app.BASE = "https://www.queuedcs.com"
h, cap = handler("/robots.txt")
h.do_GET()
assert cap["status"] == 200 and "text/plain" in cap["ctype"]
assert "Sitemap: https://www.queuedcs.com/sitemap.xml" in cap["body"]
assert "Disallow: /lobby" in cap["body"] and "Disallow: /match/" in cap["body"]
assert "Disallow: /api/" in cap["body"]
h, cap = handler("/sitemap.xml")
h.do_GET()
assert cap["status"] == 200 and "xml" in cap["ctype"]
root = ET.fromstring(cap["body"])
ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
locs = [e.text for e in root.findall("s:url/s:loc", ns)]
assert "https://www.queuedcs.com/" in locs and "https://www.queuedcs.com/how-it-works" in locs
assert "https://www.queuedcs.com/leaderboard" in locs and "https://www.queuedcs.com/forum" in locs
assert "https://www.queuedcs.com/u/" + SID in locs
print("robots + sitemap: ok", len(locs), "urls")

# 4. Dynamic /u/<id>: real profile meta + SSR; unknown profile 404 + noindex.
h, cap = handler("/u/" + SID)
h.do_GET()
assert cap["status"] == 200 and "text/html" in cap["ctype"]
body = cap["body"]
assert f"<title>{NAME} ·" in body and "ELO" in body
assert f'property="og:title" content="{NAME} ·' in body
assert f'rel="canonical" href="https://www.queuedcs.com/u/{SID}"' in body
assert f"<h1" in body and NAME in body.split('id="profile-root"', 1)[1].split("</main>", 1)[0]
assert body.count('property="og:title"') == 1, "duplicate OG tags after injection"
assert body.count('property="og:image"') == 1, "duplicate og:image after injection"
assert 'property="og:image" content="https://www.queuedcs.com/assets/og-card-v2.jpg"' in body
assert 'property="og:image:alt" content="Queued — solo queue ranked matchmaking system"' in body
assert 'name="twitter:image:alt" content="Queued — solo queue ranked matchmaking system"' in body
assert "Solo queue ranked matchmaking system." in body
assert '<meta name="keywords" content="' in body and "free CS2 skins" in body
assert "Top 10 ladder players earn free CS2 skins as seasonal Counter-Strike 2 skin rewards." in body
assert body.count('name="keywords"') == 1, "dynamic profile meta should replace static keywords"
h, cap = handler("/u/no-such-player")
h.do_GET()
assert cap["status"] == 404 and "noindex" in cap["body"] and "Profile not found" in cap["body"]
print("dynamic profile meta + SSR: ok")

# 5. Canonical host redirect: apex -> www and http -> https with 301.
h, cap = handler("/leaderboard?x=1", {"Host": "queuedcs.com", "CF-Visitor": '{"scheme":"https"}'})
assert h.maybe_canonical_redirect() is True
assert cap["redirect"] == "https://www.queuedcs.com/leaderboard?x=1" and cap["redirect_status"] == 301
h, cap = handler("/leaderboard", {"Host": "www.queuedcs.com", "CF-Visitor": '{"scheme":"http"}'})
assert h.maybe_canonical_redirect() is True
assert cap["redirect"] == "https://www.queuedcs.com/leaderboard" and cap["redirect_status"] == 301
h, cap = handler("/leaderboard", {"Host": "www.queuedcs.com", "CF-Visitor": '{"scheme":"https"}'})
assert h.maybe_canonical_redirect() is False and "redirect" not in cap
h, cap = handler("/leaderboard", {"Host": "127.0.0.1:8798"})
assert h.maybe_canonical_redirect() is False
print("canonical redirects: ok")

# 6. Optional Google/Bing verification meta is injected into served HTML.
saved_g = config.CFG.get("GOOGLE_SITE_VERIFICATION")
try:
    config.CFG["GOOGLE_SITE_VERIFICATION"] = "google-token-123"
    h, cap = handler("/")
    h.send_html("index.html")
    assert '<meta name="google-site-verification" content="google-token-123">' in cap["body"]
finally:
    if saved_g is None:
        config.CFG.pop("GOOGLE_SITE_VERIFICATION", None)
    else:
        config.CFG["GOOGLE_SITE_VERIFICATION"] = saved_g
print("verification meta injection: ok")

# 7. Optional private site gate still protects app routes when set.
saved_key = config.CFG.get("PRIVATE_ACCESS_KEY")
try:
    config.CFG["PRIVATE_ACCESS_KEY"] = "seo-test-key"
    h, cap = handler("/lobby")
    h.do_GET()
    assert cap.get("gate") == 403, cap
finally:
    if saved_key is None:
        config.CFG.pop("PRIVATE_ACCESS_KEY", None)
    else:
        config.CFG["PRIVATE_ACCESS_KEY"] = saved_key

# 8. Creator frame: smoke effect removed, clean gold trim only.
all_css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
for needle in (
    "/* Creator frame: clean gold trim only (no smoke effect). */",
    ".frame-creator-smoke {\n  border-color: rgba(211, 188, 134, .82);",
    ".avatar-box.frame-creator-smoke { border-color: rgba(211, 188, 134, .82); }",
):
    assert needle in all_css, "creator frame clean gold trim missing " + needle
for gone in (
    ".frame-creator-smoke::before", ".frame-creator-smoke::after",
    "creatorSmokeRise", "creatorSmokeWisp", "creatorSmokeRing", "--smoke-rgb",
    ".profile-head.creator .avatar-box.frame-creator-smoke",
):
    assert gone not in all_css, "creator frame smoke effect still present: " + gone
print("creator frame: smoke removed, clean gold trim: ok")

# 9. Final badge edits: star icons, free Founder, no No Badge, Lone Wolf rename, paid Elo Eater.
db_py = (ROOT / "db.py").read_text(encoding="utf-8")
for needle in (
    '"badge-first", "First Blood", "badge", "free"',
    '"badge-veteran", "Lone Wolf", "badge", "free"',
    '"badge-elo-eater", "Elo Eater", "badge", "paid", 199',
    '"badge-founder", "Founder", "badge", "free", 0',
    "badge TEXT NOT NULL DEFAULT 'badge-first'",
):
    assert needle in db_py, "badge catalog missing " + needle
for gone in (
    '"badge-none", "No Badge"', '"badge-solo", "Lone Wolf"',
    '"badge-veteran", "25 Matches"', '"badge-founder", "Founder", "badge", "paid"',
):
    assert gone not in db_py, "retired badge catalog row still present: " + gone
app_js_b = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
assert "diamond: '★'" in app_js_b and "|| '★'" in app_js_b and "diamond: '◆'" not in app_js_b
assert "u[\"badgeName\"]" in (ROOT / "app.py").read_text(encoding="utf-8")
profile_b = (ROOT / "static" / "js" / "profile.js").read_text(encoding="utf-8")
for needle in ("badgeName", "badge-chip ' + Q.esc(p.badge)", "badge-star", "★"):
    assert needle in profile_b, "profile badge rendering missing " + needle
shop_b = (ROOT / "static" / "js" / "shop.js").read_text(encoding="utf-8")
for needle in ("badge-chip ' + Q.esc(c.id)", "badge-star", "★"):
    assert needle in shop_b, "shop badge preview missing " + needle
for needle in (
    ".badge-chip .badge-star {", ".badge-chip.badge-elo-eater {",
    ".badge-chip.badge-elo-eater::after {", "@keyframes eloEaterSwipe",
    ".badge-chip.badge-elo-eater::after { animation: none; display: none; }",
):
    assert needle in all_css, "badge CSS missing " + needle
badge_links = json.loads((ROOT / "owner" / "cosmetic_links.json").read_text(encoding="utf-8"))
badge_prices = json.loads((ROOT / "owner" / "cosmetic_prices.json").read_text(encoding="utf-8"))
assert badge_links.get("badge-elo-eater") == "https://buy.stripe.com/8x2fZi6Cy47cfM22GqeAg02"
assert badge_prices.get("badge-elo-eater") == "price_1UrfcTJBiMK05ItdcDYchgYT"
assert "badge-founder" not in badge_links and "badge-founder" not in badge_prices
print("badges final catalog: ★ icons, free Founder, No Badge/old Lone Wolf removed, Lone Wolf rename, paid gold Elo Eater: ok")

# 10. Profile page edits: vouch panel centered + code row unwrapped, .rip header button, Steam inventory head link.
profile_js = (ROOT / "static" / "js" / "profile.js").read_text(encoding="utf-8")
for needle in (
    "Share this access code with someone you trust. They enter it on the Play page to unlock matchmaking.",
    'class="panel vouch-panel"', 'class="vouch-copy tiny muted"',
    'class="access-voucher-note vouch-voucher">You are recorded as their voucher.</strong>',
    'class="vouch-code-row">\' + sc.html + Q.copyCodeButton(sc.id)',
    "Open .rip profile ↗", 'class="panel rip-panel"', 'class="btn btn-sm btn-ghost rip-open-btn"',
    'class="panel-head inv-head"><h3>Steam inventory</h3>',
    'class="inv-head-link" id="steam-inv-link"', "Steam inventory ↗",
    "CS2 item(s) · Steam inventory ↗", "function setInventoryHead(count, linkUrl)",
    "setInventoryHead(d.count || 0, d.link)",
):
    assert needle in profile_js, "profile.js missing final profile edit " + needle
for gone in (
    "unlock queueing, and you are recorded as their voucher.",
    "Public CS2 stats aggregated by csst.at.", "steamcommunity.rip",
    ">CS2 items</span>", '<div class="invite-box">\' + sc.html',
):
    assert gone not in profile_js, "profile.js still has removed copy/container: " + gone
pub_start = profile_js.index("if (src === 'csst.at')")
pub_end = profile_js.index("html += '<div class=\"rip-source\">", pub_start)
pub_branch = profile_js[pub_start:pub_end]
for needle in ("cleanTitle(obj.title)", "rip-public-title", "rip-public-shot", "/api/rip/image/", "encodeURIComponent(steamid64)"):
    assert needle in pub_branch, "public .rip branch missing " + needle
for gone in ("obj.summary", "rip-source", "obj.image", "Q.esc(src)"):
    assert gone not in pub_branch, "public .rip branch still renders removed/old markup: " + gone
app_src = (ROOT / "app.py").read_text(encoding="utf-8")
for needle in (
    'if path.startswith("/api/rip/image/")', "def rip_og_image(self, conn, steamid64: str):",
    'parsed.netloc != "csst.at"', 'not parsed.path.startswith("/og/")',
):
    assert needle in app_src, "app.py missing .rip image proxy " + needle
for needle in (
    ".vouch-panel .vouch-copy {", ".vouch-panel .vouch-voucher {", ".vouch-code-row {",
    ".rip-open-btn {", ".rip-public-title {", ".rip-public-shot {", ".rip-public-shot[hidden] {",
    ".inv-head { flex-wrap: wrap; row-gap: 8px; }", ".inv-head-link {",
):
    assert needle in all_css, "app.css missing profile edit style " + needle
print("profile edits: centered vouch panel, unwrapped code row, .rip header + clean preview, inventory head link: ok")

# 11. Final page edits: profile stat headers, Play Friends List title, Support upload row.
for needle in (
    '<div class="panel-head"><h3>Overall stats</h3></div>',
    '<div class="panel-head"><h3>ELO &amp; radar</h3></div>',
):
    assert needle in profile_js, "profile.js missing final stats header " + needle
for gone in ("Overall record", "Rank #", "Solo + duo-queued", "Ranked matches"):
    assert gone not in profile_js, "profile.js still has removed stats copy " + gone
lobby_html = (ROOT / "static" / "lobby.html").read_text(encoding="utf-8")
for needle in (
    'class="players-directory-head play-friends-head"',
    'class="players-directory-title">Friends List</h3>',
):
    assert needle in lobby_html, "lobby.html missing final Friends List title markup " + needle
for needle in (
    "#play-friends-card .play-friends-head { margin: 0 0 16px; }",
    "#play-friends-card .players-directory-title { margin: 0; }",
    "#play-friends-card .players-directory-title::after",
):
    assert needle in all_css, "app.css missing final Friends List title style " + needle
support_html = (ROOT / "static" / "support.html").read_text(encoding="utf-8")
for needle in (
    'class="field ticket-photos-field"', 'id="ticket-file-btn"', '>No file chosen</span>',
    'class="tiny muted ticket-file-hint">PNG, JPEG, WebP or GIF \u00b7 max 3 MB each</div>',
    'id="ticket-files" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple hidden>',
):
    assert needle in support_html, "support.html missing final upload markup " + needle
for needle in (
    ".ticket-photos-field { align-items: center; text-align: center; }",
    ".ticket-file-row { display: flex; align-items: center; justify-content: center;",
    ".ticket-file-btn {", ".ticket-file-btn:hover {", ".ticket-file-btn:focus-visible {",
    ".ticket-file-name { font-size: 13px; }", ".ticket-file-hint { text-align: center; }",
):
    assert needle in all_css, "app.css missing final upload style " + needle
print("final page edits: profile Overall stats/ELO headers, Play Friends List title, Support upload row: ok")

print("SEO TEST: ALL PASS")
