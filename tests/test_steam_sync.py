"""Steam profile auto-sync (name/avatar/url), retry healing, and optional custom profile photo."""
import base64
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import db  # noqa: E402
import steam_auth  # noqa: E402

TMP = Path("/tmp/qsteamsynctest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
app.AVATAR_DIR = TMP / "avatars"
app.AVATAR_DIR.mkdir(parents=True, exist_ok=True)

U_BROKEN = "76561198000090001"
U_CUSTOM_NAME = "76561198000090002"
U_CUSTOM_AVATAR = "76561198000090003"
U_REAL_STEAM_NAME = "76561198000090004"
NEW_SID = "76561198000090005"
now = db.now()
captured = {}

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
STEAM_NAME = "Ry"
STEAM_AVATAR = "https://avatars.fastly.steamstatic.com/abc123_full.jpg"
STEAM_NEW_AVATAR = "https://avatars.fastly.steamstatic.com/new456_full.jpg"

# Steam XML fetch retries once after a transient failure and keeps real name/avatar/vanity URL.
class _FakeResp:
    def __init__(self, raw):
        self.raw = raw
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def read(self, n=-1):
        return self.raw

_xml = (b"<profile><steamID>Ry</steamID>"
        b"<avatarFull>https://avatars.fastly.steamstatic.com/abc123_full.jpg</avatarFull>"
        b"<customURL>djlarsu</customURL></profile>")
_calls = {"n": 0}
def _flaky_urlopen(req, timeout=0):
    _calls["n"] += 1
    if _calls["n"] == 1:
        raise OSError("transient steam timeout")
    return _FakeResp(_xml)
_saved_open = steam_auth.urllib.request.urlopen
_saved_sleep = steam_auth.time.sleep
try:
    steam_auth.urllib.request.urlopen = _flaky_urlopen
    steam_auth.time.sleep = lambda _: None
    _saved_key = app.CFG.get("STEAM_API_KEY", "")
    app.CFG["STEAM_API_KEY"] = ""
    _p = steam_auth.fetch_steam_profile("76561198000090005")
finally:
    steam_auth.urllib.request.urlopen = _saved_open
    steam_auth.time.sleep = _saved_sleep
    app.CFG["STEAM_API_KEY"] = _saved_key
assert _calls["n"] == 2, _calls
assert _p["display_name"] == "Ry" and _p["avatar"] == STEAM_AVATAR
assert _p["steam_profile_url"] == "https://steamcommunity.com/id/djlarsu"
print("Steam XML fetch retry + profile fields: ok")


def add_user(conn, sid, qid, name, custom_name=0, avatar="", custom_avatar=0):
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,custom_name,avatar,custom_avatar,"
        "created_at,last_seen_at,region) VALUES (?,?,?,?,?,?,?,?,?,'NA')",
        (sid, qid, f"STEAM{qid:03d}", name, custom_name, avatar, custom_avatar, now, now),
    )


def handler():
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    h.current_user = lambda conn: (None, None)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status, kind="json")
    h.send_redirect = lambda loc, headers=None, status=303: captured.update(loc=loc, status=status, kind="redirect")
    h.send_bytes = lambda body, status=200, ctype="text/plain", extra=None: captured.update(
        body=body, status=status, ctype=ctype, extra=extra, kind="bytes"
    )
    return h


def call_get(path):
    captured.clear()
    h = handler()
    h.api_get(path, {})
    return captured


def fake_fetch(steamid):
    if steamid == U_BROKEN:
        return {"display_name": STEAM_NAME, "avatar": STEAM_AVATAR, "country": "US",
                "steam_profile_url": "https://steamcommunity.com/id/ry"}
    if steamid == U_CUSTOM_NAME:
        return {"display_name": "Steam Should Not Overwrite", "avatar": STEAM_AVATAR, "country": "",
                "steam_profile_url": "https://steamcommunity.com/id/custom"}
    if steamid == U_CUSTOM_AVATAR:
        return {"display_name": STEAM_NAME, "avatar": STEAM_NEW_AVATAR, "country": "",
                "steam_profile_url": "https://steamcommunity.com/id/ry2"}
    if steamid == NEW_SID:
        return {"display_name": STEAM_NAME, "avatar": STEAM_AVATAR, "country": "US",
                "steam_profile_url": "https://steamcommunity.com/id/ry"}
    return {}


