"""Wave 3 item 10: neutral staff naming and removal of unused preload IPC."""
import base64
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
import db  # noqa: E402
import app  # noqa: E402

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
    assert captured.get("status") == 403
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
assert "p.isStaff" in profile_js and "Creator and staff only" in profile_js
assert "u.isStaff" in upgrade_js and "Staff access includes every tier." in upgrade_js

# The renderer keeps only a static marker bridge: no IPC channel, no preload invoke.
preload = text("desktop/electron/preload.js")
main_js = text("desktop/electron/main.js")
print("preload lines:", len(preload.splitlines()), "main has ipc:", "ipcMain" in main_js)
assert "ipcRenderer" not in preload and "browserLogin" not in preload and "queued:browser-login" not in preload
assert "exposeInMainWorld('queuedClient'" in preload
assert "ipcMain" not in main_js and "queued:browser-login" not in main_js and "net.fetch" not in main_js
assert "require('electron')" in main_js and "preload: path.join(__dirname, 'preload.js')" in main_js
assert "?client=1" not in main_js
for p in (ROOT / "static" / "js").glob("*.js"):
    assert "browserLogin" not in p.read_text(encoding="utf-8"), f"{p.name}: still calls removed IPC"
print("WAVE 3 TEST: ALL PASS")
