"""Wave 2 audit fixes: duo disable, signed client gating, subscription keying, device handoff."""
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
app.CFG["CLIENT_SIGNING_SECRET"] = "wave2-test-signing-secret"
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


def session_token(conn, sid, client_bound=0):
    token = "tok_" + str(sid) + "_" + str(client_bound) + "_" + str(now)
    conn.execute(
        "INSERT INTO sessions (token_hash, steamid64, client_bound, created_at, expires_at) VALUES (?,?,?,?,?)",
        (app.hash_token(token), sid, client_bound, now, now + 90 * 86400),
    )
    conn.commit()
    return token


# --- #8: subscription keying preserves tenure and tier ---
with db.connect() as conn:
    assert badges.paid_months_of(conn, SID) == 1
    assert conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"] == "duo"
print("subscription keying: tenure + membership ok")

# --- #1 + #10: duo queue disabled; browser sessions can play solo (no dead client gate) ---
with db.connect() as conn:
    plain = session_token(conn, SID, 0)
    h, cap = handler("q_session=" + plain)
    h.api_get("/api/me", {})
    assert "clientRequiredForPlay" not in cap["obj"]["config"]
    h, cap = handler("q_session=" + plain)
    h.lobby_create(conn, SID, {"mode": "duo", "region": "NA"}, plain)
    print("duo attempt:", cap.get("status"), cap.get("obj"))
    assert cap.get("status") == 403 and cap.get("obj", {}).get("duoDisabled") is True
    assert conn.execute("SELECT COUNT(*) FROM lobbies").fetchone()[0] == 0
    h, cap = handler("q_session=" + plain)
    h.lobby_create(conn, SID, {"mode": "solo", "region": "NA"}, plain)
    print("solo with browser session:", cap.get("status"), cap.get("obj"))
    assert cap.get("status") == 200 and cap["obj"].get("ok") is True

# --- #4 + #9: device-code handshake, signed marker, possession secret, nonce ---
with db.connect() as conn:
    h, cap = handler()
    h.client_device(conn)
    dev = cap["obj"]
    print("device code expiresIn:", dev["expiresIn"], "secret present:", bool(dev.get("clientSecret")))
    assert dev["expiresIn"] <= 300 and dev.get("clientSecret")
    assert "q_client" not in (dev.get("verifyUrl") or "") and dev["clientSecret"] not in dev["verifyUrl"]
    code = dev["userCode"]

    # Polling without the possession secret (or with wrong secret) is invalid.
    h, cap = handler()
    h.client_token(conn, {"deviceCode": dev["deviceCode"]})
    assert cap["obj"]["status"] == "invalid"
    h, cap = handler()
    h.client_token(conn, {"deviceCode": dev["deviceCode"], "clientSecret": "wrong"})
    assert cap["obj"]["status"] == "invalid"
    h, cap = handler()
    h.client_token(conn, {"deviceCode": dev["deviceCode"], "clientSecret": dev["clientSecret"]})
    assert cap["obj"]["status"] == "pending"

    # Approval requires a signed nonce bound to the approving browser's session and code.
    h, cap = handler("q_session=" + plain)
    h.client_approve(conn, SID, plain, {"userCode": code})
    print("approve without nonce:", cap.get("status"), cap.get("obj"))
    assert cap.get("status") == 400
    h, cap = handler("q_session=" + plain)
    h.client_approval_nonce(conn, SID, plain, {"code": [code]})
    nonce = cap["obj"]["nonce"]
    h, cap = handler("q_session=" + plain)
    h.client_approve(conn, SID, plain, {"userCode": "AAAA-BBBB", "approvalNonce": nonce})
    assert cap.get("status") == 400
    h, cap = handler("q_session=" + plain)
    h.client_approve(conn, OTHER, plain, {"userCode": code, "approvalNonce": nonce})
    print("approve with another account's nonce:", cap.get("status"), cap.get("obj"))
    assert cap.get("status") == 400

    h, cap = handler("q_session=" + plain)
    h.client_approve(conn, SID, plain, {"userCode": code.lower(), "approvalNonce": nonce})
    print("approve valid:", cap.get("status"), cap.get("obj"))
    assert cap.get("status") == 200 and cap.get("obj", {}).get("ok") is True

    h, cap = handler()
    h.client_token(conn, {"deviceCode": dev["deviceCode"], "clientSecret": dev["clientSecret"]})
    t = cap["obj"]
    print("token:", t["status"], "marker:", bool(t.get("clientMarker")))
    assert t["status"] == "approved" and t.get("token") and t.get("clientMarker")
    set_cookies = cap["headers"]["Set-Cookie"]
    assert any(c.startswith("q_client=" + t["clientMarker"] + ";") and "HttpOnly" in c for c in set_cookies)
    client_cookie = "q_session=" + t["token"] + "; q_client=" + t["clientMarker"]
    assert conn.execute("SELECT client_bound FROM sessions WHERE token_hash=?", (app.hash_token(t["token"]),)).fetchone()[0] == 1

    # /api/me reports isClient only for the signed, session-bound marker.
    h, cap = handler(client_cookie)
    h.api_get("/api/me", {})
    print("api/me isClient:", cap["obj"]["isClient"])
    assert cap["obj"]["isClient"] is True
    for forged in ("q_client=1", "q_client=" + t["clientMarker"][:-1] + "x", ""):
        h, cap = handler("q_session=" + t["token"] + "; " + forged)
        h.api_get("/api/me", {})
        assert cap["obj"]["isClient"] is False
    h, cap = handler(client_cookie + "; q_client=1")
    h.api_get("/api/me", {})
    assert cap["obj"]["isClient"] is False

    # /client-auth rejects a token that does not match the signed marker.
    h, cap = handler("q_client=" + t["clientMarker"])
    h.client_auth({"token": [plain]})
    print("client-auth with mismatched token:", cap.get("status"))
    assert cap.get("status") == 403
    h, cap = handler("q_client=" + t["clientMarker"])
    h.client_auth({"token": [t["token"]]})
    assert cap.get("status") == 302 and cap["headers"]["Set-Cookie"].startswith("q_session=")

    # Solo lobby now passes with the signed client session and marker.
    h, cap = handler(client_cookie)
    h.lobby_create(conn, SID, {"mode": "solo", "region": "NA"}, t["token"])
    print("client solo lobby:", cap.get("status"), cap.get("obj"))
    assert cap.get("status") == 200 and cap["obj"].get("ok") is True

    # Consumed device code cannot be replayed.
    h, cap = handler()
    h.client_token(conn, {"deviceCode": dev["deviceCode"], "clientSecret": dev["clientSecret"]})
    assert cap["obj"]["status"] == "used"

    # Expired codes are rejected on approval and token exchange.
    h, cap = handler()
    h.client_device(conn)
    exp_dev = cap["obj"]
    conn.execute("UPDATE client_logins SET expires_at=? WHERE device_code=?", (now - 1, exp_dev["deviceCode"]))
    conn.commit()
    h, cap = handler("q_session=" + plain)
    h.client_approval_nonce(conn, SID, plain, {"code": [exp_dev["userCode"]]})
    assert cap.get("status") == 404
    h, cap = handler()
    h.client_token(conn, {"deviceCode": exp_dev["deviceCode"], "clientSecret": exp_dev["clientSecret"]})
    assert cap["obj"]["status"] == "expired"

# Approval page explicitly warns users about the client handoff.
approval_js = (ROOT / "static" / "js" / "client-login.js").read_text(encoding="utf-8")
assert "Queued Windows client" in approval_js and "not a website sign-in" in approval_js
print("approval warning present")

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
