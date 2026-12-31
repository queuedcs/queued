"""Web app popup UI + backend queue-gate/security audit (no EXE, no auth bypass)."""
import io
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import app  # noqa: E402

TMP = Path("/tmp/qwebapptest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
app.BG_DIR = TMP / "backgrounds"
app.BG_DIR.mkdir(parents=True, exist_ok=True)

CREATOR = "76561199879732403"
STAFF = "76561198811753514"
LOCKED = "76561198000003001"
HELPER = "76561198000003002"

app.CFG["CREATOR_STEAMID64"] = CREATOR
app.CFG["STAFF_STEAMID64"] = STAFF
app.CFG["STAFF_TITLE"] = "Director of Operations"
now = db.now()
real_season = app.season_info
app.season_info = lambda: {"state": "active", "name": "Webapp Test Season"}
captured = {}


def add_user(conn, sid, qid, code, name, invited_by=None, readied_at=0, membership="free"):
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,membership,invited_by,readied_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (sid, qid, code, name, now, now, membership, invited_by, readied_at),
    )


def call(method, *args):
    captured.clear()
    h = object.__new__(app.Handler)
    h.headers = {"Cookie": ""}
    h.client_address = ("127.0.0.1", 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    h.send_gate = lambda status=403, wrong=False, next_path="/": captured.update(gate=status)
    h.send_html = lambda name, status=200: captured.update(page=name, status=status)
    getattr(h, method)(*args)
    body = captured.get("obj") if "obj" in captured else captured
    return captured.get("status"), body


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    add_user(conn, CREATOR, 1, "WEBOWN01", "Owner")
    add_user(conn, STAFF, 2, "WEBSTF01", "Milky")
    # LOCKED has Plus membership and an accepted friend, but no access code redeemed.
    add_user(conn, LOCKED, 3, "WEBLCK01", "Locked Plus", membership="duo")
    add_user(conn, HELPER, 4, "WEBHLP01", "Verified Helper", invited_by=CREATOR, readied_at=now - 100)
    a, b = sorted([LOCKED, HELPER])
    conn.execute(
        "INSERT INTO friends (a,b,status,requested_by,created_at,updated_at) VALUES (?,?,'accepted',?,?,?)",
        (a, b, HELPER, now, now),
    )
    conn.commit()

    locked_pub = app.user_public(conn, LOCKED)
    assert locked_pub["hasPlus"] is True and locked_pub["canMatchmake"] is False
    assert app.can_vouch(conn, HELPER) is True
    print("locked Plus account with voucher-ready friend: ok")

    # --- Query/body "webapp"/"client"/"verified" flags cannot bypass the queue gate ---
    for extras in (
        {"webapp": True}, {"webapp": "1"}, {"client": True}, {"verified": True},
        {"ready": True}, {"webapp": True, "access": True, "bypass": True},
    ):
        st, obj = call("lobby_create", conn, LOCKED, {"region": "NA", "mode": "solo", **extras})
        assert st == 403 and obj.get("accessRequired") is True, (extras, st, obj)
    assert conn.execute("SELECT COUNT(*) FROM lobbies WHERE host=?", (LOCKED,)).fetchone()[0] == 0
    assert conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (LOCKED,)).fetchone()["readied_at"] == 0
    print("webapp/client flags do not bypass lobby_create gate: ok")

    # --- Defense in depth: old/untrusted lobby rows still cannot invite, ready, start, or accept ---
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at) "
        "VALUES ('WBL','WBL1','NA','solo',?,'waiting',?,?)",
        (LOCKED, now, now),
    )
    conn.commit()
    st, obj = call("lobby_action", conn, LOCKED, "WBL", {"action": "invite", "to": HELPER})
    assert st == 403 and obj.get("accessRequired") is True
    assert conn.execute("SELECT COUNT(*) FROM lobby_invites WHERE lobby_id='WBL'").fetchone()[0] == 0
    st, obj = call("lobby_action", conn, LOCKED, "WBL", {"action": "ready", "ready": True, "webapp": True})
    assert st == 403 and obj.get("accessRequired") is True
    st, obj = call("lobby_action", conn, LOCKED, "WBL", {"action": "start", "webapp": True})
    assert st == 403 and obj.get("accessRequired") is True
    assert conn.execute("SELECT host_ready FROM lobbies WHERE id='WBL'").fetchone()["host_ready"] == 0

    st, obj = call("lobby_create", conn, CREATOR, {"region": "NA", "mode": "solo"})
    assert st == 200
    host_lid = obj["id"]
    conn.execute(
        "INSERT INTO lobby_invites (id,lobby_id,from_sid,to_sid,status,created_at) VALUES ('WBI1',?,?,?,'pending',?)",
        (host_lid, CREATOR, LOCKED, now),
    )
    conn.commit()
    st, obj = call("lobby_action", conn, LOCKED, host_lid, {"action": "accept-invite", "inviteId": "WBI1", "webapp": True})
    assert st == 403 and obj.get("accessRequired") is True
    assert conn.execute("SELECT guest FROM lobbies WHERE id=?", (host_lid,)).fetchone()["guest"] is None
    print("invite/ready/start/accept-invite all remain gated: ok")

    # --- Access code still required with webapp flag; verified flow works normally ---
    st, obj = call("redeem_referral", conn, LOCKED, {"code": "NOTACODE", "webapp": True})
    assert st == 400
    st, obj = call("redeem_referral", conn, LOCKED, {"code": "WEBHLP01", "webapp": True})
    assert st == 200 and obj["user"]["canMatchmake"] is True
    st, obj = call("lobby_create", conn, LOCKED, {"region": "EU", "mode": "solo", "webapp": True})
    assert st == 200
    print("access code gate intact through webapp flow: ok")

    # --- /lobby?webapp=1 is the same private route: no server-side bypass or special auth ---
    assert app.PUBLIC_PAGES.get("/lobby") == "lobby.html"
    saved_key = app.CFG.get("PRIVATE_ACCESS_KEY", "")
    app.CFG["PRIVATE_ACCESS_KEY"] = "webapp-test-key"
    try:
        captured.clear()
        h = object.__new__(app.Handler)
        h.path = "/lobby?webapp=1"
        h.headers = {}
        h.send_gate = lambda status=403, wrong=False, next_path="/": captured.update(gate=status)
        h.do_GET()
        assert captured.get("gate") == 403, captured
        captured.clear()
        h = object.__new__(app.Handler)
        h.path = "/lobby?webapp=1"
        h.headers = {}
        h.access_ok = lambda: True
        h.send_html = lambda name, status=200: captured.update(page=name, status=status)
        h.do_GET()
        assert captured.get("page") == "lobby.html" and captured.get("status") == 200, captured
    finally:
        app.CFG["PRIVATE_ACCESS_KEY"] = saved_key
    print("webapp query uses same private /lobby route: ok")

