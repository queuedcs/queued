"""Founders' beta: limited-use access codes, public /beta RSVP API and static page."""
import io
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import app  # noqa: E402

TMP = Path("/tmp/qbetatest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
app.BG_DIR = TMP / "backgrounds"
app.BG_DIR.mkdir(parents=True, exist_ok=True)

CREATOR = "76561199879732403"
STAFF = "76561198811753514"
U1 = "76561198000005001"
U2 = "76561198000005002"
U3 = "76561198000005003"
U4 = "76561198000005004"
U5 = "76561198000005005"
U6 = "76561198000005006"

app.CFG["CREATOR_STEAMID64"] = CREATOR
app.CFG["STAFF_STEAMID64"] = STAFF
app.CFG["STAFF_TITLE"] = "Director of Operations"
app.CFG["PRIVATE_ACCESS_KEY"] = ""
now = db.now()
real_season = app.season_info
app.season_info = lambda: {"state": "active", "name": "Beta Test Season"}

captured = {}


def add_user(conn, sid, qid, code, name, invited_by=None, readied_at=0):
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,invited_by,readied_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (sid, qid, code, name, now, now, invited_by, readied_at),
    )


def call(method, *args, ip="127.0.0.1"):
    captured.clear()
    h = object.__new__(app.Handler)
    h.headers = {"Cookie": ""}
    h.client_address = (ip, 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    getattr(h, method)(*args)
    return captured


def api_get(path, q, ip="127.0.0.1"):
    captured.clear()
    h = object.__new__(app.Handler)
    h.headers = {"Cookie": ""}
    h.client_address = (ip, 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    h.api_get(path, q)
    return captured


db.init_db()
with db.connect() as conn:
    add_user(conn, CREATOR, 1, "OWNER001", "Owner")
    add_user(conn, STAFF, 2, "STAFF001", "Milky")
    for i, sid in enumerate((U1, U2, U3, U4, U5, U6), 3):
        add_user(conn, sid, i, "USR%05d" % i, "Player %d" % i)
    conn.execute(
        "INSERT INTO beta_access_codes (code,label,max_uses,uses,expires_at,active,created_by,created_at,last_used_at) "
        "VALUES ('FOUNDERS','Founders Beta',2,0,?,1,?,?,0)",
        (now + 3600, CREATOR, now),
    )
    conn.execute(
        "INSERT INTO beta_access_codes (code,label,max_uses,uses,expires_at,active,created_by,created_at,last_used_at) "
        "VALUES ('EXPIRED1','Expired beta',10,0,?,1,?,?,0)",
        (now - 10, CREATOR, now),
    )
    conn.execute(
        "INSERT INTO beta_access_codes (code,label,max_uses,uses,expires_at,active,created_by,created_at,last_used_at) "
        "VALUES ('PAUSED1','Paused beta',10,0,0,0,?,?,0)",
        (CREATOR, now),
    )
    conn.execute(
        "INSERT INTO beta_access_codes (code,label,max_uses,uses,expires_at,active,created_by,created_at,last_used_at) "
        "VALUES ('OPENC0DE','Open beta',10,0,0,1,?,?,0)",
        (CREATOR, now),
    )
    conn.execute(
        "INSERT INTO beta_access_codes (code,label,max_uses,uses,expires_at,active,created_by,created_at,last_used_at) "
        "VALUES ('FALLBACK','Fallback inviter',5,0,0,1,'not-a-real-user',?,0)",
        (now,),
    )
    conn.commit()

    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"beta_access_codes", "beta_code_redemptions", "beta_signups"} <= tables
    print("beta schema tables: ok")

    # Records without a valid creator fall back to the configured creator.
    row = conn.execute("SELECT * FROM beta_access_codes WHERE code='FALLBACK'").fetchone()
    assert app.beta_code_inviter(conn, row) == CREATOR
    assert app.beta_code_state(row) == "ok"
    assert app.resolve_beta_code(conn, "openc0de")["code"] == "OPENC0DE"
    assert app.resolve_beta_code(conn, "PAUSED1") is None
    print("beta code state/helper rules: ok")

    # Invalid / paused / expired beta codes do not consume uses.
    cap = call("redeem_referral", conn, U1, {"code": "NOPE0000"})
    assert cap["status"] == 400, cap
    cap = call("redeem_referral", conn, U1, {"code": "PAUSED1"})
    assert cap["status"] == 400, cap
    cap = call("redeem_referral", conn, U1, {"code": "EXPIRED1"})
    assert cap["status"] == 400, cap
    assert conn.execute("SELECT uses FROM beta_access_codes WHERE code='PAUSED1'").fetchone()["uses"] == 0
    assert conn.execute("SELECT uses FROM beta_access_codes WHERE code='EXPIRED1'").fetchone()["uses"] == 0
    assert conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (U1,)).fetchone()["invited_by"] is None
    print("paused/expired/invalid beta codes rejected: ok")

    # Case-insensitive redemption, use counting, redemption row and audit entry.
    cap = call("redeem_referral", conn, U1, {"code": "founders"})
    assert cap["status"] == 200 and cap["obj"]["ok"] is True and cap["obj"].get("beta") is True, cap
    u = cap["obj"]["user"]
    assert u["canMatchmake"] is True and u["canVouch"] is False and u["accessCode"] == ""
    assert u["referredBy"]["display_name"] == "Owner"
    row = conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (U1,)).fetchone()
    assert row["invited_by"] == CREATOR
    bc = conn.execute("SELECT uses, last_used_at FROM beta_access_codes WHERE code='FOUNDERS'").fetchone()
    assert bc["uses"] == 1 and bc["last_used_at"] > 0
    red = conn.execute("SELECT code FROM beta_code_redemptions WHERE steamid64=?", (U1,)).fetchone()
    assert red and red["code"] == "FOUNDERS"
    audit = conn.execute("SELECT action, detail FROM audit_log WHERE actor=? ORDER BY id DESC LIMIT 1", (U1,)).fetchone()
    assert audit["action"] == "redeem-beta-code" and audit["detail"] == "FOUNDERS"
    print("beta code redemption + attribution + audit: ok")

    # Second use succeeds; exhausted code is rejected and uses stay capped.
    cap = call("redeem_referral", conn, U2, {"code": "FOUNDERS"})
    assert cap["status"] == 200 and cap["obj"]["user"]["canMatchmake"] is True, cap
    assert conn.execute("SELECT uses FROM beta_access_codes WHERE code='FOUNDERS'").fetchone()["uses"] == 2
    cap = call("redeem_referral", conn, U3, {"code": "FOUNDERS"})
    assert cap["status"] == 400, cap
    assert conn.execute("SELECT uses FROM beta_access_codes WHERE code='FOUNDERS'").fetchone()["uses"] == 2
    assert conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (U3,)).fetchone()["invited_by"] is None
    # Already-unlocked accounts are blocked before consuming another code.
    cap = call("redeem_referral", conn, U1, {"code": "OPENC0DE"})
    assert cap["status"] == 409, cap
    cap = call("redeem_referral", conn, CREATOR, {"code": "OPENC0DE"})
    assert cap["status"] == 409, cap
    assert conn.execute("SELECT uses FROM beta_access_codes WHERE code='OPENC0DE'").fetchone()["uses"] == 0
    # Fallback inviter resolves to a real user.
    cap = call("redeem_referral", conn, U4, {"code": "FALLBACK"})
    assert cap["status"] == 200, cap
    assert conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (U4,)).fetchone()["invited_by"] == CREATOR
    print("beta code use limit + existing access guards: ok")

    # /api/invite/check recognizes beta codes and still reports personal codes.
    cap = api_get("/api/invite/check", {"code": ["OPENC0DE"]})
    assert cap["status"] == 200 and cap["obj"]["valid"] is True and cap["obj"].get("beta") is True, cap
    cap = api_get("/api/invite/check", {"code": ["PAUSED1"]})
    assert cap["status"] == 200 and cap["obj"]["valid"] is False, cap
    print("invite check includes beta codes: ok")

    # Public RSVP: anonymous needs contact; sanitize/truncate; store window key.
    cap = call("beta_rsvp", conn, None, {"steam_name": "Anon Player", "region": "EU", "window": "jan16-eu", "has_gear": True}, ip="10.9.0.1")
    assert cap["status"] == 400, cap
    payload = {
        "steam_name": "  Anon   Player  ", "contact": "discord: anon#0001", "region": "eu", "window": "JAN16-EU",
        "timezone": "Germany (CET)", "source": "Discord", "note": "line1\nline2\x00", "has_gear": True, "website": "",
    }
    cap = call("beta_rsvp", conn, None, payload, ip="10.9.0.2")
    assert cap["status"] == 200 and cap["obj"]["ok"] is True and cap["obj"]["window"] == "jan16-eu", cap
    row = conn.execute("SELECT * FROM beta_signups ORDER BY id DESC LIMIT 1").fetchone()
    assert row["steam_name"] == "Anon Player" and row["contact"] == "discord: anon#0001"
    assert row["region"] == "EU" and row["window_key"] == "jan16-eu" and row["has_gear"] == 1
    assert row["note"] == "line1 line2" and row["user_steamid64"] == ""
    # Signed-in RSVP does not require contact and records the SteamID.
    cap = call("beta_rsvp", conn, U5, {"steam_name": "Player 5", "contact": "", "region": "NA", "window": "jan16-na", "has_gear": "on"}, ip="10.9.0.3")
    assert cap["status"] == 200, cap
    row = conn.execute("SELECT * FROM beta_signups ORDER BY id DESC LIMIT 1").fetchone()
    assert row["user_steamid64"] == U5 and row["contact"] == "" and row["window_key"] == "jan16-na"
    # Invalid fields rejected.
    for bad in (
        {"steam_name": "X", "contact": "c", "region": "NA", "window": "jan16-na", "has_gear": True},
        {"steam_name": "Valid Name", "contact": "c", "region": "MARS", "window": "jan16-na", "has_gear": True},
        {"steam_name": "Valid Name", "contact": "c", "region": "NA", "window": "nope", "has_gear": True},
        {"steam_name": "Valid Name", "contact": "c", "region": "NA", "window": "jan16-na", "has_gear": False},
    ):
        cap = call("beta_rsvp", conn, None, bad, ip="10.9.0.4")
        assert cap["status"] == 400, (bad, cap)
    before = conn.execute("SELECT COUNT(*) FROM beta_signups").fetchone()[0]
    cap = call("beta_rsvp", conn, None, {"steam_name": "Bot", "contact": "x", "region": "NA", "window": "jan16-na", "has_gear": True, "website": "http://spam"}, ip="10.9.0.5")
    assert cap["status"] == 200 and conn.execute("SELECT COUNT(*) FROM beta_signups").fetchone()[0] == before
    # Long fields are capped.
    cap = call("beta_rsvp", conn, None, {"steam_name": "A" * 200, "contact": "C" * 300, "region": "ASIA", "window": "jan17-asia", "timezone": "T" * 100, "source": "S" * 100, "note": "N" * 900, "has_gear": True}, ip="10.9.0.6")
    assert cap["status"] == 200
    row = conn.execute("SELECT * FROM beta_signups ORDER BY id DESC LIMIT 1").fetchone()
    assert len(row["steam_name"]) == 64 and len(row["contact"]) == 160 and len(row["timezone"]) == 60
    assert len(row["source"]) == 80 and len(row["note"]) == 500
    print("beta RSVP validation, sanitization, honeypot: ok")

    # Rate limit per IP.
    for i in range(10):
        call("beta_rsvp", conn, None, {"steam_name": "Rate", "contact": "x", "region": "NA", "window": "jan16-na", "has_gear": True}, ip="10.9.9.9")
    cap = call("beta_rsvp", conn, None, {"steam_name": "Rate", "contact": "x", "region": "NA", "window": "jan16-na", "has_gear": True}, ip="10.9.9.9")
    assert cap["status"] == 429, cap
    print("beta RSVP rate limit: ok")

