"""DatHost pay-as-you-go CS2 Match API integration.

Match flow (all cloud-side lifecycle is managed here):
  veto finishes -> matches.provision_state='queued'
  worker -> duplicate template at the region location -> configure duplicate ->
  POST /cs2-matches (teams/players/webhooks) -> wait for server_ready_for_players ->
  store public ip:port on the match -> on match_ended apply server stats/ELO ->
  DELETE the duplicate. Cancellations, setup failures and orphans are deleted too
  so a running DatHost server never keeps billing unnoticed.

Auth is HTTP Basic with the DatHost account email + password from owner/secrets.json
(saved by owner/set_dathost.py). Nothing here ever logs the password.
"""
from __future__ import annotations

import base64
import json
import secrets
import threading
import time
import urllib.error
import urllib.request

import locations
from config import CFG
from db import connect, now

DEFAULT_API_BASE = "https://dathost.com/api/0.1"
MAP_IDS = {
    "Mirage": "de_mirage", "Inferno": "de_inferno", "Nuke": "de_nuke",
    "Ancient": "de_ancient", "Anubis": "de_anubis", "Dust II": "de_dust2",
    "Train": "de_train", "Overpass": "de_overpass",
    "Vertigo": "de_vertigo", "Cache": "de_cache", "Cobblestone": "de_cbble",
}
WEBHOOK_EVENTS = ["server_ready_for_players", "match_started", "match_ended", "match_canceled"]
LIVE_STATES = ("queued", "duplicating", "creating", "booting", "ready", "ended", "canceled")
PROVISION_STUCK_SECONDS = 180
READY_TIMEOUT_SECONDS = 600
MAX_MATCH_SECONDS = 6 * 3600
ORPHAN_SWEEP_SECONDS = 60

_wake = threading.Event()
_last_orphan_sweep = 0.0
_last_delete_attempt: dict[str, float] = {}
_last_poll_error: dict[str, float] = {}
_ended_seen: dict[str, float] = {}
_locations_cache: tuple[float, set[str]] = (0.0, set())
_locations_fail_until = 0.0
LOCATIONS_CACHE_SECONDS = 600.0
END_GRACE_SECONDS = 25.0  # keep the duplicate briefly after match_ended for the end screen/GOTV flush


class DatHostError(Exception):
    def __init__(self, status: int, message: str):
        self.status = int(status or 0)
        self.message = str(message or "")[:400]
        super().__init__(f"DatHost API {self.status}: {self.message}" if self.status else self.message)


def _creds(creds=None) -> tuple[str, str]:
    if creds is not None:
        email, password = creds
    else:
        email = (CFG.get("DATHOST_EMAIL") or "").strip()
        password = CFG.get("DATHOST_PASSWORD") or ""
    if not email or not password:
        raise DatHostError(0, "DatHost account email/password are not configured")
    return email, password


def configured() -> bool:
    try:
        _creds()
        return True
    except DatHostError:
        return False


def api_base() -> str:
    return (CFG.get("DATHOST_API_BASE") or DEFAULT_API_BASE).strip().rstrip("/")


def location_for(region: str) -> str:
    return locations.default_location(region)


