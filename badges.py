"""Queued achievement badges and paid-tenure tiers.

Every badge is computed from real platform rows (confirmed matches, ELO, QID,
signed Stripe subscription history, access-code vouches). Nothing is ever awarded by
guesswork or seeded inventory.
"""
from __future__ import annotations

from config import CFG

MONTH_SECONDS = 30 * 86400

# Twenty achievement badges. `shape` avoids the checkmark (reserved for future
# ID verification) and `tier` stays inside the muted blue/gold/silver palette.
BADGES = [
    {"id": "first-100", "name": "First Blood", "shape": "diamond", "tier": "gold",
     "desc": "One of the first 100 verified Queued accounts.", "kind": "qid", "target": 100},
    {"id": "creator", "name": "Creator", "shape": "shield", "tier": "gold",
     "desc": "Built Queued.", "kind": "creator", "target": 1},
    {"id": "first-match", "name": "Debut", "shape": "circle", "tier": "silver",
     "desc": "Complete your first confirmed match.", "kind": "matches", "target": 1},
    {"id": "ace-club", "name": "Ace Club", "shape": "diamond", "tier": "gold",
     "desc": "Record 5+ kills in a single confirmed match.", "kind": "aces", "target": 1},
    {"id": "ace-10", "name": "Ace Master", "shape": "diamond", "tier": "platinum",
     "desc": "Record 10 career aces in confirmed matches.", "kind": "aces", "target": 10},
    {"id": "matches-10", "name": "Regular", "shape": "circle", "tier": "silver",
     "desc": "Complete 10 confirmed matches.", "kind": "matches", "target": 10},
    {"id": "matches-25", "name": "Veteran", "shape": "hex", "tier": "blue",
     "desc": "Complete 25 confirmed matches.", "kind": "matches", "target": 25},
    {"id": "matches-50", "name": "Centurion", "shape": "hex", "tier": "gold",
     "desc": "Complete 50 confirmed matches.", "kind": "matches", "target": 50},
    {"id": "matches-100", "name": "Hundred Club", "shape": "shield", "tier": "platinum",
     "desc": "Complete 100 confirmed matches.", "kind": "matches", "target": 100},
    {"id": "streak-3", "name": "Hot Streak", "shape": "circle", "tier": "blue",
     "desc": "Win 3 confirmed matches in a row.", "kind": "streak", "target": 3},
    {"id": "streak-5", "name": "Unstoppable", "shape": "diamond", "tier": "gold",
     "desc": "Win 5 confirmed matches in a row.", "kind": "streak", "target": 5},
    {"id": "elo-2000", "name": "Contender", "shape": "circle", "tier": "silver",
     "desc": "Reach 2,000 peak ELO.", "kind": "peak_elo", "target": 2000},
    {"id": "elo-4000", "name": "Elite", "shape": "hex", "tier": "blue",
     "desc": "Reach 4,000 peak ELO.", "kind": "peak_elo", "target": 4000},
    {"id": "elo-8000", "name": "Vanguard", "shape": "diamond", "tier": "gold",
     "desc": "Reach 8,000 peak ELO.", "kind": "peak_elo", "target": 8000},
    {"id": "elo-12000", "name": "Immortal", "shape": "shield", "tier": "platinum",
     "desc": "Reach 12,000 peak ELO.", "kind": "peak_elo", "target": 12000},
    {"id": "elo-15000", "name": "Supreme", "shape": "shield", "tier": "platinum",
     "desc": "Reach 15,000 peak ELO.", "kind": "peak_elo", "target": 15000},
    {"id": "plus-active", "name": "Plus Member", "shape": "diamond", "tier": "silver",
     "desc": "Active queued Plus via signed Stripe billing.", "kind": "pro", "target": 1},
    {"id": "tenure-6", "name": "Six Months", "shape": "diamond", "tier": "gold",
     "desc": "6 cumulative paid months of Plus.", "kind": "paid_months", "target": 6},
    {"id": "tenure-12", "name": "One Year", "shape": "shield", "tier": "platinum",
     "desc": "12 cumulative paid months of Plus.", "kind": "paid_months", "target": 12},
    {"id": "inviter", "name": "Trusted Inviter", "shape": "hex", "tier": "blue",
     "desc": "Vouch for a player who unlocks queueing with your access code.", "kind": "invites", "target": 1},
]