# ---- HTTP routing: GET /beta serves beta.html; POST /api/beta/rsvp is public ----
cap = {}
h = object.__new__(app.Handler)
h.path = "/beta"
h.headers = {"Host": "127.0.0.1:8798"}
h.access_ok = lambda: True
h.send_html = lambda name, status=200: cap.update(page=name, status=status)
h.send_gate = lambda status=403, wrong=False, next_path="/": cap.update(gate=status)
h.do_GET()
assert cap.get("page") == "beta.html" and cap.get("status") == 200, cap
body = json.dumps({
    "steam_name": "Route Tester", "contact": "discord: route", "region": "EU",
    "window": "jan16-eu", "timezone": "CET", "source": "route test", "note": "",
    "has_gear": True, "website": "",
}).encode("utf-8")
h = object.__new__(app.Handler)
h.path = "/api/beta/rsvp"
h.headers = {
    "Host": "127.0.0.1:8798", "Origin": "http://127.0.0.1:8798",
    "Content-Type": "application/json", "Content-Length": str(len(body)),
}
h.client_address = ("10.9.8.1", 12345)
h.rfile = io.BytesIO(body)
cap = {}
h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
h.do_POST()
assert cap.get("status") == 200 and cap["obj"].get("ok") is True, cap
with db.connect() as conn:
    row = conn.execute("SELECT steam_name, window_key FROM beta_signups WHERE steam_name='Route Tester'").fetchone()
    assert row and row["window_key"] == "jan16-eu"
