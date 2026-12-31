"""Wave 3 item 10: neutral staff naming and removal of unused preload IPC."""
import base64
import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
import db  # noqa: E402
import app  # noqa: E402
import badges  # noqa: E402
import steam_auth  # noqa: E402

TMP = Path("/tmp/qwave3test")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# --- config compatibility: legacy env key maps to STAFF_STEAMID64 only ---
saved_env, saved_secrets = config.ENV_FILE, config.SECRETS_FILE
try:
    config.SECRETS_FILE = TMP / "missing-secrets.json"
    legacy_id = "76561198811753514"
    creator_id = "76561199879732403"
    config.ENV_FILE = TMP / "legacy.env"
    config.ENV_FILE.write_text(f"COFOUNDER_STEAMID64={legacy_id}\nSTAFF_TITLE=Director of Operations\n", encoding="utf-8")
    cfg = config.load_env()
    print("legacy env -> staff:", cfg.get("STAFF_STEAMID64"), "legacy key gone:", "COFOUNDER_STEAMID64" not in cfg)
    assert cfg["STAFF_STEAMID64"] == legacy_id
    assert "COFOUNDER_STEAMID64" not in cfg
    assert cfg["STAFF_TITLE"] == "Director of Operations"

    config.ENV_FILE = TMP / "both.env"
    config.ENV_FILE.write_text(
        f"COFOUNDER_STEAMID64={legacy_id}\nSTAFF_STEAMID64={creator_id}\n", encoding="utf-8"
    )
    cfg2 = config.load_env()
    print("new env wins:", cfg2.get("STAFF_STEAMID64"))
    assert cfg2["STAFF_STEAMID64"] == creator_id
    assert "COFOUNDER_STEAMID64" not in cfg2
finally:
    config.ENV_FILE, config.SECRETS_FILE = saved_env, saved_secrets

# --- runtime staff privileges ---
db.DB_FILE = TMP / "queued.db"
app.BG_DIR = TMP / "backgrounds"
app.BG_DIR.mkdir(parents=True, exist_ok=True)

CREATOR = "76561199879732403"
STAFF = "76561198811753514"
MEMBER = "76561198000000110"
now = db.now()
app.CFG["CREATOR_STEAMID64"] = CREATOR
app.CFG["STAFF_STEAMID64"] = STAFF
app.CFG["STAFF_TITLE"] = "Director of Operations"

captured = {}
h = object.__new__(app.Handler)
h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    for sid, qid, code, name in ((CREATOR, 1, "W3CODE01", "Owner"), (STAFF, 2, "W3CODE02", "Milky"), (MEMBER, 3, "W3CODE03", "Member")):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,membership) "
            "VALUES (?,?,?,?,?,?,'free')",
            (sid, qid, code, name, now, now),
        )
    for i, cid in enumerate(("bg-grid", "frame-lumen-red", "badge-founder")):
        conn.execute(
            "INSERT INTO cosmetics (id,name,kind,tier,active,sort_order) VALUES (?,?,?,?,1,?)",
            (cid, cid, cid.split("-")[0], "paid", i),
        )
    conn.commit()

    assert app.is_creator(CREATOR) and not app.is_staff(CREATOR)
    assert app.is_staff(STAFF) and not app.is_creator(STAFF)
    assert not app.is_staff(MEMBER)
    assert app.has_full_access(CREATOR) and app.has_full_access(STAFF) and not app.has_full_access(MEMBER)
    assert app.staff_title(STAFF) == "Director of Operations" and app.staff_title(CREATOR) == ""

    su = app.user_public(conn, STAFF)
    print("staff user:", {k: su.get(k) for k in ("isCreator", "isStaff", "staffTitle", "hasPlus", "canMatchmake")})
    assert su["isStaff"] is True and su["isCreator"] is False
    assert su["staffTitle"] == "Director of Operations"
    assert su["hasPlus"] is True and su["canMatchmake"] is True
    assert su["ownedCosmetics"] == app.all_cosmetic_ids(conn)
    assert "isCofounder" not in su and "is_cofounder" not in su

    ou = app.user_public(conn, CREATOR)
    assert ou["isCreator"] is True and ou["isStaff"] is False and ou["staffTitle"] == ""
    assert ou["hasPlus"] is True and ou["ownedCosmetics"] == app.all_cosmetic_ids(conn)

    mu = app.user_public(conn, MEMBER)
    assert mu["isStaff"] is False and mu["isCreator"] is False and mu["hasPlus"] is False
    assert mu["ownedCosmetics"] == [] and mu["canMatchmake"] is False

    ag = app.agent_of(conn, STAFF)
    print("staff agent repr:", {k: ag.get(k) for k in ("isStaff", "staffTitle")})
    assert ag["isStaff"] is True and ag["staffTitle"] == "Director of Operations"
    assert "isCofounder" not in ag

    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 48).decode()
    captured.clear()
    h.upload_background(conn, MEMBER, {"mime": "image/png", "data": png})
    print("member upload:", captured.get("status"), captured.get("obj"))
    assert captured.get("status") == 200, "regular members can upload profile backgrounds"
    captured.clear()
    h.upload_background(conn, STAFF, {"mime": "image/png", "data": png})
    print("staff upload:", captured.get("status"))
    assert captured.get("status") == 200