# --- Security headers on every response ---
class HeaderCap:
    def __init__(self):
        self.status = 0
        self.headers = []

    def send_response(self, code):
        self.status = code

    def send_header(self, k, v):
        self.headers.append((k.lower(), str(v)))

    def end_headers(self):
        pass


cap = HeaderCap()
hh = object.__new__(app.Handler)
hh.wfile = io.BytesIO()
hh.send_response = cap.send_response
hh.send_header = cap.send_header
hh.end_headers = cap.end_headers
hh.send_json({"ok": True})
hdrs = dict(cap.headers)
assert cap.status == 200 and hh.wfile.getvalue() == b'{"ok":true}'
assert hdrs["x-content-type-options"] == "nosniff"
assert hdrs["x-frame-options"] == "DENY"
assert hdrs["referrer-policy"] == "strict-origin-when-cross-origin"
assert "microphone=(self)" in hdrs["permissions-policy"] and "camera=()" in hdrs["permissions-policy"]
csp = hdrs["content-security-policy"]
for needle in ("frame-ancestors 'none'", "base-uri 'self'", "object-src 'none'", "form-action 'self'"):
    assert needle in csp, needle
print("security headers: ok")

# --- Static frontend audit: Play cards + web app popup + no client artifacts ---
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_py = text("app.py")
assert "webapp" not in app_py.lower(), "backend should not special-case webapp params"

lobby_html = text("static/lobby.html")
for needle in (
    "play-top-row", "server-status-card", "server-status-text",
    "Queueing is closed.",
    "Use the web app for matchmaking", "open-webapp-btn", "webapp-note", "webapp-status",
    "webapp-actions",
):
    assert needle in lobby_html, "lobby.html missing " + needle
