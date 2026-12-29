"""Solo 5v5 matchmaker: pairs 10 searching lobbies in one region into a match."""
from __future__ import annotations

import secrets
import time

import cs2_rcon
import locations
from config import ELO_RANGE
from db import connect, now
from match_elo import register_match

ACCEPT_WINDOW = 30
VETO_WINDOW = 600          # 10 minutes to finish map veto (6 bans + final map pick)
ACTIVE_WINDOW = 3 * 3600   # manual-server match hard cap (DatHost has its own worker timeout)
PING_TTL = 12 * 3600       # stored browser ping samples older than this are ignored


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
                  AND m.state IN ('accepting','scheduled','veto','active')) < s.max_matches
           ORDER BY (SELECT COUNT(*) FROM matches m WHERE m.server_id=s.id
                     AND m.state IN ('accepting','scheduled','veto','active')) ASC,
                    s.created_at ASC LIMIT 1""",
        (region,),
    ).fetchone()
    return dict(row) if row else {}


def pick_location(conn, region: str, steamids: list[str]) -> str:
    """Pick the DatHost location with the lowest average browser-measured ping for the 10 players.

    Uses only recent real ping samples from user_pings; falls back to the
    region's configured DatHost location when samples are missing/stale or a
    location lacks responses from at least half the match. DatHost provisioning
    still falls back to the region default if the chosen location is unavailable.
    """
    region = str(region or "NA").upper()
    default = locations.default_location(region)
    sids = [str(s) for s in (steamids or []) if str(s)]
    if not sids:
        return default
    valid = {x["id"] for x in locations.for_region(region)}
    cutoff = now() - PING_TTL
    rows = conn.execute(
        "SELECT steamid64, location, ping_ms FROM user_pings WHERE region=? AND updated_at>=?",
        (region, cutoff),
    ).fetchall()
    by_loc: dict[str, dict[str, int]] = {}
    for r in rows:
        loc = str(r["location"] or "")
        sid = str(r["steamid64"] or "")
        try:
            ms = int(r["ping_ms"])
        except (TypeError, ValueError):
            continue
        if loc not in valid or sid not in sids or not (1 <= ms <= 2000):
            continue
        cur = by_loc.setdefault(loc, {})
        if sid not in cur or ms < cur[sid]:
            cur[sid] = ms
    threshold = max(1, (len(set(sids)) + 1) // 2)
    best = default
    best_avg = None
    for loc in sorted(valid):
        pings = [by_loc.get(loc, {})[sid] for sid in set(sids) if sid in by_loc.get(loc, {})]
        if len(pings) < threshold:
            continue
        avg = sum(pings) / len(pings)
        if (best_avg is None or avg < best_avg - 1e-9
                or (abs(avg - best_avg) <= 1e-9 and loc == default and best != default)):
            best = loc
            best_avg = avg
    return best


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
    # Queue rule: every individual in a match must be within 3,000 ELO of each other.
    elos = [int(p.get("elo") or 0) for p in players]
    if max(elos) - min(elos) > ELO_RANGE:
        return ""
    t1, t2 = balance_teams(players)
    mid = secrets.token_hex(8)
    t = now()
    location = pick_location(conn, region, [p["steamid64"] for p in players])
    conn.execute(
        "INSERT INTO matches (id,region,mode,map,state,accept_deadline,created_at,server_id,location) VALUES (?,?,'solo','','accepting',?,?,?,?)",
        (mid, region, t + ACCEPT_WINDOW, t, server_id, location),
    )
    for team, group in (("T1", t1), ("T2", t2)):
        for p in group:
            conn.execute(
                """INSERT INTO match_players
                   (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
                   VALUES (?,?,?,'',1000,1000,0,0,0,0,0,0,0,0)""",
                (mid, p["steamid64"], team),
            )
    # Pre-match ELO registration: every matchmade player is solo queued (+35/-35).
    register_match(conn, mid, "solo", "", [p["steamid64"] for p in players])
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
        conn.execute(
            "UPDATE matches SET state='veto', veto_deadline=? WHERE id=?",
            (now() + VETO_WINDOW, mid),
        )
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


def release_lobbies(conn, mid: str) -> None:
    """Return this match's formed lobbies to waiting after a terminal/cancelled match."""
    conn.execute(
        "UPDATE lobbies SET state='waiting', match_id=NULL, host_ready=0, guest_ready=0, updated_at=? "
        "WHERE match_id=? AND state='found'",
        (now(), mid),
    )


def expire_veto(conn) -> int:
    """Cancel matches whose map veto was abandoned past its deadline."""
    rows = conn.execute(
        "SELECT id FROM matches WHERE state='veto' AND veto_deadline > 0 AND veto_deadline < ?",
        (now(),),
    ).fetchall()
    st = now()
    for r in rows:
        mid = r["id"]
        conn.execute(
            "UPDATE matches SET state='cancelled', ended_at=?, cancel_reason='Map veto timed out' "
            "WHERE id=? AND state='veto'",
            (st, mid),
        )
        release_lobbies(conn, mid)
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES ('system','veto-timeout',?,?)",
            (mid, st),
        )
    if rows:
        conn.commit()
    return len(rows)


