"""Profile social containers: Twitch, YouTube, Discord, Steam, .rip, website and compare chips."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
text = lambda rel: (ROOT / rel).read_text(encoding="utf-8")

profile_js = text("static/js/profile.js")
for needle in (
    "const SOCIAL_ICONS", "function socialChip", "function socialHtml(p, opts)",
    "s.twitch", "s.youtube", "s.discord", "s.steam || p.steam_profile_url",
    "socialChip('twitch'", "socialChip('youtube'", "socialChip('discord'",
    "socialChip('steam'", "socialChip('rip', '.rip stats'", "socialChip('site', 'queuedcs.com'",
    "socialChip('compare', 'Compare stats'",
    "socialHtml(p, { site: true })", "socialHtml(p, {",
    "social-chip-icon", "social-handle", "opts.sub", "aria-label", "const body = opts.sub",
):
    assert needle in profile_js, "profile.js missing social chip wiring: " + needle
chip_fn = profile_js[profile_js.index("function socialChip"):profile_js.index("function socialHtml")]
assert "social-name" not in chip_fn, "link chips should be logo-only with no visible label text"
assert "social-handle" in chip_fn and "opts.href" in chip_fn
assert "s.twitch) out.push(socialChip('twitch', 'Twitch', { href: s.twitch, title: 'Twitch channel' }))" in profile_js
assert "s.youtube) out.push(socialChip('youtube', 'YouTube', { href: s.youtube, title: 'YouTube channel' }))" in profile_js
assert "s.discord) out.push(socialChip('discord', 'Discord', { sub: s.discord, title: 'Discord: ' + s.discord }))" in profile_js
social_fn = profile_js[profile_js.index("function socialHtml"):profile_js.index("const OFFICIAL_ICONS")]
discord_pos = social_fn.index("socialChip('discord'")
for other in ("socialChip('twitch'", "socialChip('youtube'", "socialChip('steam'", "socialChip('rip'",
              "socialChip('site'", "socialChip('compare'"):
    assert social_fn.index(other) < discord_pos, "Discord chip must be rendered last: " + other
assert "socialHtml(p.socials)" not in profile_js
assert "socialHtml(socials)" not in profile_js
assert profile_js.index("function socialChip") < profile_js.index("function socialHtml")
assert "socialHtml(p, { site: true })" in profile_js[profile_js.index("function officialProfileHtml"):profile_js.index("function renderRip")]
assert "Discord: ' + s.discord" in profile_js

css = text("static/css/app.css")
for needle in (
    ".social-chip {", ".social-chip:hover", ".social-ic {", ".social-txt {", ".social-name {",
    ".social-sub {", ".social-handle {", ".social-chip-icon {", ".social-twitch {", ".social-youtube {",
    ".social-discord { --brand: #5865f2; --brand-2: #3b44a8; padding-right: 8px; gap: 6px; }",
    ".social-discord .social-ic {", ".social-steam {", ".social-steam .social-ic {",
    ".social-rip {", ".social-rip .social-ic {", ".social-site {", ".social-compare {",
    '[data-theme="light"] .social-chip {', "@media (max-width: 560px)",
):
    assert needle in css, "app.css missing social chip style: " + needle

print("profile social containers + icons + styles: ok")
print("PROFILE SOCIALS TEST: ALL PASS")