print("beta page route + public RSVP POST route: ok")

# ---- static wiring ----
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")

assert app.PUBLIC_PAGES.get("/beta") == "beta.html"
beta_html = text("static/beta.html")
for needle in (
    'data-theme="dark"', 'rel="canonical" href="https://www.queuedcs.com/beta"',
    '<h1>Be part of the <span class="beta-gold">beta test</span></h1>',
    "Queued is an invite only, browser only CS2 solo queue matchmaking system. We're running <strong>Queue Nights</strong> to get real matches going. Free to play. Steam profile + CS2 account + a mic required.",
    "Saturday, January 16, 2027", "20:00 CET", "01:00 UTC Sunday", "13:00 UTC",
    "Free to join. Submit this and we'll follow up on Discord with your limited use beta code and final confirmation. Don't have Discord?",
    "Join the Queued Discord or make a Queued profile so we can reach you.",
    "<h2>Be ready for beta test</h2>",
    "<div class=\"eyebrow\">Founders' Beta Night</div>",
    'class="beta-discord-ic"', 'M20.317 4.37',
    "send your limited use beta code before the queue night",
    "Stable internet connection. (no download or EXE needed)",
    "verify voice check before play page.",
    "60–90 minutes</strong> for queue, map veto and the match.",
    "I have CS2 installed and a working mic + headset, and I'll finish the Before Play voice check before the window.</span>",
    'id="beta-access-panel"', 'id="beta-rsvp-form"', 'id="beta-name"', 'id="beta-contact"',
    'id="beta-region"', 'id="beta-window"', 'id="beta-timezone"', 'id="beta-source"', 'id="beta-note"',
    'id="beta-gear"', 'id="beta-website"', 'id="beta-rsvp-success"',
    'value="jan16-eu"', 'value="jan16-na"', 'value="jan17-asia"', 'value="jan23-next"',
    'name="website"', 'class="panel beta-needs-panel"', 'class="check-row beta-gear-check"',
):
    assert needle in beta_html, "beta.html missing " + needle