with db.connect() as conn:
    main_conn = conn
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    assert "custom_avatar" in cols
    add_user(conn, U_BROKEN, 1, "Player")
    add_user(conn, U_CUSTOM_NAME, 2, "My Custom Name", custom_name=1)
    add_user(conn, U_CUSTOM_AVATAR, 3, "Player", avatar="/api/avatar/x?v=1", custom_avatar=1)
    add_user(conn, U_REAL_STEAM_NAME, 4, "Steam Engine", avatar=STEAM_AVATAR)
    conn.commit()

    assert app.steam_placeholder_name("Steam 1234") is True
    assert app.steam_placeholder_name("Steam Engine") is False
    assert app.display_of({"display_name": "Steam Engine"}) == "Steam Engine"
    assert app.display_of({"display_name": "Steam 1234"}) == "Player"
    print("placeholder name detection: ok")

    saved_fetch = app.fetch_steam_profile
    saved_verify = app.verify_openid
    try:
        app.fetch_steam_profile = fake_fetch
        # Background heal: fills missing Steam name/avatar/url but never overwrites custom name/avatar.
        app.refresh_steam_names()
        with db.connect() as conn:
            r = conn.execute("SELECT * FROM users WHERE steamid64=?", (U_BROKEN,)).fetchone()
            assert r["display_name"] == STEAM_NAME and r["avatar"] == STEAM_AVATAR
            assert r["country"] == "US" and r["steam_profile_url"] == "https://steamcommunity.com/id/ry"
            r2 = conn.execute("SELECT * FROM users WHERE steamid64=?", (U_CUSTOM_NAME,)).fetchone()
            assert r2["display_name"] == "My Custom Name" and r2["custom_name"] == 1
            assert r2["avatar"] == STEAM_AVATAR, "missing Steam avatar should still fill when photo is not custom"
            r3 = conn.execute("SELECT * FROM users WHERE steamid64=?", (U_CUSTOM_AVATAR,)).fetchone()
            assert r3["avatar"] == "/api/avatar/x?v=1" and r3["custom_avatar"] == 1
            assert r3["display_name"] == STEAM_NAME, "placeholder Steam name should fill even with custom photo"
            r4 = conn.execute("SELECT * FROM users WHERE steamid64=?", (U_REAL_STEAM_NAME,)).fetchone()
            assert r4["display_name"] == "Steam Engine"
        print("refresh fills missing Steam info while preserving custom name/avatar: ok")

        # Retry helper succeeds on a later attempt and never clobbers custom display name.
        attempts = {"n": 0}
        def flaky(sid):
            attempts["n"] += 1
            if attempts["n"] < 2:
                return {}
            return {"display_name": "Retry Name", "avatar": STEAM_NEW_AVATAR, "country": "", "steam_profile_url": ""}
        app.fetch_steam_profile = flaky
        with db.connect() as conn:
            conn.execute("UPDATE users SET display_name='Player', avatar='', custom_name=0, custom_avatar=0 WHERE steamid64=?", (U_BROKEN,))
            conn.commit()
        saved_sleep = app.time.sleep
        app.time.sleep = lambda _: None
        try:
            assert app.refresh_steam_user(U_BROKEN, attempts=3) is True
        finally:
            app.time.sleep = saved_sleep
        assert attempts["n"] == 2
        with db.connect() as conn:
            r = conn.execute("SELECT display_name, avatar FROM users WHERE steamid64=?", (U_BROKEN,)).fetchone()
            assert r["display_name"] == "Retry Name" and r["avatar"] == STEAM_NEW_AVATAR
        print("refresh retry healing: ok")

        app.fetch_steam_profile = fake_fetch
        # New Steam sign-in callback automatically stores name/avatar/country/profile URL.
        app.verify_openid = lambda q, base: q.get("test_steamid", "")
        captured.clear()
        h = handler()
        h.steam_callback({"next": ["/lobby"], "openid.response_nonce": ["steam-sync-nonce-1"],
                          "test_steamid": [NEW_SID]})
        assert captured.get("status") == 303 and captured.get("kind") == "redirect"
        with db.connect() as conn:
            r = conn.execute("SELECT * FROM users WHERE steamid64=?", (NEW_SID,)).fetchone()
            assert r and r["display_name"] == STEAM_NAME and r["avatar"] == STEAM_AVATAR
            assert r["country"] == "US" and r["steam_profile_url"] == "https://steamcommunity.com/id/ry"
            assert r["custom_name"] == 0 and r["custom_avatar"] == 0
        print("new account sign-in auto-fills Steam name/avatar/url: ok")

        # Existing account refresh keeps custom name, updates Steam avatar unless custom photo is set.
        captured.clear()
        h = handler()
        h.profile_update(main_conn, NEW_SID, {"display_name": "Ry Custom"})
        with db.connect() as conn:
            r = conn.execute("SELECT display_name, custom_name FROM users WHERE steamid64=?", (NEW_SID,)).fetchone()
            assert r["display_name"] == "Ry Custom" and r["custom_name"] == 1

        def updated_fetch(sid):
            return {"display_name": "Steam Renamed", "avatar": STEAM_NEW_AVATAR, "country": "",
                    "steam_profile_url": "https://steamcommunity.com/id/ry"}
        app.fetch_steam_profile = updated_fetch
        captured.clear()
        h = handler()
        h.steam_callback({"next": ["/lobby"], "openid.response_nonce": ["steam-sync-nonce-2"],
                          "test_steamid": [NEW_SID]})
        with db.connect() as conn:
            r = conn.execute("SELECT display_name, avatar, custom_name, custom_avatar FROM users WHERE steamid64=?", (NEW_SID,)).fetchone()
            assert r["display_name"] == "Ry Custom" and r["custom_name"] == 1, "custom display name must survive login"
            assert r["avatar"] == STEAM_NEW_AVATAR and r["custom_avatar"] == 0, "Steam avatar updates while not custom"

        # Blank display name resets to Steam sync immediately.
        captured.clear()
        h = handler()
        h.profile_update(main_conn, NEW_SID, {"display_name": ""})
        with db.connect() as conn:
            r = conn.execute("SELECT display_name, custom_name FROM users WHERE steamid64=?", (NEW_SID,)).fetchone()
            assert r["custom_name"] == 0 and r["display_name"] == "Steam Renamed"
        print("custom display name persists; blank resets to Steam name: ok")

        # Custom profile photo upload overrides Steam and survives refresh/login; reset restores Steam photo.
        app.fetch_steam_profile = fake_fetch
        captured.clear()
        h = handler()
        h.upload_avatar(main_conn, NEW_SID, {"mime": "image/png", "data": base64.b64encode(PNG).decode()})
        print("avatar upload:", captured.get("status"), captured.get("obj", {}).get("url"))
        assert captured.get("status") == 200 and captured["obj"]["url"].startswith("/api/avatar/" + NEW_SID)
        custom_url = captured["obj"]["url"]
        with db.connect() as conn:
            r = conn.execute("SELECT avatar, custom_avatar FROM users WHERE steamid64=?", (NEW_SID,)).fetchone()
            assert r["avatar"] == custom_url and r["custom_avatar"] == 1
        assert (app.AVATAR_DIR / (NEW_SID + ".png")).is_file()
        call_get("/api/avatar/" + NEW_SID)
        assert captured.get("status") == 200 and captured.get("body") == PNG and captured.get("ctype") == "image/png"

        # Steam sync must not overwrite the custom uploaded photo.
        app.refresh_steam_names()
        captured.clear()
        h = handler()
        h.steam_callback({"next": ["/lobby"], "openid.response_nonce": ["steam-sync-nonce-3"],
                          "test_steamid": [NEW_SID]})
        with db.connect() as conn:
            r = conn.execute("SELECT avatar, custom_avatar FROM users WHERE steamid64=?", (NEW_SID,)).fetchone()
            assert r["avatar"] == custom_url and r["custom_avatar"] == 1, "custom photo must survive Steam sync"
        # Invalid upload rejected.
        captured.clear()
        h = handler()
        h.upload_avatar(main_conn, NEW_SID, {"mime": "text/plain", "data": base64.b64encode(b"hello").decode()})
        assert captured.get("status") == 400
        # Reset back to Steam photo.
        captured.clear()
        h = handler()
        h.reset_avatar(main_conn, NEW_SID, {})
        assert captured.get("status") == 200
        with db.connect() as conn:
            r = conn.execute("SELECT avatar, custom_avatar FROM users WHERE steamid64=?", (NEW_SID,)).fetchone()
            assert r["custom_avatar"] == 0 and r["avatar"] == STEAM_AVATAR
        assert not (app.AVATAR_DIR / (NEW_SID + ".png")).exists()
        print("custom photo upload/serve/persist/reset: ok")
    finally:
        app.fetch_steam_profile = saved_fetch
        app.verify_openid = saved_verify

