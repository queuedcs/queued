"""Official company profile: server-flagged account, no stats, no elevated permissions, curated links."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import db  # noqa: E402

TMP = Path("/tmp/qofficialtest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()

OFFICIAL = "76561198000060001"
REGULAR = "76561198000060002"
VIEWER = "76561198000060003"

saved_cfg = {k: app.CFG.get(k, "") for k in ("OFFICIAL_STEAMID64", "CREATOR_STEAMID64", "STAFF_STEAMID64")}
app.CFG["OFFICIAL_STEAMID64"] = OFFICIAL
app.CFG["CREATOR_STEAMID64"] = VIEWER
app.CFG["STAFF_STEAMID64"] = ""

captured = {}


def add_user(conn, sid, qid, name, vanity):
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,vanity,created_at,last_seen_at,region,elo,peak_elo,avatar) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (sid, qid, "OFF" + str(qid).zfill(5), name, vanity, now, now, "NA", 1000, 1000, "/assets/steam.svg"),
    )


def new_handler(uid=None):
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    if uid is not None:
        h.current_user = lambda conn: (uid, "tok")
    return h


def api_get(uid, path, q=None):
    captured.clear()
    h = new_handler(uid)
    h.api_get(path, q or {})
    return captured.get("status"), captured.get("obj")


try:
    with db.connect() as conn:
        conn.executescript(db.SCHEMA)
        db.migrate(conn)
        add_user(conn, OFFICIAL, 61, "Queuedcs", "queuedcs")
        add_user(conn, REGULAR, 62, "Regular", "regular")
        add_user(conn, VIEWER, 63, "Viewer", "viewer")
        conn.commit()

        assert app.is_official_account(OFFICIAL) is True
        assert app.is_official_account(REGULAR) is False
        # Visual identity only: official account keeps normal permissions.
        assert app.is_creator(OFFICIAL) is False and app.is_staff(OFFICIAL) is False
        assert app.has_full_access(OFFICIAL) is False

        st, data = api_get(None, "/api/profile/" + OFFICIAL)
        assert st == 200, (st, data)
        prof = data["profile"]
        assert prof["isOfficial"] is True
        assert prof["display_name"] == "Queuedcs" and prof["vanity"] == "queuedcs"
        assert prof["isCreator"] is False and prof["isStaff"] is False
        assert prof["stats"]["matches"] == 0

        st, reg = api_get(None, "/api/profile/" + REGULAR)
        assert st == 200 and reg["profile"]["isOfficial"] is False

        st, signed = api_get(OFFICIAL, "/api/profile/" + OFFICIAL)
        assert st == 200 and signed["profile"]["isOwn"] is True and signed["profile"]["isOfficial"] is True
        st, seen = api_get(VIEWER, "/api/profile/" + OFFICIAL)
        assert st == 200 and seen["profile"]["isOwn"] is False and seen["profile"]["isOfficial"] is True

    app_py = (ROOT / "app.py").read_text(encoding="utf-8")
    for needle in ("def is_official_account", 'CFG.get("OFFICIAL_STEAMID64"', 'profile["isOfficial"] = is_official_account(target)'):
        assert needle in app_py, "app.py missing official profile wiring " + needle
    assert app_py.index("profile[\"isOfficial\"] = is_official_account(target)") < app_py.index("def friend_action(")
    from config import DEFAULTS
    assert DEFAULTS.get("OFFICIAL_STEAMID64") == "76561198579589851"

    profile_js = (ROOT / "static" / "js" / "profile.js").read_text(encoding="utf-8")
    assert "if (p.isOfficial)" in profile_js
    assert "function officialProfileHtml" in profile_js
    official_js = profile_js[profile_js.index("function officialProfileHtml"):profile_js.index("function renderRip")]
    for needle in ("official-banner", "official-verified",
                   "official-link-grid", "official-promo-grid", "Queue up", "How it works",
                   "/how-it-works", "/leaderboard", "/forum", "/friends", "/shop", "/upgrade", "/support",
                   "Queued on Discord.", "Join our community to discuss Queued, make friends and share feedback.", "https://discord.gg/Wc38gUtye", "Join Discord", "official-promo-discord", "Official Queued company profile"):
        assert needle in official_js, "profile.js official profile missing " + needle
    assert 'class="btn btn-lg btn-primary official-queue-btn" href="/lobby">Queue up</a>' in official_js
    assert 'btn-ghost" href="/how-it-works">How it works' not in official_js, "How it works button must not be in the official hero header"
    assert "admin-badge" in official_js and ">Admin</span>" in official_js, "official profile needs the Admin banner"
    assert official_js.index("Q.badgesHtml(badges)") < official_js.index("admin-badge"), "Admin banner must sit next to earned badges (First Blood)"
    normal_js = profile_js[profile_js.index("function render(p)"):]
    assert "admin-badge" not in normal_js, "Admin banner must only render on the official Queuedcs profile"
    for forbidden in ("Overall record", "statCard(", "ELO &amp; radar", "Match history", "profile-layout", "p.elo",
                      "Season rewards", "Top 10. Real CS2 skins.", "Counter-Strike 2 skin rewards", "official-promo-rewards",
                      "official-story", "official-pillars", "official-spec-grid", "What is Queued",
                      "Community first. Trust, honesty, clarity.", "Verified by Steam", "Vouched access",
                      "Captains pick the map", "Confirmed by the server"):
        assert forbidden not in official_js, "official profile should not show removed/stat UI: " + forbidden
    assert "document.title = name + ' · Official Queued Profile'" in profile_js
    assert "profileFriendHtml(p, name)" in profile_js
    assert "(p.isOwn ? '' :" in official_js, "official page must keep ownership permission checks"

    css = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
    for needle in (".official-banner {", ".official-emblem-q", ".official-head {", ".official-verified {",
                   ".official-link-grid {", ".official-promo-grid {", ".official-promo-discord",
                   ".official-promo-yt", ".admin-badge {", ".admin-badge svg {", '@media (max-width: 720px)',
                   "@media (prefers-reduced-motion: reduce)"):
        assert needle in css, "app.css missing official profile style " + needle
    for removed in (".official-story", ".official-pillars", ".official-pillar ", ".official-spec-grid", ".official-spec ",
                    ".official-cta-row .btn-ghost"):
        assert removed not in css, "app.css still has removed official section style " + removed
    for needle in (".official-cta-row { grid-column: 1; justify-self: center; display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; margin-top: 22px; }",
                   ".official-cta-row .official-queue-btn {", "background: #7fb6f0; border-color: #7fb6f0; color: #0b1420;",
                   ".official-wordmark span { position: absolute; left: 100%; top: 0; color: #c8a55e; }",
                   ".official-emblem-q {", "font-size: 174px;"):
        assert needle in css, "app.css missing official hero Queue up style " + needle
    assert "official-emblem-label" not in official_js and "CS2 // SOLO 5V5" not in official_js, "emblem label should be removed"
    assert ".official-emblem-label" not in css, "emblem label style should be removed"
    print("official profile flag, permissions, curated content and styling: ok")
    print("OFFICIAL PROFILE TEST: ALL PASS")
finally:
    for k, v in saved_cfg.items():
        app.CFG[k] = v
