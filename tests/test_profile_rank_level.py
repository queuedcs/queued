"""Profile rank-level cube, ELO platters, and Player info cleanup."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
text = lambda rel: (ROOT / rel).read_text(encoding="utf-8")

app_js = text("static/js/app.js")
for needle in (
    "Q.rankLevel = function (p, extraClass)", "rank-level rank-t' + tier", "rank-level-cube",
    "rank-level-k\">LVL</span>", "rank-level-n", "p.rankColor", "8, Math.round(tier", "extraClass",
):
    assert needle in app_js, "app.js missing shared rank level helper: " + needle
js = text("static/js/profile.js")
for needle in (
    "profile-name-row", "Q.rankLevel(p) + '</div>'",
    "elo-stat", "elo-stat-peak", "profile-joined", "meta-dot",
    "Custom URL", "SteamID", "p.steamid64", "Membership", "Vouch status", "Badges earned",
):
    assert needle in js, "profile.js missing rank/ELO/Player-info wiring: " + needle
assert "function rankLevelHtml" not in js and "rankLevelHtml(p)" not in js, "profile.js should use shared Q.rankLevel"
# Emblem sits to the right of name + optional title, on every profile (standard and official).
render_fn = js[js.index("function render(p)"):js.index("function loadInventory")]
row_snip = render_fn[render_fn.index("profile-name-row"):render_fn.index("profile-name-row") + 420]
assert "Q.rankLevel(p) + '</div>'" in row_snip, "standard profile must render the rank level next to name/title"
official_fn = js[js.index("function officialProfileHtml"):js.index("function renderRip")]
assert "Q.rankLevel(p) + '</div>'" in official_fn, "official profile must render the rank level next to the name"
assert official_fn.index("official-verified") < official_fn.index("Q.rankLevel(p)")
# Subline keeps ELO + Peak platters + Joined but no SteamID.
sub = js[js.index('<div class="profile-subline">'):js.index('<div class="socials">', js.index('<div class="profile-subline">'))]
assert "ELO" in sub and "Peak" in sub and "Joined" in sub and "SteamID" not in sub
assert "elo-stat" in sub and sub.count("elo-stat") >= 2
# Player info shows SteamID and no longer shows Background / Frame / Badge rows.
info = js[js.index('<div class="panel-head"><h3>Player info</h3></div>'):js.index("document.querySelectorAll('#profile-tabs button')")]
assert '<span>SteamID</span><span class="mono">' in info
for gone in ("<span>Background</span>", "<span>Frame</span>", "<span>Badge</span>", "Uploaded photo", "Map photo"):
    assert gone not in info, "Player info should no longer include " + gone

css = text("static/css/app.css")
for needle in (
    ".profile-name-row {", ".profile-title {", ".rank-level {", ".rank-level-cube {", ".rank-level-cube::after {",
    ".rank-level-k {", ".rank-level-n {", ".rank-level.rank-t0 {", ".rank-level.rank-t6 {",
    ".rank-level.rank-t7 {", ".rank-level.rank-t8 {", '[data-theme="light"] .rank-level-cube {',
    ".elo-stat {", ".elo-stat-k {", ".profile-subline .elo-stat strong {",
    ".profile-joined {", ".meta-dot {",
    '[data-theme="light"] .profile-subline .elo-stat strong {',
    ".elo-stat {\n  --rank-color: var(--accent);\n  display: inline-flex; align-items: baseline; gap: 6px;\n  padding: 0; background: none; border: 0; box-shadow: none; clip-path: none;",
):
    assert needle in css, "app.css missing rank-level/ELO style: " + needle
elo_block = css[css.index(".elo-stat {"):css.index(".profile-subline .streak-chip")]
for gone in ("clip-path: polygon", "linear-gradient", "box-shadow: inset", "padding: 6px"):
    assert gone not in elo_block, "ELO/Peak must not be rendered inside containers: " + gone
assert '[data-theme="light"] .elo-stat {' not in css

# Shared level cube placements: Players/Compare, Leaderboard ELO Ranks, Play, Home FAQ.
compare_js = text("static/js/compare.js")
for needle in ("Q.rankLevel(p, 'rank-level-sm')", "Q.rankLevel(p, 'rank-level-xs')",
               "compare-card-name", "name-with-level"):
    assert needle in compare_js, "compare.js missing level cube placement: " + needle
lb_js = text("static/js/leaderboard.js")
for needle in ("Q.rankLevel({ rank: r.name", "rank-level-sm", "rank-ladder-name"):
    assert needle in lb_js, "leaderboard.js missing level cube in ELO Ranks: " + needle
lobby_js = text("static/js/lobby.js")
for needle in ("figure-with-level", "Q.rankLevel(agent, 'rank-level-md')",
               "Q.rankLevel(l.pendingInvite, 'rank-level-md')",
               "friend-name-line", "Q.rankLevel(f, 'rank-level-xs')"):
    assert needle in lobby_js, "lobby.js missing Play level cube placement: " + needle
home_html = text("static/index.html")
for needle in ("elo-ladder-levels", "rank-level rank-t1 rank-level-sm",
               "rank-level rank-t8 rank-level-sm", "--rank-color:#4898e6", "--rank-color:#efd48a",
               "Level 1 · 1,000 ELO", "Level 8 · 8,000 ELO", 'title="Level 1 ', 'title="Level 8 '):
    assert needle in home_html, "index.html home ELO FAQ missing level cube: " + needle
for gone in ("Recruit", "Contender", "Challenger", "Elite", "Master", "Apex", "Veteran", "Vanguard", "elo-lvl-name"):
    assert gone not in home_html, "index.html still has old level name or text under icons: " + gone
how_html = text("static/how-it-works.html")
assert "elo-lvl-name" not in how_html and "elo-ladder-bar" not in how_html
assert home_html.count("rank-level-k\">LVL</span>") >= 8, "home FAQ should show all 8 LVL cubes"
assert "elo-ladder-bar" not in home_html and "elo-ladder-nums" not in home_html
for needle in (".rank-level-md {", ".rank-level-sm {", ".rank-level-xs {", ".name-with-level {", ".compare-card-name {",
               ".rank-ladder-name {", ".figure-with-level {", ".figure-with-level > .rank-level {",
               "position: absolute; left: calc(50% + 82px); top: calc(50% + 8px); transform: translateY(-50%);",
               ".rank-level-md { width: 56px; height: 58px;",
               ".friend-name-line {", ".elo-ladder-levels {", ".elo-lvl {",
               ".elo-move { border: 1px solid var(--line); border-radius: 8px; background: var(--panel-2); padding: 8px 10px; display: flex; flex-direction: column; align-items: center; gap: 7px; min-width: 0; text-align: center; }",
               ".elo-move-mode { display: flex; align-items: baseline; justify-content: center;",
               ".elo-move-pills { display: flex; gap: 6px; flex-wrap: wrap; justify-content: center; }",
               ".elo-chart-foot { display: flex; flex-wrap: wrap; justify-content: center; gap: 6px; }"):
    assert needle in css, "app.css missing level cube placement style: " + needle
assert ".elo-lvl-name" not in css
# Level 8 subtle ambient glow + swipe shine everywhere cubes appear.
t8 = css[css.index(".rank-level.rank-t8 {"):css.index(".rank-level-md {")]
assert "drop-shadow(0 0 7px" in t8 and "drop-shadow(0 0 18px" in t8
assert ".rank-level.rank-t8 .rank-level-cube {" in t8 and "background: linear-gradient" in t8
assert ".rank-level.rank-t8 .rank-level-cube::after {" in t8
assert "z-index: 3;" in t8 and "animation: level8Shine 6.8s ease-in-out infinite;" in t8
assert "rgba(255, 255, 255, .94) 50%" in t8 and "rgba(255, 240, 196, .14) 37%" in t8
assert "@keyframes level8Shine {" in css
assert "animation: none; opacity: 1; transform: translateX(0) skewX(-16deg);" in css

print("rank level cube + ELO platters + Player info SteamID + shared placements: ok")
print("PROFILE RANK LEVEL TEST: ALL PASS")
