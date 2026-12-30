"""Wave 2 audit fixes: duo disable, browser-only sessions, subscription keying, rate limiter."""
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import app  # noqa: E402
import stripe_gate  # noqa: E402
import badges  # noqa: E402

TMP = Path("/tmp/qwave2test")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
app.BG_DIR = TMP / "backgrounds"
app.BG_DIR.mkdir(parents=True, exist_ok=True)
app.CFG["PRIVATE_ACCESS_KEY"] = "wave2-test-access-key"

SID = "76561198000000050"
OTHER = "76561199879732403"
now = db.now()

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    for sid, qid, code, name in ((SID, 1, "W2CODE01", "Tester"), (OTHER, 2, "W2CODE02", "Owner")):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,membership,invited_by) "
            "VALUES (?,?,?,?,?,?,'duo',?)",
            (sid, qid, code, name, now, now, OTHER if sid == SID else ""),
        )
    conn.execute(
        "INSERT INTO subscriptions (stripe_subscription_id, steamid64, status, paid_seconds, updated_at) "
        "VALUES ('sub_w2', ?, 'active', 86400*35, ?)",
        (SID, now),
    )
    conn.commit()


def handler(cookie="", headers=None):
    h = object.__new__(app.Handler)
    h.headers = {"Cookie": cookie, **(headers or {})}
    h.client_address = ("127.0.0.1", 12345)
    h.path = "/"
    cap = {}
    h.send_redirect = lambda loc, hdrs=None: cap.update(loc=loc, headers=hdrs, status=302)
    h.send_json = lambda obj, status=200, hdrs=None: cap.update(obj=obj, status=status, headers=hdrs)
    h.send_bytes = lambda body, status, ctype, extra=None: cap.update(obj=body, status=status, headers=extra)
    h.send_gate = lambda status=403, access=True, path="": cap.update(status=status, gate=True)
    return h, cap


def session_token(conn, sid):
    token = "tok_" + str(sid) + "_" + str(now)
    conn.execute(
        "INSERT INTO sessions (token_hash, steamid64, created_at, expires_at) VALUES (?,?,?,?)",
        (app.hash_token(token), sid, now, now + 90 * 86400),
    )
    conn.commit()
    return token


# --- #8: subscription keying preserves tenure and tier ---
with db.connect() as conn:
    assert badges.paid_months_of(conn, SID) == 1
    assert conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"] == "duo"
print("subscription keying: tenure + membership ok")

# --- #1 + #10: browser sessions can play (no dead client gate); a lobby starts solo and
# becomes a duo lobby only when an accepted friend joins the host's friend slot ---
with db.connect() as conn:
    plain = session_token(conn, SID)
    h, cap = handler("q_session=" + plain)
    h.api_get("/api/me", {})
    assert "clientRequiredForPlay" not in cap["obj"]["config"]
    h, cap = handler("q_session=" + plain)
    h.lobby_create(conn, SID, {"mode": "duo", "region": "NA"}, plain)
    print("duo-mode lobby create:", cap.get("status"), cap.get("obj"))
    assert cap.get("status") == 200 and cap["obj"].get("ok") is True
    row = conn.execute("SELECT state, mode, guest FROM lobbies WHERE id=?", (cap["obj"]["id"],)).fetchone()
    assert row["state"] == "waiting" and row["mode"] == "solo" and row["guest"] is None
    h, cap = handler("q_session=" + plain)
    h.lobby_create(conn, SID, {"mode": "solo", "region": "NA"}, plain)
    print("solo with browser session:", cap.get("status"), cap.get("obj"))
    assert cap.get("status") == 200 and cap["obj"].get("ok") is True
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "duoDisabled" not in app_src and "temporarily disabled" not in app_src

# --- #4 + #9: browser-only auth; no device-code handoff or client session marker ---
assert "client_logins" not in db.SCHEMA and "client_bound" not in db.SCHEMA and "client_member" not in db.SCHEMA
for name in ("client_device", "client_token", "client_approve", "client_approval_nonce", "client_auth"):
    assert not hasattr(app.Handler, name), "removed client route handler still exists: " + name