for old in ("Matchmaking opens when the Queued game server is live.", "The owner opens it when servers are live."):
    assert old not in lobby_html, "lobby.html still has old server status copy: " + old

app_js = text("static/js/app.js")
for needle in (
    "Q.isWebAppWindow", "Q.openWebApp", "queued-webapp",
    "/lobby?webapp=1", "popup=yes", "webapp-window", "Pop-up blocked",
):
    assert needle in app_js, "app.js missing " + needle
for bad in ("Q.openAppWindow", "Q.browserKind", "manifest.webmanifest", "/sw.js", "/api/client/"):
    assert bad not in app_js, "app.js should not contain " + bad

lobby_js = text("static/js/lobby.js")
for needle in (
    "renderMatchStatus", "renderWebAppCard", "open-webapp-btn", "Q.isWebAppWindow",
    "Web app window active", "webapp-note", "any browser",
):
    assert needle in lobby_js, "lobby.js missing " + needle
assert "live ? 'Queueing is open.' : 'Queueing is closed.'" in lobby_js
for old in ("Matchmaking opens when the Queued game server is live.", "The owner opens it when servers are live.", "Click Queue up to enter the ladder."):
    assert old not in lobby_js, "lobby.js still has old server status copy: " + old
assert "notice('Matchmaking opens" not in lobby_js
assert "'Chrome:'" not in lobby_js and "'Edge:'" not in lobby_js and "'Firefox:'" not in lobby_js
assert "browserKind" not in lobby_js

# Home FAQ "Do I need to download a client?" -> big NO! + centered Open web app button (same popup as Play).
home_html = text("static/index.html")
for needle in (
    'class="card faq-client-card"', '<strong class="faq-no">NO!</strong>',
    "Queued runs in your browser with no EXE, installer, kernel client or separate anti-cheat.",
    "You only need Steam, Counter-Strike 2 and a browser to play matches, and the site can also be opened in its own browser window.",
    'id="faq-open-webapp"', ">Open web app</button>", 'class="faq-client-action"',
    'class="faq-webapp" aria-hidden="true"', "www.queuedcs.com",
    "Small group project. Built for the community.", 'class="btn btn-primary faq-webapp-btn"',
):
    assert needle in home_html, "index.html FAQ client card missing " + needle
assert "No. Queued runs in your browser" not in home_html, "old 'No.' copy should be the big NO!"
home_js = text("static/js/home.js")
for needle in ("faq-open-webapp", "Q.openWebApp()"):
    assert needle in home_js, "home.js missing FAQ web app binding " + needle

css = text("static/css/app.css")
for needle in (
    ".play-top-row", ".play-top-card", ".webapp-window .site-header",
    ".webapp-window .site-footer", "grid-template-columns: 1fr 1fr",
    ".play-top-row { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, .55fr) minmax(0, .65fr);",
    ".play-top-card.play-elo-card {", ".play-elo-value {", ".play-rewards-line {",
    ".webapp-actions { display: flex; flex-direction: column; align-items: center;",
    '.nav-links a[href="/lobby"].active { font-size: 16px; }',
    ".faq-no, .faq-yes, .faq-region-hi { font-family: var(--font-display); font-weight: 700; font-size: 28px;",
    ".faq-client-action { display: flex; flex-direction: column; align-items: center; gap: 16px; margin-top: 18px; }",
    ".faq-webapp { width: 100%; max-width: 430px;", ".faq-webapp-btn { min-height: 62px; padding: 16px 34px;",
):
    assert needle in css, "app.css missing " + needle

