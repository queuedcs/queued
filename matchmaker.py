"""Solo 5v5 matchmaker: pairs 10 searching lobbies in one region into a match."""
from __future__ import annotations

import secrets
import time

import cs2_rcon
from db import connect, now

ACCEPT_WINDOW = 30


def balance_teams(players: list[dict]) -> tuple[list[dict], list[dict]]:
    """Snake draft by ELO so the two teams are as even as possible."""
    ordered = sorted(players, key=lambda p: (-(p.get("elo") or 0), p["steamid64"]))
    t1, t2 = [], []
    for i, p in enumerate(ordered):
        (t1 if i % 4 in (0, 3) else t2).append(p)
    return t1, t2


def pick_server(conn, region: str) -> dict:
    """Pick an online server with spare capacity in this region, if any."""
    row = conn.execute(
        """SELECT s.* FROM servers s WHERE s.region=? AND s.status='online'
             AND (SELECT COUNT(*) FROM matches m WHERE m.server_id=s.id
                  AND m.state IN ('accepting','scheduled','veto','knife','active')) < s.max_matches
           ORDER BY (SELECT COUNT(*) FROM matches m WHERE m.server_id=s.id
                     AND m.state IN ('accepting','scheduled','veto','knife','active')) ASC,
                    s.created_at ASC LIMIT 1""",
        (region,),
    ).fetchone()
    return dict(row) if row else {}


def make_match(conn, region: str, rows: list, server_id: str = "") -> str:
    players = []
    for r in rows:
        u = conn.execute(
            "SELECT steamid64, elo FROM users WHERE steamid64=?", (r["host"],)
        ).fetchone()
        if u:
            players.append(dict(u))
    if len(players) < 10:
        return ""
    t1, t2 = balance_teams(players)
    mid = secrets.token_hex(8)
    t = now()
    conn.execute(
        "INSERT INTO matches (id,region,mode,map,state,accept_deadline,created_at,server_id) VALUES (?,?,'solo','','accepting',?,?,?)",
        (mid, region, t + ACCEPT_WINDOW, t, server_id),
    )
    for team, group in (("T1", t1), ("T2", t2)):
        for p in group:
            conn.execute(
                """INSERT INTO match_players
                   (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
                   VALUES (?,?,?,'',1000,1000,0,0,0,0,0,0,0,0)""",
                (mid, p["steamid64"], team),
            )
    for r in rows:
        conn.execute(
            "UPDATE lobbies SET state='found', match_id=?, updated_at=? WHERE id=?",
            (mid, t, r["id"]),
        )
    conn.commit()
    return mid


def cancel_match(conn, mid: str, decliner: str = "") -> None:
    conn.execute("UPDATE matches SET state='cancelled', ended_at=? WHERE id=? AND state='accepting'", (now(), mid))
    for r in conn.execute("SELECT id, host FROM lobbies WHERE match_id=?", (mid,)):
        back = "waiting" if decliner and r["host"] == decliner else "finding"
        conn.execute(
            "UPDATE lobbies SET state=?, match_id=NULL, host_ready=0, guest_ready=0, updated_at=? WHERE id=?",
            (back, now(), r["id"]),
        )


def accept_match(conn, mid: str, sid: str) -> tuple[str, int]:
    m = conn.execute("SELECT state, accept_deadline FROM matches WHERE id=?", (mid,)).fetchone()
    if not m or m["state"] != "accepting":
        return "not accepting", 409
    if m["accept_deadline"] < now():
        cancel_match(conn, mid)
        conn.commit()
        return "expired", 409
    cur = conn.execute(
        "UPDATE match_players SET accepted=1 WHERE match_id=? AND steamid64=? AND accepted=0", (mid, sid)
    )
    if cur.rowcount == 0:
        conn.commit()
        return "already", 200
    left = conn.execute(
        "SELECT COUNT(*) FROM match_players WHERE match_id=? AND accepted=0", (mid,)
    ).fetchone()[0]
    if left == 0:
        conn.execute("UPDATE matches SET state='veto' WHERE id=?", (mid,))
    conn.commit()
    return "accepted", 200


def decline_match(conn, mid: str, sid: str) -> tuple[str, int]:
    m = conn.execute("SELECT state, accept_deadline FROM matches WHERE id=?", (mid,)).fetchone()
    if not m or m["state"] != "accepting":
        return "not accepting", 409
    mp = conn.execute(
        "SELECT accepted FROM match_players WHERE match_id=? AND steamid64=?", (mid, sid)
    ).fetchone()
    if not mp:
        return "not in match", 403
    if m["accept_deadline"] < now():
        cancel_match(conn, mid)
        conn.commit()
        return "expired", 409
    conn.execute("UPDATE match_players SET accepted=-1 WHERE match_id=? AND steamid64=?", (mid, sid))
    cancel_match(conn, mid, sid)
    conn.commit()
    return "declined", 200


def expire_accepting(conn) -> int:
    rows = conn.execute(
        "SELECT id FROM matches WHERE state='accepting' AND accept_deadline < ?", (now(),)
    ).fetchall()
    for r in rows:
        cancel_match(conn, r["id"])
    if rows:
        conn.commit()
    return len(rows)


def form_matches(conn) -> list[str]:
    made = []
    regions = [r["region"] for r in conn.execute(
        "SELECT DISTINCT region FROM lobbies WHERE state='finding' AND guest IS NULL AND mode='solo'"
    )]
    for region in regions:
        while True:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except Exception:
                pass
            rows = conn.execute(
                """SELECT * FROM lobbies
                   WHERE state='finding' AND guest IS NULL AND mode='solo' AND region=?
                   ORDER BY COALESCE(search_started_at, created_at) ASC, created_at ASC LIMIT 10""",
                (region,),
            ).fetchall()
            if len(rows) < 10:
                conn.commit()
                break
            srv = pick_server(conn, region)
            if not srv:
                # Wait for a free server instead of forming a match nobody can host.
                conn.commit()
                break
            mid = make_match(conn, region, rows, srv["id"])
            if not mid:
                conn.commit()
                break
            made.append(mid)
    return made


def loop() -> None:
    while True:
        try:
            with connect() as conn:
                expire_accepting(conn)
                form_matches(conn)
                cs2_rcon.push_pending(conn)
        except Exception:
            pass
        time.sleep(3)
