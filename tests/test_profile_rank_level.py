"""Profile rank-level cube, ELO platters, and Player info cleanup."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
text = lambda rel: (ROOT / rel).read_text(encoding="utf-8")

js = text("static/js/profile.js")
for needle in (
    "function rankLevelHtml(p)", "rank-level rank-t' + tier", "rank-level-cube", "rank-level-k\">LVL</span>",
    "rank-level-n", "p.rankColor", "8, Math.round(tier", "profile-name-row",
    "rankLevelHtml(p) + '</div>'",
    "elo-stat", "elo-stat-peak", "profile-joined", "meta-dot",
    "Custom URL", "SteamID", "p.steamid64", "Membership", "Vouch status", "Badges earned",
):
    assert needle in js, "profile.js missing rank/ELO/Player-info wiring: " + needle
# Emblem sits to the right of name + optional title, on every profile (standard and official).
render_fn = js[js.index("function render(p)"):js.index("function loadInventory")]
row_snip = render_fn[render_fn.index("profile-name-row"):render_fn.index("profile-name-row") + 420]
assert "rankLevelHtml(p) + '</div>'" in row_snip, "standard profile must render the rank level next to name/title"
official_fn = js[js.index("function officialProfileHtml"):js.index("function renderRip")]
assert "rankLevelHtml(p) + '</div>'" in official_fn, "official profile must render the rank level next to the name"
assert official_fn.index("official-verified") < official_fn.index("rankLevelHtml(p)")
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

print("rank level cube + ELO platters + Player info SteamID: ok")
print("PROFILE RANK LEVEL TEST: ALL PASS")