# --- static naming / IPC audit ---
# Internal "cofounder" naming must not return in app code or frontend assets.
# config.py is the only allowed exception: it maps the legacy env key on load.
for p in sorted(ROOT.glob("*.py")) + sorted((ROOT / "owner").glob("*.py")) + sorted((ROOT / "tools").glob("*.py")):
    if p.name == "config.py" and p.parent == ROOT:
        continue
    assert not re.search(r"cofounder|is_founder", p.read_text(encoding="utf-8"), re.I), f"{p.name}: stale founder naming"
for p in (ROOT / "static").rglob("*"):
    if p.is_file() and p.suffix in (".js", ".html", ".css"):
        assert not re.search(r"cofounder", p.read_text(encoding="utf-8"), re.I), f"{p.name}: stale cofounder naming"

app_js = text("static/js/app.js")
css = text("static/css/app.css")
profile_js = text("static/js/profile.js")
upgrade_js = text("static/js/upgrade.js")
assert "isStaff" in app_js and 'class="pill staff-chip"' in app_js
assert ".staff-chip" in css and ".cofounder-chip" not in css
assert "p.isStaff" in profile_js and "Creator and staff only" not in profile_js
assert "Upload your own background" in profile_js and 'id="bg-file"' in profile_js
assert "u.isStaff" in upgrade_js and "Staff access includes every tier." in upgrade_js

# Browser only: no EXE, app-window, PWA-install or device-code client artifacts/routes.
for gone in ("desktop", ".github/workflows/build-client.yml", "static/client.html",
             "static/client-login.html", "static/js/client.js", "static/js/client-login.js",
             "static/manifest.webmanifest", "static/sw.js", "static/assets/Queued-Client.bat",
             "static/assets/launchers", "owner/grant_client.py"):
    assert not (ROOT / gone).exists(), f"client artifact should be removed: {gone}"
exe_files = [p for p in ROOT.rglob("*") if p.is_file() and p.suffix.lower() == ".exe" and ".git" not in p.parts]
assert not exe_files, "exe files found: " + ", ".join(str(p.relative_to(ROOT)) for p in exe_files[:5])
for rel in ("app.py", "static/js/app.js", "static/js/signin.js", "static/js/lobby.js"):
    body = text(rel)
    for needle in ("/api/client/", "/client-auth", "q_client", "Q.isClient", "Q.inElectron",
                   "Q.openAppWindow", "manifest.webmanifest", "/sw.js"):
        assert needle not in body, f"{rel}: stale client reference {needle}"
for p in (ROOT / "static" / "js").glob("*.js"):
    assert "browserLogin" not in p.read_text(encoding="utf-8"), f"{p.name}: still calls removed IPC"