def expire_active(conn) -> int:
    """Cancel manual-hosted matches that never reported a result in time."""
    rows = conn.execute(
        """SELECT m.id FROM matches m LEFT JOIN servers s ON s.id=m.server_id
           WHERE m.state='active' AND m.active_deadline > 0 AND m.active_deadline < ?
             AND m.provider_server_id='' AND m.provider_match_id=''
             AND (s.provider IS NULL OR s.provider='manual')""",
        (now(),),
    ).fetchall()
    st = now()
    for r in rows:
        mid = r["id"]
        conn.execute(
            "UPDATE matches SET state='cancelled', ended_at=?, cancel_reason='Match timed out' "
            "WHERE id=? AND state='active'",
            (st, mid),
        )
        release_lobbies(conn, mid)
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES ('system','match-timeout',?,?)",
            (mid, st),
        )
    if rows:
        conn.commit()
    return len(rows)


def blocked_pairs(conn) -> set[tuple[str, str]]:
    """Undirected set of pairs with a block in either direction."""
    out: set[tuple[str, str]] = set()
    for r in conn.execute("SELECT blocker, blocked FROM player_blocks"):
        out.add((r["blocker"], r["blocked"]))
        out.add((r["blocked"], r["blocker"]))
    return out


def pick_compatible(candidates: list, bad: set[tuple[str, str]], need: int = 10,
                    elo_range: int = ELO_RANGE) -> list:
    """Pick the earliest compatible group of `need` searching lobbies.

    Rules: no blocked pairs, and every player in the match must be within
    `elo_range` ELO of each other (highest ELO minus lowest ELO <= elo_range;
    3,000 by default). Candidates are ordered by queue wait time and each row
    carries its host's current ELO as `host_elo` (fallback `elo`/1,000).
    """
    rows = [r if isinstance(r, dict) else dict(r) for r in candidates]
    for start in range(0, max(0, len(rows) - need + 1)):
        anchor = rows[start]
        group = [anchor]
        lo = hi = int(anchor.get("host_elo", anchor.get("elo", 1000)) or 0)
        for row in rows[start + 1:]:
            elo = int(row.get("host_elo", row.get("elo", 1000)) or 0)
            nlo, nhi = min(lo, elo), max(hi, elo)
            if nhi - nlo > elo_range:
                continue
            host = row["host"]
            if all((host, g["host"]) not in bad for g in group):
                group.append(row)
                lo, hi = nlo, nhi
                if len(group) == need:
                    return group
    return []


def form_matches(conn) -> list[str]:
    made = []
    setting = conn.execute("SELECT value FROM settings WHERE key='matchmaking_open'").fetchone()
    if setting is not None and str(setting["value"]).strip() == "0":
        # Matchmaking was closed by the owner: pause every waiting search.
        cur = conn.execute(
            "UPDATE lobbies SET state='waiting', search_started_at=NULL, host_ready=0, guest_ready=0, updated_at=? "
            "WHERE state='finding' AND guest IS NULL AND mode='solo'",
            (now(),),
        )
        if cur.rowcount:
            conn.commit()
        return made
    regions = [r["region"] for r in conn.execute(
        """SELECT DISTINCT region FROM lobbies WHERE state='finding' AND guest IS NULL AND mode='solo'
           AND NOT EXISTS (SELECT 1 FROM match_players mp JOIN matches m ON m.id=mp.match_id
                           WHERE mp.steamid64=lobbies.host
                             AND m.state IN ('accepting','scheduled','veto','active'))"""
    )]
    for region in regions:
        while True:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except Exception:
                pass
            candidates = conn.execute(
                """SELECT l.*, u.elo AS host_elo FROM lobbies l
                   JOIN users u ON u.steamid64=l.host
                   WHERE l.state='finding' AND l.guest IS NULL AND l.mode='solo' AND l.region=?
                     AND NOT EXISTS (SELECT 1 FROM match_players mp JOIN matches m ON m.id=mp.match_id
                                     WHERE mp.steamid64=l.host
                                       AND m.state IN ('accepting','scheduled','veto','active'))
                   ORDER BY COALESCE(l.search_started_at, l.created_at) ASC, l.created_at ASC LIMIT 400""",
                (region,),
            ).fetchall()
            rows = pick_compatible(candidates, blocked_pairs(conn), 10, ELO_RANGE)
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
                expire_veto(conn)
                expire_active(conn)
                form_matches(conn)
                cs2_rcon.push_pending(conn)
        except Exception:
            pass
        time.sleep(3)
