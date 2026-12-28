"""DatHost CS2 Match API adapter (only runs when the owner saves an API key)."""
from __future__ import annotations

import json
import urllib.request

from config import CFG
from db import connect, now

API_BASE = "https://dathost.net/api/0.1"
MAP_IDS = {
    "Mirage": "de_mirage", "Inferno": "de_inferno", "Nuke": "de_nuke",
    "Ancient": "de_ancient", "Anubis": "de_anubis", "Dust II": "de_dust2",
    "Train": "de_train", "Overpass": "de_overpass", "Vertigo": "de_vertigo",
    "Cache": "de_cache", "Cobblestone": "de_cbble",
}


def configured() -> bool:
    return bool(CFG.get("DATHOST_API_KEY"))


def create_cs2_match(game_server_id: str, match_id: str, map_name: str, players: list[dict]) -> dict:
    key = CFG.get("DATHOST_API_KEY", "")
    if not key:
        raise RuntimeError("DatHost API key is not configured")
    teams = sorted({str(p.get("team") or "") for p in players if p.get("team")})
    if len(teams) < 2:
        raise RuntimeError("players need two teams")
    team_map = {teams[0]: "team1", teams[1]: "team2"}
    base = CFG.get("PUBLIC_BASE", "").rstrip("/")
    body = {
        "game_server_id": game_server_id,
        "players": [
            {
                "steam_id_64": str(p["steamid64"]),
                "team": team_map.get(str(p.get("team") or ""), "team1"),
                "nickname_override": (p.get("display_name") or "")[:32],
            }
            for p in players
        ],
        "team1": {"name": "Team " + teams[0][:16]},
        "team2": {"name": "Team " + teams[1][:16]},
        "settings": {
            "map": MAP_IDS.get(map_name, "de_mirage"),
            "connect_time": 300,
            "match_begin_countdown": 30,
            "wait_for_gotv": False,
            "enable_plugin": True,
        },
        "webhooks": {
            "match_end_url": base + "/api/server/event",
            "round_end_url": base + "/api/server/event",
            "authorization_header": "Bearer " + CFG.get("SERVER_API_KEY", ""),
        },
    }
    header = CFG.get("DATHOST_API_HEADER", "X-Dathost-Api-Key") or "X-Dathost-Api-Key"
    req = urllib.request.Request(
        API_BASE + "/cs2-matches",
        data=json.dumps(body).encode("utf-8"),
        headers={header: key, "Content-Type": "application/json", "User-Agent": "Queued/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read(262144).decode("utf-8"))


def provision_match(mid: str) -> None:
    """Best effort: called in a background thread after the veto completes."""
    if not configured():
        return
    with connect() as conn:
        m = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        if not m or not m["server_id"]:
            return
        srv = conn.execute("SELECT * FROM servers WHERE id=?", (m["server_id"],)).fetchone()
        if not srv or srv["provider"] != "dathost" or not srv["provider_ref"]:
            return
        players = [
            dict(r) for r in conn.execute(
                """SELECT mp.steamid64, mp.team, u.display_name FROM match_players mp
                   LEFT JOIN users u ON u.steamid64=mp.steamid64 WHERE mp.match_id=?""", (mid,)
            )
        ]
        try:
            resp = create_cs2_match(srv["provider_ref"], mid, m["map"], players)
        except Exception as e:
            conn.execute(
                "INSERT INTO server_events (match_id,kind,payload,created_at) VALUES (?,?,?,?)",
                (mid, "dathost_error", json.dumps({"error": str(e)[:300]}), now()),
            )
            conn.commit()
            return
        conn.execute(
            "INSERT INTO server_events (match_id,kind,payload,created_at) VALUES (?,?,?,?)",
            (mid, "dathost_create", json.dumps(resp)[:1000000], now()),
        )
        addr = str(resp.get("connect_string") or resp.get("server_addr") or resp.get("server_address") or "")
        if not addr:
            so = resp.get("server") or {}
            ip = so.get("ip") or so.get("ip_address") or ""
            port = so.get("port") or so.get("game_port") or ""
            if ip and port:
                addr = f"{ip}:{port}"
        if addr:
            conn.execute("UPDATE matches SET server_addr=?, connect_url=? WHERE id=?",
                         (addr, "steam://connect/" + addr, mid))
        conn.commit()