# Paid tenure tiers: cumulative months accrued only from signed Stripe events.
# An active member who lapses and returns keeps counting where they left off.
TENURE_TIERS = [
    (48, "Legacy", "legacy"),
    (36, "Onyx", "onyx"),
    (24, "Diamond", "diamond"),
    (12, "Platinum", "platinum"),
    (6, "Gold", "gold"),
    (1, "Silver", "silver"),
]


def subscription_tier(paid_months: int) -> dict | None:
    for months, name, tone in TENURE_TIERS:
        if paid_months >= months:
            return {"name": name, "tone": tone, "months": paid_months}
    return None


def paid_months_of(conn, steamid64: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(paid_seconds), 0) AS seconds FROM subscriptions WHERE steamid64=?",
        (steamid64,),
    ).fetchone()
    seconds = row["seconds"] if row else 0
    return max(0, int(seconds or 0) // MONTH_SECONDS)


def longest_win_streak(results_desc: list[str]) -> int:
    best = cur = 0
    for r in results_desc:
        if r == "W":
            cur += 1
            best = max(best, cur)
        elif r == "L":
            cur = 0
    return best


def compute_badges(conn, steamid64: str, user: dict | None = None) -> list[dict]:
    u = user or conn.execute("SELECT * FROM users WHERE steamid64=?", (steamid64,)).fetchone()
    u = dict(u) if u else {}
    rows = conn.execute(
        """SELECT mp.result, mp.kills FROM match_players mp
           JOIN matches m ON m.id=mp.match_id
           WHERE mp.steamid64=? AND m.state='finished' AND mp.confirmed=1 AND m.mode IN ('solo','duo')
           ORDER BY m.ended_at DESC""",
        (steamid64,),
    ).fetchall()
    matches = len(rows)
    aces = sum(1 for r in rows if int(r["kills"] or 0) >= 5)
    streak = longest_win_streak([r["result"] for r in rows])
    qid = int(u.get("qid") or 0)
    creator = CFG.get("CREATOR_STEAMID64", "").strip()
    is_creator = bool(creator) and steamid64 == creator
    staff_ids = {x.strip() for x in CFG.get("STAFF_STEAMID64", "").split(",") if x.strip()}
    is_staff = steamid64 in staff_ids
    friend_of_creator = False
    if creator and not is_creator:
        a, b = (creator, steamid64) if creator < steamid64 else (steamid64, creator)
        fr = conn.execute("SELECT status FROM friends WHERE a=? AND b=?", (a, b)).fetchone()
        friend_of_creator = bool(fr and fr["status"] == "accepted")
    # Match has_plus(): paid membership, creator/staff access, or creator friend.
    is_pro = u.get("membership") == "duo" or is_creator or is_staff or friend_of_creator
    months = paid_months_of(conn, steamid64)
    invites = conn.execute(
        "SELECT COUNT(*) FROM users WHERE invited_by=?", (steamid64,)
    ).fetchone()[0]

    metrics = {
        "qid": qid,
        "creator": 1 if is_creator else 0,
        "matches": matches,
        "aces": aces,
        "streak": streak,
        "peak_elo": int(u.get("peak_elo") or 0),
        "pro": 1 if is_pro else 0,
        "paid_months": months,
        "invites": invites,
    }
    out = []
    for b in BADGES:
        val = metrics.get(b["kind"], 0)
        if b["kind"] == "qid":
            # First 100 means 1..100, not "at least 100".
            earned = 0 < qid <= b["target"]
            progress = qid
        else:
            earned = val >= b["target"]
            progress = min(val, b["target"])
        out.append({**b, "earned": earned, "progress": progress})
    return out