with db.connect() as conn:
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='client_logins'").fetchone()
    assert "client_bound" not in {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}
    assert "client_member" not in {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    h, cap = handler("q_session=" + plain)
    h.api_get("/api/me", {})
    assert "isClient" not in cap["obj"]
    assert "clientMember" not in cap["obj"]["user"]
    assert "clientInviteOk" not in cap["obj"]["user"]
for gone in ("static/client.html", "static/client-login.html", "static/js/client.js",
             "static/js/client-login.js", "static/manifest.webmanifest", "static/sw.js"):
    assert not (ROOT / gone).exists(), "client artifact returned: " + gone
print("browser-only auth: removed client tables, flags, routes and assets ok")

# --- #4/#9: rate limiting persists in SQLite across in-memory resets ---
app._RATE_INIT.clear()
for i in range(3):
    assert app.rate_ok("ip:127.0.0.1", "wave2-probe", 2, 60) is (i < 2)
app._RATE_INIT.clear()
assert app.rate_ok("ip:127.0.0.1", "wave2-probe", 2, 60) is False
assert (TMP / "rate_limits.db").exists()
print("persistent rate limiter: ok")

# --- #8: migration from legacy user-keyed subscriptions table ---
LEGACY = TMP / "legacy.db"
if LEGACY.exists():
    LEGACY.unlink()
with sqlite3.connect(str(LEGACY)) as c:
    c.row_factory = sqlite3.Row
    c.executescript(db.SCHEMA)
    # Simulate an older live DB left over from the removed client.
    c.execute("ALTER TABLE sessions ADD COLUMN client_bound INTEGER NOT NULL DEFAULT 0")
    c.execute("ALTER TABLE users ADD COLUMN client_member INTEGER NOT NULL DEFAULT 0")
    c.execute("CREATE TABLE client_logins (device_code TEXT PRIMARY KEY, user_code TEXT, status TEXT, expires_at INTEGER)")
    c.execute("CREATE INDEX idx_client_logins_code ON client_logins(user_code, status)")
    c.execute("DROP TABLE subscriptions")
    c.execute(
        """CREATE TABLE subscriptions (
               steamid64 TEXT PRIMARY KEY REFERENCES users(steamid64) ON DELETE CASCADE,
               stripe_customer_id TEXT NOT NULL DEFAULT '',
               stripe_subscription_id TEXT NOT NULL DEFAULT '',
               status TEXT NOT NULL DEFAULT 'inactive',
               current_period_end INTEGER NOT NULL DEFAULT 0,
               paid_seconds INTEGER NOT NULL DEFAULT 0,
               last_active_at INTEGER NOT NULL DEFAULT 0,
               first_paid_at INTEGER NOT NULL DEFAULT 0,
               updated_at INTEGER NOT NULL
           )"""
    )
    c.execute("DROP TABLE subscription_history")
    c.execute("CREATE TABLE subscription_history (stripe_subscription_id TEXT PRIMARY KEY, steamid64 TEXT NOT NULL, status TEXT NOT NULL DEFAULT '', current_period_end INTEGER NOT NULL DEFAULT 0, updated_at INTEGER NOT NULL)")
    c.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,membership) VALUES (?,?,?,?,?,?,'duo')",
              (SID, 1, "LEGACY01", "Legacy", now, now))
    c.execute("INSERT INTO subscriptions VALUES (?,?,?,?,?,?,?,?,?)",
              (SID, "cus_legacy", "sub_legacy", "active", now + 86400, 86400 * 62, now, now - 86400 * 62, now))
    c.commit()
    db.migrate(c)
    db.migrate(c)  # idempotent
    c.commit()
    pk = {r["name"] for r in c.execute("PRAGMA table_info(subscriptions)") if r["pk"]}
    row = c.execute("SELECT * FROM subscriptions").fetchone()
    hist = c.execute("SELECT * FROM subscription_history").fetchall()
    print("migrated pk:", pk, "row:", row["stripe_subscription_id"], row["paid_seconds"], "history:", len(hist))
    assert pk == {"stripe_subscription_id"}
    assert row["steamid64"] == SID and row["paid_seconds"] == 86400 * 62
    assert row["stripe_subscription_id"] == "sub_legacy" and len(hist) == 1
    assert c.execute("SELECT name FROM sqlite_master WHERE type='index' AND name='idx_subscriptions_user'").fetchone()
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='client_logins'").fetchone()
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='idx_client_logins_code'").fetchone()
    pub = app.user_public(c, SID)
    assert "client_member" not in pub and "clientMember" not in pub
    print("legacy client_logins cleanup + hidden legacy columns: ok")

# --- Medium: redirect targets reject control characters; invite codes are not profile IDs ---
assert app.safe_local_path("/match/abc?x=1") == "/match/abc?x=1"
assert app.safe_local_path("/x%0d%0aSet-Cookie:%20a=b", "/") == "/"
assert app.safe_local_path("/x\r\nSet-Cookie: a=b", "/") == "/"
assert app.safe_local_path("//evil.example", "/") == "/"
redir = []
h = object.__new__(app.Handler)
h.send_response = lambda code: redir.append(("status", code))
h.send_header = lambda k, v: redir.append((k, v))
h.end_headers = lambda: None
h.send_redirect("/lobby\r\nSet-Cookie: x=1")
loc = [v for k, v in redir if k == "Location"][0]
print("redirect location sanitized:", repr(loc))
assert "\r" not in loc and "\n" not in loc and loc == "/lobbySet-Cookie: x=1"
with db.connect() as conn:
    assert app.resolve_user(conn, "W2CODE01") is None
    assert app.resolve_user(conn, SID) == SID
print("invite code is not a public lookup key: ok")

# --- Proxy-aware rate-limit IPs ---
# A loopback proxy may pass the client IP. A direct remote peer cannot spoof it.
hp, _ = handler()
hp.headers = {"CF-Connecting-IP": "198.51.100.7"}
assert hp.client_ip() == "198.51.100.7"
hp.headers = {"X-Forwarded-For": "203.0.113.5, 10.0.0.1"}
assert hp.client_ip() == "203.0.113.5"
hp.headers = {"X-Real-IP": "198.51.100.8", "X-Forwarded-For": "203.0.113.5"}
assert hp.client_ip() == "198.51.100.8"
hp.headers = {"CF-Connecting-IP": "not-an-ip"}
assert hp.client_ip() == "127.0.0.1"
hp.client_address = ("198.51.100.9", 12345)
hp.headers = {"CF-Connecting-IP": "1.2.3.4", "X-Forwarded-For": "5.6.7.8"}
assert hp.client_ip() == "198.51.100.9"
print("proxy-aware client IP: ok")

print("WAVE 2 TEST: ALL PASS")