# --- Low audit fixes ---
# Owner helper saves the Plus link; secrets.json maps legacy staff key.
helper = text("owner/write_queued_config.py")
assert "STRIPE_PAYMENT_LINK_PLUS" in helper
saved_env, saved_secrets = config.ENV_FILE, config.SECRETS_FILE
saved_port = os.environ.get("PORT")
try:
    config.ENV_FILE = TMP / "low.env"
    config.ENV_FILE.write_text("PORT=9001\n", encoding="utf-8")
    config.SECRETS_FILE = TMP / "low-secrets.json"
    config.SECRETS_FILE.write_text(json.dumps({
        "COFOUNDER_STEAMID64": STAFF,
        "STRIPE_PAYMENT_LINK_PLUS": "https://buy.example/plus",
    }), encoding="utf-8")
    os.environ["PORT"] = "0"
    cfg = config.load_env()
    print("low config:", cfg["PORT"], cfg.get("STAFF_STEAMID64"), "legacy key gone:", "COFOUNDER_STEAMID64" not in cfg)
    assert cfg["PORT"] == "9001" and cfg["STAFF_STEAMID64"] == STAFF
    assert "COFOUNDER_STEAMID64" not in cfg
    assert cfg["STRIPE_PAYMENT_LINK_PLUS"] == "https://buy.example/plus"
    os.environ["PORT"] = "9123"
    assert config.load_env()["PORT"] == "9123"
finally:
    config.ENV_FILE, config.SECRETS_FILE = saved_env, saved_secrets
    if saved_port is None:
        os.environ.pop("PORT", None)
    else:
        os.environ["PORT"] = saved_port

