"""Players page: all-account directory API + two-slot autofill compare UI wiring."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import db  # noqa: E402

TMP = Path("/tmp/qplayerscomparetest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()

A = "76561198000080001"
B = "76561198000080002"
C = "76561198000080003"
captured = {}


def add_user(conn, sid, qid, name, vanity, elo, region="NA", avatar="/assets/steam.svg"):
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,vanity,avatar,created_at,last_seen_at,region,elo,peak_elo) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (sid, qid, "PLC" + str(qid).zfill(5), name, vanity, avatar, now, now, region, elo, elo),
    )


def api_get(uid, path):
    captured.clear()
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    h.current_user = lambda conn: (uid, "tok")
    h.api_get(path, {})
    return captured.get("status"), captured.get("obj")


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    add_user(conn, A, 1, "Zulu Tester", "zulu", 1120)
    add_user(conn, B, 2, "Alpha Tester", "alpha", 1000, region="EU")
    add_user(conn, C, 3, "Mike Tester", "", 1040, region="ASIA")
    # Non-Steam / non-account row must not appear in the real account directory.
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) "
        "VALUES ('not-a-steamid', 4, 'PLCBAD01', 'Not An Account', ?, ?, 'NA')",
        (now, now),
    )
    conn.commit()

    # Signed-out cannot read the directory.
    st, data = api_get(None, "/api/players")
    assert st == 401 and "sign in" in data.get("error", "").lower(), (st, data)

    # Signed-in gets every real Steam account, sorted by display name, excluding non-accounts.
    st, data = api_get(A, "/api/players")
    print("players api:", st, data.get("count"), [p.get("display_name") for p in data.get("players", [])])
    assert st == 200 and data["count"] == 3 and len(data["players"]) == 3
    names = [p["display_name"] for p in data["players"]]
    assert names == ["Alpha Tester", "Mike Tester", "Zulu Tester"], names
    assert {p["steamid64"] for p in data["players"]} == {A, B, C}
    by = {p["steamid64"]: p for p in data["players"]}
    assert by[A]["vanity"] == "zulu" and by[B]["vanity"] == "alpha" and by[C]["vanity"] == ""
    assert by[A]["qidLabel"] == "Q1" and by[A]["region"] == "NA" and by[A]["elo"] == 1120
    assert by[B]["region"] == "EU" and by[C]["region"] == "ASIA"
    for p in data["players"]:
        for k in ("steamid64", "display_name", "avatar", "vanity", "qidLabel", "rank", "elo", "region"):
            assert k in p, (k, p)
        for secret in ("invite_code", "invited_by", "accessCode", "voiceMutes", "blockedPlayers",
                       "discord_id", "discordName", "email", "password"):
            assert secret not in p, "players directory leaked " + secret
    print("players directory API (all real accounts, safe fields): ok")

# ---------- Static compare/players page checks ----------
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


html = text("static/compare.html")
for needle in (
    "<title>Players · Queued</title>",
    '<div class="eyebrow">Player database</div>',
    ">Player database and compare</h1>",
    'id="compare-slots"', 'class="compare-slot" data-slot="a"', 'class="compare-slot" data-slot="b"',
    'id="a"', 'id="b"', 'id="suggest-a"', 'id="suggest-b"',
    'id="compare-slot-status"', 'id="clear-compare"', 'data-remove="a"', 'data-remove="b"',
    'id="result"', 'id="player-search"', 'id="player-directory"', 'id="player-directory-empty"',
    'class="players-directory-head"', 'class="players-directory-title"><label for="player-search">Search all players</label>',
    'class="field players-search-field"', 'class="players-search-box"', 'class="players-search-icon"',
    'class="slot-badge">1</span>Player 1', 'class="slot-badge">2</span>Player 2',
    "/js/charts.js", "/js/compare.js", "<body data-no-left-player-menu>",
):
    assert needle in html, "compare.html missing " + needle
app_js = text("static/js/app.js")
assert "if (document.body.hasAttribute('data-no-left-player-menu')) return;" in app_js, "app.js missing Players page left-click guard"
assert app_js.index("document.addEventListener('click', function (e) {") < app_js.index("if (document.body.hasAttribute('data-no-left-player-menu')) return;"), "Players page left-click guard must be inside the player menu click handler"
for gone in ("All players", "Search player database", "Player A", "Player B"):
    assert gone not in html, "compare.html still has old header/label: " + gone
assert 'id="player-count-pill"' not in html, "account count pill outside All players should be removed"
assert 'id="player-count"' not in html, "All players account count pill should be removed"
compare_js = text("static/js/compare.js")
assert "player-count" not in compare_js, "compare.js still updates a removed account count"
# Filled compare slots expose the picked player so the right-click player menu works on them.
for needle in (
    "slotEl.setAttribute('data-player-id', p.steamid64 || '');",
    "slotEl.setAttribute('data-player-name', Q.nameOf(p));",
    "slotEl.removeAttribute('data-player-id');",
    "slotEl.removeAttribute('data-player-name');",
):
    assert needle in compare_js, "compare.js missing compare slot player menu wiring: " + needle
for old in ("Head to head", "Compare players", 'id="go"', "Enter two Queued players"):
    assert old not in html, "compare.html still has old design text " + old

js = text("static/js/compare.js")
for needle in (
    "/api/players", "function matchesQuery", "function renderSuggest", "function hideSuggest",
    "if (!list.length) {", "hideSuggest(slot);", "otherSid", "p.steamid64 === otherSid",
    "function pickPlayer", "function removeSlot", "function clearSlots", "function syncUrl",
    "history.replaceState", "data-slot-pick", "data-pick-sid", "data-swap-slot",
    "aria-expanded", "ArrowDown", "ArrowUp", "Escape", "player-directory-empty",
    "Q.requireSignIn('/compare')", "Q.get('/api/profile/'", "Q.drawCompareRadar",
    "No players match", "account",
):
    assert needle in js, "compare.js missing " + needle
assert "Enter their vanity URL or SteamID64 to compare real stats." not in js
assert "fake" not in js.lower() and "sample" not in js.lower()
meta_fn = js[js.index("function playerMeta(p)"):js.index("function avatar(p, size)")]
assert "p.qidLabel" in meta_fn and "p.vanity" in meta_fn and "p.elo" in meta_fn
assert "p.region" not in meta_fn and "p.rank" not in meta_fn, "player subtext should not show region or level"
assert "avatar(p, 38)" in js and "avatar(p, 42)" in js
for needle in ("player-meta-qid", "player-meta-vanity", "player-meta-elo", "player-meta-dot",
               "compare-swap-btn", "'→ 2'", "'← 1'", "Player 1", "Player 2"):
    assert needle in js, "compare.js missing new compare/meta wiring " + needle
assert "Player A" not in js and "Player B" not in js, "compare.js still uses Player A/B labels"
assert "'⇄ B'" not in js and "'⇄ A'" not in js, "swap arrows should point to destination side"

css = text("static/css/app.css")
for needle in (
    ".players-layout { display: grid; grid-template-columns: minmax(0, 1.75fr) minmax(300px, 1fr);",
    "@media (max-width: 960px) { .players-layout { grid-template-columns: 1fr; } }",
    ".compare-slots { position: relative; display: grid; grid-template-columns: 1fr 1fr; gap: 38px; }",
    ".compare-slot-picked", ".compare-picked-main", ".compare-slot-picker",
    ".player-suggest { position: absolute;", ".player-suggest[hidden] { display: none; }",
    ".player-suggest-item:hover, .player-suggest-item.active",
    ".player-directory {", ".player-row {", ".player-row.in-slot",
    ".player-row-actions .btn.active",
    '[data-theme="light"] .player-row-actions .btn.active',
    ".players-directory-head { text-align: center;", ".players-directory-title {",
    ".players-directory-title label {", ".players-search-box input { width: 100%;",
    ".compare-slot::before", ".compare-slots::after { content: \"VS\";", ".compare-slot[data-slot=\"b\"] { --slot-accent: var(--gold); }",
    ".slot-badge {", ".compare-swap-btn {", ".player-meta {", ".player-meta-qid {", ".player-meta-vanity {",
    ".player-meta-elo {", ".player-meta-elo b {", ".player-row:hover", ".player-row .ps-avatar",
):
    assert needle in css, "app.css missing compare players style " + needle
assert ".player-directory { display: flex; flex-direction: column; gap: 9px; max-height: 600px; overflow-y: auto; padding-right: 4px; padding-top: 10px; }" in css, "Players directory list must start 10px lower"

# FAQ title + leaderboard copy/style wiring live in the pages too.
home = text("static/index.html")
assert "<h2>Frequently Asked Questions</h2>" in home and "CS2 solo queue questions" not in home
lb = text("static/leaderboard.html")
assert ">Leaderboard</h1>" in lb and "CS2 Rankings" not in lb
lb_js = text("static/js/leaderboard.js")
assert "Q.seasonBanner(document.getElementById('season-panel'), { hype: 'Get ready to play' })" in lb_js
print("compare/players redesign + left-click menu off + directory spacing + FAQ title + Leaderboard copy wiring: ok")
print("PLAYERS COMPARE TEST: ALL PASS")
