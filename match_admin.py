"""Owner-side manual match creation (no automatic matchmaker yet)."""
from __future__ import annotations

import secrets

from db import now


def create_manual_match(conn, team1: list[str], team2: list[str], region: str = "NA",
                        mode: str = "solo", map_name: str = "", state: str = "veto",
                        pair_key: str = "") -> str:
    ids = team1 + team2
    if not team1 or not team2:
        raise ValueError("both teams need at least one player")
    if len(set(ids)) != len(ids):
        raise ValueError("a player appears twice")
    known = {r["steamid64"] for r in conn.execute(
        "SELECT steamid64 FROM users WHERE steamid64 IN (" + ",".join("?" for _ in ids) + ")", ids
    )}
    missing = [x for x in ids if x not in known]
    if missing:
        raise ValueError("unknown SteamID(s): " + ", ".join(missing))
    mid = secrets.token_hex(8)
    t = now()
    conn.execute(
        """INSERT INTO matches (id,region,mode,pair_key,map,state,created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (mid, region, mode, pair_key, map_name, state, t),
    )
    for team, members in (("T1", team1), ("T2", team2)):
        for sid in members:
            conn.execute(
                """INSERT INTO match_players
                   (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
                   VALUES (?,?,?,'',1000,1000,0,0,0,0,0,0,0,0)""",
                (mid, sid, team),
            )
    conn.commit()
    return mid
