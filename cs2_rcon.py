"""Tell the official CS2 server which match is starting (Source RCON).

When a match becomes active and a manual (official) server is assigned, the app
sends `css_queued_match <matchId>` to that server's RCON. The QueuedReporter
plugin saves the id and reports the match result at match end.
"""
from __future__ import annotations

import json
import socket
import struct
import threading
import time

from config import CFG
from db import connect, now

SERVERDATA_AUTH = 3
SERVERDATA_AUTH_RESPONSE = 2
SERVERDATA_EXECCOMMAND = 2
SERVERDATA_RESPONSE_VALUE = 0

RETRY_SECONDS = 15
_attempt_lock = threading.Lock()
_last_attempt: dict[str, float] = {}


class RconError(Exception):
    pass


def configured() -> bool:
    return bool((CFG.get("CS2_RCON_PASSWORD") or "").strip())


def parse_addr(addr: str) -> tuple[str, int]:
    text = (addr or "").strip()
    if text.count(":") != 1:
        raise RconError("server address must look like host:port")
    host, port_text = text.rsplit(":", 1)
    if not host:
        raise RconError("server address has no host")
    try:
        port = int(port_text)
    except ValueError:
        raise RconError("server address has a bad port") from None
    if not 1 <= port <= 65535:
        raise RconError("server address has a bad port")
    return host, port


def _packet(req_id: int, kind: int, body: str) -> bytes:
    data = body.encode("utf-8") + b"\x00\x00"
    return struct.pack("<iii", len(data) + 8, req_id, kind) + data


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    buf = b""
    while len(buf) < count:
        chunk = sock.recv(count - len(buf))
        if not chunk:
            raise RconError("connection closed")
        buf += chunk
    return buf


def _read_packet(sock: socket.socket) -> tuple[int, int, str]:
    raw_size = _recv_exact(sock, 4)
    (size,) = struct.unpack("<i", raw_size)
    if size < 10 or size > 65536:
        raise RconError("bad RCON packet size")
    payload = _recv_exact(sock, size)
    req_id, kind = struct.unpack("<ii", payload[:8])
    body = payload[8:-2].decode("utf-8", "replace") if len(payload) > 10 else ""
    return req_id, kind, body


def send_command(addr: str, password: str, command: str, timeout: float = 4.0) -> str:
    """Run one console command over Source RCON and return its reply text."""
    host, port = parse_addr(addr)
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(_packet(1, SERVERDATA_AUTH, password))
        authed = False
        # Source servers may send an empty response packet before the auth reply.
        for _ in range(4):
            req_id, kind, _body = _read_packet(sock)
            if kind != SERVERDATA_AUTH_RESPONSE:
                continue
            if req_id == -1:
                raise RconError("RCON authentication failed")
            if req_id == 1:
                authed = True
                break
        if not authed:
            raise RconError("RCON authentication failed")
        sock.sendall(_packet(2, SERVERDATA_EXECCOMMAND, command))
        sock.settimeout(2.0)
        # The plugin answer is a short line and fits one RCON packet.
        for _ in range(4):
            try:
                req_id, kind, body = _read_packet(sock)
            except socket.timeout:
                break
            if req_id == 2 and kind == SERVERDATA_RESPONSE_VALUE:
                return body.strip()
        return ""


def _log_event(mid: str, payload: dict, ok: bool) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO server_events (match_id,kind,payload,created_at,processed) VALUES (?,?,?,?,?)",
            (mid, "match_start", json.dumps(payload)[:1000000], now(), 1 if ok else 0),
        )
        conn.commit()


def push_match_start(mid: str) -> bool:
    """Send css_queued_match <mid> to the official server assigned to this match."""
    password = (CFG.get("CS2_RCON_PASSWORD") or "").strip()
    if not password:
        return False
    with connect() as conn:
        match = conn.execute(
            "SELECT id, state, server_id, server_addr FROM matches WHERE id=?", (mid,)
        ).fetchone()
        if not match or match["state"] != "active":
            return False
        addr = (match["server_addr"] or "").strip()
        rcon_target = addr
        if match["server_id"]:
            srv = conn.execute("SELECT * FROM servers WHERE id=?", (match["server_id"],)).fetchone()
            if srv:
                if srv["provider"] != "manual":
                    # DatHost matches start through the DatHost Match API.
                    return False
                addr = addr or (srv["addr"] or "").strip()
                # A same-box/LAN server can keep RCON on loopback while players
                # connect through the public address.
                rcon_target = (srv["rcon_addr"] or "").strip() or addr
    if not rcon_target:
        return False
    command = "css_queued_match " + mid
    try:
        reply = send_command(rcon_target, password, command)
    except Exception as exc:
        _log_event(mid, {"addr": rcon_target, "ok": False, "command": command, "error": str(exc)[:300]}, False)
        return False
    _log_event(mid, {"addr": rcon_target, "ok": True, "command": command, "reply": reply[:300]}, True)
    return True


def push_pending(conn) -> int:
    """Retry the push for active official-server matches that are not confirmed yet."""
    if not configured():
        return 0
    rows = conn.execute(
        """SELECT m.id FROM matches m LEFT JOIN servers s ON s.id=m.server_id
           WHERE m.state='active' AND m.server_id != ''
             AND (s.id IS NULL OR s.provider='manual')
             AND NOT EXISTS (SELECT 1 FROM server_events e
                             WHERE e.match_id=m.id AND e.kind='match_start' AND e.processed=1)"""
    ).fetchall()
    cutoff = time.time() - RETRY_SECONDS
    sent = 0
    for r in rows:
        mid = r["id"]
        with _attempt_lock:
            if _last_attempt.get(mid, 0) > cutoff:
                continue
            _last_attempt[mid] = time.time()
        if push_match_start(mid):
            sent += 1
    return sent
