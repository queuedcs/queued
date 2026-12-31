"""Background catalog and profile uploads: every background is free and granted
at account creation except Nebula Drift, which stays paid and must be purchased,
and every signed-in player can upload and change their profile background."""
import base64
import io
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402

TMP = Path("/tmp/qbackgroundstest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

import app  # noqa: E402

app.BG_DIR = TMP / "backgrounds"
app.BG_DIR.mkdir(parents=True, exist_ok=True)

SID = "76561198000000501"
OLD = "76561198000000502"
FREE_BACKGROUNDS = {
    "bg-grid", "bg-vector", "bg-deep", "bg-gilded", "bg-amber", "bg-pulse", "bg-gold-pulse",
}
ALL_BACKGROUNDS = FREE_BACKGROUNDS | {"bg-nebula"}
now = db.now()

captured = {}


def make_handler():
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)

    def send_json(obj, status=200, headers=None):
        captured.update(obj=obj, status=status)

    def send_redirect(loc, headers=None):
        captured.update(loc=loc, status=302, headers=headers)

    h.send_json = send_json
    h.send_redirect = send_redirect
    return h


def post_json(path, body, sid):
    raw = json.dumps(body).encode("utf-8")
    h = object.__new__(app.Handler)
    h.path = path
    h.headers = {
        "Host": "127.0.0.1:8798", "Origin": "http://127.0.0.1:8798",
        "Content-Type": "application/json", "Content-Length": str(len(raw)),
    }
    h.client_address = ("127.0.0.1", 12345)
    h.rfile = io.BytesIO(raw)
    h.current_user = lambda conn: (sid, "tok")
    cap = {}

    def send_json(obj, status=200, headers=None):
        cap.update(obj=obj, status=status)

    h.send_json = send_json
    h.do_POST()
    return cap


def api_get(path, sid=None):
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    h.current_user = lambda conn: (sid, "tok") if sid else (None, None)
    cap = {}

    def send_json(obj, status=200, headers=None):
        cap.update(obj=obj, status=status)

    h.send_json = send_json
    h.api_get(path, {})
    return cap


# 1. Catalog: every background is free except Nebula Drift, which stays paid.
with db.connect() as conn:
    bgs = {
        r["id"]: (r["tier"], r["price_cents"])
        for r in conn.execute("SELECT id,tier,price_cents FROM cosmetics WHERE kind='background' AND active=1")
    }
    assert set(bgs) == ALL_BACKGROUNDS, bgs
    for cid in FREE_BACKGROUNDS:
        assert bgs[cid] == ("free", 0), (cid, bgs[cid])
    assert bgs["bg-nebula"] == ("paid", 99), bgs["bg-nebula"]
print("background catalog: free backgrounds + paid Nebula Drift only: ok")

# 2. New account creation grants every free background, never Nebula Drift.
saved_verify, saved_fetch = app.verify_openid, app.fetch_steam_profile
try:
    app.verify_openid = lambda q, base: q.get("test_steamid", "")
    app.fetch_steam_profile = lambda sid: {
        "display_name": "Background Tester", "avatar": "https://example.invalid/avatar.jpg",
        "country": "US", "steam_profile_url": "https://steamcommunity.com/profiles/" + sid,
    }
    captured.clear()
    h = make_handler()
    h.steam_callback({
        "next": ["/lobby"], "openid.response_nonce": ["bg-test-nonce-1"], "test_steamid": [SID],
    })
    assert captured.get("loc") == "/lobby", captured
finally:
    app.verify_openid, app.fetch_steam_profile = saved_verify, saved_fetch

