"""Regression tests for audit hardening (#1 HSTS, #2 HEAD, #3 Content-Length, #5 Owner Console,
#6 DatHost webhook envelope, #7 inactive background privacy, #10 backup helper)."""
import importlib.util
import os
import shutil
import socket
import sqlite3
import stat
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402

TMP = Path("/tmp/qhardeningtest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

import app  # noqa: E402
import config  # noqa: E402
import dathost  # noqa: E402

now = db.now()
config.CFG["PRIVATE_ACCESS_KEY"] = ""
config.CFG["SERVER_API_KEY"] = "hardening-server-key"
config.CFG["CREATOR_STEAMID64"] = "76561198000090003"

# ---------- #6 DatHost webhook envelope ----------
real_payload = {
    "id": "665f0c0d0d0d0d0d0d0d0d0d",
    "game_server_id": "srv1",
    "team1": {"name": "Team A", "stats": {"score": 13}},
    "team2": {"name": "Team B", "stats": {"score": 9}},
    "players": [],
    "events": [{"event": "match_ended", "timestamp": 1}],
    "webhooks": {"event_url": "https://www.queuedcs.com/api/server/event"},
    "rounds_played": 22,
    "finished": True,
}
assert dathost.is_webhook(real_payload) is True
assert dathost.is_webhook({"matchId": "x", "event": "match_end", "players": []}) is False
assert dathost.is_webhook({"id": "x", "event": "match_started"}) is False
assert dathost.is_webhook({"events": [], "game_server_id": "srv1"}) is False
assert dathost.is_webhook({"id": "x", "team1": {}, "players": []}) is False
assert dathost.is_webhook({"id": "x"}) is False
assert dathost.is_webhook("not a dict") is False
print("DatHost webhook envelope: ok")

# ---------- HTTP server: #1 HSTS, #2 HEAD, #3 Content-Length ----------
app.DATA = TMP / "data"
(TMP / "data" / "shares").mkdir(parents=True)
TOKEN = "AbCdEfGhIjKlMnOpQrStUvWx"
ZIP = b"PK\x03\x04hardening-zip-bytes"
(TMP / "data" / "shares" / (TOKEN + ".zip")).write_bytes(ZIP)

srv = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
srv.daemon_threads = True
PORT = srv.server_address[1]
th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
th.start()


def http(raw: bytes):
    with socket.create_connection(("127.0.0.1", PORT), timeout=5) as s:
        s.settimeout(5)
        s.sendall(raw)
        out = b""
        while True:
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            out += chunk
    head, _, body = out.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    hdrs = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            hdrs[k.strip().lower()] = v.strip()
    return status, hdrs, body


try:
    # #1 + #2: GET has HSTS; HEAD returns the same headers/Content-Length with no body.
    status, hdrs, body = http(
        b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
    )
    assert status == 200 and body == b'{"ok":true}', (status, body)
    assert hdrs.get("strict-transport-security") == app.HSTS_HEADER, hdrs
    assert hdrs.get("x-content-type-options") == "nosniff"
    get_len = hdrs.get("content-length")

    status, hdrs, body = http(
        b"HEAD /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
    )
    assert status == 200, status
    assert hdrs.get("strict-transport-security") == app.HSTS_HEADER, hdrs
    assert hdrs.get("content-length") == get_len
    assert body == b"", body
    print("HSTS + HEAD /healthz: ok")

    # #1 + #2 on the streamed shared zip route.
    status, hdrs, body = http(
        f"HEAD /shared?k={TOKEN} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
    )
    assert status == 200 and body == b"", (status, body)
    assert hdrs.get("content-length") == str(len(ZIP)), hdrs
    assert hdrs.get("strict-transport-security") == app.HSTS_HEADER, hdrs
    status, hdrs, body = http(
        f"GET /shared?k={TOKEN} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
    )
    assert status == 200 and body == ZIP and hdrs.get("strict-transport-security") == app.HSTS_HEADER
    print("HSTS + HEAD /shared: ok")

    # #3: malformed / negative / oversized Content-Length never hangs or raises 500.
    for bad in ("nope", "-1", "-999", "9999999999", "5.5"):
        raw = (
            "POST /webhook/stripe HTTP/1.1\r\nHost: localhost\r\n"
            f"Content-Length: {bad}\r\nConnection: close\r\n\r\n"
        ).encode()
        status, hdrs, body = http(raw)
        assert status == 400, (bad, status, body)
        assert b"invalid content length" in body, (bad, body)
    status, hdrs, body = http(
        b"POST /webhook/stripe HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n"
        b"Connection: close\r\n\r\n"
    )
    assert status == 400 and b"invalid signature" in body, (status, body)

    for bad in ("nope", "-1", "-4096", "999999"):
        raw = (
            "POST /enter HTTP/1.1\r\nHost: localhost\r\n"
            f"Content-Length: {bad}\r\nConnection: close\r\n\r\n"
        ).encode()
        status, hdrs, body = http(raw)
        assert status == 400, (bad, status, body)

    for bad in ("nope", "-1", "0", "9999999999"):
        raw = (
            "POST /api/server/event HTTP/1.1\r\nHost: localhost\r\n"
            "Authorization: Bearer hardening-server-key\r\n"
            f"Content-Length: {bad}\r\nConnection: close\r\n\r\n"
        ).encode()
        status, hdrs, body = http(raw)
        assert status == 400, (bad, status, body)
    print("Content-Length validation: ok")
finally:
    srv.shutdown()
    srv.server_close()
    th.join(2)

# ---------- #7 inactive backgrounds are not public ----------
BG = TMP / "backgrounds"
BG.mkdir(parents=True)
app.BG_DIR = BG
UPLOADER = "76561198000090001"
OTHER = "76561198000090002"
CREATOR = "76561198000090003"
ACTIVE_ID = "aaaaaaaaaaaaaaaa"
INACTIVE_ID = "bbbbbbbbbbbbbbbb"
ACTIVE_BYTES = b"\x89PNG\r\n\x1a\nactive-bg-bytes"
INACTIVE_BYTES = b"\x89PNG\r\n\x1a\ninactive-bg-bytes"
(BG / (ACTIVE_ID + ".png")).write_bytes(ACTIVE_BYTES)
(BG / (INACTIVE_ID + ".png")).write_bytes(INACTIVE_BYTES)
with db.connect() as conn:
    for i, (sid, bg) in enumerate((
        (UPLOADER, "upload:" + ACTIVE_ID),
        (OTHER, ""),
        (CREATOR, ""),
    ), 1):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,background) "
            "VALUES (?,?,?,?,?,?,'NA',?)",
            (sid, 9100 + i, f"BG{i:04d}XX", f"BG {i}", now, now, bg),
        )
    for bid, sid in ((ACTIVE_ID, UPLOADER), (INACTIVE_ID, UPLOADER)):
        conn.execute(
            "INSERT INTO profile_backgrounds (id, steamid64, filename, mime, size, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (bid, sid, bid + ".png", "image/png", 20, now),
        )
    conn.commit()