# Play layout: Server status banner (red offline / green pulsing live) above the
# Season One (left) + Web app (right) row; the old region-picker notice is gone.
assert "Pick the region where you are playing" not in lobby_html
assert lobby_html.index('id="server-status-card"') < lobby_html.index('id="play-top-row"')
row_html = lobby_html[lobby_html.index('id="play-top-row"'):lobby_html.index('id="referral-box"')]
assert row_html.index('id="season-play"') < row_html.index('id="play-elo-card"') < row_html.index('id="webapp-card"')
assert 'id="play-elo-value"' in row_html and 'Current ELO' in row_html and '>Current ELO<' in row_html
assert 'play-elo-card' in row_html and 'Current ELO' in row_html and 'rank-level' not in row_html
assert 'class="server-status-card off"' in lobby_html and 'class="server-status-dot"' in lobby_html
# Compact Server status chip lives in the header next to the NA/EU/Asia region selector (no banner row above the top row).
head_html = lobby_html[lobby_html.index('class="section-head play-head"'):lobby_html.index('id="play-top-row"')]
assert 'class="play-head-side"' in head_html and 'id="region-seg"' in head_html and 'id="server-status-card"' in head_html
assert head_html.index('id="region-seg"') < head_html.index('id="server-status-card"')
# Short Queue up subtext keeps the region selector + server status on the same row as the heading.
assert "Grind Matchmaking to climb the ELO ladder across NA, EU and Asia." in head_html
assert 'class="play-rewards-line">Top 10 players at the end of each season receive free skin rewards!</p>' in head_html
assert "Ranked solo 5v5 matchmaking. Queue up, play on real servers, and climb the leaderboard." not in head_html
assert "Queue up while servers are open; accept, map veto and server setup start when the match is found." not in lobby_html
assert "Players are matched only with others within 3,000 ELO of each other." not in head_html
assert 'id="server-status-card"' not in row_html
for needle in ("classList.toggle('on', live)", "classList.toggle('off', !live)",
               "live ? 'Queueing is open.' : 'Queueing is closed.'"):
    assert needle in lobby_js, "lobby.js missing server status state " + needle
for needle in (".server-status-card", ".server-status-card.on", ".server-status-card.off", ".server-status-dot",
               "@keyframes serverPulse", "animation: serverPulse", "#season-play .season-banner",
               ".play-head-side", ".play-head-side .server-status-card { max-width: 100%; }"):
    assert needle in css, "app.css missing server status style " + needle

# Nothing from the old client/EXE/PWA install era came back.
for gone in (
    "static/client.html", "static/client-login.html", "static/js/client.js",
    "static/manifest.webmanifest", "static/sw.js", "static/assets/launchers", "desktop",
):
    assert not (ROOT / gone).exists(), "removed client artifact returned: " + gone
lobby_notes = app_js + lobby_html + lobby_js
for bad in ("Queued-Client", "Queued-App-Window", "manifest.webmanifest", "/sw.js", "/api/client/"):
    assert bad not in lobby_notes, "stale client reference: " + bad

# Light theme colours: container outlines are dark steel-blue, not gold/beige;
# server status keeps its red/green colours with darker readable tones.
theme_css = text("static/css/theme.css")
light_block = theme_css[theme_css.index('[data-theme="light"]'):]
for needle in ("--bg: #f6f2e9;", "--line: #9db4cd;", "--line-bright: #587796;", "--gold: #8a6a22;"):
    assert needle in light_block, "theme.css light palette missing " + needle
for needle in (
    '[data-theme="light"] .server-status-card.off', '[data-theme="light"] .server-status-card.on',
    '[data-theme="light"] .server-status-card.off .eyebrow { color: #a9272e; }',
    '[data-theme="light"] .server-status-card.on .eyebrow { color: #147445; }',
    'serverPulseLight', '[data-theme="light"] #live-counts .stat.top-stat',
    '[data-theme="light"] .tenure-card.tone-silver', '[data-theme="light"] .staff-chip',
    '[data-theme="light"] .match-ready-stamp',
):
    assert needle in css, "app.css missing light theme colour polish " + needle

# Site-wide auto-hiding custom scrollbar: hidden by default, shown while scrolling.
for needle in ("initScrollFeel", "q-scrolling", "HIDE_MS = 900", "pointermove", "'scroll'", "{ passive: true }"):
    assert needle in app_js, "app.js missing auto-hide scrollbar " + needle
for needle in ("::-webkit-scrollbar", "::-webkit-scrollbar-thumb", ".q-scrolling::-webkit-scrollbar-thumb",
               "background-clip: padding-box", "not selector(::-webkit-scrollbar)", "scrollbar-color: transparent transparent"):
    assert needle in css, "app.css missing auto-hide scrollbar style " + needle