# Static wiring: auto-sync helpers, periodic loop, customize profile photo controls.
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_py = text("app.py")
for needle in (
    "def sync_steam_profile_fields", "def refresh_steam_user", "def steam_sync_loop",
    "refresh_steam_user, args=(steamid, 3)", "target=steam_sync_loop",
    "custom_avatar", "def upload_avatar", "def reset_avatar",
    'path == "/api/avatar"', 'path == "/api/avatar/reset"', 'path.startswith("/api/avatar/")',
    "custom_name=0", "sync_name_from_steam",
):
    assert needle in app_py, "app.py missing Steam sync/avatar wiring " + needle
auth_py = text("steam_auth.py")
for needle in ("for attempt in range(2):", "time.sleep(0.4)", "avatarMedium", "avatarFull"):
    assert needle in auth_py, "steam_auth.py missing retry/avatar fallback " + needle
db_py = text("db.py")
assert "custom_avatar INTEGER NOT NULL DEFAULT 0" in db_py and '"custom_avatar": "INTEGER NOT NULL DEFAULT 0"' in db_py
profile_js = text("static/js/profile.js")
for needle in (
    'id="avatar-file"', 'id="avatar-reset"', 'id="avatar-msg"', "avatar-edit-preview",
    "/api/avatar", "/api/avatar/reset", "Use Steam photo", "Using your Steam photo automatically.",
    "p.customAvatar", "setAvatarPreview",
):
    assert needle in profile_js, "profile.js missing customize photo control " + needle
css = text("static/css/app.css")
for needle in (".avatar-edit-row", ".avatar-edit-preview", ".avatar-edit-controls"):
    assert needle in css, "app.css missing avatar edit style " + needle
print("steam auto-sync + custom photo static wiring: ok")
print("STEAM SYNC TEST: ALL PASS")