def bg_get(bid: str, viewer: str | None = None):
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 1)
    cap = {}
    h.send_json = lambda obj, status=200, headers=None: cap.update(kind="json", status=status, obj=obj)
    h.send_bytes = lambda body, status=200, ctype="", extra_headers=None: cap.update(
        kind="bytes", status=status, body=body, ctype=ctype, headers=extra_headers or {}
    )
    if viewer is not None:
        h.current_user = lambda conn: (viewer, "tok")
    app.Handler.api_get(h, "/api/backgrounds/" + bid, {})
    return cap


res = bg_get(ACTIVE_ID)
assert res["kind"] == "bytes" and res["status"] == 200 and res["body"] == ACTIVE_BYTES, res
assert res["headers"].get("Cache-Control") == "public, max-age=86400", res

res = bg_get(INACTIVE_ID)
assert res["kind"] == "json" and res["status"] == 404, res
res = bg_get(INACTIVE_ID, OTHER)
assert res["kind"] == "json" and res["status"] == 404, res

for viewer in (UPLOADER, CREATOR):
    res = bg_get(INACTIVE_ID, viewer)
    assert res["kind"] == "bytes" and res["status"] == 200 and res["body"] == INACTIVE_BYTES, (viewer, res)
    assert res["headers"].get("Cache-Control") == "private, no-store", res

res = bg_get("cccccccccccccccc")
assert res["kind"] == "json" and res["status"] == 404, res
print("inactive background privacy: ok")

# ---------- #5 Owner Console hardening (static shell checks) ----------
main_js = (ROOT.parent / "owner-console" / "main.js").read_text(encoding="utf-8")
assert "sandbox: true" in main_js and "sandbox: false" not in main_js
assert "webSecurity: true" in main_js and "webviewTag: false" in main_js
assert "setWindowOpenHandler" in main_js and "action: 'deny'" in main_js
assert "will-navigate" in main_js and "will-redirect" in main_js
assert "will-attach-webview" in main_js
assert "u.protocol !== 'https:'" in main_js and "u.protocol !== 'http:'" not in main_js
preload_js = (ROOT.parent / "owner-console" / "preload.js").read_text(encoding="utf-8")
assert "require('electron')" in preload_js and "require(" not in preload_js.replace("require('electron')", "")
print("Owner Console hardening: ok")

# ---------- #10 owner-only backup helper ----------
bk_root = TMP / "backup_root"
(bk_root / "data").mkdir(parents=True)
src = sqlite3.connect(str(bk_root / "data" / "queued.db"))
src.execute("PRAGMA journal_mode=WAL")
src.execute("CREATE TABLE t (v INTEGER)")
src.execute("INSERT INTO t VALUES (42)")
src.commit()
src.close()
old_env = os.environ.get("QUEUED_ROOT")
os.environ["QUEUED_ROOT"] = str(bk_root)
try:
    spec = importlib.util.spec_from_file_location("queued_backup_db_test", ROOT / "tools" / "backup_db.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    created = [mod.backup(keep=2) for _ in range(3)]
    backups = sorted((bk_root / "data").glob("queued.db.bak-*"))
    assert len(backups) == 2, backups
    assert created[-1] in backups
    assert stat.S_IMODE((bk_root / "data").stat().st_mode) == 0o700
    for b in backups:
        assert stat.S_IMODE(b.stat().st_mode) == 0o600, b
    conn = sqlite3.connect(str(backups[-1]))
    try:
        assert conn.execute("SELECT v FROM t").fetchone()[0] == 42
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        conn.close()
    assert not (backups[-1].parent / (backups[-1].name + "-shm")).exists()
    assert not (backups[-1].parent / (backups[-1].name + "-wal")).exists()
finally:
    if old_env is None:
        os.environ.pop("QUEUED_ROOT", None)
    else:
        os.environ["QUEUED_ROOT"] = old_env
print("backup helper mode + retention: ok")

print("HARDENING TEST: ALL PASS")