# Play Friends List: WHO'S AROUND / Friends online text removed, renamed Friends List,
# shows the full friends list with green dots for online and red dots for offline users.
assert "WHO'S AROUND" not in lobby_html and "Friends online" not in lobby_html
assert 'id="play-friends-card"' in lobby_html and 'id="play-friends"' in lobby_html
assert 'class="players-directory-head play-friends-head"' in lobby_html
assert 'class="players-directory-title">Friends List</h3>' in lobby_html
for needle in ("friend-presence-dot", "friend-state", "online ? 'online' : 'offline'", "loadFriends();"):
    assert needle in lobby_js, "lobby.js missing friends list presence " + needle
for needle in ("#play-friends-card h3", "#play-friends-card .play-friends-head", "#play-friends-card .players-directory-title", "#play-friends-card .players-directory-title::after", ".friend-presence-dot", ".friend-presence-dot.online", ".friend-presence-dot.offline",
               ".friend-state.online", ".friend-state.offline", '[data-theme="light"] .friend-presence-dot.online'):
    assert needle in css, "app.css missing friends list presence style " + needle

# Default match alert is the 30s queue-pop mp3 (8s alert / 2s gap x3);
# "Test match found alert" plays/stops it, with a saved volume slider to its right.
for needle in ("DEFAULT_ALERT_SRC = '/assets/audio/match-alert.mp3'", "ALERT_DURATION_MS = 30000",
               "ensureAlertAudio", "customAlertSrc", "state.alertStopTimer",
               "DEFAULT_ALERT_VOLUME = 100", "q-alert-volume", "function alertVolume()",
               "function saveAlertVolume", "applyAlertVolume", "state.alertAudio.volume",
               "renderAlertVolume", "alert-volume", "alert-volume-val"):
    assert needle in lobby_js, "lobby.js missing default match alert / volume " + needle
for needle in ('id="alert-test" type="button">Test match found alert</button>',
               'class="alert-test-row"', 'id="alert-volume" type="range" min="0" max="100" step="5" value="100"',
               'id="alert-volume-val"', 'class="field alert-file-field"',
               'id="alert-file" accept="audio/*"',
               '<label class="alert-mute-toggle"><input type="checkbox" id="alert-mute"><span>Mute</span></label>'):
    assert needle in lobby_html, "lobby.html missing alert button/volume/note " + needle
assert "Server list and ping appear here once real game servers are configured." not in lobby_html
assert "alert-server-note" not in lobby_html
assert 'id="alert-test"' in lobby_html and '>Test alert</button>' not in lobby_html
for needle in (
    ".alert-test-row { display: flex; align-items: center; justify-content: center;",
    ".alert-volume { display: inline-flex; align-items: center;",
    '.alert-volume input[type="range"] { width: 118px;',
    ".alert-mute-toggle { display: inline-flex;",
    ".alert-mute-toggle input:checked::after { left: 18px;",
    ".alert-file-field { align-items: center; text-align: center; }",
    "#alert-file { display: block; width: fit-content; max-width: 100%; margin: 0 auto; padding: 0; border: 0; background: transparent;",
    "#alert-file::file-selector-button",
):
    assert needle in css, "app.css missing centered alert row/volume style " + needle
alert_mp3 = ROOT / "static" / "assets" / "audio" / "match-alert.mp3"
assert alert_mp3.is_file() and alert_mp3.stat().st_size > 100000, "default match alert mp3 missing"
head = alert_mp3.read_bytes()[:3]
assert head == b"ID3" or head[:2] == b"\xff\xfb", "default match alert is not an MP3"

# Discord invite button: glowing blurple icon to the right of Upgrade / Upgraded in every header.
for needle in ("https://discord.gg/kH34jE8V8X", 'class="discord-link"', 'target="_blank"', 'rel="noopener noreferrer"',
               'aria-label="Join the Queued Discord"', "navExtra + discordLink"):
    assert needle in app_js, "app.js missing Discord invite button " + needle
assert app_js.count("navExtra + discordLink") == 2, "Discord button must follow Upgrade/Upgraded in signed-in and signed-out headers"
for needle in (".discord-link {", ".discord-link svg", ".discord-link:hover", '[data-theme="light"] .discord-link',
               "box-shadow: 0 0 0 3px rgba(88, 101, 242, .16), 0 0 16px rgba(88, 101, 242, .55)"):
    assert needle in css, "app.css missing Discord button style " + needle

app.season_info = real_season
print("WEB APP TEST: ALL PASS")
