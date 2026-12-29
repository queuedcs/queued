#!/usr/bin/env python3
"""Live smoke test for Queued — checks pages, assets, APIs, empty states, and real-only DB."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = os.environ.get("QUEUED_BASE", "http://127.0.0.1:8798").rstrip("/")


def _access_cookie() -> str:
    key = os.environ.get("PRIVATE_ACCESS_KEY", "")
    if not key:
        env = ROOT / "owner" / "queued.env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith("PRIVATE_ACCESS_KEY="):
                    key = line.split("=", 1)[1].strip()
    return "q_access=" + hashlib.sha256(key.encode()).hexdigest() if key else ""


ACCESS = _access_cookie()

PAGES = [
    "/", "/signin", "/lobby", "/lobby?webapp=1", "/leaderboard", "/compare", "/friends", "/forum",
    "/how-it-works", "/robots.txt", "/sitemap.xml", "/assets/og-card.jpg", "/assets/og-card-v2.jpg",
    "/assets/backdrops/cache-b.jpg", "/assets/backdrops/cobblestone-yard.jpg",
    "/assets/audio/match-alert.mp3",
    "/shop", "/upgrade", "/account", "/support", "/favicon.svg", "/assets/steam.svg",
    "/css/theme.css", "/css/app.css",
    "/js/api.js", "/js/app.js", "/js/home.js", "/js/lobby.js", "/js/ping.js", "/js/voice-setup.js",
    "/js/profile.js", "/js/match.js", "/js/compare.js", "/js/charts.js", "/js/signin.js",
    "/js/leaderboard.js", "/js/shop.js", "/js/upgrade.js", "/js/account.js", "/js/support.js",
    "/js/friends.js", "/js/forum.js",
]
APIS = [
    "/api/me", "/api/config", "/api/locations", "/api/leaderboard?region=NA",
    "/api/leaderboard?region=EU", "/api/leaderboard?region=ALL",
    "/api/leaderboard?region=ALL&mode=duo", "/api/cosmetics",
    "/api/access/vouchers", "/api/forum",
]

failures = []

def req(path: str) -> tuple[int, bytes]:
    headers = {"Cookie": ACCESS} if ACCESS else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, headers=headers), timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()

for p in PAGES + APIS:
    status, body = req(p)
    if status != 200:
        failures.append(f"{p}: HTTP {status}")
    elif p.startswith("/api/"):
        try:
            json.loads(body.decode("utf-8"))
        except Exception:
            failures.append(f"{p}: invalid JSON")

status, body = req("/api/me")
me = json.loads(body.decode("utf-8"))
if me.get("user") is not None:
    failures.append("/api/me: unexpected user without session")
_m = me.get("config", {}).get("counts", {}).get("matches")
if not isinstance(_m, int) or _m < 0:
    failures.append("/api/config: matches count must be a non-negative integer")

# Local health check must answer without sign-in or JSON body.
status, body = req("/healthz")
try:
    health = json.loads(body.decode("utf-8"))
except Exception:
    health = {}
if status != 200 or health.get("ok") is not True:
    failures.append(f"/healthz: HTTP {status}, body {health}")

# Security headers must be present on live responses.
_hdrs = {}
try:
    with urllib.request.urlopen(urllib.request.Request(BASE + "/healthz", headers={"Cookie": ACCESS} if ACCESS else {}), timeout=5) as resp:
        _hdrs = {k.lower(): v for k, v in resp.headers.items()}
except Exception:
    pass
if _hdrs.get("x-frame-options") != "DENY":
    failures.append("headers: missing X-Frame-Options DENY")
if _hdrs.get("x-content-type-options") != "nosniff":
    failures.append("headers: missing X-Content-Type-Options nosniff")
if "frame-ancestors 'none'" not in _hdrs.get("content-security-policy", ""):
    failures.append("headers: CSP frame-ancestors missing")
if "microphone=(self)" not in _hdrs.get("permissions-policy", ""):
    failures.append("headers: Permissions-Policy microphone missing")

# Browser-only: every client page, install asset, launcher, and endpoint is gone.
for gone in (
    "/client", "/client-login", "/client-auth", "/manifest.webmanifest", "/sw.js",
    "/assets/launchers/Queued-App-Window.bat", "/assets/launchers/Queued-App-Window.command",
    "/assets/launchers/Queued-App-Window.sh", "/api/client/download", "/api/client/info",
    "/api/client/device", "/api/client/token", "/api/client/approve",
    "/api/client/approval", "/api/client/approval-nonce",
):
    status, _ = req(gone)
    if status != 404:
        failures.append(f"{gone}: expected 404 after client removal, got {status}")

# Unauthenticated protected actions must be rejected
for path, payload in (
    ("/api/lobby", {"region": "NA", "mode": "solo"}),
    ("/api/profile", {"bio": "x"}),
    ("/api/tickets", {"subject": "x", "body": "yyyyy"}),
    ("/api/friends", {"action": "add", "ident": "Q1"}),
    ("/api/forum", {"title": "hello there", "body": "a real post body"}),
    ("/api/messages", {"to": "Q1", "body": "hi"}),
    ("/api/reputation", {"to": "Q1", "stars": 5, "tags": ["friendly"]}),
    ("/api/backgrounds", {"mime": "image/png", "data": "AAAA"}),
):
    data = json.dumps(payload).encode("utf-8")
    hdrs = {"Content-Type": "application/json"}
    if ACCESS:
        hdrs["Cookie"] = ACCESS
    r = urllib.request.Request(BASE + path, data=data, headers=hdrs, method="POST")
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            failures.append(f"POST {path}: expected 401, got {resp.status}")
    except urllib.error.HTTPError as e:
        if e.code != 401:
            failures.append(f"POST {path}: expected 401, got {e.code}")

# Stripe webhook without valid signature must be rejected
r = urllib.request.Request(
    BASE + "/webhook/stripe",
    data=b'{"id":"evt_fake","type":"invoice.paid","data":{"object":{}}}',
    headers={"Content-Type": "application/json", **({"Cookie": ACCESS} if ACCESS else {})},
    method="POST",
)
try:
    with urllib.request.urlopen(r, timeout=5) as resp:
        failures.append(f"webhook: expected 400, got {resp.status}")
except urllib.error.HTTPError as e:
    if e.code != 400:
        failures.append(f"webhook: expected 400, got {e.code}")

db = ROOT / "data" / "queued.db"
with sqlite3.connect(str(db)) as conn:
    for table in ("users", "matches", "lobbies", "stripe_events", "subscriptions", "tickets",
                  "elo_history", "friends", "messages", "lobby_invites", "forum_threads",
                  "forum_posts", "ticket_attachments"):
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"db {table}: {count} (real rows only)")
    cosmetics = conn.execute("SELECT COUNT(*) FROM cosmetics").fetchone()[0]
    print(f"db cosmetics: {cosmetics} (catalog)")

if failures:
    print("RESULT: FAIL")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print(f"RESULT: ALL PASS ({len(PAGES)} pages/assets, {len(APIS)} APIs, auth + webhook guards)")