with db.connect() as conn:
    rows = {
        r["cosmetic_id"]: r["source"]
        for r in conn.execute("SELECT cosmetic_id, source FROM user_cosmetics WHERE steamid64=?", (SID,))
    }
    print("signup background grants:", sorted(rows))
    assert set(rows) == FREE_BACKGROUNDS, rows
    assert all(v == "signup" for v in rows.values())
    assert "bg-nebula" not in rows
    u = app.user_public(conn, SID)
    assert FREE_BACKGROUNDS.issubset(set(u["ownedCosmetics"])), u["ownedCosmetics"]
    assert "bg-nebula" not in u["ownedCosmetics"], "Nebula Drift must not be granted for free"
    assert app.owns_cosmetic(conn, SID, "bg-pulse") and app.owns_cosmetic(conn, SID, "bg-gold-pulse")
    assert not app.owns_cosmetic(conn, SID, "bg-nebula")
print("new account granted all free backgrounds, not Nebula Drift: ok")

# 3. Shop API reports free backgrounds owned and Nebula Drift paid.
cap = api_get("/api/cosmetics", SID)
assert cap["status"] == 200, cap
obj = cap["obj"]
backgrounds = {c["id"]: (c["tier"], c["price_cents"]) for c in obj["cosmetics"] if c["kind"] == "background"}
assert backgrounds == {cid: (("paid", 99) if cid == "bg-nebula" else ("free", 0)) for cid in ALL_BACKGROUNDS}, backgrounds
assert FREE_BACKGROUNDS.issubset(set(obj["owned"])), obj["owned"]
assert "bg-nebula" not in obj["owned"], "Nebula Drift must stay locked until purchased"
print("shop API: all backgrounds free and owned except Nebula Drift: ok")

# 4. Free backgrounds equip immediately; Nebula Drift is rejected until purchased.
cap = post_json("/api/cosmetics/equip", {"id": "bg-pulse"}, SID)
assert cap["status"] == 200 and cap["obj"].get("equipped") == "bg-pulse", cap
cap = post_json("/api/cosmetics/equip", {"id": "bg-gold-pulse"}, SID)
assert cap["status"] == 200 and cap["obj"].get("equipped") == "bg-gold-pulse", cap
cap = post_json("/api/cosmetics/equip", {"id": "bg-nebula"}, SID)
assert cap["status"] == 403 and cap["obj"].get("error") == "cosmetic not owned", cap

with db.connect() as conn:
    h = make_handler()
    captured.clear()
    h.profile_update(conn, SID, {"background": "bg-nebula"})
    row = conn.execute("SELECT background FROM users WHERE steamid64=?", (SID,)).fetchone()
    assert row["background"] == "bg-gold-pulse", "profile save must not equip unowned Nebula Drift"
    captured.clear()
    h.profile_update(conn, SID, {"background": "bg-nebula"})
print("free backgrounds equip, paid Nebula Drift blocked: ok")

# 5. Any regular player can upload a background and use it on their profile.
png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 48).decode()
with db.connect() as conn:
    h = make_handler()
    captured.clear()
    h.upload_background(conn, SID, {"mime": "image/png", "data": png})
    print("regular player upload:", captured.get("status"), captured.get("obj"))
    assert captured.get("status") == 200, captured
    bid = captured["obj"]["id"]

    cap = api_get("/api/backgrounds", SID)
    assert cap["status"] == 200 and len(cap["obj"]["backgrounds"]) == 1, cap
    uploaded = cap["obj"]["backgrounds"][0]
    assert uploaded["id"] == bid and uploaded["active"] is False, uploaded

    captured.clear()
    h.profile_update(conn, SID, {"background": "upload:" + bid})
    row = conn.execute("SELECT background FROM users WHERE steamid64=?", (SID,)).fetchone()
    assert row["background"] == "upload:" + bid
    u = app.user_public(conn, SID)
    assert u["backgroundUrl"] == "/api/backgrounds/" + bid, u.get("backgroundUrl")
print("regular player upload + apply + serve: ok")