for gone in (
    "Be one of the first", "10 players.", "Founders' Queue Nights",
    "No fake matches. No fake players.", 'id="beta-hero-status"', "beta-hero-note",
    "<span class=\"pill pill-muted\">Founders' Beta</span>",
    "How it works", "Four steps to the first match", "What we're testing",
    "Real queue. Real server. Real ELO.", "limited-use", "beta-two-col", "beta-step-grid",
    "finish the Before Play voice check before your window.", "accept, map veto, connecting and the match",
    "add your Steam profile", "before the window. *", "Ready on the night", "Founders' Queue Night",
    "/assets/steam.svg", "A browser — no Queued download or EXE, and no separate anti-cheat client",
):
    assert gone not in beta_html, "beta.html still has removed beta copy/section: " + gone
assert "<script>" not in beta_html and "<script " in beta_html
assert 'href="/beta"' not in beta_html.split("</head>")[0]

app_js = text("static/js/app.js")
assert '<a href="/beta">Beta Test</a>' in app_js, "footer should link to /beta"
nav_items_block = app_js[app_js.index("const items = ["):app_js.index("];", app_js.index("const items = ["))]
assert "/beta" not in nav_items_block and "Beta Test" not in nav_items_block, "beta page must not be in header nav"
footer_block = app_js[app_js.index("site-footer"):app_js.index("toastWrap", app_js.index("site-footer"))]
assert '<a href="/beta">Beta Test</a>' in footer_block, "Beta Test link must be in footer links"