# Ticket body limit fits three maximum-size images as base64 plus JSON text.
assert app.MAX_BODY >= 3 * (4 * ((app.MAX_ATTACH_BYTES + 2) // 3)) + 64 * 1024

# Steam OpenID endpoint check rejects a non-Steam endpoint before any network call.
bad_openid = {
    "openid.ns": "http://specs.openid.net/auth/2.0", "openid.mode": "id_res",
    "openid.op_endpoint": "https://evil.example/openid",
    "openid.claimed_id": "https://steamcommunity.com/openid/id/" + MEMBER,
    "openid.identity": "https://steamcommunity.com/openid/id/" + MEMBER,
    "openid.return_to": "http://127.0.0.1:8798/api/auth/steam/callback",
    "openid.response_nonce": "nonce", "openid.assoc_handle": "handle",
    "openid.signed": "signed", "openid.sig": "sig",
}
assert steam_auth.verify_openid(bad_openid, "http://127.0.0.1:8798") is None

# Steam icon cache serves JPG and WebP files, not only PNG.
img_dir = TMP / "steamimg"
img_dir.mkdir(exist_ok=True)
saved_img_dir = app.STEAM_IMG_DIR
app.STEAM_IMG_DIR = img_dir
try:
    jpg_icon, webp_icon = "steamIconABC123", "steamIconABC124"
    (img_dir / (jpg_icon + ".jpg")).write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 16)
    (img_dir / (webp_icon + ".webp")).write_bytes(b"RIFFxxxxWEBP" + b"0" * 16)
    cap2 = {}
    h2 = object.__new__(app.Handler)
    h2.send_json = lambda obj, status=200, headers=None: cap2.update(obj=obj, status=status)
    h2.send_bytes = lambda body, status, ctype, extra=None: cap2.update(body=body, status=status, ctype=ctype)
    h2.steam_item_image(jpg_icon)
    assert cap2["status"] == 200 and cap2["ctype"] == "image/jpeg" and cap2["body"].startswith(b"\xff\xd8")
    cap2.clear()
    h2.steam_item_image(webp_icon)
    assert cap2["status"] == 200 and cap2["ctype"] == "image/webp" and cap2["body"].startswith(b"RIFF")
    print("icon cache jpg/webp: ok")
finally:
    app.STEAM_IMG_DIR = saved_img_dir

with db.connect() as conn:
    # Badges: staff and creator friends have Plus; inviter text matches referrals.
    staff_badges = {b["id"]: b for b in badges.compute_badges(conn, STAFF)}
    assert staff_badges["plus-active"]["earned"] is True
    assert "access code" in staff_badges["inviter"]["desc"]
    mem_badges = {b["id"]: b for b in badges.compute_badges(conn, MEMBER)}
    assert mem_badges["plus-active"]["earned"] is False
    fa, fb = sorted([CREATOR, MEMBER])
    conn.execute(
        "INSERT INTO friends (a,b,status,requested_by,created_at,updated_at) VALUES (?,?,'accepted',?,?,?)",
        (fa, fb, CREATOR, now, now),
    )
    conn.commit()
    mem_badges = {b["id"]: b for b in badges.compute_badges(conn, MEMBER)}
    assert mem_badges["plus-active"]["earned"] is True
    print("badges plus/inviter: ok")

    # Public config hides the server address; match list needs sign-in.
    conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('server_addr','1.2.3.4:27015')")
    conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('matchmaking_open','1')")
    conn.commit()
    assert app.public_config(conn, False)["serverAddr"] == ""
    assert app.public_config(conn, True)["serverAddr"] == "1.2.3.4:27015"

    OTHER = "76561198000000111"
    conn.execute(
        "INSERT OR IGNORE INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,membership) "
        "VALUES (?,?,?,?,?,?,'free')",
        (OTHER, 4, "W3CODE04", "Other", now, now),
    )
    conn.execute(
        "INSERT INTO tickets (id,steamid64,subject,body,created_at) VALUES ('T-LOW',?,'Need help','Details here',?)",
        (MEMBER, now),
    )
    att_dir = TMP / "attachments"
    att_dir.mkdir(exist_ok=True)
    (att_dir / "A-LOW.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    conn.execute(
        "INSERT INTO ticket_attachments (id,ticket_id,steamid64,filename,mime,size,created_at) "
        "VALUES ('A-LOW','T-LOW',?,'A-LOW.png','image/png',40,?)",
        (MEMBER, now),
    )
    conn.commit()

    def api_get_as(who, path):
        cap = {}
        hh = object.__new__(app.Handler)
        hh.headers = {"Cookie": ""}
        hh.client_address = ("127.0.0.1", 10001)
        hh.current_user = lambda c: (who, "tok" if who else None)
        hh.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
        hh.send_bytes = lambda body, status, ctype, extra=None: cap.update(obj=body, status=status)
        hh.api_get(path, {})
        return cap

    saved_att = app.ATTACH_DIR
    app.ATTACH_DIR = att_dir
    try:
        assert api_get_as(None, "/api/config")["obj"]["serverAddr"] == ""
        assert api_get_as(MEMBER, "/api/config")["obj"]["serverAddr"] == "1.2.3.4:27015"
        assert api_get_as(None, "/api/matches")["status"] == 401
        staff_tickets = api_get_as(STAFF, "/api/tickets")
        assert any(t["id"] == "T-LOW" for t in staff_tickets["obj"]["tickets"])
        assert api_get_as(STAFF, "/api/attachments/A-LOW")["status"] == 200
        assert api_get_as(MEMBER, "/api/attachments/A-LOW")["status"] == 200
        assert api_get_as(OTHER, "/api/attachments/A-LOW")["status"] == 403
        print("public config/match list + staff attachments: ok")
    finally:
        app.ATTACH_DIR = saved_att

# Local health check reports ok when SQLite answers.
cap_h = {}
hh = object.__new__(app.Handler)
hh.send_json = lambda obj, status=200, headers=None: cap_h.update(obj=obj, status=status)
hh.healthz()
assert cap_h["status"] == 200 and cap_h["obj"] == {"ok": True}
print("healthz: ok")

print("WAVE 3 TEST: ALL PASS")