# 6. Buying Nebula Drift unlocks equipping it and marks it owned.
with db.connect() as conn:
    conn.execute(
        """INSERT OR IGNORE INTO user_cosmetics
           (steamid64, cosmetic_id, acquired_at, source, source_ref)
           VALUES (?,?,?,'stripe','evt_bg_nebula')""",
        (SID, "bg-nebula", now),
    )
    conn.commit()
cap = post_json("/api/cosmetics/equip", {"id": "bg-nebula"}, SID)
assert cap["status"] == 200 and cap["obj"].get("equipped") == "bg-nebula", cap
with db.connect() as conn:
    row = conn.execute("SELECT background FROM users WHERE steamid64=?", (SID,)).fetchone()
    assert row["background"] == "bg-nebula"
    u = app.user_public(conn, SID)
    assert "bg-nebula" in u["ownedCosmetics"]
print("purchased Nebula Drift equips + unlocks: ok")

# 7. Existing accounts are backfilled on startup while old catalog rows normalize.
with db.connect() as conn:
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,background) "
        "VALUES (?,?,?,?,?,?,'bg-gold-pulse')",
        (OLD, 999, "BGOLD001", "Old Player", now, now),
    )
    conn.execute("UPDATE cosmetics SET tier='paid', price_cents=99 WHERE id IN ('bg-pulse','bg-gold-pulse')")
    conn.execute("DELETE FROM user_cosmetics WHERE steamid64=?", (OLD,))
    conn.commit()
db.init_db()
with db.connect() as conn:
    norm = {
        r["id"]: (r["tier"], r["price_cents"])
        for r in conn.execute("SELECT id,tier,price_cents FROM cosmetics WHERE id IN ('bg-pulse','bg-gold-pulse','bg-nebula')")
    }
    assert norm == {"bg-pulse": ("free", 0), "bg-gold-pulse": ("free", 0), "bg-nebula": ("paid", 99)}, norm
    old_rows = {
        r["cosmetic_id"]
        for r in conn.execute("SELECT cosmetic_id FROM user_cosmetics WHERE steamid64=?", (OLD,))
    }
    assert old_rows == FREE_BACKGROUNDS, old_rows
    assert "bg-nebula" not in old_rows
    row = conn.execute("SELECT background FROM users WHERE steamid64=?", (OLD,)).fetchone()
    assert row["background"] == "bg-gold-pulse", "existing equipped background must remain valid"
print("existing account backfill + migration normalization: ok")

# 8. Front-end wiring: upload UI is present for every player and shop shows the catalog.
profile_src = (ROOT / "static" / "js" / "profile.js").read_text(encoding="utf-8")
assert "Creator and staff only" not in profile_src
assert "Upload your own background" in profile_src and 'id="bg-file"' in profile_src
for needle in (
    'class="field bg-upload-field"', 'id="bg-file-btn"', "Choose background",
    'id="bg-file-name"', "No file chosen", "fileInput.click()",
    "bg-file-btn", "bg-file-name", "bg-upload-msg",
):
    assert needle in profile_src, "missing centered background upload UI: " + needle
assert "await Q.get('/api/backgrounds')" in profile_src
css_src = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
for needle in (
    ".bg-upload-field { align-items: center; text-align: center; }",
    ".bg-upload-field label { text-align: center; }",
    ".bg-file-row { display: flex; align-items: center; justify-content: center; gap: 10px; flex-wrap: wrap; }",
    ".bg-file-btn {\n  min-height: 38px; padding: 8px 18px; border-radius: 999px;",
    ".bg-file-btn:hover { background: var(--accent); border-color: var(--accent); color: #101722;",
    ".bg-upload-msg { text-align: center; max-width: 560px; }",
):
    assert needle in css_src, "app.css missing centered background upload style: " + needle
app_src = (ROOT / "app.py").read_text(encoding="utf-8")
assert "Background uploads are limited to the creator and staff" not in app_src
assert "grant_free_backgrounds(conn, steamid)" in app_src
print("background UI/API wiring: ok")

print("BACKGROUNDS TEST: ALL PASS")