beta_js = text("static/js/beta.js")
for needle in (
    "/api/referral", "/api/beta/rsvp", "beta-code-input", "beta-code-submit", "beta-access-panel",
    "beta-rsvp-form", "beta-rsvp-success", "Q.steamButton('Sign in with Steam', '/beta')",
    "WINDOW_LABELS", "jan16-eu", "jan17-asia", "jan23-next", "has_gear", "website",
    "Sign in with Steam, then enter your beta code on this page or in the Play page access gate. (Queued will never ask for your steam username or password)",
):
    assert needle in beta_js, "beta.js missing " + needle
for gone in ("renderMatchCount", "beta-hero-status", "limited-use", "Sign-in only shares your public SteamID64, name and avatar - never your Steam password."):
    assert gone not in beta_js, "beta.js still has removed beta wiring/copy: " + gone

css = text("static/css/app.css")
for needle in (
    ".beta-hero { display: grid;", ".beta-status-card {", ".beta-needs-panel {",
    ".beta-discord-ic { width: 22px; height: 22px; flex: none; display: block; color: #fff; }",
    ".beta-form-grid { display: grid; grid-template-columns: 1fr 1fr;",
    ".beta-gear-check {", '.beta-gear-check input[type="checkbox"] {',
    '.beta-gear-check input[type="checkbox"]:checked {', ".beta-form-actions {",
    "flex-direction: column; align-items: center; justify-content: center;",
    ".beta-honeypot { position: absolute; left: -9999px;",
    ".beta-rsvp-success[hidden]", "@media (max-width: 980px)",
):
    assert needle in css, "app.css missing beta style " + needle
for gone in (".beta-step-grid", ".beta-hero-note", ".beta-two-col", ".beta-region-pills"):
    assert gone not in css, "app.css still has removed beta style " + gone
h1_start = css.index(".beta-hero-copy h1 {")
h1_rule = css[h1_start:css.index("}", h1_start)]
assert "white-space: nowrap;" in h1_rule and "clamp(22px, 4.2vw, 55px)" in h1_rule, "beta hero title must stay on one line"
gear_start = css.index(".beta-gear-check {")
gear_rule = css[gear_start:css.index("}", gear_start)]
assert "border: 0;" in gear_rule and "background: none;" in gear_rule and "padding: 0;" in gear_rule, "beta gear checkbox must not sit inside a boxed container"

print("beta page + footer-only link + JS/CSS wiring: ok")
print("BETA TEST: ALL PASS")
