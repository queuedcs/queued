"""Pre-match ELO registration: lock each player's queue type and +/- deltas before a match.

Every player in a match is registered on `match_players` at match creation:

  queue_mode='solo', pair_key=''    elo_win=+35, elo_loss=-35  -> moves that player's users.elo
  queue_mode='duo',  pair_key=a:b   elo_win=+20, elo_loss=-50  -> also moves that player's users.elo

There is ONE ELO per player: solo and duo-queued matches both move the same
users.elo; duo queuing simply uses the harder +20/-50 delta. pair_key keeps the
duo partner identity for profiles/partner stats. Duo registration comes from the
match/lobby pair keys (one pair "a:b" or comma-separated "a:b,c:d"); everyone
else in the same lobby is registered solo. Finalization verifies and uses these
locked values per player.
"""
from __future__ import annotations

from config import DUO_LOSS, DUO_WIN, SOLO_LOSS, SOLO_WIN


def pair_key_for(a: str, b: str) -> str:
    a, b = str(a).strip(), str(b).strip()
    return ":".join(sorted((a, b)))


def rules_for(queue_mode: str) -> tuple[int, int]:
    """(win delta, loss delta) for a registered queue type."""
    if str(queue_mode) == "duo":
        return DUO_WIN, DUO_LOSS
    return SOLO_WIN, SOLO_LOSS


def _parse_pairs(pair_key: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for chunk in str(pair_key or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = [p.strip() for p in chunk.split(":")]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError("duo pair_key must look like steamidA:steamidB")
        pairs.append((parts[0], parts[1]))
    return pairs


def plan_registration(mode: str, pair_key: str, steamids: list[str]) -> dict[str, dict]:
    """Validate and build the per-player pre-match ELO registration plan.

    Players named in pair_key are duo queued; everyone else in the match is solo
    queued. mode='duo' requires at least one duo pair. Raises ValueError before a
    match row exists when the lobby/duo registration is invalid.
    """
    ids = [str(s).strip() for s in steamids]
    if not ids or any(not s for s in ids) or len(set(ids)) != len(ids):
        raise ValueError("match players must be unique SteamID64 strings")
    idset = set(ids)
    pairs = _parse_pairs(pair_key)
    if str(mode) == "duo" and not pairs:
        raise ValueError("duo match requires pair_key steamidA:steamidB")
    duo_map: dict[str, str] = {}
    seen: set[str] = set()
    for a, b in pairs:
        if a == b:
            raise ValueError("duo pair needs two different players")
        if a not in idset or b not in idset:
            raise ValueError("both duo players must be in the match")
        if a in duo_map or b in duo_map:
            raise ValueError("a player cannot belong to two duo pairs")
        pk = pair_key_for(a, b)
        if pk in seen:
            raise ValueError("duplicate duo pair")
        seen.add(pk)
        duo_map[a] = pk
        duo_map[b] = pk
    plan: dict[str, dict] = {}
    for sid in ids:
        qmode = "duo" if sid in duo_map else "solo"
        win, loss = rules_for(qmode)
        plan[sid] = {
            "queue_mode": qmode,
            "pair_key": duo_map.get(sid, ""),
            "elo_win": win,
            "elo_loss": loss,
        }
    return plan


def register_match_elo(conn, match_id: str, plan: dict[str, dict]) -> None:
    """Write a validated registration plan onto match_players (caller commits)."""
    for sid, row in plan.items():
        cur = conn.execute(
            "UPDATE match_players SET queue_mode=?, pair_key=?, elo_win=?, elo_loss=? "
            "WHERE match_id=? AND steamid64=?",
            (row["queue_mode"], row["pair_key"], row["elo_win"], row["elo_loss"], match_id, sid),
        )
        if cur.rowcount != 1:
            raise ValueError("match player not found for ELO registration: " + sid)


def register_match(conn, match_id: str, mode: str, pair_key: str, steamids: list[str]) -> dict[str, dict]:
    """Validate + register pre-match ELO rules for a newly created match."""
    plan = plan_registration(mode, pair_key, steamids)
    register_match_elo(conn, match_id, plan)
    return plan


def _val(row, key: str, default=None):
    try:
        value = row[key]
    except (IndexError, KeyError):
        return default
    return default if value is None else value


def verify_registration(conn, match_id: str) -> list[str]:
    """Return problems with a match's locked pre-match registration (empty = valid)."""
    match = conn.execute("SELECT mode, pair_key FROM matches WHERE id=?", (match_id,)).fetchone()
    rows = conn.execute("SELECT * FROM match_players WHERE match_id=?", (match_id,)).fetchall()
    if not match or not rows:
        return ["match or players missing"]
    issues: list[str] = []
    reg: dict[str, tuple[str, str]] = {}
    for r in rows:
        sid = r["steamid64"]
        qm = str(_val(r, "queue_mode", "") or "")
        pk = str(_val(r, "pair_key", "") or "")
        try:
            ew = int(_val(r, "elo_win", 0) or 0)
            el = int(_val(r, "elo_loss", 0) or 0)
        except (TypeError, ValueError):
            ew = el = 0
        if qm not in ("solo", "duo"):
            issues.append(sid + ": queue_mode not registered")
            continue
        want_win, want_loss = rules_for(qm)
        if (ew, el) != (want_win, want_loss):
            issues.append(sid + ": deltas " + str(ew) + "/" + str(el) + " != " + str(want_win) + "/" + str(want_loss))
        if qm == "duo":
            parts = pk.split(":")
            if len(parts) != 2 or parts[0] == parts[1] or sid not in parts:
                issues.append(sid + ": bad duo pair_key " + repr(pk))
        elif pk:
            issues.append(sid + ": solo player has duo pair_key")
        reg[sid] = (qm, pk)
    for sid, (qm, pk) in reg.items():
        if qm != "duo" or ":" not in pk:
            continue
        parts = pk.split(":")
        if len(parts) != 2:
            continue
        other = parts[0] if parts[1] == sid else (parts[1] if parts[0] == sid else "")
        if not other or reg.get(other) != ("duo", pk):
            issues.append(sid + ": duo partner not registered with same pair_key")
    if str(match["mode"]) == "duo" and reg and not any(qm == "duo" for qm, _ in reg.values()):
        issues.append("duo match has no registered duo pair")
    return issues
