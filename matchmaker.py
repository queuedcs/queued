"""5v5 matchmaker: fills ten seats in one region from searching solo and duo lobbies.

A solo lobby seats one player (its host). A duo lobby (host + invited friend) seats
two players and is matched as a unit: duo partners always land on the same team and
are registered with the duo ELO rules (+20 win / -50 loss).
"""
from __future__ import annotations

import secrets
import time

import cs2_rcon
import locations
from config import ELO_RANGE, ELO_START
from db import connect, now
from match_elo import pair_key_for, register_match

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


def team_split(units: list[list[dict]]) -> tuple[list[dict], list[dict]]:
    """Split queue units into two 5-player teams with every duo pair kept together.

    Duo units (2 players) are placed first, balanced by head-count then ELO, and solo
    players then fill the remaining slots by ELO. A valid composition needs at least
    two solo players (each 5-player team has an odd number of solo slots once pairs
    take whole spots); pick_compatible enforces that. Returns ([], []) when the units
    cannot make two legal teams.
    """
    duos = [u for u in units if len(u) == 2]
    solos = [u for u in units if len(u) == 1]
    t1: list[dict] = []
    t2: list[dict] = []
    s1 = s2 = 0
    duos.sort(key=lambda u: (-sum(int(p.get("elo") or 0) for p in u), u[0]["steamid64"], u[1]["steamid64"]))
    for u in duos:
        total = sum(int(p.get("elo") or 0) for p in u)
        c1, c2 = len(t1), len(t2)
        if c1 + 2 > 5 and c2 + 2 > 5:
            return [], []
        if c1 + 2 > 5:
            pick = 2
        elif c2 + 2 > 5:
            pick = 1
        elif c1 != c2:
            pick = 1 if c1 < c2 else 2
        elif s1 != s2:
            pick = 1 if s1 < s2 else 2
        else:
            pick = 1 if (len(t1) + len(t2)) % 4 == 0 else 2
        if pick == 1:
            t1.extend(u)
            s1 += total
        else:
            t2.extend(u)
            s2 += total
    solos.sort(key=lambda u: (-int(u[0].get("elo") or 0), u[0]["steamid64"]))
    for i, u in enumerate(solos):
        total = int(u[0].get("elo") or 0)
        if len(t1) >= 5 and len(t2) >= 5:
            return [], []
        if len(t1) >= 5:
            pick = 2
        elif len(t2) >= 5:
            pick = 1
        elif s1 != s2:
            pick = 1 if s1 < s2 else 2
        elif len(t1) != len(t2):
            pick = 1 if len(t1) < len(t2) else 2
        else:
            pick = 1 if i % 2 == 0 else 2
        if pick == 1:
            t1.extend(u)
            s1 += total
        else:
            t2.extend(u)
            s2 += total
    if len(t1) != 5 or len(t2) != 5:
        return [], []
    return t1, t2


def make_match(conn, region: str, rows: list, server_id: str = "") -> str:
    units: list[list[dict]] = []
    pair_keys: list[str] = []
    players: list[dict] = []
    for r in rows:
        u = conn.execute(
            "SELECT steamid64, elo FROM users WHERE steamid64=?", (r["host"],)
        ).fetchone()
        if not u:
            return ""
        host = dict(u)
        guest_sid = str(r["guest"] or "") if "guest" in r.keys() else ""
        if guest_sid:
            g = conn.execute(
                "SELECT steamid64, elo FROM users WHERE steamid64=?", (guest_sid,)
            ).fetchone()
            if not g:
                return ""
            guest = dict(g)
            units.append([host, guest])
            players.extend([host, guest])
            pair_keys.append(pair_key_for(host["steamid64"], guest["steamid64"]))
        else:
            units.append([host])
            players.append(host)
    if len(players) != 10:
        return ""
    # Queue rule: every individual in a match must be within 1,000 ELO of each other.
    elos = [int(p.get("elo") or 0) for p in players]
    if max(elos) - min(elos) > ELO_RANGE:
        return ""
    t1, t2 = team_split(units)
    if len(t1) != 5 or len(t2) != 5:
        return ""
    mode = "duo" if pair_keys else "solo"
    pair_key = ",".join(pair_keys)
    mid = secrets.token_hex(8)
    t = now()
    location = pick_location(conn, region, [p["steamid64"] for p in players])
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,accept_deadline,created_at,server_id,location) VALUES (?,?,?,?,'','accepting',?,?,?,?)",
        (mid, region, mode, pair_key, t + ACCEPT_WINDOW, t, server_id, location),
    )
    for team, group in (("T1", t1), ("T2", t2)):
        for p in group:
            conn.execute(
                """INSERT INTO match_players
                   (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
                   VALUES (?,?,?,'',?,?,0,0,0,0,0,0,0,0)""",
                (mid, p["steamid64"], team, ELO_START, ELO_START),
            )
    # Pre-match ELO registration: duo pairs get +20/-50, solo players +35/-35.
    register_match(conn, mid, mode, pair_key, [p["steamid64"] for p in players])
    for r in rows:
        conn.execute(
            "UPDATE lobbies SET state='found', match_id=?, updated_at=? WHERE id=?",
            (mid, t, r["id"]),
        )
    conn.commit()
    return mid


def cancel_match(conn, mid: str, decliner: str = "") -> None:
    conn.execute("UPDATE matches SET state='cancelled', ended_at=? WHERE id=? AND state='accepting'", (now(), mid))
    for r in conn.execute("SELECT id, host, guest FROM lobbies WHERE match_id=?", (mid,)):
        # The decliner's lobby (host or invited duo partner) returns to its lobby;
        # every other lobby keeps searching.
        back = "waiting" if decliner and decliner in (r["host"], r["guest"]) else "finding"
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