def _cfg_int(key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(str(CFG.get(key, default)).strip())
    except (TypeError, ValueError):
        value = default
    return max(lo, min(hi, value))


def _multipart(fields: dict) -> tuple[bytes, str]:
    boundary = "----queued" + secrets.token_hex(12)
    parts: list[bytes] = []
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, bool):
            value = "true" if value else "false"
        parts.append(
            (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n").encode("utf-8")
            + str(value).encode("utf-8") + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


def _request(method: str, path: str, *, fields: dict | None = None, json_body=None,
             timeout: float = 20.0, creds=None):
    email, password = _creds(creds)
    url = api_base() + path
    headers = {
        "Authorization": "Basic " + base64.b64encode((email + ":" + password).encode("utf-8")).decode("ascii"),
        "Accept": "application/json",
        "User-Agent": "Queued/1.0",
    }
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif fields is not None:
        data, content_type = _multipart(fields)
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(1_000_000)
            if not raw:
                return {}
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                # DatHost can return plain-text errors with HTTP 200; never treat them as success.
                detail = " ".join(raw.decode("utf-8", "replace").split())[:300]
                raise DatHostError(resp.status, detail or "DatHost returned a non-JSON response") from None
    except DatHostError:
        raise
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read(600).decode("utf-8", "replace")
        except Exception:
            detail = ""
        try:
            parsed = json.loads(detail)
            if isinstance(parsed, dict):
                detail = str(parsed.get("error") or parsed.get("message") or detail)
        except Exception:
            pass
        raise DatHostError(exc.code, " ".join(detail.split())[:300]) from None
    except urllib.error.URLError as exc:
        raise DatHostError(0, "connection error: " + str(getattr(exc, "reason", exc))[:200]) from None
    except Exception as exc:
        raise DatHostError(0, type(exc).__name__ + ": " + str(exc)[:200]) from None


# ---------- DatHost API ----------

def account_info(creds=None) -> dict:
    return _request("GET", "/account", creds=creds)


def list_servers() -> list[dict]:
    data = _request("GET", "/game-servers")
    return data if isinstance(data, list) else []


def list_locations() -> list[dict]:
    data = _request("GET", "/locations?game=cs2", timeout=4.0)
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def available_location_ids(force: bool = False) -> set[str] | None:
    """DatHost location IDs currently available for CS2; None when unavailable."""
    global _locations_cache, _locations_fail_until
    now_ts = time.time()
    if not force and _locations_cache[0] and now_ts - _locations_cache[0] < LOCATIONS_CACHE_SECONDS:
        return set(_locations_cache[1])
    if not force and now_ts < _locations_fail_until:
        return None
    if not configured():
        return None
    try:
        rows = list_locations()
    except Exception:
        _locations_fail_until = now_ts + 60.0
        return None
    ids = {
        str(r.get("location") or "")
        for r in rows
        if r.get("location") and not r.get("out_of_stock")
    }
    if not ids:
        _locations_fail_until = now_ts + 60.0
        return None
    _locations_cache = (now_ts, ids)
    return set(ids)


def get_server(server_id: str) -> dict:
    data = _request("GET", f"/game-servers/{server_id}")
    return data if isinstance(data, dict) else {}


def create_server(fields: dict) -> dict:
    data = _request("POST", "/game-servers", fields=fields)
    return data if isinstance(data, dict) else {}


def update_server(server_id: str, fields: dict) -> dict:
    data = _request("PUT", f"/game-servers/{server_id}", fields=fields)
    return data if isinstance(data, dict) else {}


def duplicate_server(template_id: str, location: str) -> dict:
    data = _request("POST", f"/game-servers/{template_id}/duplicate", fields={"location": location})
    return data if isinstance(data, dict) else {}


def stop_server(server_id: str) -> dict:
    data = _request("POST", f"/game-servers/{server_id}/stop")
    return data if isinstance(data, dict) else {}


def sync_files(server_id: str) -> dict:
    data = _request("POST", f"/game-servers/{server_id}/sync-files")
    return data if isinstance(data, dict) else {}


def delete_server(server_id: str) -> bool:
    try:
        _request("DELETE", f"/game-servers/{server_id}")
    except DatHostError as exc:
        if exc.status == 404:
            return True
        raise
    return True


def create_match(payload: dict) -> dict:
    data = _request("POST", "/cs2-matches", json_body=payload)
    return data if isinstance(data, dict) else {}


def get_match(match_id: str) -> dict:
    data = _request("GET", f"/cs2-matches/{match_id}")
    return data if isinstance(data, dict) else {}


def cancel_match(match_id: str) -> dict:
    data = _request("POST", f"/cs2-matches/{match_id}/cancel", json_body={})
    return data if isinstance(data, dict) else {}


def verify_credentials(email: str, password: str) -> dict:
    return account_info(creds=(email, password))


# ---------- match helpers ----------

def _log(conn, mid: str, kind: str, payload: dict) -> None:
    try:
        conn.execute(
            "INSERT INTO server_events (match_id,kind,payload,created_at,processed) VALUES (?,?,?,?,?)",
            (mid, kind[:40], json.dumps(payload)[:1000000], now(), 1),
        )
        conn.commit()
    except Exception:
        pass


def _update_match(conn, mid: str, **fields) -> None:
    allowed = {"provision_state", "provision_error", "provider_server_id", "provider_match_id",
               "server_addr", "connect_url", "cancel_reason", "ended_at", "state"}
    clean = {k: v for k, v in fields.items() if k in allowed}
    clean["provision_updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in clean)
    conn.execute(f"UPDATE matches SET {cols} WHERE id=?", (*clean.values(), mid))
    conn.commit()


def _match_row(conn, mid: str) -> dict:
    r = conn.execute(
        """SELECT m.*, s.provider AS srv_provider, s.provider_ref AS template_id
           FROM matches m LEFT JOIN servers s ON s.id=m.server_id WHERE m.id=?""",
        (mid,),
    ).fetchone()
    return dict(r) if r else {}


def _user_data(mid: str) -> str:
    return "queued:" + mid


def _int(value, default: int = 0) -> int:
    try:
        if isinstance(value, bool):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _events(match: dict) -> list:
    events = match.get("events")
    return events if isinstance(events, list) else []


def _has_event(match: dict, name: str) -> bool:
    return any(isinstance(e, dict) and e.get("event") == name for e in _events(match))


def _is_canceled(match: dict) -> bool:
    return bool(match.get("cancel_reason")) or _has_event(match, "match_canceled")


def _is_finished(match: dict) -> bool:
    if match.get("finished") is True:
        return True
    if _is_canceled(match):
        return False
    return _has_event(match, "gotv_stopped") or _has_event(match, "players_exited")


def _ended_grace_elapsed(mid: str, match: dict) -> bool:
    """After match_ended, wait for DatHost's post-match grace before teardown."""
    if not (_has_event(match, "match_ended") or _has_event(match, "players_exited")):
        return False
    if _is_canceled(match):
        return False
    first = _ended_seen.setdefault(mid, time.monotonic())
    return time.monotonic() - first >= END_GRACE_SECONDS


def _addr_from_server(srv: dict) -> str:
    host = str(srv.get("ip") or "").strip()
    if not host or " " in host or ":" in host:
        host = str(srv.get("raw_ip") or "").strip()
    ports = srv.get("ports") if isinstance(srv.get("ports"), dict) else {}
    port = _int(ports.get("game"), 0)
    if host and 1 <= port <= 65535:
        return f"{host}:{port}"
    return ""


def _active_pool_template(conn, mid: str) -> tuple[str, str]:
    row = _match_row(conn, mid)
    return str(row.get("template_id") or ""), str(row.get("region") or "NA")


def _configure_duplicate(server_id: str, mid: str) -> None:
    slots = _cfg_int("DATHOST_SLOTS", 11, 5, 64)
    autostop = _cfg_int("DATHOST_AUTOSTOP_MINUTES", 15, 5, 240)
    fields = {
        "name": "Queued " + mid[:8],
        "user_data": _user_data(mid),
        # A duplicate may copy the template's deletion_protection; always clear it
        # on throwaway match servers so teardown can delete them.
        "deletion_protection": "false",
        "autostop": "true",
        "autostop_minutes": str(autostop),
        "cs2_settings.slots": str(slots),
        "cs2_settings.rcon": secrets.token_hex(16),
        "cs2_settings.game_mode": "competitive",
        "cs2_settings.disable_bots": "true",
        "cs2_settings.enable_gotv": "false",
        "cs2_settings.insecure": "false",
    }
    update_server(server_id, fields)


def _team_slot_map(row: dict) -> dict[str, str]:
    """Map internal teams to DatHost match slots.

    DatHost's CS2 Match API starts team1 as CT and team2 as T. The team that
    picked the final map (matches.t_start_team) must start on T, so it goes to
    team2; the other team goes to team1 (CT). Legacy rows without a picker keep
    the original T1->team1, T2->team2 mapping.
    """
    picker = str(row.get("t_start_team") or "").strip().upper()
    if picker == "T1":
        return {"T1": "team2", "T2": "team1"}
    return {"T1": "team1", "T2": "team2"}


def _match_payload(conn, mid: str) -> dict:
    row = _match_row(conn, mid)
    map_id = MAP_IDS.get(str(row.get("map") or ""), "")
    if not map_id:
        raise DatHostError(0, "unsupported map for DatHost: " + str(row.get("map") or ""))
    team_slots = _team_slot_map(row)
    slot_to_team = {slot: team for team, slot in team_slots.items()}
    rows = conn.execute(
        """SELECT mp.steamid64, mp.team, u.display_name FROM match_players mp
           LEFT JOIN users u ON u.steamid64=mp.steamid64 WHERE mp.match_id=?""", (mid,)
    ).fetchall()
    players = []
    for r in rows:
        team = str(r["team"] or "").upper()
        dh_team = team_slots.get(team, "")
        if not dh_team:
            raise DatHostError(0, "unexpected team label: " + team)
        players.append({
            "steam_id_64": str(r["steamid64"]),
            "team": dh_team,
            "nickname_override": str(r["display_name"] or "")[:32],
        })
    if not players:
        raise DatHostError(0, "no players in match")
    public_base = (CFG.get("PUBLIC_BASE") or "").strip().rstrip("/")
    if not public_base:
        raise DatHostError(0, "PUBLIC_BASE is not configured")
    server_key = (CFG.get("SERVER_API_KEY") or "").strip()
    if not server_key:
        raise DatHostError(0, "SERVER_API_KEY is not configured")
    return {
        "game_server_id": row.get("provider_server_id") or "",
        "team1": {"name": "Team " + slot_to_team.get("team1", "T2")},
        "team2": {"name": "Team " + slot_to_team.get("team2", "T1")},
        "players": players,
        "settings": {
            "map": map_id,
            "password": None,
            "connect_time": _cfg_int("DATHOST_CONNECT_TIME", 300, 60, 1800),
            "match_begin_countdown": _cfg_int("DATHOST_START_COUNTDOWN", 20, 5, 120),
            "team_size": 5,
            "wait_for_gotv": False,
            "enable_plugin": True,
            "enable_tech_pause": True,
        },
        "webhooks": {
            "match_end_url": "",
            "round_end_url": "",
            "player_votekick_success_url": "",
            "event_url": public_base + "/api/server/event",
            "enabled_events": list(WEBHOOK_EVENTS),
            "authorization_header": "Bearer " + server_key,
        },
    }


def _adopt_match_id(server_id: str) -> str:
    """After an uncertain create_match call, look for a running match on the server."""
    try:
        srv = get_server(server_id)
    except Exception:
        return ""
    return str(srv.get("match_id") or "")


def _provision_from_server(conn, mid: str, server_id: str) -> None:
    _update_match(conn, mid, provider_server_id=server_id, provision_state="creating")
    row = _match_row(conn, mid)
    try:
        _configure_duplicate(server_id, mid)
    except Exception as exc:
        _fail(conn, _match_row(conn, mid), "configure", str(exc))
        return
    try:
        payload = _match_payload(conn, mid)
        payload["game_server_id"] = server_id
        resp = create_match(payload)
        pm = str(resp.get("id") or "")
    except Exception as exc:
        pm = _adopt_match_id(server_id)
        if pm:
            _update_match(conn, mid, provider_match_id=pm, provision_state="booting")
            return
        _fail(conn, _match_row(conn, mid), "create_match", str(exc))
        return
    if not pm:
        pm = _adopt_match_id(server_id)
    if not pm:
        _fail(conn, _match_row(conn, mid), "create_match", "DatHost did not return a match id")
        return
    _update_match(conn, mid, provider_match_id=pm, provision_state="booting")
    _log(conn, mid, "dathost_match_create", {"provider_match_id": pm, "provider_server_id": server_id})


def _teardown(conn, row: dict) -> None:
    mid = row["id"]
    sid = str(row.get("provider_server_id") or "")
    if not sid:
        _update_match(conn, mid, provision_state="deleted")
        return
    last = _last_delete_attempt.get(mid, 0.0)
    if time.monotonic() - last < 60.0:
        return
    _last_delete_attempt[mid] = time.monotonic()
    try:
        delete_server(sid)
    except DatHostError as exc:
        _log(conn, mid, "dathost_error", {"step": "delete_server", "status": exc.status, "error": exc.message})
        return
    _last_delete_attempt.pop(mid, None)
    _log(conn, mid, "dathost_deleted", {"server_id": sid})
    _update_match(conn, mid, provision_state="deleted")


def _fail(conn, row: dict, step: str, error: str) -> None:
    mid = row["id"]
    msg = str(error or "DatHost setup failed")[:300]
    _log(conn, mid, "dathost_error", {"step": step, "error": msg})
    t = now()
    local = conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()
    if local and local["state"] == "active":
        conn.execute(
            "UPDATE matches SET state='cancelled', ended_at=COALESCE(ended_at, ?), cancel_reason=? WHERE id=? AND state='active'",
            (t, ("Server setup failed: " + msg)[:200], mid),
        )
        conn.execute(
            "UPDATE lobbies SET state='waiting', match_id=NULL, host_ready=0, guest_ready=0, updated_at=? "
            "WHERE match_id=? AND state='found'", (t, mid),
        )
    _update_match(conn, mid, provision_state="canceled", provision_error=msg)
    conn.commit()
    _teardown(conn, _match_row(conn, mid))


def _payload_from_match(conn, mid: str, match: dict) -> dict:
    row = _match_row(conn, mid)
    team_slots = _team_slot_map(row)
    slot_to_team = {slot: team for team, slot in team_slots.items()}
    roster = {
        r["steamid64"]: dict(r) for r in conn.execute(
            """SELECT mp.steamid64, mp.team, u.display_name FROM match_players mp
               LEFT JOIN users u ON u.steamid64=mp.steamid64 WHERE mp.match_id=?""", (mid,)
        ).fetchall()
    }
    rounds = _int(match.get("rounds_played"), 0)

    def score(side) -> int:
        if isinstance(side, dict):
            st = side.get("stats") if isinstance(side.get("stats"), dict) else {}
            return _int(st.get("score"), 0)
        return 0

    slot_scores = {"team1": score(match.get("team1")), "team2": score(match.get("team2"))}
    teams = {our: slot_scores.get(slot, 0) for our, slot in team_slots.items()}
    if all(v == 0 for v in teams.values()):
        # Fallback: the last round_end event carries the score if team stats are absent.
        for ev in reversed(_events(match)):
            if isinstance(ev, dict) and ev.get("event") == "round_end" and isinstance(ev.get("payload"), dict):
                pl = ev["payload"]
                if "team1_score" in pl or "team2_score" in pl:
                    slot_scores = {"team1": _int(pl.get("team1_score"), 0), "team2": _int(pl.get("team2_score"), 0)}
                    teams = {our: slot_scores.get(slot, 0) for our, slot in team_slots.items()}
                    break
    dh_players = {}
    for p in match.get("players") or []:
        if isinstance(p, dict):
            sid = str(p.get("steam_id_64") or p.get("steamid64") or "")
            if sid:
                dh_players[sid] = p
    out = []
    for sid, rp in roster.items():
        p = dh_players.get(sid) or {}
        dh_team = str(p.get("team") or "")
        mapped = slot_to_team.get(dh_team, "")
        our_team = str(rp.get("team") or mapped or "")
        st = p.get("stats") if isinstance(p.get("stats"), dict) else {}
        kills = max(0, _int(st.get("kills"), 0))
        deaths = max(0, _int(st.get("deaths"), 0))
        assists = max(0, _int(st.get("assists"), 0))
        hs = max(0, _int(st.get("kills_with_headshot"), 0))
        dmg = max(0, _int(st.get("damage_dealt"), 0))
        adr = round(dmg / rounds, 1) if rounds > 0 else 0.0
        hs_pct = round(min(100.0, 100.0 * hs / kills), 1) if kills > 0 else 0.0
        out.append({
            "steamid64": sid, "team": our_team, "kills": kills, "deaths": deaths, "assists": assists,
            "adr": adr, "hs_pct": hs_pct, "kast": 0, "rating": 0, "kast_known": 0, "rating_known": 0,
        })
    return {"matchId": mid, "event": "match_end", "teams": teams, "players": out}


def _handle_end(conn, row: dict, match: dict) -> None:
    mid = row["id"]
    _ended_seen.pop(mid, None)
    local = conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()
    if local and local["state"] == "finished":
        _update_match(conn, mid, provision_state="ended")
        _teardown(conn, _match_row(conn, mid))
        return
    if local and local["state"] == "cancelled":
        # The match was already cancelled locally (for example a readiness timeout).
        _update_match(conn, mid, provision_state="canceled")
        _teardown(conn, _match_row(conn, mid))
        return
    payload = _payload_from_match(conn, mid, match)
    try:
        import app
        handler = app.Handler.__new__(app.Handler)
        msg, status = handler.apply_server_result(conn, mid, payload)
    except Exception as exc:
        _log(conn, mid, "dathost_error", {"step": "apply_result", "error": str(exc)[:300]})
        return
    if status >= 300:
        _log(conn, mid, "dathost_error", {"step": "apply_result", "status": status, "result": msg})
        return
    conn.commit()
    state_row = conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()
    if not state_row or state_row["state"] != "finished":
        _log(conn, mid, "dathost_error", {"step": "apply_result", "result": msg, "error": "match not finalized"})
        return
    _log(conn, mid, "dathost_match_end", {
        "teams": payload.get("teams"), "rounds_played": _int(match.get("rounds_played"), 0),
        "provider_match_id": row.get("provider_match_id"),
    })
    _update_match(conn, mid, provision_state="ended", provision_error="")
    _teardown(conn, _match_row(conn, mid))


def _handle_cancel(conn, row: dict, match: dict) -> None:
    mid = row["id"]
    _ended_seen.pop(mid, None)
    reason = str(match.get("cancel_reason") or "Server canceled the match")[:200]
    local = conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()
    if local and local["state"] == "finished":
        _update_match(conn, mid, provision_state="ended")
        _teardown(conn, _match_row(conn, mid))
        return
    t = now()
    if local and local["state"] == "active":
        conn.execute(
            "UPDATE matches SET state='cancelled', ended_at=COALESCE(ended_at, ?), cancel_reason=? WHERE id=? AND state='active'",
            (t, reason, mid),
        )
        conn.execute(
            "UPDATE lobbies SET state='waiting', match_id=NULL, host_ready=0, guest_ready=0, updated_at=? "
            "WHERE match_id=? AND state='found'", (t, mid),
        )
    _update_match(conn, mid, provision_state="canceled", cancel_reason=reason, provision_error="", ended_at=t)
    conn.commit()
    _log(conn, mid, "dathost_canceled", {"reason": reason, "provider_match_id": row.get("provider_match_id")})
    _teardown(conn, _match_row(conn, mid))


def _timeout_cancel(conn, row: dict, match: dict | None, reason: str) -> None:
    pm = str(row.get("provider_match_id") or "")
    if pm:
        try:
            cancel_match(pm)
        except DatHostError:
            pass
    _handle_cancel(conn, row, {"cancel_reason": reason})


def _provision(conn, row: dict) -> None:
    mid = row["id"]
    if not configured():
        _fail(conn, row, "config", "DatHost account email/password are not configured")
        return
    if not (CFG.get("SERVER_API_KEY") or "").strip():
        _fail(conn, row, "config", "SERVER_API_KEY is not configured")
        return
    if not (CFG.get("PUBLIC_BASE") or "").strip():
        _fail(conn, row, "config", "PUBLIC_BASE is not configured")
        return
    local = conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()
    if not local or local["state"] != "active":
        _update_match(conn, mid, provision_state="canceled", provision_error="Match is no longer active")
        _teardown(conn, _match_row(conn, mid))
        return
    template_id = str(row.get("template_id") or "")
    if not template_id:
        _fail(conn, row, "config", "DatHost pool server has no template id")
        return
    cur = conn.execute(
        "UPDATE matches SET provision_state='duplicating', provision_error='', provision_updated_at=? "
        "WHERE id=? AND provision_state='queued'", (now(), mid),
    )
    conn.commit()
    if cur.rowcount == 0:
        return
    fallback_location = location_for(str(row.get("region") or "NA"))
    preferred = str(row.get("location") or "").strip() or fallback_location
    attempts = [preferred] + ([fallback_location] if fallback_location != preferred else [])
    dup = {}
    location = preferred
    last_error = ""
    for loc in attempts:
        try:
            res = duplicate_server(template_id, loc)
        except Exception as exc:
            last_error = str(exc)
            continue
        if str(res.get("id") or ""):
            dup = res
            location = loc
            break
        last_error = "DatHost did not return a server id"
    if not dup.get("id"):
        _fail(conn, _match_row(conn, mid), "duplicate", last_error or "DatHost did not return a server id")
        return
    server_id = str(dup.get("id") or "")
    if location != preferred:
        _log(conn, mid, "dathost_location_fallback", {
            "preferred": preferred, "fallback": location, "error": last_error[:200],
        })
    _log(conn, mid, "dathost_duplicate", {
        "server_id": server_id, "location": location, "cost_per_hour": dup.get("cost_per_hour"),
    })
    _provision_from_server(conn, mid, server_id)


def _recover_provision(conn, row: dict) -> None:
    mid = row["id"]
    try:
        servers = list_servers()
    except Exception:
        return
    sid = str(row.get("provider_server_id") or "")
    found = None
    for s in servers:
        if not isinstance(s, dict):
            continue
        if sid and str(s.get("id") or "") == sid:
            found = s
            break
        if str(s.get("user_data") or "") == _user_data(mid):
            found = s
    if found is None:
        _update_match(conn, mid, provision_state="queued")
        return
    sid = str(found.get("id") or "")
    if not sid:
        _update_match(conn, mid, provision_state="queued")
        return
    ongoing = str(found.get("match_id") or "")
    if ongoing:
        _update_match(conn, mid, provider_server_id=sid, provider_match_id=ongoing, provision_state="booting")
        return
    _provision_from_server(conn, mid, sid)


def _tick_match(conn, row: dict) -> None:
    mid = row["id"]
    state = str(row.get("provision_state") or "")
    updated = _int(row.get("provision_updated_at"), 0)
    sid = str(row.get("provider_server_id") or "")
    pm = str(row.get("provider_match_id") or "")
    if state == "queued":
        _provision(conn, row)
        return
    if state in ("duplicating", "creating"):
        if now() - updated <= PROVISION_STUCK_SECONDS:
            return
        _recover_provision(conn, row)
        return
    if state == "booting":
        if not pm:
            _recover_provision(conn, row)
            return
        try:
            m = get_match(pm)
        except DatHostError as exc:
            if exc.status == 404:
                _timeout_cancel(conn, row, None, "DatHost match not found")
            elif now() - updated > READY_TIMEOUT_SECONDS:
                _timeout_cancel(conn, row, None, "Server did not become ready in time")
            return
        if _is_canceled(m):
            _handle_cancel(conn, row, m)
            return
        if _is_finished(m) or _ended_grace_elapsed(mid, m):
            _handle_end(conn, row, m)
            return
        if _has_event(m, "server_ready_for_players") and sid:
            try:
                srv = get_server(sid)
            except DatHostError:
                srv = {}
            addr = _addr_from_server(srv)
            if addr:
                _update_match(conn, mid, server_addr=addr, connect_url="steam://connect/" + addr,
                              provision_state="ready", provision_error="")
                _log(conn, mid, "dathost_ready", {
                    "addr": addr, "cost_per_hour": srv.get("cost_per_hour"), "provider_server_id": sid,
                })
                return
        if now() - updated > READY_TIMEOUT_SECONDS:
            _timeout_cancel(conn, row, m, "Server did not become ready in time")
        return
    if state == "ready":
        if not pm:
            _timeout_cancel(conn, row, None, "DatHost match id missing")
            return
        try:
            m = get_match(pm)
        except DatHostError as exc:
            if exc.status == 404:
                _timeout_cancel(conn, row, None, "DatHost match not found")
            elif now() - updated > MAX_MATCH_SECONDS:
                _timeout_cancel(conn, row, None, "Match exceeded the maximum running time")
            return
        if _is_canceled(m):
            _handle_cancel(conn, row, m)
            return
        if _is_finished(m) or _ended_grace_elapsed(mid, m):
            _handle_end(conn, row, m)
            return
        if now() - updated > MAX_MATCH_SECONDS:
            _timeout_cancel(conn, row, m, "Match exceeded the maximum running time")
        return
    if state in ("ended", "canceled"):
        _teardown(conn, row)


def _maybe_orphan_sweep(conn) -> None:
    global _last_orphan_sweep
    if time.monotonic() - _last_orphan_sweep < ORPHAN_SWEEP_SECONDS:
        return
    _last_orphan_sweep = time.monotonic()
    try:
        templates = {
            str(r["provider_ref"]) for r in conn.execute(
                "SELECT DISTINCT provider_ref FROM servers WHERE provider='dathost' AND provider_ref != ''"
            ).fetchall()
        }
        servers = list_servers()
    except Exception:
        return
    t = now()
    for s in servers:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or "")
        if not sid or sid in templates or str(s.get("user_data") or "") == "queued:template":
            continue
        ud = str(s.get("user_data") or "")
        if not ud.startswith("queued:"):
            continue
        mid = ud.split(":", 1)[1]
        if not mid:
            continue
        m = conn.execute("SELECT state, provision_state FROM matches WHERE id=?", (mid,)).fetchone()
        created = _int(s.get("created_at"), 0)
        stray = False
        if m is None:
            stray = created < t - 300
        elif m["state"] in ("finished", "cancelled") and m["provision_state"] in ("deleted", "error", "canceled"):
            stray = True
        if not stray:
            continue
        try:
            delete_server(sid)
        except DatHostError as exc:
            _log(conn, mid, "dathost_error", {"step": "orphan_delete", "server_id": sid, "error": exc.message})
            continue
        _log(conn, mid, "dathost_deleted", {"server_id": sid, "orphan_sweep": True})


def tick() -> int:
    """Process every DatHost match that needs lifecycle work. Safe to call repeatedly."""
    worked = 0
    with connect() as conn:
        rows = conn.execute(
            """SELECT m.*, s.provider AS srv_provider, s.provider_ref AS template_id
               FROM matches m LEFT JOIN servers s ON s.id=m.server_id
               WHERE m.provision_state IN ('queued','duplicating','creating','booting','ready','ended','canceled')
                 AND (s.provider='dathost' OR m.provider_server_id != '' OR m.provider_match_id != '')
               ORDER BY m.created_at ASC"""
        ).fetchall()
        for row in rows:
            worked += 1
            try:
                _tick_match(conn, dict(row))
            except Exception as exc:
                _log(conn, row["id"], "dathost_error", {"step": "tick", "error": (type(exc).__name__ + ": " + str(exc))[:300]})
        _maybe_orphan_sweep(conn)
    return worked


def wake() -> None:
    _wake.set()


def worker_loop() -> None:
    while True:
        try:
            tick()
        except Exception:
            pass
        _wake.wait(3.0)
        _wake.clear()


# ---------- webhook entry ----------

def is_webhook(data) -> bool:
    """True only for DatHost match objects (full webhook payloads), not server plugin events."""
    if not isinstance(data, dict):
        return False
    if data.get("matchId") or data.get("match_id"):
        return False
    if not str(data.get("id") or "").strip():
        return False
    markers = 0
    if isinstance(data.get("team1"), dict) and isinstance(data.get("team2"), dict):
        markers += 1
    if isinstance(data.get("players"), list):
        markers += 1
    if isinstance(data.get("events"), list):
        markers += 1
    if isinstance(data.get("webhooks"), dict):
        markers += 1
    rounds = data.get("rounds_played")
    if isinstance(rounds, int) and not isinstance(rounds, bool):
        markers += 1
    if str(data.get("game_server_id") or "").strip():
        markers += 1
    if str(data.get("cancel_reason") or "").strip():
        markers += 1
    return markers >= 2


def handle_webhook(conn, data: dict) -> str:
    pm = str(data.get("id") or "")
    gsid = str(data.get("game_server_id") or "")
    mid = ""
    if pm:
        r = conn.execute("SELECT id FROM matches WHERE provider_match_id=?", (pm,)).fetchone()
        if r:
            mid = r["id"]
    if not mid and gsid:
        r = conn.execute("SELECT id FROM matches WHERE provider_server_id=?", (gsid,)).fetchone()
        if r:
            mid = r["id"]
    _log(conn, mid, "dathost_webhook", data)
    wake()
    return mid