QUEUED_UNIT_SQL = (
    "((l.mode='solo' AND l.guest IS NULL) OR (l.mode='duo' AND l.guest IS NOT NULL))"
)
NO_LIVE_MATCH_SQL = (
    "NOT EXISTS (SELECT 1 FROM match_players mp JOIN matches m ON m.id=mp.match_id "
    "WHERE mp.steamid64 IN (l.host, l.guest) "
    "AND m.state IN ('accepting','scheduled','veto','active'))"
)


def _queue_unit(row: dict) -> tuple[list[tuple[str, int]], bool] | None:
    """Return ([(steamid, elo), ...], is_duo) for a searching lobby row, or None."""
    host = str(row.get("host") or "")
    if not host:
        return None
    mode = str(row.get("mode") or "solo")
    guest = str(row.get("guest") or "")
    host_elo = int(row.get("host_elo", row.get("elo", ELO_START)) or 0)
    if mode == "duo":
        if not guest:
            return None
        guest_elo = int(row.get("guest_elo", ELO_START) or 0)
        return [(host, host_elo), (guest, guest_elo)], True
    if guest:
        return None
    return [(host, host_elo)], False


def _blocked_with(members: list[tuple[str, int]], bad: set[tuple[str, str]],
                  current: list[str]) -> bool:
    sids = [m[0] for m in members]
    for a in sids:
        for b in current + sids:
            if a != b and (a, b) in bad:
                return True
    return False


def pick_compatible(candidates: list, bad: set[tuple[str, str]], need: int = 10,
                    elo_range: int = ELO_RANGE) -> list:
    """Pick the earliest-wait compatible group of searching lobbies filling `need` seats.

    A solo lobby seats 1 player (host); a duo lobby (host + guest) seats 2 and is
    never split. Rules: no blocked pairs between any players in the match, every
    player within `elo_range` ELO of each other (highest minus lowest <= elo_range;
    1,000 by default), and at least two solo players so each 5-player team can hold
    its duo pairs. Candidates are ordered by queue wait time and each row carries
    `host_elo` (fallback `elo`/1,000) and, for duo lobbies, `guest_elo`.
    """
    rows: list[dict] = []
    units: list[tuple[list[tuple[str, int]], bool]] = []
    for r in candidates:
        row = r if isinstance(r, dict) else dict(r)
        unit = _queue_unit(row)
        if unit is None:
            continue
        rows.append(row)
        units.append(unit)
    n = len(rows)
    for start in range(n):
        m0, duo0 = units[start]
        k0 = len(m0)
        if k0 > need:
            continue
        elos0 = [e for _, e in m0]
        lo0, hi0 = min(elos0), max(elos0)
        if hi0 - lo0 > elo_range:
            continue
        cur: list[str] = [s for s, _ in m0]
        failed: set[tuple] = set()

        def dfs(idx: int, seats_left: int, solos: int, lo: int, hi: int):
            if seats_left == 0:
                return [] if solos >= 2 else None
            if idx >= n:
                return None
            key = (idx, seats_left, solos, lo, hi, frozenset(cur))
            if key in failed:
                return None
            members, is_duo = units[idx]
            k = len(members)
            if k <= seats_left and not _blocked_with(members, bad, cur):
                elos = [e for _, e in members]
                nlo, nhi = min(lo, min(elos)), max(hi, max(elos))
                if nhi - nlo <= elo_range:
                    cur.extend(s for s, _ in members)
                    res = dfs(idx + 1, seats_left - k, solos + (0 if is_duo else 1), nlo, nhi)
                    if res is not None:
                        return [idx] + res
                    del cur[-k:]
            res = dfs(idx + 1, seats_left, solos, lo, hi)
            if res is None:
                failed.add(key)
            return res

        rest = dfs(start + 1, need - k0, 0 if duo0 else 1, lo0, hi0)
        if rest is not None:
            return [rows[start]] + [rows[i] for i in rest]
    return []


def form_matches(conn) -> list[str]:
    made = []
    setting = conn.execute("SELECT value FROM settings WHERE key='matchmaking_open'").fetchone()
    if setting is not None and str(setting["value"]).strip() == "0":
        # Matchmaking was closed by the host: pause every waiting search (solo and duo).
        cur = conn.execute(
            "UPDATE lobbies AS l SET state='waiting', search_started_at=NULL, host_ready=0, guest_ready=0, updated_at=? "
            "WHERE l.state='finding' AND " + QUEUED_UNIT_SQL,
            (now(),),
        )
        if cur.rowcount:
            conn.commit()
        return made
    regions = [r["region"] for r in conn.execute(
        "SELECT DISTINCT l.region FROM lobbies l WHERE l.state='finding' AND "
        + QUEUED_UNIT_SQL + " AND " + NO_LIVE_MATCH_SQL
    )]
    for region in regions:
        while True:
            try:
                conn.execute("BEGIN IMMEDIATE")
            except Exception:
                pass
            candidates = conn.execute(
                """SELECT l.*, u.elo AS host_elo, gu.elo AS guest_elo FROM lobbies l
                   JOIN users u ON u.steamid64=l.host
                   LEFT JOIN users gu ON gu.steamid64=l.guest
                   WHERE l.state='finding' AND l.region=? AND """ + QUEUED_UNIT_SQL + " AND " + NO_LIVE_MATCH_SQL + """
                   ORDER BY COALESCE(l.search_started_at, l.created_at) ASC, l.created_at ASC LIMIT 400""",
                (region,),
            ).fetchall()
            rows = pick_compatible(candidates, blocked_pairs(conn), 10, ELO_RANGE)
            if sum(2 if (r["guest"] and r["mode"] == "duo") else 1 for r in rows) < 10:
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
