"""Queued — invite-only solo queue ranking platform. Python stdlib HTTP + SQLite.

Real data only: zero players, zero matches, zero messages, zero forum posts and
zero revenue until Steam sign-ins, real matches, and signed Stripe webhooks
create them. Nothing here is simulated or seeded.
"""
from __future__ import annotations

import base64
import hashlib
import html as html_lib
import ipaddress
import json
import mimetypes
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from badges import BADGES, compute_badges, paid_months_of, subscription_tier
from config import (
    CFG, DUO_LOSS, DUO_WIN, ELO_FLOOR, ELO_RANGE, ELO_START, MAP_POOL, MODES, PLAY_REGIONS,
    REGIONS, SOLO_LOSS, SOLO_WIN, STREAK_MIN, backdrops, cosmetic_links, cosmetic_prices,
    rank_for, rank_index, rank_ladder, rank_rewards, season_info,
)
import db as dbmod
import locations
from db import DATA, connect, init_db, now, rowdict
from steam_auth import (
    cookie_header,
    fetch_steam_profile,
    login_redirect,
    new_session,
    verify_openid,
)
from mailer import support_ticket_mail
from stripe_gate import handle_event, verify_signature

init_db()

BASE = CFG["PUBLIC_BASE"].rstrip("/")
SECURE_COOKIE = BASE.startswith("https://")
HSTS_HEADER = "max-age=31536000; includeSubDomains"
STATIC = Path(__file__).resolve().parent / "static"
ATTACH_DIR = DATA / "attachments"
ATTACH_DIR.mkdir(parents=True, exist_ok=True)
BG_DIR = DATA / "backgrounds"
BG_DIR.mkdir(parents=True, exist_ok=True)
AVATAR_DIR = DATA / "avatars"
AVATAR_DIR.mkdir(parents=True, exist_ok=True)
STEAM_IMG_DIR = DATA / "steamimg"
STEAM_IMG_DIR.mkdir(parents=True, exist_ok=True)
COOKIE_RE = re.compile(r"(?:^|;\s*)q_session=([A-Za-z0-9_\-]+)")
ACCESS_COOKIE = "q_access"
# 3 max-size ticket images (3 MB each) become about 12.6 MB as base64 + JSON.
MAX_BODY = 16 * 1024 * 1024
MAX_JSON_BODY = 512 * 1024
MAX_ATTACH_BYTES = 3 * 1024 * 1024
MAX_ATTACH_COUNT = 3
IMAGE_TYPES = {
    "image/png": (".png", b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": (".jpg", b"\xff\xd8\xff"),
    "image/webp": (".webp", b"RIFF"),
    "image/gif": (".gif", b"GIF8"),
}
ONLINE_WINDOW = 300
FORUM_CATEGORIES = ("general", "site-feedback", "strategy", "bug-reports")
_RATE_INIT: set[str] = set()


def rate_ok(sid: str, action: str, limit: int, window: int) -> bool:
    """Persistent SQLite sliding window, shared across processes and restarts."""
    path = Path(dbmod.DB_FILE).with_name("rate_limits.db")
    bucket = sid + ":" + action
    t = now()
    with sqlite3.connect(str(path), timeout=10) as rc:
        if str(path) not in _RATE_INIT:
            rc.execute("CREATE TABLE IF NOT EXISTS rate_limits (bucket TEXT NOT NULL, ts INTEGER NOT NULL)")
            rc.execute("CREATE INDEX IF NOT EXISTS idx_rate_limits_bucket_ts ON rate_limits(bucket, ts)")
            rc.commit()
            _RATE_INIT.add(str(path))
        rc.execute("BEGIN IMMEDIATE")
        rc.execute("DELETE FROM rate_limits WHERE bucket=? AND ts<=?", (bucket, t - window))
        cnt = rc.execute("SELECT COUNT(*) FROM rate_limits WHERE bucket=?", (bucket,)).fetchone()[0]
        if cnt >= limit:
            rc.commit()
            return False
        rc.execute("INSERT INTO rate_limits (bucket, ts) VALUES (?,?)", (bucket, t))
        if secrets.randbelow(64) == 0:
            rc.execute("DELETE FROM rate_limits WHERE ts < ?", (t - 86400,))
        rc.commit()
        return True


def prune_dir(directory: Path, max_files: int, max_bytes: int) -> None:
    try:
        files = [(p.stat().st_mtime, p.stat().st_size, p) for p in directory.iterdir() if p.is_file()]
    except OSError:
        return
    files.sort()
    total = sum(s for _, s, _ in files)
    while files and (len(files) > max_files or total > max_bytes):
        _, size, p = files.pop(0)
        total -= size
        try:
            p.unlink()
        except OSError:
            pass


REP_TAGS = (
    "friendly", "good-comms", "team-player", "clutch", "toxic", "rage-quit",
    "suspected-cheat", "igl", "entry", "awper", "support", "lurker", "afk",
    "leaves-matches",
)
TICKET_STATUSES = ("open", "in_progress", "answered", "resolved", "closed")
TICKET_PRIORITIES = ("low", "normal", "high", "urgent")


def ticket_replies_for(conn, ticket_id: str, include_internal: bool = False) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM ticket_replies WHERE ticket_id=?"
        + ("" if include_internal else " AND is_internal=0")
        + " ORDER BY created_at, rowid",
        (ticket_id,),
    ).fetchall()
    names: dict[str, str] = {}
    out = []
    for r in rows:
        sid = r["steamid64"]
        if sid not in names:
            u = conn.execute(
                "SELECT display_name, qid FROM users WHERE steamid64=?", (sid,)
            ).fetchone()
            names[sid] = display_of(rowdict(u)) if u else "Queued Support"
        out.append({
            "id": r["id"], "ticketId": ticket_id, "steamid64": sid,
            "author": names[sid], "body": r["body"],
            "isStaff": bool(r["is_staff"]), "isInternal": bool(r["is_internal"]),
            "created_at": r["created_at"],
        })
    return out

SEO_IMAGE_PATH = "/assets/og-card-v2.jpg"
OG_IMAGE_ALT = "Queued — solo queue ranked matchmaking system"
SEO_KEYWORDS = (
    "Queued, CS2 solo queue, Counter-Strike 2 ranked matchmaking, free CS2 skins, "
    "free Counter-Strike 2 skins, free Counter-Strike skins, free counterstrike skins, "
    "free skins, CS2 skin rewards, Counter-Strike 2 skins, CS2 skins, CS2 ELO ladder"
)

PUBLIC_PAGES = {
    "/": "index.html",
    "/how-it-works": "how-it-works.html",
    "/signin": "signin.html",
    "/lobby": "lobby.html",
    "/leaderboard": "leaderboard.html",
    "/compare": "compare.html",
    "/friends": "friends.html",
    "/forum": "forum.html",
    "/shop": "shop.html",
    "/upgrade": "upgrade.html",
    "/account": "account.html",
    "/support": "support.html",
    "/profile": "profile.html",
    "/match": "match.html",
    "/beta": "beta.html",
}

# Founders' beta queue-night windows offered on /beta and stored with RSVPs.
BETA_WINDOWS = ("jan16-eu", "jan16-na", "jan17-asia", "jan23-next")
BETA_REGIONS = ("NA", "EU", "ASIA")


def absolute_url(path: str) -> str:
    path = str(path or "/")
    if not path.startswith("/"):
        path = "/" + path
    return BASE.rstrip("/") + path


def meta_tags(title: str, description: str, path: str, og_type: str = "website",
              robots: str = "index,follow", image: str = SEO_IMAGE_PATH, extra: str = "",
              keywords: str = "") -> str:
    """Open Graph + Twitter Card + canonical tags for link previews and search snippets."""
    esc = lambda value: html_lib.escape(str(value or ""), quote=True)
    url = esc(absolute_url(path))
    img = esc(absolute_url(image))
    title_e = esc(title)
    desc_e = esc(description)
    kw_e = esc(keywords or SEO_KEYWORDS)
    tags = [
        f'<meta name="description" content="{desc_e}">',
        f'<meta name="keywords" content="{kw_e}">',
        f'<meta name="robots" content="{esc(robots)}">',
        f'<link rel="canonical" href="{url}">',
        '<meta property="og:site_name" content="Queued">',
        f'<meta property="og:type" content="{esc(og_type)}">',
        f'<meta property="og:title" content="{title_e}">',
        f'<meta property="og:description" content="{desc_e}">',
        f'<meta property="og:url" content="{url}">',
        f'<meta property="og:image" content="{img}">',
        '<meta property="og:image:type" content="image/jpeg">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        f'<meta property="og:image:alt" content="{esc(OG_IMAGE_ALT)}">',
        '<meta name="twitter:card" content="summary_large_image">',
        '<meta name="twitter:site" content="@Queuedcs">',
        '<meta name="twitter:creator" content="@Queuedcs">',
        f'<meta name="twitter:title" content="{title_e}">',
        f'<meta name="twitter:description" content="{desc_e}">',
        f'<meta name="twitter:image" content="{img}">',
        f'<meta name="twitter:image:alt" content="{esc(OG_IMAGE_ALT)}">',
    ]
    if extra:
        tags.append(extra)
    return "\n".join(tags)


def verification_meta() -> str:
    """Optional Google/Bing site-verification meta tags from owner/queued.env."""
    out = []
    for key, name in (("GOOGLE_SITE_VERIFICATION", "google-site-verification"),
                      ("BING_SITE_VERIFICATION", "msvalidate.01")):
        val = (CFG.get(key) or "").strip()
        if val:
            out.append(f'<meta name="{name}" content="{html_lib.escape(val, quote=True)}">')
    return ("\n" + "\n".join(out)) if out else ""


def apply_page_meta(html: str, title: str, meta: str) -> str:
    """Replace a page's title and SEO tags (used by the dynamic profile renderer)."""
    html = re.sub(r"<title>.*?</title>", "<title>" + html_lib.escape(title, quote=False) + "</title>",
                  html, count=1, flags=re.S | re.I)
    html = re.sub(
        r'\n?\s*<(?:meta|link)\s+(?:name|property|rel)="(?:description|keywords|robots|canonical|og:[^"]*|twitter:[^"]*)"[^>]*>',
        "", html, flags=re.I,
    )
    return html.replace("</head>", meta + verification_meta() + "\n</head>", 1)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def named_cookie(name: str, value: str, max_age: int, secure: bool) -> str:
    parts = [f"{name}={value}", "Path=/", "HttpOnly", "SameSite=Lax", f"Max-Age={max_age}"]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def qid_label(qid) -> str:
    return "Q" + str(qid) if qid else ""


def steam_placeholder_name(name: str) -> bool:
    """Legacy generated placeholders looked like 'Steam 1234'; real Steam names are kept."""
    return bool(re.fullmatch(r"Steam \d{4}", (name or "").strip()))


def display_of(u: dict) -> str:
    name = (u or {}).get("display_name") or ""
    if name and not steam_placeholder_name(name):
        return name
    return "Player"


def is_creator(steamid64: str) -> bool:
    owner = CFG.get("CREATOR_STEAMID64", "").strip()
    return bool(owner and steamid64 == owner)


def is_staff(steamid64: str) -> bool:
    """Operations staff listed in STAFF_STEAMID64 (not the creator)."""
    ids = {x.strip() for x in CFG.get("STAFF_STEAMID64", "").split(",") if x.strip()}
    return bool(steamid64 and steamid64 in ids)


def is_official_account(steamid64: str) -> bool:
    """The public Queued company profile account (visual identity only, no staff powers)."""
    official = CFG.get("OFFICIAL_STEAMID64", "").strip()
    return bool(official and steamid64 == official)


def has_full_access(steamid64: str) -> bool:
    """Creator or operations staff: free Plus, all cosmetics, background uploads."""
    return is_creator(steamid64) or is_staff(steamid64)


def staff_title(steamid64: str) -> str:
    if not is_staff(steamid64):
        return ""
    return (CFG.get("STAFF_TITLE") or "Staff").strip()[:40]


def has_queue_access(conn, steamid64: str) -> bool:
    """True for creator/staff and players who redeemed an eligible access code."""
    if has_full_access(steamid64):
        return True
    row = conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (steamid64,)).fetchone()
    return bool(row and (row["invited_by"] or "").strip())


def can_vouch(conn, steamid64: str) -> bool:
    """Creator/staff always vouch; players vouch after they have readied up once."""
    if has_full_access(steamid64):
        return True
    row = conn.execute(
        "SELECT invited_by, readied_at FROM users WHERE steamid64=?", (steamid64,)
    ).fetchone()
    return bool(row and (row["invited_by"] or "").strip() and row["readied_at"])


def mark_readied(conn, steamid64: str) -> bool:
    """Record the first time a player readies up. Caller commits."""
    cur = conn.execute(
        "UPDATE users SET readied_at=? WHERE steamid64=? AND readied_at=0",
        (now(), steamid64),
    )
    return cur.rowcount > 0


def vouch_code_for(conn, steamid64: str) -> str:
    """Access code shown on a profile only when the player can vouch for others."""
    if not can_vouch(conn, steamid64):
        return ""
    row = conn.execute("SELECT invite_code FROM users WHERE steamid64=?", (steamid64,)).fetchone()
    return (row["invite_code"] or "") if row else ""


def is_friend_of_creator(conn, steamid64: str) -> bool:
    owner = CFG.get("CREATOR_STEAMID64", "").strip()
    if not owner or not steamid64 or steamid64 == owner:
        return False
    a, b = pair(owner, steamid64)
    row = conn.execute("SELECT status FROM friends WHERE a=? AND b=?", (a, b)).fetchone()
    return bool(row and row["status"] == "accepted")


def tier_for(conn, steamid64: str, membership: str) -> dict | None:
    months = paid_months_of(conn, steamid64)
    if is_creator(steamid64):
        t = subscription_tier(max(months, 1))
        return {"name": "Creator Plus", "tone": "gold", "months": months, "creator": True} if not t else {**t, "creator": True}
    if membership != "duo":
        return None
    return subscription_tier(max(months, 1))


def has_plus(conn, steamid64: str, membership: str) -> bool:
    # Friends of the creator get Plus while the friendship is accepted; it is
    # recomputed on every request, so removing the friend revokes it.
    return membership == "duo" or has_full_access(steamid64) or is_friend_of_creator(conn, steamid64)


def all_cosmetic_ids(conn) -> list[str]:
    return [r["id"] for r in conn.execute("SELECT id FROM cosmetics WHERE active=1 ORDER BY sort_order")]


def owned_cosmetic_ids(conn, sid: str) -> list[str]:
    """Active cosmetics a player owns: free catalog items, creator/staff all, plus purchased."""
    if has_full_access(sid):
        return all_cosmetic_ids(conn)
    if not sid:
        return []
    return [
        r["id"] for r in conn.execute(
            """SELECT id FROM cosmetics
               WHERE active=1 AND (
                 tier='free'
                 OR id IN (SELECT cosmetic_id FROM user_cosmetics WHERE steamid64=?)
               )
               ORDER BY sort_order""",
            (sid,),
        )
    ]


def owns_cosmetic(conn, sid: str, cosmetic_id: str) -> bool:
    if has_full_access(sid):
        return bool(conn.execute("SELECT 1 FROM cosmetics WHERE id=? AND active=1", (cosmetic_id,)).fetchone())
    if not sid:
        return False
    row = conn.execute("SELECT tier FROM cosmetics WHERE id=? AND active=1", (cosmetic_id,)).fetchone()
    if not row:
        return False
    if row["tier"] == "free":
        return True
    return bool(conn.execute(
        "SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id=?", (sid, cosmetic_id)
    ).fetchone())


def get_settings(conn) -> dict:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}


def locations_payload() -> dict:
    """Public DatHost location catalog grouped by queue region (available locations only)."""
    import dathost
    available = dathost.available_location_ids()
    return {
        "regions": {r: locations.for_region(r, available) for r in PLAY_REGIONS},
        "defaults": {r: locations.default_location(r) for r in PLAY_REGIONS},
    }


def stripe_webhooks_ready() -> bool:
    """Stripe purchases are only exposed once a webhook signing secret can fulfill them."""
    raw = str(CFG.get("STRIPE_WEBHOOK_SECRET", "") or "")
    return any(part.strip().startswith("whsec_") for part in raw.split(","))


STEAM_ID_GLOB = "7656119" + "[0-9]" * 10  # individual SteamID64: 17 digits, 7656119 prefix


def steam_verified_accounts(conn) -> int:
    """Accounts created through our Steam OpenID sign-in ("Verified players" stat).

    Every row in users is inserted only by the Steam callback after verify_openid
    accepts Steam's check_authentication response, so each valid SteamID64 here is
    a real Steam-verified sign-in. Queue codes / queue access / readied state are
    separate and do not change this count.
    """
    return conn.execute(
        "SELECT COUNT(*) FROM users WHERE steamid64 GLOB ?", (STEAM_ID_GLOB,)
    ).fetchone()[0]


def top_elo_holders(conn, limit: int) -> list[dict]:
    """Top players overall on the single unified ladder (solo + duo-queued matches).

    Ordering matches the All-regions leaderboard exactly, so reward place #N in
    the catalog belongs to the player shown at #N in the ladder table.
    """
    rows = conn.execute(
        """SELECT u.steamid64, u.qid, u.display_name, u.avatar, u.vanity, u.elo, u.peak_elo, u.region, u.membership,
                  COUNT(m.id) AS matches,
                  SUM(CASE WHEN m.id IS NOT NULL AND mp.result='W' THEN 1 ELSE 0 END) AS wins
           FROM users u
           LEFT JOIN match_players mp ON mp.steamid64=u.steamid64 AND mp.confirmed=1
           LEFT JOIN matches m ON m.id=mp.match_id AND m.mode IN ('solo','duo') AND m.state='finished'
           GROUP BY u.steamid64
           HAVING COUNT(m.id) > 0
           ORDER BY u.elo DESC, matches DESC, u.created_at ASC, u.steamid64 ASC
           LIMIT ?""",
        (max(0, int(limit)),),
    ).fetchall()
    out = []
    for i, r in enumerate(rows):
        d = rowdict(r)
        d["matches"] = d["matches"] or 0
        d["wins"] = d["wins"] or 0
        d["qidLabel"] = qid_label(d.get("qid"))
        d["display_name"] = display_of(d)
        d["rank"], d["rankColor"] = rank_for(d["elo"])
        d["rankTier"] = rank_index(d["elo"])
        d["place"] = i + 1
        out.append(d)
    return out


def ladder_place_for(conn, steamid64: str) -> int | None:
    """1-based place on the single unified ladder (same ordering as the leaderboard)."""
    me = conn.execute(
        """SELECT COUNT(m.id) AS matches, u.elo, u.created_at
           FROM users u
           LEFT JOIN match_players mp ON mp.steamid64=u.steamid64 AND mp.confirmed=1
           LEFT JOIN matches m ON m.id=mp.match_id AND m.mode IN ('solo','duo') AND m.state='finished'
           WHERE u.steamid64=? GROUP BY u.steamid64""",
        (steamid64,),
    ).fetchone()
    if not me or not me["matches"]:
        return None
    ahead = conn.execute(
        """SELECT COUNT(*) FROM (
             SELECT u.steamid64, u.elo, u.created_at, COUNT(m.id) AS matches
             FROM users u
             LEFT JOIN match_players mp ON mp.steamid64=u.steamid64 AND mp.confirmed=1
             LEFT JOIN matches m ON m.id=mp.match_id AND m.mode IN ('solo','duo') AND m.state='finished'
             GROUP BY u.steamid64 HAVING COUNT(m.id) > 0
           ) lb
           WHERE lb.elo > ? OR (lb.elo = ? AND (lb.matches > ? OR (lb.matches = ? AND
                 (lb.created_at < ? OR (lb.created_at = ? AND lb.steamid64 < ?)))))""",
        (me["elo"], me["elo"], me["matches"], me["matches"], me["created_at"], me["created_at"], steamid64),
    ).fetchone()[0]
    return ahead + 1


def public_config(conn, private: bool = False) -> dict:
    s = get_settings(conn)
    stripe_ready = stripe_webhooks_ready()
    # The public countdown is month-level (January 2027); exact boundary timestamps stay server-side.
    season = {k: v for k, v in season_info().items() if k not in ("startsAt", "endsAt")}
    verified_players = steam_verified_accounts(conn)
    finished = conn.execute("SELECT COUNT(*) FROM matches WHERE state='finished'").fetchone()[0]
    active_lobbies = conn.execute(
        "SELECT COUNT(*) FROM lobbies WHERE state IN ('waiting','ready','finding')"
    ).fetchone()[0]
    online = conn.execute("SELECT COUNT(*) FROM users WHERE last_seen_at>=?", (now() - ONLINE_WINDOW,)).fetchone()[0]
    return {
        "brand": "Queued",
        "regions": REGIONS,
        "playRegions": PLAY_REGIONS,
        "regionNames": {"NA": "North America", "EU": "Europe", "ASIA": "Asia", "ALL": "All regions"},
        "modes": MODES,
        "mapPool": MAP_POOL,
        "announcement": s.get("announcement", ""),
        "serverMode": server_mode(conn),
        "plusPriceLabel": CFG.get("PLUS_PRICE_LABEL", "$3.99/mo") or "$3.99/mo",
        "serverAddr": s.get("server_addr", "") if private else "",
        "matchmakingOpen": matchmaking_ready(conn),
        "openRegions": open_regions(conn),
        "rewards": rank_rewards(),
        "rewardSlots": 10,
        "counts": {
            "verifiedPlayers": verified_players,
            "matches": finished,
            "lobbies": active_lobbies,
            "online": online,
        },
        "backdrops": backdrops(),
        "ranks": rank_ladder(),
        "eloRules": {
            "start": ELO_START, "floor": ELO_FLOOR, "range": ELO_RANGE,
            "soloWin": SOLO_WIN, "soloLoss": SOLO_LOSS,
            "duoWin": DUO_WIN, "duoLoss": DUO_LOSS, "streakMin": STREAK_MIN,
        },
        "season": season,
        "duoPaymentLink": CFG.get("STRIPE_PAYMENT_LINK_DUO", "") if (private and stripe_ready) else "",
        "plusPaymentLink": (CFG.get("STRIPE_PAYMENT_LINK_PLUS", "") or CFG.get("STRIPE_PAYMENT_LINK_DUO", "")) if (private and stripe_ready) else "",
        "plusCheckout": bool(CFG.get("STRIPE_SECRET_KEY") and CFG.get("STRIPE_PRICE_PLUS") and stripe_ready),
        "discordConfigured": bool(CFG.get("DISCORD_CLIENT_ID") and CFG.get("DISCORD_CLIENT_SECRET")),
        "cosmeticsPaymentLink": CFG.get("STRIPE_PAYMENT_LINK_COSMETICS", "") if (private and stripe_ready) else "",
        "csstRipBase": "https://csst.at/profile/",
        "csstApiConfigured": bool(CFG.get("CSST_API_KEY", "")),
        "steamApiConfigured": bool(CFG.get("STEAM_API_KEY", "")),
    }


def clamp_volume(value, default: int = 100) -> int:
    """Voice volumes are whole percentages from 0 to 200 (100 = normal)."""
    try:
        if isinstance(value, bool):
            return default
        return max(0, min(200, int(value)))
    except (TypeError, ValueError):
        return default


def user_public(conn, steamid64: str, private: bool = False) -> dict:
    row = conn.execute("SELECT * FROM users WHERE steamid64=?", (steamid64,)).fetchone()
    if not row:
        return {}
    u = rowdict(row)
    u.pop("membership_expires_at", None)
    if u["membership"] == "duo" and row["membership_expires_at"] and row["membership_expires_at"] < now():
        u["membership"] = "free"
        conn.execute("UPDATE users SET membership='free' WHERE steamid64=?", (steamid64,))
        conn.commit()
    u["socials"] = json.loads(u.get("socials") or "{}")
    bg = str(u.get("background") or "")
    u["backgroundUrl"] = ""
    if bg.startswith("map:"):
        u["backgroundUrl"] = bg[4:]
    elif bg.startswith("upload:"):
        bid = bg[7:]
        if conn.execute("SELECT 1 FROM profile_backgrounds WHERE id=? AND steamid64=?", (bid, steamid64)).fetchone():
            u["backgroundUrl"] = "/api/backgrounds/" + bid
    u["rank"], u["rankColor"] = rank_for(u["elo"])
    u["rankTier"] = rank_index(u["elo"])
    u["streak"], u["streakDelta"] = elo_streak(conn, steamid64)
    badge_id = str(u.get("badge") or "")
    badge_row = conn.execute(
        "SELECT name FROM cosmetics WHERE id=? AND kind='badge' AND active=1", (badge_id,)
    ).fetchone() if badge_id else None
    u["badgeName"] = badge_row["name"] if badge_row else ""
    u["qidLabel"] = qid_label(u.get("qid"))
    u["isCreator"] = is_creator(steamid64)
    u["isStaff"] = is_staff(steamid64)
    u["staffTitle"] = staff_title(steamid64)
    u["isFounderFriend"] = is_friend_of_creator(conn, steamid64)
    u["discordLinked"] = bool(u.get("discord_id"))
    u["canMatchmake"] = has_full_access(steamid64) or bool((u.get("invited_by") or "").strip())
    u["canVouch"] = has_full_access(steamid64) or bool(
        (u.get("invited_by") or "").strip() and u.get("readied_at")
    )
    u["hasPlus"] = has_plus(conn, steamid64, u["membership"])
    u["tier"] = tier_for(conn, steamid64, u["membership"])
    u["paidMonths"] = paid_months_of(conn, steamid64)
    u["display_name"] = display_of(u)
    u["customAvatar"] = bool(u.get("custom_avatar"))
    u["ownedCosmetics"] = owned_cosmetic_ids(conn, steamid64)
    u["referredBy"] = None
    invited = u.get("invited_by") or ""
    if invited:
        r = conn.execute(
            "SELECT steamid64, display_name, vanity FROM users WHERE steamid64=?", (invited,)
        ).fetchone()
        if r and not is_creator(steamid64):
            u["referredBy"] = {
                "display_name": display_of(rowdict(r)),
                "vanity": r["vanity"] or "",
                "steamid64": r["steamid64"],
            }
    place = ladder_place_for(conn, steamid64)
    if place is not None:
        u["ladderPlace"] = place
        eligible = place <= CFG.get("REWARD_SLOTS", 10)
        reward_skin = next((r["skin"] for r in rank_rewards() if r["place"] == place), "")
        u["rankReward"] = {"place": place, "skin": reward_skin, "qualified": eligible} if eligible else None
    else:
        u["ladderPlace"] = None
        u["rankReward"] = None
    if private:
        u["accessCode"] = (u.get("invite_code") or "") if u["canVouch"] else ""
        u["invitedBy"] = u.get("invited_by") or ""
        u["customName"] = bool(u.get("custom_name"))
        u["discordName"] = u.get("discord_name") or ""
        u["micMode"] = u.get("mic_mode") or "open"
        u["pttKey"] = u.get("ptt_key") or "KeyV"
        u["micDevice"] = u.get("mic_device") or ""
        u["audioOutput"] = u.get("audio_output") or ""
        u["micVolume"] = clamp_volume(u.get("mic_volume"), 100)
        u["outputVolume"] = clamp_volume(u.get("output_volume"), 100)
        u["voiceMutes"] = [
            r["muted"] for r in conn.execute(
                "SELECT muted FROM voice_mutes WHERE muter=? ORDER BY created_at, muted", (steamid64,)
            )
        ]
        u["blockedPlayers"] = [
            r["blocked"] for r in conn.execute(
                "SELECT blocked FROM player_blocks WHERE blocker=? ORDER BY created_at, blocked", (steamid64,)
            )
        ]
    u.pop("invite_code", None)
    u.pop("invited_by", None)
    u.pop("custom_name", None)
    u.pop("custom_avatar", None)
    u.pop("discord_id", None)
    u.pop("discord_name", None)
    u.pop("discord_linked_at", None)
    u.pop("mic_mode", None)
    u.pop("ptt_key", None)
    u.pop("mic_device", None)
    u.pop("audio_output", None)
    u.pop("mic_volume", None)
    u.pop("output_volume", None)
    u.pop("readied_at", None)
    u.pop("client_member", None)
    return u


def queue_mode_of_row(row) -> str:
    """Queue type for a finished match row: pre-match registration, else legacy match mode."""
    qm = str(_row_val(row, "queue_mode", "") or "").strip()
    if qm in ("solo", "duo"):
        return qm
    return "duo" if str(_row_val(row, "match_mode", "") or "") == "duo" else "solo"


def current_streak_rows(rows) -> tuple[int, int]:
    """Consecutive W/L run from the most recent rows plus its actual ELO swing.

    Positive streak = wins in a row, negative = losses in a row. Each game uses
    its queue type's flat delta (solo +35/-35, duo-queued +20/-50), so a mixed
    streak's ELO total is exact. Draws or the other result end the run.
    """
    streak = 0
    delta_total = 0
    for r in rows:
        res = str(_row_val(r, "result", "") or "")
        duo = queue_mode_of_row(r) == "duo"
        if res == "W" and streak >= 0:
            streak += 1
            delta_total += DUO_WIN if duo else SOLO_WIN
        elif res == "L" and streak <= 0:
            streak -= 1
            delta_total += DUO_LOSS if duo else SOLO_LOSS
        else:
            break
    return streak, delta_total


def elo_streak(conn, steamid64: str) -> tuple[int, int]:
    """Current run across all confirmed finished matches (solo and duo-queued), with ELO swing."""
    rows = conn.execute(
        """SELECT mp.result, mp.queue_mode, m.mode AS match_mode
           FROM match_players mp JOIN matches m ON m.id=mp.match_id
           WHERE mp.steamid64=? AND m.state='finished' AND mp.confirmed=1 AND m.mode IN ('solo','duo')
           ORDER BY m.ended_at DESC, m.created_at DESC, mp.rowid DESC""",
        (steamid64,),
    ).fetchall()
    return current_streak_rows(rows)


def _row_val(row, key: str, default=None):
    try:
        value = row[key]
    except (IndexError, KeyError):
        return default
    return default if value is None else value


def match_player_elo_mode(row, match) -> tuple[str, str]:
    """Queue type + duo pair for a match_players row.

    Prefers the pre-match registration written at match creation
    (match_players.queue_mode / pair_key). Legacy rows created before
    registration fall back to the match-level mode/pair_key: a legacy
    mode='duo' match with one pair key marks only that pair as duo, and
    mode='duo' without a pair key stays unrated.
    """
    qm = str(_row_val(row, "queue_mode", "") or "").strip()
    pk = str(_row_val(row, "pair_key", "") or "").strip()
    if qm in ("solo", "duo"):
        return qm, (pk if qm == "duo" else "")
    if match["mode"] == "duo" and match["pair_key"] and ":" in match["pair_key"]:
        parts = match["pair_key"].split(":", 1)
        if row["steamid64"] in parts:
            return "duo", match["pair_key"]
        return "solo", ""
    if match["mode"] == "duo":
        return "", ""
    return "solo", ""


def match_player_deltas(row, queue_mode: str) -> tuple[int, int]:
    """Locked (win, loss) ELO deltas from pre-match registration.

    Uses the registered values only when they match the rule for that queue
    type; legacy rows or tampered values fall back to the canonical rule.
    """
    want_win, want_loss = (DUO_WIN, DUO_LOSS) if queue_mode == "duo" else (SOLO_WIN, SOLO_LOSS)
    try:
        ew = int(_row_val(row, "elo_win", 0) or 0)
        el = int(_row_val(row, "elo_loss", 0) or 0)
    except (TypeError, ValueError):
        ew = el = 0
    if (ew, el) == (want_win, want_loss):
        return ew, el
    return want_win, want_loss


def player_stats(conn, steamid64: str, mode: str = "all") -> dict:
    """Confirmed finished match stats for the unified ladder.

    mode='all' (default) counts solo and duo-queued matches together; 'solo' or
    'duo' filters by queue type for breakdowns. All matches move the same ELO.
    """
    rows = conn.execute(
        """SELECT mp.*, m.map, m.mode AS match_mode, m.region, m.ended_at
           FROM match_players mp JOIN matches m ON m.id=mp.match_id
           WHERE mp.steamid64=? AND m.state='finished' AND mp.confirmed=1 AND m.mode IN ('solo','duo')
           ORDER BY m.ended_at DESC, m.created_at DESC, mp.rowid DESC""",
        (steamid64,),
    ).fetchall()
    matches = []
    for r in rows:
        d = rowdict(r)
        d["queue_mode"] = queue_mode_of_row(d)
        d["mode"] = d["queue_mode"]
        if mode in ("solo", "duo") and d["queue_mode"] != mode:
            continue
        matches.append(d)
    n = len(matches)
    if n == 0:
        return {
            "matches": 0, "wins": 0, "losses": 0, "draws": 0, "winrate": 0,
            "kills": 0, "deaths": 0, "assists": 0, "kd": 0, "adr": 0,
            "hs_pct": 0, "kast": 0, "rating": 0, "kastKnown": False, "ratingKnown": False,
            "kastMatches": 0, "ratingMatches": 0, "streak": 0, "streakDelta": 0,
            "duoMatches": 0, "soloMatches": 0, "duoPct": 0,
            "bestMap": "", "recent": [],
        }
    wins = sum(1 for m in matches if m["result"] == "W")
    losses = sum(1 for m in matches if m["result"] == "L")
    draws = n - wins - losses
    kills = sum(m["kills"] for m in matches)
    deaths = sum(m["deaths"] for m in matches)
    streak, streak_delta = current_streak_rows(matches)
    duo_matches = sum(1 for m in matches if m["queue_mode"] == "duo")
    map_counts: dict[str, int] = {}
    for m in matches:
        if m["map"]:
            map_counts[m["map"]] = map_counts.get(m["map"], 0) + 1
    best_map = max(map_counts, key=map_counts.get) if map_counts else ""
    kast_vals = [m["kast"] for m in matches if m.get("kast_known", 1)]
    rating_vals = [m["rating"] for m in matches if m.get("rating_known", 1)]
    return {
        "matches": n,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "winrate": round(wins / n * 100, 1),
        "kills": kills,
        "deaths": deaths,
        "assists": sum(m["assists"] for m in matches),
        "kd": round(kills / max(deaths, 1), 2),
        "adr": round(sum(m["adr"] for m in matches) / n, 1),
        "hs_pct": round(sum(m["hs_pct"] for m in matches) / n, 1),
        # KAST / rating are only averaged over matches whose provider reported them.
        "kast": round(sum(kast_vals) / len(kast_vals), 1) if kast_vals else None,
        "rating": round(sum(rating_vals) / len(rating_vals), 2) if rating_vals else None,
        "kastKnown": bool(kast_vals),
        "ratingKnown": bool(rating_vals),
        "kastMatches": len(kast_vals),
        "ratingMatches": len(rating_vals),
        "streak": streak,
        "streakDelta": streak_delta,
        "duoMatches": duo_matches,
        "soloMatches": n - duo_matches,
        "duoPct": round(duo_matches / n * 100, 1),
        "bestMap": best_map,
        "recent": matches[:25],
    }


def duo_partnerships(conn, steamid64: str) -> list[dict]:
    """User-specific duo partner records on the profile, ordered by most duo games together.

    Duo matches now move the same player ELO ladder; this breakdown keeps the
    per-partner history/stat line separate and sorted by most duo games played.
    """
    rows = conn.execute(
        """SELECT m.id AS match_id, m.ended_at, m.pair_key
           FROM matches m JOIN match_players mp ON mp.match_id=m.id AND mp.steamid64=?
           WHERE m.state='finished' AND m.mode='duo' AND mp.confirmed=1
             AND (m.pair_key LIKE ? OR m.pair_key LIKE ?)
           ORDER BY m.ended_at DESC, m.created_at DESC, m.rowid DESC""",
        (steamid64, steamid64 + ":%", "%:" + steamid64),
    ).fetchall()
    if not rows:
        return []
    ids = [r["match_id"] for r in rows]
    marks = ",".join("?" for _ in ids)
    by_match: dict[str, dict] = {}
    for r in conn.execute(
        "SELECT match_id, steamid64, team, result, kills, deaths, assists, adr, hs_pct, kast, rating, kast_known, rating_known "
        "FROM match_players WHERE match_id IN (" + marks + ") AND confirmed=1",
        ids,
    ):
        by_match.setdefault(r["match_id"], {})[r["steamid64"]] = rowdict(r)
    agreed = {
        (r["match_id"], r["team"]): r["result"]
        for r in conn.execute(
            "SELECT match_id, team, result FROM match_results WHERE match_id IN (" + marks + ")", ids
        )
    }
    pairs: dict[str, dict] = {}
    for r in rows:
        parts = (r["pair_key"] or "").split(":")
        if len(parts) != 2 or steamid64 not in parts:
            continue
        partner = parts[0] if parts[1] == steamid64 else parts[1]
        if partner == steamid64:
            continue
        mps = by_match.get(r["match_id"], {})
        me, them = mps.get(steamid64), mps.get(partner)
        if not me or not them:
            continue
        d = pairs.setdefault(partner, {
            "matches": 0, "wins": 0, "losses": 0, "kills": 0, "deaths": 0, "assists": 0,
            "adr": 0.0, "hs": 0.0, "kast": 0.0, "rating": 0.0, "kast_n": 0, "rating_n": 0, "lastPlayed": 0,
        })
        d["matches"] += 1
        pair_team = me.get("team") or r["pair_key"]
        pair_result = agreed.get((r["match_id"], pair_team), me["result"])
        if pair_result == "W":
            d["wins"] += 1
        elif pair_result == "L":
            d["losses"] += 1
        for row in (me, them):
            d["kills"] += row["kills"] or 0
            d["deaths"] += row["deaths"] or 0
            d["assists"] += row["assists"] or 0
        d["adr"] += ((me["adr"] or 0) + (them["adr"] or 0)) / 2
        d["hs"] += ((me["hs_pct"] or 0) + (them["hs_pct"] or 0)) / 2
        if me.get("kast_known", 1) and them.get("kast_known", 1):
            d["kast"] += ((me["kast"] or 0) + (them["kast"] or 0)) / 2
            d["kast_n"] += 1
        if me.get("rating_known", 1) and them.get("rating_known", 1):
            d["rating"] += ((me["rating"] or 0) + (them["rating"] or 0)) / 2
            d["rating_n"] += 1
        d["lastPlayed"] = max(d["lastPlayed"], r["ended_at"] or 0)
    out = []
    for partner, d in pairs.items():
        n = d["matches"]
        ag = agent_of(conn, partner)
        if not ag:
            continue
        out.append({
            "partner": ag,
            "matches": n,
            "wins": d["wins"],
            "losses": d["losses"],
            "winrate": round(d["wins"] / n * 100, 1) if n else 0,
            "kills": d["kills"],
            "deaths": d["deaths"],
            "assists": d["assists"],
            "kd": round(d["kills"] / max(d["deaths"], 1), 2),
            "adr": round(d["adr"] / n, 1),
            "hs_pct": round(d["hs"] / n, 1),
            "kast": round(d["kast"] / d["kast_n"], 1) if d["kast_n"] else None,
            "rating": round(d["rating"] / d["rating_n"], 2) if d["rating_n"] else None,
            "kastKnown": bool(d["kast_n"]),
            "ratingKnown": bool(d["rating_n"]),
            "lastPlayed": d["lastPlayed"],
        })
    out.sort(key=lambda x: (x["matches"], x["lastPlayed"]), reverse=True)
    return out


def voice_session_of(conn, sid: str) -> str:
    row = conn.execute("SELECT session FROM voice_sessions WHERE steamid64=?", (sid,)).fetchone()
    return row["session"] if row else ""


def new_voice_session(conn, sid: str) -> str:
    session = secrets.token_hex(12)
    conn.execute("DELETE FROM voice_sessions WHERE updated_at < ?", (now() - 3600,))
    conn.execute(
        "INSERT INTO voice_sessions (steamid64, session, updated_at) VALUES (?,?,?) "
        "ON CONFLICT(steamid64) DO UPDATE SET session=excluded.session, updated_at=excluded.updated_at",
        (sid, session, now()),
    )
    conn.commit()
    return session


def store_voice_signal(conn, sid: str, to: str, kind: str, payload) -> int:
    raw = payload if isinstance(payload, str) else json.dumps(payload, separators=(",", ":"))
    if not raw or len(raw) > 20000:
        raise ValueError("bad payload")
    conn.execute("DELETE FROM voice_signals WHERE created_at < ?", (now() - 120,))
    cur = conn.execute(
        "INSERT INTO voice_signals (from_sid, to_sid, kind, payload, created_at, from_session, to_session) "
        "VALUES (?,?,?,?,?,?,?)",
        (sid, to, kind, raw, now(), voice_session_of(conn, sid), voice_session_of(conn, to)),
    )
    conn.commit()
    return cur.lastrowid


def voice_signals_for(conn, sid: str, since: int) -> dict:
    peers = voice_peers(conn, sid)
    mine = voice_session_of(conn, sid)
    rows = conn.execute(
        """SELECT id, from_sid, kind, payload, created_at, from_session, to_session
           FROM voice_signals WHERE to_sid=? AND id>? ORDER BY id LIMIT 100""",
        (sid, since),
    ).fetchall()
    latest = rows[-1]["id"] if rows else since
    sender_sessions: dict[str, str] = {}
    out = []
    for r in rows:
        if r["from_sid"] not in peers:
            continue
        if r["from_session"]:
            if r["from_sid"] not in sender_sessions:
                sender_sessions[r["from_sid"]] = voice_session_of(conn, r["from_sid"])
            current_sender = sender_sessions[r["from_sid"]]
            if current_sender and r["from_session"] != current_sender:
                continue  # sender has rejoined voice since this signal
        if mine and r["to_session"] and r["to_session"] != mine:
            continue  # signal was addressed to an earlier voice session of mine
        out.append({
            "id": r["id"], "from": r["from_sid"], "kind": r["kind"],
            "payload": r["payload"], "createdAt": r["created_at"],
            "fromSession": r["from_session"],
        })
    return {"signals": out, "latest": latest}


def voice_peers(conn, steamid64: str) -> set[str]:
    """Allowed voice peers for the player's current stage.

    - Active match (game server created / in game): same-team teammates only.
    - Pre-game match lobby (accepting / scheduled / veto): all players in that match.
    - Otherwise Play lobby: the other lobby participant (friend slot) only.
    """
    peers: set[str] = set()
    blocked = blocked_with(conn, steamid64)
    live = conn.execute(
        """SELECT m.id, m.state, me.team FROM match_players me
           JOIN matches m ON m.id=me.match_id
           WHERE me.steamid64=? AND m.state IN ('accepting','scheduled','veto','active')
           ORDER BY CASE m.state WHEN 'active' THEN 0 ELSE 1 END, m.created_at DESC LIMIT 1""",
        (steamid64,),
    ).fetchone()
    if live:
        if live["state"] == "active":
            team = str(live["team"] or "")
            if not team:
                return peers
            for r in conn.execute(
                "SELECT steamid64 FROM match_players WHERE match_id=? AND steamid64<>? AND team=?",
                (live["id"], steamid64, team),
            ):
                peers.add(r["steamid64"])
            return peers - blocked
        # Pre-game lobby: every other player in the match can talk together.
        for r in conn.execute(
            "SELECT steamid64 FROM match_players WHERE match_id=? AND steamid64<>?",
            (live["id"], steamid64),
        ):
            peers.add(r["steamid64"])
        return peers - blocked
    # Play lobby: the other lobby participant only.
    for r in conn.execute(
        """SELECT host, guest FROM lobbies
           WHERE (host=? OR guest=?) AND state IN ('waiting','ready','finding','found')""",
        (steamid64, steamid64),
    ):
        other = r["guest"] if r["host"] == steamid64 else r["host"]
        if other and other != steamid64:
            peers.add(other)
    return peers - blocked


def match_region(conn, mid: str, fallback: str = "NA") -> str:
    row = conn.execute(
        """SELECT u.region, COUNT(*) AS c FROM match_players mp
           JOIN users u ON u.steamid64=mp.steamid64
           WHERE mp.match_id=? AND u.region != ''
           GROUP BY u.region ORDER BY c DESC, u.region LIMIT 1""",
        (mid,),
    ).fetchone()
    return row["region"] if row else fallback


def assign_server(conn, region: str) -> dict:
    row = conn.execute(
        """SELECT s.*, (SELECT COUNT(*) FROM matches m
                        WHERE m.server_id=s.id AND m.state IN ('accepting','scheduled','veto','active')) AS load
           FROM servers s WHERE s.region=? AND s.status='online'
             AND (SELECT COUNT(*) FROM matches m
                  WHERE m.server_id=s.id AND m.state IN ('accepting','scheduled','veto','active')) < s.max_matches
           ORDER BY load ASC, s.created_at ASC LIMIT 1""",
        (region,),
    ).fetchone()
    return rowdict(row) if row else {}


def reserved_server(conn, server_id: str) -> dict:
    if not server_id:
        return {}
    row = conn.execute(
        "SELECT * FROM servers WHERE id=? AND status='online'", (server_id,)
    ).fetchone()
    return rowdict(row) if row else {}


def region_has_server(conn, region: str) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM servers WHERE region=? AND status='online' LIMIT 1", (region,)
    ).fetchone())


def any_server_online(conn) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM servers WHERE status='online' LIMIT 1"
    ).fetchone())


def server_mode(conn) -> str:
    """Which online server provider(s) matchmaking can use right now."""
    providers = {
        r["provider"] for r in conn.execute("SELECT DISTINCT provider FROM servers WHERE status='online'")
    }
    has_dathost = "dathost" in providers
    has_manual = "manual" in providers
    if has_dathost and has_manual:
        return "mixed"
    if has_dathost:
        return "dathost"
    if has_manual:
        return "manual"
    return ""


def region_server_ready(conn, region: str) -> bool:
    """True when matchmaking_open can host this region."""
    if not region_has_server(conn, region):
        return False
    if conn.execute(
        "SELECT 1 FROM servers WHERE region=? AND status='online' AND provider='dathost' AND provider_ref != '' LIMIT 1",
        (region,),
    ).fetchone():
        import dathost
        return dathost.configured()
    # Manual/Linux server rows still need the owner-configured public server_addr.
    return bool(get_settings(conn).get("server_addr"))


def open_regions(conn) -> list[str]:
    """Regions where the owner trigger is ON and a ready server exists (owner opens/closes queueing)."""
    if get_settings(conn).get("matchmaking_open", "0") != "1":
        return []
    return [r for r in PLAY_REGIONS if region_server_ready(conn, r)]


def matchmaking_ready(conn) -> bool:
    return bool(open_regions(conn))


def has_shared_match(conn, a: str, b: str) -> bool:
    return bool(conn.execute(
        """SELECT 1 FROM match_players x
           JOIN matches m ON m.id=x.match_id
           JOIN match_players y ON y.match_id=x.match_id
           WHERE x.steamid64=? AND y.steamid64=? AND m.state='finished' LIMIT 1""",
        (a, b),
    ).fetchone())


def friends_of(conn, steamid64: str, limit: int = 8) -> list[dict]:
    rows = conn.execute(
        """SELECT CASE WHEN a=? THEN b ELSE a END AS other FROM friends
           WHERE (a=? OR b=?) AND status='accepted'""",
        (steamid64, steamid64, steamid64),
    ).fetchall()
    blocked = blocked_with(conn, steamid64)
    out = []
    for r in rows:
        if r["other"] in blocked:
            continue
        ag = agent_of(conn, r["other"])
        if ag:
            out.append(ag)
    out.sort(key=lambda x: (-(x.get("elo") or 0), (x.get("display_name") or "").lower()))
    return out[:limit]


def veto_state(conn, mid: str, sid: str | None = None) -> dict:
    match = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
    if not match:
        return {"available": False, "reason": "Match not found"}
    teams = [r["team"] for r in conn.execute(
        "SELECT DISTINCT team FROM match_players WHERE match_id=? AND team != '' ORDER BY team", (mid,)
    )]
    actions = [rowdict(r) for r in conn.execute(
        """SELECT v.*, u.display_name, u.avatar FROM match_veto v
           LEFT JOIN users u ON u.steamid64=v.steamid64
           WHERE v.match_id=? ORDER BY v.id""", (mid,)
    )]
    ban_actions = [a for a in actions if (a.get("action") or "ban") == "ban"]
    pick_actions = [a for a in actions if a.get("action") == "pick"]
    pick_action = pick_actions[-1] if pick_actions else None
    banned = {a["map"] for a in ban_actions}
    remaining = [m for m in MAP_POOL if m not in banned]
    # Alternating bans leave 2 maps; the next team captain picks the final map.
    bans_needed = max(0, len(MAP_POOL) - 2)
    steps = bans_needed + 1 if len(MAP_POOL) >= 2 else 0
    idx = len(actions)
    complete = bool(pick_action) or len(remaining) <= 1
    if complete:
        phase = "complete"
    elif len(ban_actions) >= bans_needed:
        phase = "pick"
    else:
        phase = "ban"
    turn_team = None
    if teams and not complete:
        if phase == "ban":
            turn_team = teams[len(ban_actions) % len(teams)]
        elif phase == "pick":
            turn_team = teams[bans_needed % len(teams)]
    pick_team = pick_action["team"] if pick_action else (
        teams[bans_needed % len(teams)] if phase == "pick" and teams else ""
    )
    your_team = None
    you_are_captain = False
    if sid:
        row = conn.execute(
            "SELECT team FROM match_players WHERE match_id=? AND steamid64=?", (mid, sid)
        ).fetchone()
        your_team = row["team"] if row else None
        if your_team:
            cap = conn.execute(
                """SELECT mp.steamid64 FROM match_players mp JOIN users u ON u.steamid64=mp.steamid64
                   WHERE mp.match_id=? AND mp.team=? ORDER BY u.elo DESC, mp.steamid64 LIMIT 1""",
                (mid, your_team),
            ).fetchone()
            you_are_captain = bool(cap and cap["steamid64"] == sid)
    can_act = bool(your_team and turn_team == your_team and you_are_captain and not complete)
    if pick_action:
        selected = pick_action["map"]
    elif complete and remaining:
        selected = remaining[0]
    else:
        selected = "" if phase == "pick" else (match["map"] or "")
    return {
        "available": len(teams) >= 2,
        "reason": "" if len(teams) >= 2 else "Teams are not assigned yet",
        "state": match["state"],
        "pool": list(MAP_POOL),
        "teams": teams,
        "actions": actions,
        "remaining": remaining,
        "turnTeam": turn_team,
        "yourTeam": your_team,
        "yourTurn": bool(your_team and turn_team == your_team and not complete),
        "youAreCaptain": you_are_captain,
        "canAct": can_act,
        "complete": complete,
        "selectedMap": selected,
        "phase": phase,
        "pickTeam": pick_team,
        "startSideTeam": pick_action["team"] if pick_action else "",
        "step": min(idx + 1, steps) if steps else 0,
        "steps": steps,
        "bansNeeded": bans_needed,
    }


def agent_of(conn, steamid64: str) -> dict:
    """Compact lobby/friend representation — only real signed-in players."""
    row = conn.execute(
        "SELECT steamid64, qid, display_name, avatar, frame, elo, membership, region, last_seen_at "
        "FROM users WHERE steamid64=?",
        (steamid64,),
    ).fetchone()
    if not row:
        return {}
    d = rowdict(row)
    d["rank"], d["rankColor"] = rank_for(d["elo"])
    d["rankTier"] = rank_index(d["elo"])
    d["qidLabel"] = qid_label(d.get("qid"))
    d["display_name"] = display_of(d)
    d["isCreator"] = is_creator(steamid64)
    d["isStaff"] = is_staff(steamid64)
    d["staffTitle"] = staff_title(steamid64)
    d["isFounderFriend"] = is_friend_of_creator(conn, steamid64)
    d["hasPlus"] = has_plus(conn, steamid64, d["membership"])
    d["tier"] = tier_for(conn, steamid64, d["membership"])
    return d


def pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def blocks_of(conn, sid: str) -> set[str]:
    """SteamID64s this player has blocked (persisted per profile)."""
    if not sid:
        return set()
    return {r["blocked"] for r in conn.execute("SELECT blocked FROM player_blocks WHERE blocker=?", (sid,))}


def blocked_with(conn, sid: str) -> set[str]:
    """Every player with a block relationship to this player (either direction)."""
    if not sid:
        return set()
    rows = conn.execute(
        """SELECT blocked AS other FROM player_blocks WHERE blocker=?
           UNION SELECT blocker AS other FROM player_blocks WHERE blocked=?""",
        (sid, sid),
    )
    return {r["other"] for r in rows}


def blocked_between(conn, a: str, b: str) -> bool:
    if not a or not b or a == b:
        return False
    return bool(conn.execute(
        """SELECT 1 FROM player_blocks
           WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?) LIMIT 1""",
        (a, b, b, a),
    ).fetchone())


def block_player(conn, sid: str, target: str) -> None:
    """Persist the block and cut existing friendship, invites and Play-lobby pairing. Caller commits."""
    st = now()
    conn.execute(
        "INSERT OR IGNORE INTO player_blocks (blocker, blocked, created_at) VALUES (?,?,?)",
        (sid, target, st),
    )
    a, b = pair(sid, target)
    conn.execute("DELETE FROM friends WHERE a=? AND b=?", (a, b))
    conn.execute(
        """UPDATE lobby_invites SET status='declined', responded_at=?
           WHERE status='pending' AND ((from_sid=? AND to_sid=?) OR (from_sid=? AND to_sid=?))""",
        (st, sid, target, target, sid),
    )
    # If they share a Play lobby, unseat the guest so they are never queued/voiced together.
    conn.execute(
        """UPDATE lobbies SET guest=NULL, guest_ready=0, state='waiting', mode='solo', updated_at=?
           WHERE ((host=? AND guest=?) OR (host=? AND guest=?))
             AND state IN ('waiting','ready','finding')""",
        (st, sid, target, target, sid),
    )


def resolve_user(conn, ident: str) -> str | None:
    """Resolve SteamID64, vanity URL, or QID (Q1, Q2...). Never an access code."""
    ident = (ident or "").strip()
    if not ident:
        return None
    row = conn.execute(
        "SELECT steamid64 FROM users WHERE steamid64=? OR lower(vanity)=lower(?)",
        (ident, ident),
    ).fetchone()
    if row:
        return row["steamid64"]
    m = re.fullmatch(r"[Qq](\d{1,6})", ident)
    if m:
        row = conn.execute("SELECT steamid64 FROM users WHERE qid=?", (int(m.group(1)),)).fetchone()
        if row:
            return row["steamid64"]
    return None


def resolve_invite_code(conn, code: str) -> str | None:
    """Return the voucher behind a code only if that player can vouch right now."""
    code = (code or "").strip()
    if not code:
        return None
    row = conn.execute(
        "SELECT steamid64 FROM users WHERE upper(invite_code)=upper(?)", (code,)
    ).fetchone()
    if not row:
        return None
    return row["steamid64"] if can_vouch(conn, row["steamid64"]) else None


def beta_code_state(row, ts: int | None = None) -> str:
    """Return ok / inactive / expired / used_up for a beta_access_codes row."""
    if not row:
        return "missing"
    ts = now() if ts is None else ts
    if not int(row["active"] or 0):
        return "inactive"
    if int(row["expires_at"] or 0) and int(row["expires_at"]) <= ts:
        return "expired"
    if int(row["uses"] or 0) >= int(row["max_uses"] or 0):
        return "used_up"
    return "ok"


def resolve_beta_code(conn, code: str):
    """Return an active, unexpired, unused-up beta code row, or None."""
    code = (code or "").strip().upper()
    if not code:
        return None
    row = conn.execute("SELECT * FROM beta_access_codes WHERE code=?", (code,)).fetchone()
    return row if row and beta_code_state(row) == "ok" else None


def beta_code_inviter(conn, row) -> str:
    """Real SteamID64 recorded as invited_by for a beta code redemption."""
    candidates = [str(row["created_by"] or "").strip(), str(CFG.get("CREATOR_STEAMID64", "")).strip()]
    for sid in candidates:
        if sid and conn.execute("SELECT 1 FROM users WHERE steamid64=?", (sid,)).fetchone():
            return sid
    return ""


def clean_text_field(value, limit: int) -> str:
    """Single-line, control-character-free user text capped at limit chars."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def safe_local_path(raw: str, default: str = "/") -> str:
    """Return a safe local redirect target (path + query). Reject control characters."""
    raw = str(raw or "").strip()
    if not raw.startswith("/") or raw.startswith("//") or "\\" in raw:
        return default
    if any(ord(c) < 32 or ord(c) == 127 for c in raw):
        return default
    decoded = urllib.parse.unquote(raw)
    if (not decoded.startswith("/") or decoded.startswith("//") or "\\" in decoded
            or any(ord(c) < 32 or ord(c) == 127 for c in decoded)):
        return default
    pn = urllib.parse.urlparse(raw)
    clean = pn.path or "/"
    if not clean.startswith("/") or clean.startswith("//"):
        return default
    if pn.query:
        clean += "?" + pn.query
    return clean


LIVE_MATCH_STATES = ("accepting", "scheduled", "veto", "active")


def live_match_for(conn, sid: str):
    """The live match currently involving this player, if any."""
    return conn.execute(
        """SELECT m.id, m.state FROM matches m JOIN match_players mp ON mp.match_id=m.id
           WHERE mp.steamid64=? AND m.state IN ('accepting','scheduled','veto','active')
           ORDER BY m.created_at DESC LIMIT 1""",
        (sid,),
    ).fetchone()


def presence_of(conn, sid: str) -> dict:
    """Real activity state derived from live matches, lobbies and last_seen_at."""
    mat = conn.execute(
        """SELECT m.id, m.state FROM matches m JOIN match_players mp ON mp.match_id=m.id
           WHERE mp.steamid64=? AND m.state IN ('accepting','scheduled','veto','active')
           ORDER BY m.created_at DESC LIMIT 1""",
        (sid,),
    ).fetchone()
    if mat:
        return {
            "state": "Match found" if mat["state"] == "accepting" else "In match",
            "matchId": mat["id"], "online": True,
        }
    lob = conn.execute(
        "SELECT id, state FROM lobbies WHERE (host=? OR guest=?) AND state IN ('waiting','ready','finding') "
        "ORDER BY updated_at DESC LIMIT 1",
        (sid, sid),
    ).fetchone()
    if lob:
        label = {"waiting": "In lobby", "ready": "In lobby · ready", "finding": "Searching for match"}.get(lob["state"], "In lobby")
        return {"state": label, "lobbyId": lob["id"], "online": True}
    row = conn.execute("SELECT last_seen_at FROM users WHERE steamid64=?", (sid,)).fetchone()
    seen = row["last_seen_at"] if row else 0
    return {"state": "Online" if seen >= now() - ONLINE_WINDOW else "Offline", "online": seen >= now() - ONLINE_WINDOW}


def reputation_summary(conn, target: str) -> dict:
    rows = conn.execute("SELECT stars, tags FROM reputation WHERE target=?", (target,)).fetchall()
    tag_counts: dict[str, int] = {}
    total = 0
    for r in rows:
        total += int(r["stars"])
        try:
            for tag in json.loads(r["tags"] or "[]"):
                if tag in REP_TAGS:
                    tag_counts[tag] = tag_counts.get(tag, 0) + 1
        except Exception:
            pass
    count = len(rows)
    return {
        "count": count,
        "average": round(total / count, 2) if count else 0,
        "tags": tag_counts,
    }


def pending_counts(conn, sid: str) -> dict:
    blocked = blocked_with(conn, sid)
    friend_reqs = sum(
        1 for r in conn.execute(
            """SELECT CASE WHEN a=? THEN b ELSE a END AS other FROM friends
               WHERE status='pending' AND (a=? OR b=?) AND requested_by!=?""",
            (sid, sid, sid, sid),
        )
        if r["other"] not in blocked
    )
    lobby_invites = sum(
        1 for r in conn.execute(
            """SELECT li.from_sid, l.host FROM lobby_invites li JOIN lobbies l ON l.id=li.lobby_id
               WHERE li.to_sid=? AND li.status='pending' AND l.state IN ('waiting','ready')""",
            (sid,),
        )
        if r["from_sid"] not in blocked and r["host"] not in blocked
    )
    unread = sum(
        1 for r in conn.execute(
            "SELECT from_sid FROM messages WHERE to_sid=? AND read_at=0", (sid,)
        )
        if r["from_sid"] not in blocked
    )
    return {"friendRequests": friend_reqs, "lobbyInvites": lobby_invites, "unreadMessages": unread}


def sync_steam_profile_fields(conn, sid: str, profile: dict) -> bool:
    """Fill name/avatar/link from Steam for fields the user has not customized. Caller commits."""
    if not profile:
        return False
    row = conn.execute(
        "SELECT custom_name, custom_avatar FROM users WHERE steamid64=?", (sid,)
    ).fetchone()
    if not row:
        return False
    sets, vals = [], []
    if not row["custom_name"] and profile.get("display_name"):
        sets.append("display_name=?")
        vals.append(str(profile["display_name"])[:64])
    if not row["custom_avatar"] and profile.get("avatar"):
        sets.append("avatar=?")
        vals.append(str(profile["avatar"])[:300])
    if profile.get("country"):
        sets.append("country=?")
        vals.append(str(profile["country"])[:8])
    if profile.get("steam_profile_url"):
        sets.append("steam_profile_url=?")
        vals.append(str(profile["steam_profile_url"])[:300])
    if not sets:
        return False
    conn.execute("UPDATE users SET " + ", ".join(sets) + " WHERE steamid64=?", (*vals, sid))
    return True


def refresh_steam_user(steamid64: str, attempts: int = 3) -> bool:
    """Retry Steam profile sync for one account; never overwrites custom name/avatar."""
    for attempt in range(max(1, attempts)):
        p = fetch_steam_profile(steamid64)
        if p:
            try:
                with connect() as conn:
                    if sync_steam_profile_fields(conn, steamid64, p):
                        conn.commit()
                    row = conn.execute(
                        "SELECT custom_name, custom_avatar, display_name, avatar FROM users WHERE steamid64=?",
                        (steamid64,),
                    ).fetchone()
                if row:
                    name_ok = bool(
                        row["custom_name"]
                        or (row["display_name"] and row["display_name"] != "Player"
                            and not steam_placeholder_name(row["display_name"]))
                    )
                    avatar_ok = bool(row["custom_avatar"] or row["avatar"])
                    if name_ok and avatar_ok:
                        return True
            except Exception:
                pass
        if attempt + 1 < max(1, attempts):
            time.sleep(0.7 * (attempt + 1))
    return False


def refresh_steam_names():
    """Heal accounts still missing their Steam name/avatar (custom values always win)."""
    try:
        with connect() as conn:
            rows = conn.execute(
                """SELECT steamid64 FROM users
                   WHERE (custom_name=0 AND (display_name='' OR display_name='Player'
                                             OR display_name GLOB 'Steam [0-9][0-9][0-9][0-9]'))
                      OR (custom_avatar=0 AND avatar='')
                   ORDER BY created_at LIMIT 100"""
            ).fetchall()
            users = [r["steamid64"] for r in rows]
        for sid in users:
            try:
                p = fetch_steam_profile(sid)
                if not p:
                    continue
                with connect() as conn:
                    if sync_steam_profile_fields(conn, sid, p):
                        conn.commit()
            except Exception:
                continue
    except Exception:
        pass


def steam_sync_loop():
    """Keep retrying placeholder/missing Steam profiles without waiting for a restart."""
    while True:
        time.sleep(300)
        try:
            refresh_steam_names()
        except Exception:
            pass


class Handler(BaseHTTPRequestHandler):
    server_version = "Queued/1.0"
    sys_version = ""

    def log_message(self, fmt, *args):
        msg = fmt % args
        # Never write query strings (access keys, invite codes) to the journal.
        msg = re.sub(r"\?\S*", "", msg)
        sys.stderr.write("[queued] " + msg + "\n")

    # ---------- helpers ----------
    def send_bytes(self, body: bytes, status: int, ctype: str, extra_headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Strict-Transport-Security", HSTS_HEADER)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' https://avatars.steamstatic.com "
            "https://avatars.fastly.steamstatic.com https://community.cloudflare.steamstatic.com "
            "https://community.akamai.steamstatic.com https://community.steamstatic.com https://csst.at data: blob:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; media-src 'self' data: blob:; "
            "script-src 'self'; connect-src 'self' wss://*.dathost.net; frame-ancestors 'none'; base-uri 'self'; "
            "object-src 'none'; form-action 'self'",
        )
        for k, v in (extra_headers or {}).items():
            if isinstance(v, (list, tuple)):
                for item in v:
                    self.send_header(k, item)
            else:
                self.send_header(k, v)
        self.end_headers()
        if getattr(self, "_head_only", False):
            return
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def send_json(self, obj: dict, status: int = 200, headers: dict | None = None):
        body = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        self.send_bytes(body, status, "application/json; charset=utf-8", headers)

    def send_html(self, name: str, status: int = 200):
        path = STATIC / name
        if not path.exists():
            self.send_json({"error": "page not built"}, 404)
            return
        body = path.read_bytes()
        ver = verification_meta()
        if ver:
            text = body.decode("utf-8", "replace")
            if "</head>" in text:
                text = text.replace("</head>", ver + "\n</head>", 1)
            body = text.encode("utf-8")
        self.send_bytes(body, status, "text/html; charset=utf-8", {"Cache-Control": "no-store"})

    def client_ip(self) -> str:
        """Real client IP. Trust proxy headers only when the proxy is on loopback."""
        addr = getattr(self, "client_address", None)
        remote = addr[0] if addr else ""
        try:
            from_proxy = ipaddress.ip_address(remote).is_loopback
        except ValueError:
            from_proxy = False
        if from_proxy:
            headers = getattr(self, "headers", None) or {}
            candidates = [headers.get("CF-Connecting-IP", ""), headers.get("X-Real-IP", "")]
            xff = str(headers.get("X-Forwarded-For", "") or "")
            if xff:
                candidates.append(xff.split(",")[0])
            for raw in candidates:
                raw = str(raw or "").strip()
                if not raw:
                    continue
                try:
                    return str(ipaddress.ip_address(raw))
                except ValueError:
                    continue
        return remote or "?"

    def send_redirect(self, location: str, headers: dict | None = None, status: int = 303):
        # Strip control characters so no redirect target can inject a header.
        location = re.sub(r"[\x00-\x1f\x7f]", "", str(location))
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Strict-Transport-Security", HSTS_HEADER)
        for k, v in (headers or {}).items():
            self.send_header(re.sub(r"[\x00-\x1f\x7f]", "", str(k)), re.sub(r"[\x00-\x1f\x7f]", "", str(v)))
        self.end_headers()

    def request_proto(self) -> str:
        proto = str(self.headers.get("X-Forwarded-Proto", "") or "").split(",")[0].strip().lower()
        if proto in ("http", "https"):
            return proto
        visitor = str(self.headers.get("CF-Visitor", "") or "")
        m = re.search(r'"scheme"\s*:\s*"(http|https)"', visitor)
        return m.group(1) if m else ""

    def maybe_canonical_redirect(self) -> bool:
        """301 http -> https and queuedcs.com -> www.queuedcs.com for SEO/canonical URLs."""
        host = str(self.headers.get("Host", "") or "").split(":")[0].strip().lower()
        want = urllib.parse.urlparse(BASE).netloc.lower().split(":")[0]
        if host not in {want, "queuedcs.com", "www.queuedcs.com"}:
            return False
        if host != want or self.request_proto() == "http":
            target = BASE.rstrip("/") + (self.path if self.path.startswith("/") else "/" + self.path)
            self.send_redirect(target, status=301)
            return True
        return False

    def robots_txt(self):
        body = (
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /enter\n"
            "Disallow: /lobby\n"
            "Disallow: /match/\n"
            "Disallow: /friends\n"
            "Disallow: /account\n"
            "Disallow: /support\n"
            "Disallow: /shop\n"
            "Disallow: /upgrade\n"
            "Disallow: /webhook/\n"
            "Disallow: /api/\n"
            f"Sitemap: {absolute_url('/sitemap.xml')}\n"
        )
        self.send_bytes(body.encode("utf-8"), 200, "text/plain; charset=utf-8",
                        {"Cache-Control": "public, max-age=3600"})

    def sitemap_xml(self):
        urls = [
            ("/", "1.0", "daily"),
            ("/how-it-works", "0.8", "weekly"),
            ("/leaderboard", "0.9", "daily"),
            ("/forum", "0.6", "daily"),
            ("/beta", "0.7", "weekly"),
        ]
        with connect() as conn:
            users = conn.execute(
                "SELECT steamid64, vanity, created_at FROM users ORDER BY created_at ASC"
            ).fetchall()
        xml = ['<?xml version="1.0" encoding="UTF-8"?>',
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        for path, priority, freq in urls:
            xml.append(
                f"<url><loc>{html_lib.escape(absolute_url(path))}</loc>"
                f"<changefreq>{freq}</changefreq><priority>{priority}</priority></url>"
            )
        for u in users:
            slug = u["vanity"] or u["steamid64"]
            loc = absolute_url("/u/" + urllib.parse.quote(slug, safe=""))
            lastmod = ""
            if u["created_at"]:
                lastmod = "<lastmod>" + time.strftime("%Y-%m-%d", time.gmtime(u["created_at"])) + "</lastmod>"
            xml.append(f"<url><loc>{html_lib.escape(loc)}</loc>{lastmod}<changefreq>weekly</changefreq><priority>0.6</priority></url>")
        xml.append("</urlset>")
        self.send_bytes("\n".join(xml).encode("utf-8"), 200, "application/xml; charset=utf-8",
                        {"Cache-Control": "public, max-age=3600"})

    def send_profile_page(self, raw_ident: str):
        """Server-rendered profile meta + basic HTML so link previews and crawlers see real player info."""
        ident = urllib.parse.unquote(raw_ident or "").strip("/")
        with connect() as conn:
            target = resolve_user(conn, ident) if ident else None
            prof = user_public(conn, target) if target else None
        page = STATIC / "profile.html"
        html = page.read_text(encoding="utf-8")
        if not prof:
            title = "Player not found · Queued"
            meta = meta_tags(title, "No Queued player matches this profile URL.", "/u/" + urllib.parse.quote(ident, safe=""),
                             robots="noindex,follow")
            html = apply_page_meta(html, title, meta)
            html = re.sub(
                r'(<main[^>]*id="profile-root"[^>]*>).*?(</main>)',
                r'\1<div class="empty"><strong>Profile not found</strong>No Queued player matches this URL.</div>\2',
                html, count=1, flags=re.S,
            )
            self.send_bytes(html.encode("utf-8"), 404, "text/html; charset=utf-8", {"Cache-Control": "no-store"})
            return
        name = prof.get("display_name") or "Player"
        rank = prof.get("rank") or "Unranked"
        elo = prof.get("elo") or ELO_START
        region = prof.get("region") or "NA"
        slug = prof.get("vanity") or prof.get("steamid64") or ident
        path = "/u/" + urllib.parse.quote(str(slug), safe="")
        title = f"{name} · {rank} · {elo} ELO · Queued"
        desc = f"{name}'s Queued profile — {rank}, {elo} ELO, {region} region. Solo queue ranked matchmaking system. Free CS2 skins as seasonal Counter-Strike 2 skin rewards."
        meta = meta_tags(title, desc, path, og_type="profile", robots="index,follow")
        html = apply_page_meta(html, title, meta)
        ssr = (
            '<div class="panel"><div class="eyebrow">Queued player profile</div>'
            f'<h1 style="font-size:clamp(28px,4vw,42px)">{html_lib.escape(name)}</h1>'
            f'<p>{html_lib.escape(rank)} · {int(elo)} ELO · {html_lib.escape(str(region))} region</p>'
            '<p class="tiny muted">Full CS2 match stats, ELO history, reputation and inventory load in the browser. Top 10 ladder players earn free CS2 skins as seasonal Counter-Strike 2 skin rewards.</p>'
            f'<a class="btn btn-sm btn-primary" href="/signin?next={urllib.parse.quote(path, safe="/")}">Sign in with Steam</a></div>'
        )
        html = re.sub(
            r'(<main[^>]*id="profile-root"[^>]*>).*?(</main>)',
            lambda m: m.group(1) + ssr + m.group(2),
            html, count=1, flags=re.S,
        )
        self.send_bytes(html.encode("utf-8"), 200, "text/html; charset=utf-8", {"Cache-Control": "no-store"})

    def serve_static(self, rel: str):
        rel = rel.lstrip("/")
        path = (STATIC / rel).resolve()
        if not path.is_relative_to(STATIC.resolve()) or not path.is_file():
            self.send_json({"error": "not found"}, 404)
            return
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if ctype.startswith("text/") or "javascript" in ctype:
            ctype += "; charset=utf-8"
        cache = "no-store" if str(path).endswith((".js", ".css")) else "public, max-age=3600"
        self.send_bytes(path.read_bytes(), 200, ctype, {"Cache-Control": cache})

    def serve_shared(self, q: dict):
        """Stream a large file from data/shares by unguessable token (links are public)."""
        if not rate_ok("ip:" + self.client_ip(), "shared-file", 120, 3600):
            self.send_json({"error": "Too many downloads. Try again later."}, 429)
            return
        token = str((q.get("k") or [""])[0])
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", token):
            self.send_json({"error": "not found"}, 404)
            return
        shares = (DATA / "shares").resolve()
        path = (shares / (token + ".zip")).resolve()
        if not path.is_relative_to(shares) or not path.is_file():
            self.send_json({"error": "not found"}, 404)
            return
        size = path.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", 'attachment; filename="Queued.zip"')
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Strict-Transport-Security", HSTS_HEADER)
        self.end_headers()
        if getattr(self, "_head_only", False):
            return
        try:
            with open(path, "rb") as f:
                shutil.copyfileobj(f, self.wfile, 64 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def content_length(self, limit: int) -> int | None:
        """Strict non-negative integer Content-Length within limit; None if invalid."""
        raw = self.headers.get("Content-Length")
        if raw is None or str(raw).strip() == "":
            return 0
        try:
            n = int(str(raw).strip())
        except (TypeError, ValueError):
            return None
        if n < 0 or n > limit:
            return None
        return n

    def read_json(self, limit: int = MAX_JSON_BODY) -> dict | None:
        """Parse a JSON object body. None means invalid/oversized; {} is valid."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            return None
        if length < 0 or length > limit:
            return None
        if length == 0:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def check_origin(self) -> bool:
        host = self.headers.get("Host", "")
        allowed = {host, "127.0.0.1:" + CFG["PORT"], "localhost:" + CFG["PORT"]}
        try:
            allowed.add(urllib.parse.urlparse(BASE).netloc)
        except Exception:
            pass
        origin = self.headers.get("Origin")
        if origin:
            try:
                ohost = urllib.parse.urlparse(origin).netloc
            except Exception:
                return False
            if ohost not in allowed:
                return False
        # Browsers send this even when Origin is absent; block cross-site posts.
        sfs = self.headers.get("Sec-Fetch-Site")
        if sfs and sfs not in ("same-origin", "none"):
            return False
        return True

    def current_user(self, conn) -> tuple[str | None, str | None]:
        cookie = self.headers.get("Cookie", "")
        m = COOKIE_RE.search(cookie)
        if not m:
            return None, None
        th = hash_token(m.group(1))
        row = conn.execute(
            "SELECT steamid64, expires_at FROM sessions WHERE token_hash=?", (th,)
        ).fetchone()
        if not row or row["expires_at"] < now():
            return None, None
        conn.execute("UPDATE users SET last_seen_at=? WHERE steamid64=?", (now(), row["steamid64"]))
        conn.commit()
        return row["steamid64"], m.group(1)

    def access_ok(self) -> bool:
        key = CFG.get("PRIVATE_ACCESS_KEY", "").strip()
        if not key:
            return True
        m = re.search(r"(?:^|;\s*)" + ACCESS_COOKIE + r"=([a-f0-9]{64})", self.headers.get("Cookie", ""))
        return bool(m and secrets.compare_digest(m.group(1), hash_token(key)))

    def send_gate(self, status: int = 403, wrong: bool = False, next_path: str = "/"):
        html = (
            '<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Queued · Private</title><link rel="stylesheet" href="/css/theme.css">'
            '<link rel="stylesheet" href="/css/app.css"></head><body><div class="page">'
            '<main class="narrow" style="padding:90px 0"><div class="panel" style="text-align:center;max-width:520px;margin:0 auto;padding:38px 30px">'
            '<div class="brand" style="justify-content:center;margin-bottom:18px"><span class="brand-mark">Q</span><span>Queued</span></div>'
            '<h1 style="font-size:clamp(28px,5vw,42px)">Private for now</h1>'
            '<p>Queued is not public right now. Use the access link the owner shared with you.</p>' +
            ('<div class="notice warn">That key did not work.</div>' if wrong else '') +
            '<form method="post" action="/enter" style="margin-top:16px">'
            '<input type="hidden" name="next" value="' + html_lib.escape(next_path, quote=True) + '">'
            '<div class="field"><label for="key">Access key</label>'
            '<input id="key" name="key" type="password" autocomplete="off" placeholder="Paste your access key"></div>'
            '<button class="btn btn-primary" type="submit">Enter</button></form>'
            '</div></main></div><script src="/js/gate.js"></script></body></html>'
        )
        self.send_bytes(html.encode("utf-8"), status, "text/html; charset=utf-8")

    def send_steam_notice(self, next_path: str):
        cont = "/api/auth/steam/login?" + urllib.parse.urlencode({"next": next_path, "ack": "1"})
        html = (
            '<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Before you sign in · Queued</title><link rel="stylesheet" href="/css/theme.css">'
            '<link rel="stylesheet" href="/css/app.css"></head><body><div class="page">'
            '<main class="narrow" style="padding:70px 0"><div class="panel" style="max-width:560px;margin:0 auto;padding:34px 28px">'
            '<div class="eyebrow">Steam sign in</div><h1 style="font-size:clamp(28px,5vw,42px)">Before you sign in</h1>'
            '<p><strong>Queued never asks for your Steam password.</strong></p>'
            '<p>You sign in on Steam\'s own page at steamcommunity.com, then come right back here.</p>'
            '<div class="tiny muted" style="line-height:1.9">We only receive your public SteamID64, name and avatar. '
            'Never enter your Steam password on any site that is not Steam.</div>'
            '<div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:18px">'
            '<a class="btn btn-steam" href="' + cont + '">'
            '<img src="/assets/steam.svg" alt="" width="22" height="22"><span>Continue to Steam</span></a>'
            '<a class="btn btn-ghost" href="/">Cancel</a></div>'
            '</div></main></div></body></html>'
        )
        self.send_bytes(html.encode("utf-8"), 200, "text/html; charset=utf-8")

    def healthz(self):
        """Local health check: 200 when the database schema answers."""
        try:
            with connect() as conn:
                conn.execute("SELECT COUNT(*) FROM settings").fetchone()
            self.send_json({"ok": True}, 200, {"Cache-Control": "no-store"})
        except Exception:
            self.send_json({"ok": False}, 503, {"Cache-Control": "no-store"})

    def server_match_info(self, q: dict):
        """Active match and roster for the official CS2 server plugin."""
        key = CFG.get("SERVER_API_KEY", "")
        if not key:
            self.send_json({"error": "server API is not configured"}, 503)
            return
        auth = self.headers.get("Authorization", "") or self.headers.get("X-Server-Key", "")
        given = auth[7:] if auth.lower().startswith("bearer ") else auth
        if not secrets.compare_digest(given, key):
            self.send_json({"error": "bad server key"}, 401)
            return
        addr = (q.get("addr") or [""])[0].strip()
        mid = (q.get("matchId") or q.get("match_id") or [""])[0].strip()
        if not addr and not mid:
            self.send_json({"error": "addr or matchId is required"}, 400)
            return
        with connect() as conn:
            if mid:
                match = conn.execute(
                    "SELECT id, map, state, server_addr, t_start_team FROM matches WHERE id=? AND state='active'", (mid,)
                ).fetchone()
            else:
                match = conn.execute(
                    "SELECT id, map, state, server_addr, t_start_team FROM matches WHERE server_addr=? AND state='active' ORDER BY created_at DESC LIMIT 1",
                    (addr,),
                ).fetchone()
            if not match:
                self.send_json({"error": "no active match for this server"}, 404)
                return
            players = conn.execute(
                "SELECT steamid64, team FROM match_players WHERE match_id=? ORDER BY team, steamid64",
                (match["id"],),
            ).fetchall()
        self.send_json({"match": {
            "id": match["id"],
            "map": match["map"],
            "state": match["state"],
            "serverAddr": match["server_addr"],
            "tStartTeam": match["t_start_team"] or "",
            "players": [{"steamid64": r["steamid64"], "team": r["team"] or ""} for r in players],
        }}, 200, {"Cache-Control": "no-store"})

    def enter_site(self, q: dict):
        key = CFG.get("PRIVATE_ACCESS_KEY", "").strip()
        if not key:
            self.send_redirect("/")
            return
        given = (q.get("key") or [""])[0]
        next_path = safe_local_path((q.get("next") or ["/"])[0], "/")
        if given and not rate_ok("ip:" + self.client_ip(), "enter", 15, 600):
            self.send_gate(429, False, next_path)
            return
        if given and secrets.compare_digest(given, key):
            self.send_redirect(next_path, {
                "Set-Cookie": named_cookie(ACCESS_COOKIE, hash_token(key), 30 * 86400, SECURE_COOKIE)
            })
            return
        self.send_gate(403, bool(given), next_path)

    # ---------- HEAD / GET ----------
    def do_HEAD(self):
        self._head_only = True
        try:
            self.do_GET()
        finally:
            self._head_only = False

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = urllib.parse.parse_qs(parsed.query)
        if self.maybe_canonical_redirect():
            return
        if path == "/enter":
            self.enter_site(q)
            return
        if path == "/healthz":
            self.healthz()
            return
        if path == "/robots.txt":
            self.robots_txt()
            return
        if path == "/sitemap.xml":
            self.sitemap_xml()
            return
        if path == "/shared":
            self.serve_shared(q)
            return
        if path == "/api/server/match":
            self.server_match_info(q)
            return
        if not self.access_ok() and not (path == "/favicon.svg" or path.startswith(("/assets/", "/css/", "/js/"))):
            self.send_gate(403, False, self.path)
            return
        if path == "/api/auth/steam/callback":
            self.steam_callback(q)
            return
        if path.startswith("/api/"):
            self.api_get(path, q)
            return
        if (path.startswith("/assets/") or path.startswith("/css/") or path.startswith("/js/")
                or path.endswith((".svg", ".ico", ".png", ".woff2"))):
            self.serve_static(path)
            return
        if path in PUBLIC_PAGES:
            self.send_html(PUBLIC_PAGES[path])
            return
        if path.startswith("/u/"):
            self.send_profile_page(path[len("/u/"):])
            return
        if path.startswith("/match/"):
            self.send_html("match.html")
            return
        self.send_html("index.html", 404)

    def api_get(self, path: str, q: dict):
        with connect() as conn:
            sid, token = self.current_user(conn)
            cfg = public_config(conn, bool(sid))
            if path == "/api/me":
                self.send_json({
                    "user": user_public(conn, sid, private=True) if sid else None,
                    "config": cfg,
                    "pending": pending_counts(conn, sid) if sid else {"friendRequests": 0, "lobbyInvites": 0},
                })
                return
            if path == "/api/config":
                self.send_json(cfg)
                return
            if path == "/api/locations":
                self.send_json(locations_payload())
                return
            if path == "/api/auth/discord/login":
                self.discord_login(sid)
                return
            if path == "/api/auth/discord/callback":
                self.discord_callback(conn, sid, q)
                return
            if path == "/api/invite/check":
                if not rate_ok("ip:" + self.client_ip(), "invite-check", 20, 600):
                    self.send_json({"error": "Too many checks. Try again later."}, 429)
                    return
                code = (q.get("code") or [""])[0].strip()
                target = resolve_invite_code(conn, code)
                inviter = agent_of(conn, target) if target else None
                beta = False
                if not inviter:
                    beta_row = resolve_beta_code(conn, code)
                    if beta_row:
                        beta_sid = beta_code_inviter(conn, beta_row)
                        inviter = agent_of(conn, beta_sid) if beta_sid else None
                        beta = bool(inviter)
                self.send_json({"valid": bool(inviter), "inviter": inviter, "beta": beta})
                return
            if path == "/api/auth/steam/login":
                next_path = safe_local_path((q.get("next") or ["/lobby"])[0], "/lobby")
                if (q.get("ack") or [""])[0] != "1":
                    self.send_steam_notice(next_path)
                    return
                self.send_redirect(login_redirect(BASE, next_path))
                return

            if path == "/api/lobby":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                row = conn.execute(
                    """SELECT l.* FROM lobbies l LEFT JOIN matches m ON m.id=l.match_id
                       WHERE (l.host=? OR l.guest=?) AND (
                         l.state IN ('waiting','ready','finding')
                         OR (l.state='found' AND m.state IN ('accepting','scheduled','veto','active'))
                       )
                       ORDER BY l.updated_at DESC LIMIT 1""",
                    (sid, sid),
                ).fetchone()
                d = None
                if row:
                    d = rowdict(row)
                    d.pop("code", None)
                    d["hostAgent"] = agent_of(conn, d["host"])
                    d["guestAgent"] = agent_of(conn, d["guest"]) if d["guest"] else None
                    d["mapPrefs"] = json.loads(d.get("map_prefs") or "[]")
                    d["matchState"] = ""
                    if d.get("state") == "found" and d.get("match_id"):
                        mr = conn.execute("SELECT state FROM matches WHERE id=?", (d["match_id"],)).fetchone()
                        d["matchState"] = mr["state"] if mr else ""
                    pend = conn.execute(
                        "SELECT to_sid FROM lobby_invites WHERE lobby_id=? AND status='pending' "
                        "ORDER BY created_at DESC LIMIT 1",
                        (d["id"],),
                    ).fetchone()
                    d["pendingInvite"] = agent_of(conn, pend["to_sid"]) if pend else None
                blocked = blocked_with(conn, sid)
                if d and d.get("pendingInvite") and d["pendingInvite"].get("steamid64") in blocked:
                    d["pendingInvite"] = None
                invites = [
                    {
                        "id": r["id"], "lobbyId": r["lobby_id"], "createdAt": r["created_at"],
                        "host": agent_of(conn, r["from_sid"]),
                        "region": r["region"], "mode": r["mode"],
                    }
                    for r in conn.execute(
                        """SELECT li.*, l.region, l.mode FROM lobby_invites li
                           JOIN lobbies l ON l.id=li.lobby_id
                           WHERE li.to_sid=? AND li.status='pending'
                             AND l.state IN ('waiting','ready')
                           ORDER BY li.created_at DESC""",
                        (sid,),
                    )
                    if r["from_sid"] not in blocked
                ]
                regions_open = open_regions(conn)
                self.send_json({
                    "lobby": d, "invites": invites,
                    "openRegions": regions_open, "matchmakingOpen": bool(regions_open),
                    "serverAddr": get_settings(conn).get("server_addr") or "",
                    "serverMode": server_mode(conn),
                })
                return
            if path == "/api/friends":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                rows = conn.execute(
                    "SELECT * FROM friends WHERE (a=? OR b=?) AND status != 'blocked' ORDER BY updated_at DESC",
                    (sid, sid),
                ).fetchall()
                blocked = blocked_with(conn, sid)
                accepted, incoming, outgoing = [], [], []
                for r in rows:
                    other = r["b"] if r["a"] == sid else r["a"]
                    if other in blocked:
                        continue
                    ag = agent_of(conn, other)
                    if not ag:
                        continue
                    ag["status"] = r["status"]
                    ag["requestedAt"] = r["created_at"]
                    if r["status"] == "accepted":
                        ag.update(presence_of(conn, other))
                        ag["unread"] = conn.execute(
                            "SELECT COUNT(*) FROM messages WHERE from_sid=? AND to_sid=? AND read_at=0",
                            (other, sid),
                        ).fetchone()[0]
                        accepted.append(ag)
                    elif r["status"] == "pending":
                        (incoming if r["requested_by"] != sid else outgoing).append(ag)
                invites = [
                    {
                        "id": r["id"], "lobbyId": r["lobby_id"], "createdAt": r["created_at"],
                        "host": agent_of(conn, r["from_sid"]),
                        "region": r["region"], "mode": r["mode"],
                    }
                    for r in conn.execute(
                        """SELECT li.*, l.region, l.mode FROM lobby_invites li
                           JOIN lobbies l ON l.id=li.lobby_id
                           WHERE li.to_sid=? AND li.status='pending' AND l.state IN ('waiting','ready')
                           ORDER BY li.created_at DESC""",
                        (sid,),
                    )
                    if r["from_sid"] not in blocked
                ]
                self.send_json({
                    "accepted": accepted, "incoming": incoming, "outgoing": outgoing,
                    "lobbyInvites": invites,
                    "pending": pending_counts(conn, sid),
                })
                return
            if path == "/api/voice/signals":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                try:
                    since = int((q.get("since") or ["0"])[0] or 0)
                except ValueError:
                    since = 0
                self.send_json(voice_signals_for(conn, sid, since))
                return
            if path == "/api/messages":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                other = resolve_user(conn, (q.get("with") or [""])[0])
                if not other:
                    self.send_json({"error": "friend not found"}, 404)
                    return
                if blocked_between(conn, sid, other):
                    self.send_json({"error": "this player is blocked"}, 403)
                    return
                a, b = pair(sid, other)
                fr = conn.execute(
                    "SELECT status FROM friends WHERE a=? AND b=?", (a, b)
                ).fetchone()
                if not fr or fr["status"] != "accepted":
                    self.send_json({"error": "accept this friend first"}, 403)
                    return
                rows = conn.execute(
                    "SELECT * FROM messages WHERE (from_sid=? AND to_sid=?) OR (from_sid=? AND to_sid=?) "
                    "ORDER BY created_at DESC LIMIT 100",
                    (sid, other, other, sid),
                ).fetchall()
                self.send_json({"with": agent_of(conn, other), "messages": [rowdict(r) for r in reversed(rows)]})
                return
            if path == "/api/backgrounds":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                me = conn.execute("SELECT background FROM users WHERE steamid64=?", (sid,)).fetchone()
                rows = conn.execute(
                    "SELECT id, mime, size, created_at FROM profile_backgrounds WHERE steamid64=? ORDER BY created_at DESC",
                    (sid,),
                ).fetchall()
                self.send_json({
                    "backgrounds": [
                        {"id": r["id"], "url": "/api/backgrounds/" + r["id"], "mime": r["mime"],
                         "size": r["size"], "createdAt": r["created_at"],
                         "active": me and me["background"] == "upload:" + r["id"]}
                        for r in rows
                    ],
                    "max": 8,
                })
                return
            if path.startswith("/api/backgrounds/"):
                bid = path.rsplit("/", 1)[-1]
                row = conn.execute("SELECT * FROM profile_backgrounds WHERE id=?", (bid,)).fetchone()
                if not row:
                    self.send_json({"error": "background not found"}, 404)
                    return
                owner = conn.execute(
                    "SELECT background FROM users WHERE steamid64=?", (row["steamid64"],)
                ).fetchone()
                active = bool(owner and owner["background"] == "upload:" + row["id"])
                if not active and not (sid and (row["steamid64"] == sid or has_full_access(sid))):
                    self.send_json({"error": "background not found"}, 404)
                    return
                fp = BG_DIR / row["filename"]
                if not fp.is_file():
                    self.send_json({"error": "file unavailable"}, 404)
                    return
                cache = "public, max-age=86400" if active else "private, no-store"
                self.send_bytes(fp.read_bytes(), 200, row["mime"], {"Cache-Control": cache})
                return
            if path.startswith("/api/avatar/"):
                target = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                if not re.fullmatch(r"\d{17}", target):
                    self.send_json({"error": "avatar not found"}, 404)
                    return
                for ext in (".jpg", ".png", ".webp"):
                    fp = AVATAR_DIR / (target + ext)
                    if fp.is_file():
                        ctype = mimetypes.guess_type(fp.name)[0] or "image/jpeg"
                        self.send_bytes(fp.read_bytes(), 200, ctype, {"Cache-Control": "public, max-age=60"})
                        return
                self.send_json({"error": "avatar not found"}, 404)
                return
            if path.startswith("/api/attachments/"):
                aid = path.rsplit("/", 1)[-1]
                row = conn.execute("SELECT * FROM ticket_attachments WHERE id=?", (aid,)).fetchone()
                if not row:
                    self.send_json({"error": "attachment not found"}, 404)
                    return
                if row["steamid64"] != sid and not has_full_access(sid or ""):
                    self.send_json({"error": "not allowed"}, 403)
                    return
                fp = ATTACH_DIR / row["filename"]
                if not fp.is_file():
                    self.send_json({"error": "file unavailable"}, 404)
                    return
                self.send_bytes(fp.read_bytes(), 200, row["mime"])
                return
            if path == "/api/matches":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                rows = conn.execute(
                    "SELECT id, region, mode, map, state, created_at, ended_at "
                    "FROM matches ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
                self.send_json({"matches": [rowdict(r) for r in rows]})
                return
            if path.startswith("/api/matches/"):
                mid = path.rsplit("/", 1)[-1]
                row = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
                if not row:
                    self.send_json({"error": "match not found"}, 404)
                    return
                players = conn.execute(
                    """SELECT mp.*, u.display_name, u.avatar, u.elo, u.frame, u.show_stats
                       FROM match_players mp
                       LEFT JOIN users u ON u.steamid64=mp.steamid64
                       WHERE mp.match_id=?""", (mid,)
                ).fetchall()
                ids = {p["steamid64"] for p in players}
                match = rowdict(row)
                match.pop("pair_key", None)
                match.pop("provider_server_id", None)
                match.pop("provider_match_id", None)
                match["locationLabel"] = locations.label(match.get("location") or "")
                if sid not in ids:
                    match["server_addr"] = ""
                    match["connect_url"] = ""
                # Honor the per-player "show stats publicly" setting even in match details.
                out_players = []
                for p in players:
                    d = rowdict(p)
                    visible = (bool(sid) and sid == d["steamid64"]) or has_full_access(sid or "") or bool(d.get("show_stats", 1))
                    d.pop("show_stats", None)
                    if visible:
                        d["statsHidden"] = False
                    else:
                        d.update({
                            "result": "", "kills": 0, "deaths": 0, "assists": 0, "adr": 0.0,
                            "hs_pct": 0.0, "kast": 0.0, "rating": 0.0,
                            "kast_known": 0, "rating_known": 0, "confirmed": 0,
                            "statsHidden": True,
                        })
                    out_players.append(d)
                self.send_json({
                    "match": match,
                    "players": out_players,
                    "you": sid,
                    "isParticipant": sid in ids,
                    "veto": veto_state(conn, mid, sid),
                })
                return
            if path == "/api/leaderboard":
                region = (q.get("region") or ["NA"])[0].upper()
                if region not in REGIONS:
                    region = "NA"
                # ONE unified leaderboard: solo and duo-queued matches both move the same users.elo.
                if region == "ALL":
                    rows = conn.execute(
                        """SELECT u.steamid64, u.qid, u.display_name, u.avatar, u.elo, u.peak_elo,
                                  u.membership, u.region, u.last_seen_at,
                                  COUNT(m.id) AS matches,
                                  SUM(CASE WHEN m.id IS NOT NULL AND mp.result='W' THEN 1 ELSE 0 END) AS wins
                           FROM users u
                           LEFT JOIN match_players mp ON mp.steamid64=u.steamid64 AND mp.confirmed=1
                           LEFT JOIN matches m ON m.id=mp.match_id AND m.mode IN ('solo','duo') AND m.state='finished'
                           GROUP BY u.steamid64
                           HAVING COUNT(m.id) > 0
                           ORDER BY u.elo DESC, matches DESC, u.created_at ASC, u.steamid64 ASC
                           LIMIT 100"""
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """SELECT u.steamid64, u.qid, u.display_name, u.avatar, u.elo, u.peak_elo,
                                  u.membership, u.region, u.last_seen_at,
                                  COUNT(m.id) AS matches,
                                  SUM(CASE WHEN m.id IS NOT NULL AND mp.result='W' THEN 1 ELSE 0 END) AS wins
                           FROM users u
                           LEFT JOIN match_players mp ON mp.steamid64=u.steamid64 AND mp.confirmed=1
                           LEFT JOIN matches m ON m.id=mp.match_id AND m.mode IN ('solo','duo') AND m.state='finished'
                           WHERE u.region=?
                           GROUP BY u.steamid64
                           HAVING COUNT(m.id) > 0
                           ORDER BY u.elo DESC, matches DESC, u.created_at ASC, u.steamid64 ASC
                           LIMIT 100""",
                        (region,),
                    ).fetchall()
                rewards = rank_rewards()
                # Top 10 overall on the unified ladder hold the reward slots; empty slots stay null.
                holders = top_elo_holders(conn, len(rewards))
                for i, rw in enumerate(rewards):
                    rw["holder"] = holders[i] if i < len(holders) else None
                out = []
                for i, r in enumerate(rows):
                    d = rowdict(r)
                    d["matches"] = d["matches"] or 0
                    d["wins"] = d["wins"] or 0
                    d["winrate"] = round(d["wins"] / d["matches"] * 100, 1) if d["matches"] else 0
                    d["rank"], d["rankColor"] = rank_for(d["elo"])
                    d["rankTier"] = rank_index(d["elo"])
                    d["place"] = i + 1
                    d["qidLabel"] = qid_label(d.get("qid"))
                    d["display_name"] = display_of(d)
                    d["isCreator"] = is_creator(d["steamid64"])
                    d["hasPlus"] = has_plus(conn, d["steamid64"], d["membership"])
                    d["tier"] = tier_for(conn, d["steamid64"], d["membership"])
                    rskin = next((x["skin"] for x in rewards if x["place"] == d["place"]), "")
                    d["reward"] = rskin if (region == "ALL" and d["matches"] > 0 and rskin) else ""
                    out.append(d)
                # Current rank distribution over every real account (index = tier 0..8).
                # Includes signed-in players with no finished matches yet: every account
                # holds an ELO, so the leaderboard's ELO Ranks panel shows live counts.
                rank_counts = [0] * len(rank_ladder())
                for u in conn.execute("SELECT elo FROM users"):
                    tier_i = rank_index(u["elo"])
                    if 0 <= tier_i < len(rank_counts):
                        rank_counts[tier_i] += 1
                self.send_json({"region": region, "mode": "all", "players": out, "rewards": rewards,
                                "rankCounts": rank_counts})
                return
            if path == "/api/players":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                if not rate_ok(sid, "players-directory", 120, 60):
                    self.send_json({"error": "Too many player lookups. Try again shortly."}, 429)
                    return
                rows = conn.execute(
                    "SELECT steamid64, vanity FROM users WHERE steamid64 GLOB ?",
                    (STEAM_ID_GLOB,),
                ).fetchall()
                players = []
                for r in rows:
                    ag = agent_of(conn, r["steamid64"])
                    if not ag:
                        continue
                    ag["vanity"] = r["vanity"] or ""
                    players.append(ag)
                players.sort(key=lambda p: ((p.get("display_name") or "").lower(), p["steamid64"]))
                self.send_json({"players": players, "count": len(players)})
                return
            if path.startswith("/api/profile/"):
                if not rate_ok("ip:" + self.client_ip(), "profile-lookup", 120, 600):
                    self.send_json({"error": "Too many lookups. Try again later."}, 429)
                    return
                ident = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                target = resolve_user(conn, ident)
                if not target:
                    self.send_json({"error": "profile not found"}, 404)
                    return
                profile = user_public(conn, target)
                profile["vouchCode"] = vouch_code_for(conn, target)
                # Hidden stats are enforced server-side, not just hidden in the UI.
                can_see_stats = bool(
                    sid == target or has_full_access(sid or "") or profile.get("show_stats")
                )
                if can_see_stats:
                    profile["stats"] = player_stats(conn, target, "all")
                    profile["duoPartners"] = duo_partnerships(conn, target)
                    profile["eloHistory"] = [
                        rowdict(r) for r in conn.execute(
                            "SELECT elo, recorded_at, match_id FROM elo_history WHERE steamid64=? ORDER BY recorded_at DESC LIMIT 60",
                            (target,),
                        )
                    ]
                else:
                    profile["stats"] = None
                    profile["duoPartners"] = []
                    profile["eloHistory"] = []
                profile["cosmetics"] = [
                    rowdict(r) for r in conn.execute(
                        """SELECT c.id, c.name, c.kind, c.description, uc.acquired_at, uc.source
                           FROM user_cosmetics uc JOIN cosmetics c ON c.id=uc.cosmetic_id
                           WHERE uc.steamid64=? ORDER BY c.sort_order""",
                        (target,),
                    )
                ]
                if sid:
                    a, b = pair(sid, target)
                    fr = conn.execute("SELECT status, requested_by FROM friends WHERE a=? AND b=?", (a, b)).fetchone()
                    profile["friendStatus"] = fr["status"] if fr else ""
                    profile["friendRequestedByMe"] = bool(
                        fr and fr["status"] == "pending" and fr["requested_by"] == sid
                    )
                else:
                    profile["friendStatus"] = ""
                    profile["friendRequestedByMe"] = False
                all_badges = compute_badges(conn, target, profile)
                profile["badges"] = [b for b in all_badges if b["earned"]]
                profile["badgeCatalog"] = all_badges
                profile["friendsList"] = friends_of(conn, target)
                profile["isOwn"] = sid == target
                profile["isOfficial"] = is_official_account(target)
                profile["blocked"] = bool(
                    sid and sid != target and conn.execute(
                        "SELECT 1 FROM player_blocks WHERE blocker=? AND blocked=?", (sid, target)
                    ).fetchone()
                )
                profile["muted"] = bool(
                    sid and sid != target and conn.execute(
                        "SELECT 1 FROM voice_mutes WHERE muter=? AND muted=?", (sid, target)
                    ).fetchone()
                )
                profile["canRate"] = bool(
                    sid and sid != target and not blocked_between(conn, sid, target)
                    and has_shared_match(conn, sid, target)
                )
                if profile.get("blocked"):
                    profile["friendStatus"] = ""
                    profile["friendRequestedByMe"] = False
                profile["reputation"] = reputation_summary(conn, target)
                mine = conn.execute(
                    "SELECT stars, tags FROM reputation WHERE rater=? AND target=?", (sid, target)
                ).fetchone() if sid else None
                profile["myReputation"] = (
                    {"stars": mine["stars"], "tags": json.loads(mine["tags"] or "[]")} if mine else None
                )
                self.send_json({"profile": profile})
                return
            if path.startswith("/api/player/"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                if not rate_ok(sid, "player-lookup", 120, 60):
                    self.send_json({"error": "Too many player lookups. Try again shortly."}, 429)
                    return
                ident = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                target = resolve_user(conn, ident)
                if not target:
                    self.send_json({"error": "player not found"}, 404)
                    return
                vrow = conn.execute("SELECT vanity FROM users WHERE steamid64=?", (target,)).fetchone()
                ag = agent_of(conn, target)
                ag["vanity"] = (vrow["vanity"] or "") if vrow else ""
                is_self = target == sid
                blocked = bool(not is_self and conn.execute(
                    "SELECT 1 FROM player_blocks WHERE blocker=? AND blocked=?", (sid, target)
                ).fetchone())
                muted = bool(not is_self and conn.execute(
                    "SELECT 1 FROM voice_mutes WHERE muter=? AND muted=?", (sid, target)
                ).fetchone())
                can_rate = bool(
                    not is_self and not blocked_between(conn, sid, target)
                    and has_shared_match(conn, sid, target)
                )
                friend_status, friend_requested_by_me = "", False
                if not is_self:
                    a, b = pair(sid, target)
                    fr = conn.execute(
                        "SELECT status, requested_by FROM friends WHERE a=? AND b=?", (a, b)
                    ).fetchone()
                    if fr and fr["status"] in ("accepted", "pending"):
                        friend_status = fr["status"]
                        friend_requested_by_me = bool(
                            fr["status"] == "pending" and fr["requested_by"] == sid
                        )
                self.send_json({
                    "player": ag, "isSelf": is_self, "blocked": blocked,
                    "muted": muted, "canRate": can_rate,
                    "friendStatus": friend_status,
                    "friendRequestedByMe": friend_requested_by_me,
                })
                return
            if path == "/api/cosmetics":
                rows = conn.execute(
                    "SELECT * FROM cosmetics WHERE active=1 ORDER BY sort_order"
                ).fetchall()
                owned = owned_cosmetic_ids(conn, sid or "")
                self.send_json({
                    "cosmetics": [rowdict(r) for r in rows],
                    "owned": owned,
                    "signedIn": bool(sid),
                    # Never hand purchase links to signed-out visitors, and hide them until a
                    # Stripe webhook signing secret is present so nobody can pay without fulfillment.
                    "paymentLink": CFG.get("STRIPE_PAYMENT_LINK_COSMETICS", "") if (sid and stripe_webhooks_ready()) else "",
                    "links": cosmetic_links() if (sid and stripe_webhooks_ready()) else {},
                    "prices": cosmetic_prices() if sid else {},
                    "checkoutEnabled": bool(CFG.get("STRIPE_SECRET_KEY") and stripe_webhooks_ready()),
                })
                return
            if path.startswith("/api/rip/image/"):
                if not rate_ok("ip:" + self.client_ip(), "rip-image", 120, 600):
                    self.send_json({"error": "Too many .rip image requests. Try again later."}, 429)
                    return
                ident = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                target = resolve_user(conn, ident)
                if not target:
                    self.send_json({"error": "player not found"}, 404)
                    return
                if target != sid and not has_full_access(sid or ""):
                    pref = conn.execute("SELECT show_rip FROM users WHERE steamid64=?", (target,)).fetchone()
                    if pref and not pref["show_rip"]:
                        self.send_json({"error": "This player keeps .rip intel private."}, 404)
                        return
                self.rip_og_image(conn, target)
                return
            if path.startswith("/api/rip/"):
                if not rate_ok("ip:" + self.client_ip(), "rip-lookup", 60, 600):
                    self.send_json({"error": "Too many .rip lookups. Try again later."}, 429)
                    return
                ident = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                target = resolve_user(conn, ident)
                if not target:
                    self.send_json({"error": "player not found"}, 404)
                    return
                if target != sid and not has_full_access(sid or ""):
                    pref = conn.execute("SELECT show_rip FROM users WHERE steamid64=?", (target,)).fetchone()
                    if pref and not pref["show_rip"]:
                        self.send_json({"sources": {}, "note": "This player keeps .rip intel private."})
                        return
                self.rip_lookup(conn, target)
                return
            if path.startswith("/api/steamimg/"):
                self.steam_item_image(path.rsplit("/", 1)[-1])
                return
            if path.startswith("/api/inventory/"):
                if not rate_ok("ip:" + self.client_ip(), "inventory-lookup", 60, 600):
                    self.send_json({"error": "Too many inventory lookups. Try again later."}, 429)
                    return
                ident = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                target = resolve_user(conn, ident)
                if not target:
                    self.send_json({"error": "player not found"}, 404)
                    return
                self.send_json(self.steam_inventory(conn, target))
                return
            if path.startswith("/api/reputation/"):
                ident = urllib.parse.unquote(path.rsplit("/", 1)[-1])
                target = resolve_user(conn, ident)
                if not target:
                    self.send_json({"error": "player not found"}, 404)
                    return
                data = reputation_summary(conn, target)
                data["target"] = agent_of(conn, target)
                data["tags"] = list(REP_TAGS)
                mine = conn.execute(
                    "SELECT stars, tags FROM reputation WHERE rater=? AND target=?", (sid, target)
                ).fetchone() if sid else None
                data["mine"] = (
                    {"stars": mine["stars"], "tags": json.loads(mine["tags"] or "[]")} if mine else None
                )
                self.send_json(data)
                return
            if path == "/api/tickets":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                staff_view = has_full_access(sid)
                if staff_view:
                    # Creator and staff can review all tickets and their attachments.
                    rows = conn.execute(
                        "SELECT * FROM tickets ORDER BY COALESCE(NULLIF(updated_at,0), created_at) DESC LIMIT 100"
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM tickets WHERE steamid64=? ORDER BY COALESCE(NULLIF(updated_at,0), created_at) DESC LIMIT 50",
                        (sid,),
                    ).fetchall()
                out = []
                for r in rows:
                    d = rowdict(r)
                    d.setdefault("priority", "normal")
                    if not d.get("updated_at"):
                        d["updated_at"] = d.get("created_at", 0)
                    d["attachments"] = [
                        {"id": a["id"], "mime": a["mime"]}
                        for a in conn.execute(
                            "SELECT id, mime FROM ticket_attachments WHERE ticket_id=?", (d["id"],)
                        )
                    ]
                    d["replies"] = ticket_replies_for(conn, d["id"], include_internal=staff_view)
                    out.append(d)
                self.send_json({"tickets": out})
                return
            if path == "/api/forum":
                rows = conn.execute(
                    """SELECT t.*, u.display_name, u.qid, u.avatar, u.elo,
                              (SELECT COUNT(*) FROM forum_posts p WHERE p.thread_id=t.id) AS replies,
                              (SELECT MAX(p.created_at) FROM forum_posts p WHERE p.thread_id=t.id) AS last_post_at
                       FROM forum_threads t JOIN users u ON u.steamid64=t.steamid64
                       ORDER BY t.pinned DESC, COALESCE(last_post_at, t.created_at) DESC LIMIT 100"""
                ).fetchall()
                out = []
                for r in rows:
                    d = rowdict(r)
                    d["author"] = {
                        "steamid64": d["steamid64"],
                        "display_name": display_of(d),
                        "qidLabel": qid_label(d.get("qid")),
                        "avatar": d.get("avatar", ""),
                        "isCreator": is_creator(d["steamid64"]),
                    }
                    out.append(d)
                self.send_json({"threads": out, "categories": FORUM_CATEGORIES})
                return
            if path.startswith("/api/forum/"):
                rest = path[len("/api/forum/"):]
                if rest.endswith("/posts"):
                    tid = rest[:-len("/posts")]
                    thread = conn.execute("SELECT * FROM forum_threads WHERE id=?", (tid,)).fetchone()
                    if not thread:
                        self.send_json({"error": "thread not found"}, 404)
                        return
                    rows = conn.execute(
                        """SELECT p.*, u.display_name, u.qid, u.avatar, u.elo
                           FROM forum_posts p JOIN users u ON u.steamid64=p.steamid64
                           WHERE p.thread_id=? ORDER BY p.created_at ASC LIMIT 300""",
                        (tid,),
                    ).fetchall()
                    posts = []
                    for r in rows:
                        d = rowdict(r)
                        d["author"] = {
                            "steamid64": d["steamid64"],
                            "display_name": display_of(d),
                            "qidLabel": qid_label(d.get("qid")),
                            "avatar": d.get("avatar", ""),
                            "isCreator": is_creator(d["steamid64"]),
                        }
                        posts.append(d)
                    self.send_json({"posts": posts})
                    return
                tid = rest
                row = conn.execute(
                    """SELECT t.*, u.display_name, u.qid, u.avatar, u.elo
                       FROM forum_threads t JOIN users u ON u.steamid64=t.steamid64 WHERE t.id=?""",
                    (tid,),
                ).fetchone()
                if not row:
                    self.send_json({"error": "thread not found"}, 404)
                    return
                d = rowdict(row)
                d["author"] = {
                    "steamid64": d["steamid64"],
                    "display_name": display_of(d),
                    "qidLabel": qid_label(d.get("qid")),
                    "avatar": d.get("avatar", ""),
                    "isCreator": is_creator(d["steamid64"]),
                }
                self.send_json({"thread": d})
                return
            self.send_json({"error": "not found"}, 404)

    def steam_inventory(self, conn, steamid: str) -> dict:
        """Public CS2 inventory for a SteamID64 (appid 730, context 2), cached 10 min."""
        link = "https://steamcommunity.com/profiles/" + steamid + "/inventory/#730_2"
        cache_key = "inv:" + steamid
        cached = conn.execute(
            "SELECT payload_json, fetched_at FROM rip_cache WHERE steamid64=?", (cache_key,)
        ).fetchone()
        if cached and cached["fetched_at"] > now() - 600:
            try:
                return json.loads(cached["payload_json"])
            except Exception:
                pass
        payload = {"ok": False, "items": [], "count": 0, "link": link,
                   "note": "Steam inventory could not be read right now."}
        try:
            url = ("https://steamcommunity.com/inventory/" + steamid +
                   "/730/2?l=english&count=200")
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (Queued/1.0)", "Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read(4 * 1024 * 1024).decode("utf-8", "ignore"))
        except Exception:
            return payload | {"note": "Steam did not return the inventory (private, empty, or rate-limited)."}
        assets = data.get("assets") or []
        descs = {(d.get("classid"), d.get("instanceid")): d for d in (data.get("descriptions") or [])}
        agg: dict[str, dict] = {}
        for a in assets:
            d = descs.get((a.get("classid"), a.get("instanceid")))
            if not d:
                continue
            name = d.get("market_name") or d.get("name") or "Item"
            icon = d.get("icon_url") or ""
            key = name + "|" + icon
            row = agg.setdefault(key, {
                "name": name, "icon": icon, "count": 0, "type": d.get("type", ""),
                "nameColor": "#" + (d.get("name_color") or "b6c4d6"),
            })
            row["count"] += 1
        items = sorted(agg.values(), key=lambda x: x["name"].lower())[:150]
        payload = {
            "ok": bool(items),
            "items": items,
            "count": len(assets),
            "link": link,
            "fetched": now(),
            "note": "" if items else "Steam inventory is private or empty.",
        }
        conn.execute(
            """INSERT INTO rip_cache (steamid64, payload_json, fetched_at) VALUES (?,?,?)
               ON CONFLICT(steamid64) DO UPDATE SET
                 payload_json=excluded.payload_json, fetched_at=excluded.fetched_at""",
            (cache_key, json.dumps(payload), now()),
        )
        conn.commit()
        return payload

    def steam_item_image(self, icon: str):
        """Same-origin, disk-cached proxy for public Steam inventory icons."""
        if not re.fullmatch(r"[A-Za-z0-9_\-]{10,220}", icon or ""):
            self.send_json({"error": "bad icon"}, 400)
            return
        for ext, mime in ((".png", "image/png"), (".jpg", "image/jpeg"), (".webp", "image/webp")):
            cached = STEAM_IMG_DIR / (icon + ext)
            if cached.is_file():
                self.send_bytes(cached.read_bytes(), 200, mime,
                                {"Cache-Control": "public, max-age=2592000"})
                return
        url = "https://community.steamstatic.com/economy/image/" + icon + "/128fx96f"
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (Queued/1.0)", "Accept": "image/*"}
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0]
                raw = resp.read(2 * 1024 * 1024)
        except Exception:
            self.send_json({"error": "image unavailable"}, 502)
            return
        if not ctype.startswith("image/") or len(raw) < 16:
            self.send_json({"error": "image unavailable"}, 502)
            return
        ext = ".png" if "png" in ctype else ".jpg" if "jpeg" in ctype or "jpg" in ctype else ".webp"
        prune_dir(STEAM_IMG_DIR, 250, 120 * 1024 * 1024)
        fp = STEAM_IMG_DIR / (icon + ext)
        fp.write_bytes(raw)
        self.send_bytes(raw, 200, ctype, {"Cache-Control": "public, max-age=2592000"})

    def rip_og_image(self, conn, steamid64: str):
        """Proxy the public .rip OG preview image (csst.at blocks browser hotlinks)."""
        cache_dir = DATA / "rip_og"
        cache_path = cache_dir / (steamid64 + ".img")
        if cache_path.exists() and time.time() - cache_path.stat().st_mtime < 3600:
            raw = cache_path.read_bytes()
            ctype = "image/png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else ("image/jpeg" if raw[:2] == b"\xff\xd8" else "image/webp")
            self.send_bytes(raw, 200, ctype, {"Cache-Control": "public, max-age=1800"})
            return
        data = self.rip_public(conn, steamid64)
        src = str(((data.get("sources") or {}).get("csst.at") or {}).get("image") or "").strip()
        parsed = urllib.parse.urlparse(src)
        if parsed.scheme != "https" or parsed.netloc != "csst.at" or not parsed.path.startswith("/og/"):
            self.send_json({"error": "no .rip preview image"}, 404)
            return
        try:
            req = urllib.request.Request(src, headers={
                "User-Agent": "Mozilla/5.0 (Queued/1.0)",
                "Accept": "image/png,image/jpeg,image/webp",
            })
            with urllib.request.urlopen(req, timeout=10) as resp:
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                raw = resp.read(3 * 1024 * 1024 + 1)
        except Exception:
            self.send_json({"error": "preview image unavailable"}, 502)
            return
        if len(raw) > 3 * 1024 * 1024 or ctype not in ("image/png", "image/jpeg", "image/webp"):
            self.send_json({"error": "invalid preview image"}, 502)
            return
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_path.write_bytes(raw)
        except Exception:
            pass
        self.send_bytes(raw, 200, ctype, {"Cache-Control": "public, max-age=1800"})

    def rip_public(self, conn, ident: str) -> dict:
        """Read the public csst.at (.rip) profile page for headline stats.

        No API key needed: only public og: metadata and visible metric labels are
        extracted, cached for an hour. Nothing is invented if the page is down.
        """
        link = "https://csst.at/profile/" + urllib.parse.quote(ident, safe="")
        cache_key = ident + ":public"
        cached = conn.execute(
            "SELECT payload_json, fetched_at FROM rip_cache WHERE steamid64=?", (cache_key,)
        ).fetchone()
        if cached and cached["fetched_at"] > now() - 3600:
            try:
                return json.loads(cached["payload_json"])
            except Exception:
                pass
        payload = {"configured": False, "link": link, "sources": {},
                   "note": "Live .rip stats could not be read right now; the direct link above works."}
        try:
            req = urllib.request.Request(
                link, headers={"User-Agent": "Mozilla/5.0 (Queued/1.0)", "Accept": "text/html"}
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                src = resp.read(400000).decode("utf-8", "ignore")
        except Exception:
            return payload
        def meta(prop):
            m = re.search(r'<meta (?:property|name)="' + prop + r'" content="([^"]*)"', src)
            return html_lib.unescape(m.group(1)) if m else ""
        text = re.sub(r"<script.*?</script>", " ", src, flags=re.S)
        text = re.sub(r"<style.*?</style>", " ", text, flags=re.S)
        text = html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)))
        metrics = {}
        for label in ("Aim", "Preaim", "TTD", "Accuracy", "KAST", "Win rate",
                      "Counter-strafe", "Avg HE dmg", "Reaction time", "Utility"):
            m = re.search(re.escape(label) + r"\s+([0-9]+(?:\.[0-9]+)?\s*%?)", text)
            if m:
                metrics[label] = m.group(1).strip()
        def tidy(s: str) -> str:
            return s.replace(" — ", " · ").replace(" – ", " · ")
        payload = {
            "configured": False,
            "link": link,
            "sources": {"csst.at": {
                "title": tidy(meta("og:title")),
                "summary": tidy(meta("og:description")),
                "image": meta("og:image"),
                "metrics": metrics,
            }},
            "note": "Headline stats read from the public .rip profile page. An owner csst.at API key adds per-source detail.",
        }
        conn.execute(
            """INSERT INTO rip_cache (steamid64, payload_json, fetched_at) VALUES (?,?,?)
               ON CONFLICT(steamid64) DO UPDATE SET
                 payload_json=excluded.payload_json, fetched_at=excluded.fetched_at""",
            (cache_key, json.dumps(payload), now()),
        )
        conn.commit()
        return payload

    def rip_lookup(self, conn, ident: str):
        key = CFG.get("CSST_API_KEY", "")
        link = "https://csst.at/profile/" + urllib.parse.quote(ident, safe="")
        if not key:
            self.send_json(self.rip_public(conn, ident), 200)
            return
        sources = ("steam", "faceit", "leetify")
        results = {}
        for src in sources:
            url = f"https://api.csst.at/{urllib.parse.quote(ident, safe='')}/{src}"
            req = urllib.request.Request(
                url, headers={"Authorization": "Bearer " + key, "User-Agent": "Queued/1.0"}
            )
            try:
                with urllib.request.urlopen(req, timeout=6) as resp:
                    results[src] = json.loads(resp.read(65536).decode("utf-8"))
            except Exception as exc:
                results[src] = {"unavailable": str(type(exc).__name__)}
        row = conn.execute(
            "SELECT payload_json FROM rip_cache WHERE steamid64=?", (ident,)
        ).fetchone()
        if row and not results:
            results = json.loads(row["payload_json"])
        else:
            conn.execute(
                """INSERT INTO rip_cache (steamid64, payload_json, fetched_at)
                   VALUES (?,?,?)
                   ON CONFLICT(steamid64) DO UPDATE SET
                     payload_json=excluded.payload_json, fetched_at=excluded.fetched_at""",
                (ident, json.dumps(results), now()),
            )
            conn.commit()
        self.send_json({"configured": True, "link": link, "sources": results})

    # ---------- POST ----------
    def do_POST(self):
        if urllib.parse.urlparse(self.path).path == "/api/server/event":
            self.server_event()
            return
        if self.path == "/enter":
            length = self.content_length(4096)
            if length is None:
                self.send_json({"error": "invalid content length"}, 400)
                return
            try:
                body = self.rfile.read(length).decode("utf-8", "ignore") if length else ""
            except Exception:
                body = ""
            self.enter_site(urllib.parse.parse_qs(body))
            return
        if self.path == "/webhook/stripe":
            length = self.content_length(1024 * 1024)
            if length is None:
                self.send_json({"error": "invalid content length"}, 400)
                return
            payload = self.rfile.read(length) if length else b""
            sig = self.headers.get("Stripe-Signature", "")
            if not verify_signature(payload, sig):
                self.send_json({"error": "invalid signature"}, 400)
                return
            try:
                event = json.loads(payload.decode("utf-8"))
            except Exception:
                self.send_json({"error": "bad json"}, 400)
                return
            msg, status = handle_event(event)
            self.send_json({"result": msg}, status)
            return

        if not self.access_ok():
            self.send_json({"error": "not available"}, 403)
            return
        if not self.check_origin():
            self.send_json({"error": "bad origin"}, 403)
            return
        limit = MAX_BODY if self.path in ("/api/tickets", "/api/backgrounds", "/api/avatar") else MAX_JSON_BODY
        with connect() as conn:
            sid, token = self.current_user(conn)
            path = urllib.parse.urlparse(self.path).path
            if path == "/api/auth/logout":
                try:
                    length = int(self.headers.get("Content-Length", "0") or 0)
                    if 0 < length <= MAX_JSON_BODY:
                        self.rfile.read(length)
                except Exception:
                    pass
                if sid:
                    conn.execute("DELETE FROM sessions WHERE steamid64=?", (sid,))
                    conn.commit()
                self.send_json({"ok": True}, 200, {"Set-Cookie": cookie_header("", 0, SECURE_COOKIE)})
                return
            data = self.read_json(limit)
            if data is None:
                self.send_json({"error": "invalid or oversized request"}, 400)
                return

            if path == "/api/beta/rsvp":
                self.beta_rsvp(conn, sid, data)
                return
            if path == "/api/pings":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.save_pings(conn, sid, data)
                return
            if path == "/api/lobby":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.lobby_create(conn, sid, data, token)
                return
            if path.startswith("/api/lobby/"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.lobby_action(conn, sid, path.rsplit("/", 1)[-1], data)
                return
            if path == "/api/profile":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.profile_update(conn, sid, data)
                return
            if path == "/api/player/block":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.player_block(conn, sid, data)
                return
            if path == "/api/avatar":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.upload_avatar(conn, sid, data)
                return
            if path == "/api/avatar/reset":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.reset_avatar(conn, sid, data)
                return
            if path == "/api/friends":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.friend_action(conn, sid, data)
                return
            if path == "/api/messages":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.send_message(conn, sid, data)
                return
            if path == "/api/messages/read":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.mark_messages_read(conn, sid, data)
                return
            if path == "/api/cosmetics/equip":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                cid = str(data.get("id", ""))
                cos = conn.execute("SELECT kind, tier FROM cosmetics WHERE id=? AND active=1", (cid,)).fetchone()
                if not cos or not owns_cosmetic(conn, sid, cid):
                    self.send_json({"error": "cosmetic not owned"}, 403)
                    return
                if cos["tier"] == "creator" and not is_creator(sid):
                    self.send_json({"error": "creator-only cosmetic"}, 403)
                    return
                conn.execute(
                    "UPDATE users SET " + cos["kind"] + "=? WHERE steamid64=?",
                    (cid, sid),
                )
                conn.commit()
                self.send_json({"ok": True, "equipped": cid})
                return
            if path.startswith("/api/matches/") and path.endswith("/accept"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                mid = path.split("/")[3]
                import matchmaker
                msg, status = matchmaker.accept_match(conn, mid, sid)
                self.send_json({"result": msg}, status)
                return
            if path.startswith("/api/matches/") and path.endswith("/decline"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                mid = path.split("/")[3]
                import matchmaker
                msg, status = matchmaker.decline_match(conn, mid, sid)
                self.send_json({"result": msg}, status)
                return
            if path.startswith("/api/matches/") and path.endswith("/veto"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                mid = path.split("/")[3]
                self.match_veto_action(conn, sid, mid, data)
                return
            if path.startswith("/api/matches/") and path.endswith("/report"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                mid = path.split("/")[3]
                self.match_report(conn, sid, mid, data)
                return
            if path == "/api/voice/session":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                if not rate_ok(sid, "voice-session", 60, 60):
                    self.send_json({"error": "Too many voice sessions"}, 429)
                    return
                self.send_json({"session": new_voice_session(conn, sid)})
                return
            if path == "/api/voice/settings":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.save_voice_settings(conn, sid, data)
                return
            if path == "/api/voice/mute":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.save_voice_mute(conn, sid, data)
                return
            if path == "/api/voice/signal":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.voice_signal(conn, sid, data)
                return
            if path == "/api/referral":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.redeem_referral(conn, sid, data)
                return
            if path == "/api/checkout/plus":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.create_plus_checkout(sid)
                return
            if path == "/api/checkout/cosmetic":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.create_cosmetic_checkout(conn, sid, data)
                return
            if path == "/api/backgrounds":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.upload_background(conn, sid, data)
                return
            if path == "/api/reputation":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.rate_player(conn, sid, data)
                return
            if path == "/api/tickets":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.create_ticket(conn, sid, data)
                return
            if path.startswith("/api/tickets/") and path.endswith("/reply"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.ticket_reply(conn, sid, path[len("/api/tickets/"):-len("/reply")], data)
                return
            if path.startswith("/api/tickets/") and path.endswith("/status"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.ticket_status(conn, sid, path[len("/api/tickets/"):-len("/status")], data)
                return
            if path == "/api/forum":
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.create_thread(conn, sid, data)
                return
            if path.startswith("/api/forum/") and path.endswith("/reply"):
                if not sid:
                    self.send_json({"error": "sign in with Steam first"}, 401)
                    return
                self.reply_thread(conn, sid, path[len("/api/forum/"):-len("/reply")], data)
                return
            self.send_json({"error": "not found"}, 404)

    def discord_login(self, sid):
        if not sid:
            self.send_redirect("/signin?next=/upgrade")
            return
        cid = CFG.get("DISCORD_CLIENT_ID", "")
        secret = CFG.get("DISCORD_CLIENT_SECRET", "")
        if not cid or not secret:
            self.send_redirect("/account?discord=unconfigured")
            return
        state = secrets.token_urlsafe(18)
        redirect_uri = CFG.get("DISCORD_REDIRECT_URI") or (BASE + "/api/auth/discord/callback")
        params = urllib.parse.urlencode({
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "identify",
            "state": state,
        })
        self.send_redirect("https://discord.com/oauth2/authorize?" + params, {
            "Set-Cookie": named_cookie("q_discord_state", state, 600, SECURE_COOKIE)
        })

    def discord_callback(self, conn, sid, q):
        if not sid:
            self.send_redirect("/signin?next=/upgrade")
            return
        code = (q.get("code") or [""])[0]
        state = (q.get("state") or [""])[0]
        cookie = self.headers.get("Cookie", "")
        m = re.search(r"(?:^|;\s*)q_discord_state=([A-Za-z0-9_\-]+)", cookie)
        clear = {"Set-Cookie": named_cookie("q_discord_state", "", 0, SECURE_COOKIE)}
        if not code or not state or not m or state != m.group(1):
            self.send_redirect("/account?discord=error", clear)
            return
        cid = CFG.get("DISCORD_CLIENT_ID", "")
        secret = CFG.get("DISCORD_CLIENT_SECRET", "")
        redirect_uri = CFG.get("DISCORD_REDIRECT_URI") or (BASE + "/api/auth/discord/callback")
        try:
            form = urllib.parse.urlencode({
                "client_id": cid,
                "client_secret": secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://discord.com/api/oauth2/token", data=form,
                headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Queued/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                tok = json.loads(resp.read(65536).decode("utf-8"))
            access = str(tok.get("access_token", ""))
            req2 = urllib.request.Request(
                "https://discord.com/api/users/@me",
                headers={"Authorization": "Bearer " + access, "User-Agent": "Queued/1.0"},
            )
            with urllib.request.urlopen(req2, timeout=12) as resp:
                du = json.loads(resp.read(65536).decode("utf-8"))
        except Exception:
            self.send_redirect("/account?discord=error", clear)
            return
        did = str(du.get("id", ""))
        dname = str(du.get("global_name") or du.get("username") or "")[:64]
        if not did:
            self.send_redirect("/account?discord=error", clear)
            return
        try:
            conn.execute(
                "UPDATE users SET discord_id=?, discord_name=?, discord_linked_at=? WHERE steamid64=?",
                (did, dname, now(), sid),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            self.send_redirect("/account?discord=taken", clear)
            return
        self.send_redirect("/account?discord=linked", clear)

    def steam_callback(self, q: dict):
        qflat = {k: v[0] for k, v in q.items()}
        steamid = verify_openid(qflat, BASE)
        if not steamid:
            self.send_redirect("/signin?error=steam")
            return
        profile = fetch_steam_profile(steamid)
        token = new_session()
        expires = now() + int(CFG.get("SESSION_DAYS", "14")) * 86400
        next_path = safe_local_path(qflat.get("next", "/lobby"), "/lobby")
        inv_code = (urllib.parse.parse_qs(urllib.parse.urlparse(next_path).query).get("inv") or [""])[0]
        with connect() as conn:
            nonce = qflat.get("openid.response_nonce", "")
            if nonce:
                conn.execute("DELETE FROM openid_nonces WHERE created_at < ?", (now() - 900,))
                cur = conn.execute(
                    "INSERT OR IGNORE INTO openid_nonces (nonce, created_at) VALUES (?,?)",
                    (nonce, now()),
                )
                conn.commit()
                if cur.rowcount == 0:
                    self.send_redirect("/signin?error=steam")
                    return
            row = conn.execute("SELECT * FROM users WHERE steamid64=?", (steamid,)).fetchone()
            if not row:
                # Sign-in is open. An eligible access code is optional here and
                # can be redeemed later on the Play page to unlock queueing.
                inviter = resolve_invite_code(conn, inv_code) if inv_code else None
                if inviter == steamid:
                    inviter = None
                qid = conn.execute("SELECT COALESCE(MAX(qid), 0) + 1 FROM users").fetchone()[0]
                code = secrets.token_hex(4).upper()
                while conn.execute("SELECT 1 FROM users WHERE invite_code=?", (code,)).fetchone():
                    code = secrets.token_hex(4).upper()
                conn.execute(
                    """INSERT INTO users (steamid64, qid, invite_code, invited_by, display_name,
                                          avatar, country, steam_profile_url, elo, peak_elo, badge, created_at, last_seen_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        steamid,
                        qid,
                        code,
                        inviter,
                        str(profile.get("display_name") or "Player")[:64],
                        str(profile.get("avatar") or "")[:300],
                        str(profile.get("country") or "")[:8],
                        str(profile.get("steam_profile_url") or "")[:300],
                        ELO_START,
                        ELO_START,
                        "badge-first",
                        now(),
                        now(),
                    ),
                )
            else:
                sets = ["last_seen_at=?"]
                vals = [now()]
                if not row["custom_name"] and profile.get("display_name"):
                    sets.append("display_name=?")
                    vals.append(str(profile["display_name"])[:64])
                if not row["custom_avatar"] and profile.get("avatar"):
                    sets.append("avatar=?")
                    vals.append(str(profile["avatar"])[:300])
                if profile.get("country"):
                    sets.append("country=?")
                    vals.append(str(profile["country"])[:8])
                if profile.get("steam_profile_url"):
                    sets.append("steam_profile_url=?")
                    vals.append(str(profile["steam_profile_url"])[:300])
                if not row["qid"]:
                    qid = conn.execute("SELECT COALESCE(MAX(qid), 0) + 1 FROM users").fetchone()[0]
                    sets.append("qid=?")
                    vals.append(qid)
                if not row["invite_code"]:
                    code = secrets.token_hex(4).upper()
                    while conn.execute("SELECT 1 FROM users WHERE invite_code=?", (code,)).fetchone():
                        code = secrets.token_hex(4).upper()
                    sets.append("invite_code=?")
                    vals.append(code)
                conn.execute(
                    "UPDATE users SET " + ", ".join(sets) + " WHERE steamid64=?",
                    (*vals, steamid),
                )
            conn.execute(
                "INSERT INTO sessions (token_hash, steamid64, created_at, expires_at) VALUES (?,?,?,?)",
                (hash_token(token), steamid, now(), expires),
            )
            conn.commit()
        if not profile.get("display_name") or not profile.get("avatar"):
            # Steam XML occasionally times out during the sign-in callback; heal it in the background.
            threading.Thread(target=refresh_steam_user, args=(steamid, 3), daemon=True).start()
        self.send_redirect(next_path, {
            "Set-Cookie": cookie_header(token, expires - now(), SECURE_COOKIE)
        })

    # ---------- actions ----------
    def save_pings(self, conn, sid, data):
        """Store real browser-measured WebSocket ping medians to DatHost locations."""
        if not rate_ok(sid, "pings", 60, 600):
            self.send_json({"error": "Too many ping tests. Try again later."}, 429)
            return
        region = str(data.get("region", "")).upper()
        if region not in PLAY_REGIONS:
            self.send_json({"error": "invalid region"}, 400)
            return
        rows = data.get("pings")
        if not isinstance(rows, list):
            self.send_json({"error": "pings must be a list"}, 400)
            return
        valid = {x["id"] for x in locations.for_region(region)}
        clean: dict[str, int] = {}
        for item in rows[:80]:
            if not isinstance(item, dict):
                continue
            loc = str(item.get("location") or item.get("id") or "").strip()
            try:
                ms = int(round(float(item.get("pingMs", item.get("ping_ms", 0)))))
            except (TypeError, ValueError):
                continue
            if loc in valid and 1 <= ms <= 2000:
                clean[loc] = ms
        if not clean:
            self.send_json({"error": "no valid ping measurements"}, 400)
            return
        t = now()
        conn.execute("DELETE FROM user_pings WHERE steamid64=? AND region=?", (sid, region))
        for loc, ms in clean.items():
            conn.execute(
                "INSERT OR REPLACE INTO user_pings (steamid64,region,location,ping_ms,updated_at) VALUES (?,?,?,?,?)",
                (sid, region, loc, ms, t),
            )
        conn.commit()
        self.send_json({"ok": True, "region": region, "count": len(clean), "updatedAt": t})

    def lobby_create(self, conn, sid, data, token=None):
        u = user_public(conn, sid)
        if not u or not u.get("canMatchmake"):
            self.send_json({
                "error": "Enter an access code from a verified player to unlock queueing",
                "accessRequired": True,
            }, 403)
            return
        region = str(data.get("region", u.get("region", "NA"))).upper()
        mode = str(data.get("mode", "solo")).lower()
        if region not in PLAY_REGIONS or mode not in MODES:
            self.send_json({"error": "invalid region or mode"}, 400)
            return
        # A lobby always starts solo; it becomes a duo lobby when an accepted friend
        # joins the host's friend slot (mode='duo', guest=<steamid64>).
        mode = "solo"
        live = live_match_for(conn, sid)
        if live:
            self.send_json({
                "error": "You are already in a live match",
                "inMatch": True, "matchId": live["id"],
            }, 409)
            return
        # Stale formed lobbies from finished/cancelled matches are discarded; live matches are kept.
        conn.execute(
            """DELETE FROM lobbies WHERE (host=? OR guest=?) AND state='found'
               AND (match_id IS NULL OR match_id='' OR match_id IN (
                    SELECT id FROM matches WHERE state NOT IN ('accepting','scheduled','veto','active')))""",
            (sid, sid),
        )
        conn.execute(
            "DELETE FROM lobbies WHERE (host=? OR guest=?) AND state IN ('waiting','finding','ready')",
            (sid, sid),
        )
        prefs = [m for m in data.get("mapPrefs", []) if m in MAP_POOL][:5]
        lid = secrets.token_hex(8)
        code = secrets.token_hex(3).upper()  # internal DB identifier only; never exposed to clients
        # Creating a lobby never queues the player; the gated "ready" action starts
        # the search and activates vouch eligibility.
        conn.execute(
            """INSERT INTO lobbies (id, code, region, mode, host, state, map_prefs,
                                    host_ready, created_at, updated_at)
               VALUES (?,?,?,?,?,'waiting',?,0,?,?)""",
            (lid, code, region, mode, sid, json.dumps(prefs), now(), now()),
        )
        conn.execute("UPDATE users SET region=? WHERE steamid64=?", (region, sid))
        conn.commit()
        self.send_json({"ok": True, "id": lid})

    def lobby_action(self, conn, sid, lid, data):
        action = str(data.get("action", ""))
        row = conn.execute("SELECT * FROM lobbies WHERE id=?", (lid,)).fetchone()
        if not row:
            self.send_json({"error": "lobby not found"}, 404)
            return
        lob = rowdict(row)
        is_host = lob["host"] == sid
        is_guest = lob["guest"] == sid
        st = now()

        if action == "invite":
            if not is_host:
                self.send_json({"error": "only the host can invite a friend"}, 403)
                return
            if lob["state"] not in ("waiting", "ready"):
                self.send_json({"error": "this lobby is already in a match"}, 409)
                return
            if not has_queue_access(conn, sid):
                self.send_json({
                    "error": "Enter an access code from a verified player to unlock queueing",
                    "accessRequired": True,
                }, 403)
                return
            u = user_public(conn, sid)
            if not u or not u["hasPlus"]:
                self.send_json({"error": "Inviting a friend requires Queued Plus", "upgrade": True}, 403)
                return
            if lob["guest"]:
                self.send_json({"error": "your friend slot is already filled"}, 409)
                return
            friend = resolve_user(conn, str(data.get("to", "")))
            if not friend or friend == sid:
                self.send_json({"error": "friend not found"}, 404)
                return
            if blocked_between(conn, sid, friend):
                self.send_json({"error": "this player is blocked"}, 403)
                return
            a, b = pair(sid, friend)
            fr = conn.execute("SELECT status FROM friends WHERE a=? AND b=?", (a, b)).fetchone()
            if not fr or fr["status"] != "accepted":
                self.send_json({"error": "you can only invite an accepted friend"}, 403)
                return
            dup = conn.execute(
                "SELECT 1 FROM lobby_invites WHERE lobby_id=? AND to_sid=? AND status='pending'",
                (lob["id"], friend),
            ).fetchone()
            if dup:
                self.send_json({"error": "invite already sent"}, 409)
                return
            iid = secrets.token_hex(8)
            conn.execute(
                "INSERT INTO lobby_invites (id, lobby_id, from_sid, to_sid, status, created_at) "
                "VALUES (?,?,?,?,'pending',?)",
                (iid, lob["id"], sid, friend, st),
            )
            conn.commit()
            self.send_json({"ok": True, "inviteId": iid, "to": agent_of(conn, friend)})
            return

        if action in ("accept-invite", "decline-invite"):
            iid = str(data.get("inviteId", ""))
            inv = conn.execute("SELECT * FROM lobby_invites WHERE id=?", (iid,)).fetchone()
            if not inv or inv["to_sid"] != sid or inv["status"] != "pending":
                self.send_json({"error": "invite not found or already handled"}, 404)
                return
            if blocked_between(conn, inv["from_sid"], sid):
                conn.execute("UPDATE lobby_invites SET status='declined', responded_at=? WHERE id=?", (st, iid))
                conn.commit()
                self.send_json({"error": "this player is blocked"}, 403)
                return
            if action == "decline-invite":
                conn.execute("UPDATE lobby_invites SET status='declined', responded_at=? WHERE id=?", (st, iid))
                conn.commit()
                self.send_json({"ok": True})
                return
            lob = conn.execute("SELECT * FROM lobbies WHERE id=?", (inv["lobby_id"],)).fetchone()
            if not lob or lob["state"] not in ("waiting", "ready") or lob["guest"]:
                self.send_json({"error": "lobby is no longer accepting friends"}, 409)
                return
            if blocked_between(conn, lob["host"], sid) or blocked_between(conn, inv["from_sid"], sid):
                self.send_json({"error": "this player is blocked"}, 403)
                return
            if not has_queue_access(conn, sid):
                self.send_json({
                    "error": "Enter an access code from a verified player to unlock queueing",
                    "accessRequired": True,
                }, 403)
                return
            # One active lobby per player: cancel a lobby you host, leave a lobby
            # where you were the guest, and clear other pending invites.
            conn.execute(
                "UPDATE lobbies SET state='cancelled', updated_at=? "
                "WHERE host=? AND id<>? AND state IN ('waiting','ready','finding')",
                (st, sid, lob["id"]),
            )
            conn.execute(
                "UPDATE lobbies SET guest=NULL, guest_ready=0, host_ready=0, state='waiting', mode='solo', updated_at=? "
                "WHERE guest=? AND id<>? AND state IN ('waiting','ready','finding')",
                (st, sid, lob["id"]),
            )
            conn.execute(
                "UPDATE lobby_invites SET status='declined', responded_at=? "
                "WHERE to_sid=? AND status='pending' AND id<>?",
                (st, sid, iid),
            )
            conn.execute("UPDATE lobby_invites SET status='accepted', responded_at=? WHERE id=?", (st, iid))
            conn.execute(
                "UPDATE lobbies SET guest=?, guest_ready=0, state='ready', mode='duo', updated_at=? WHERE id=?",
                (sid, st, lob["id"]),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM lobbies WHERE id=?", (lob["id"],)).fetchone()
            d = rowdict(updated)
            d.pop("code", None)
            d["hostAgent"] = agent_of(conn, d["host"])
            d["guestAgent"] = agent_of(conn, d["guest"]) if d["guest"] else None
            d["mapPrefs"] = json.loads(d.get("map_prefs") or "[]")
            self.send_json({"ok": True, "lobby": d})
            return

        if not is_host and not is_guest:
            self.send_json({"error": "not in this lobby"}, 403)
            return
        if action in ("ready", "start"):
            if lob["state"] == "found":
                self.send_json({
                    "error": "This lobby is already in a live match", "inMatch": True,
                    "matchId": lob["match_id"] or "",
                }, 409)
                return
            if lob["state"] not in ("waiting", "ready", "finding"):
                self.send_json({"error": "this lobby is closed"}, 409)
                return
            live = live_match_for(conn, sid)
            if live:
                self.send_json({
                    "error": "You are already in a live match", "inMatch": True, "matchId": live["id"],
                }, 409)
                return
            u = user_public(conn, sid)
            if not u or not u.get("canMatchmake"):
                self.send_json({
                    "error": "Enter an access code from a verified player to unlock queueing",
                    "accessRequired": True,
                }, 403)
                return
        if action == "ready":
            if lob["state"] == "finding":
                self.send_json({"error": "search already started"}, 409)
                return
            col = "host_ready" if is_host else "guest_ready"
            val = 1 if data.get("ready", True) else 0
            cfg_now = get_settings(conn)
            if val:
                # Queueing is gated only by the owner trigger + live server for the region.
                if cfg_now.get("matchmaking_open", "0") != "1":
                    self.send_json({
                        "error": "Queueing is closed until the owner opens servers.",
                        "serverReady": False, "queueClosed": True,
                    }, 409)
                    return
                if not region_server_ready(conn, lob["region"]):
                    self.send_json({
                        "error": "No game server is online for " + str(lob["region"] or "this region") + " yet.",
                        "serverReady": False,
                    }, 409)
                    return
            conn.execute(f"UPDATE lobbies SET {col}=?, updated_at=? WHERE id=?", (val, st, lob["id"]))
            if val:
                mark_readied(conn, sid)
            host_ready = val if is_host else lob["host_ready"]
            guest_ready = (val if not is_host else lob["guest_ready"]) if lob["guest"] else 0
            # Solo lobby: the host's Queue up starts the search. Duo lobby: both the
            # host and the invited friend must ready up before the pair starts searching.
            all_ready = bool(host_ready) and (not lob["guest"] or bool(guest_ready))
            if (
                all_ready
                and cfg_now.get("matchmaking_open") == "1"
                and region_server_ready(conn, lob["region"])
            ):
                conn.execute(
                    "UPDATE lobbies SET state='finding', search_started_at=?, updated_at=? WHERE id=?",
                    (st, st, lob["id"]),
                )
        elif action == "leave":
            if lob["state"] == "found":
                live = live_match_for(conn, sid)
                if live and live["id"] == lob["match_id"]:
                    self.send_json({
                        "error": "Your match is already in progress", "inMatch": True, "matchId": live["id"],
                    }, 409)
                    return
            # Leave queue only applies while actually queued (or to exit/close a duo lobby).
            own_ready = lob["host_ready"] if is_host else lob["guest_ready"]
            in_queue = lob["state"] == "finding" or (
                bool(own_ready)
                and get_settings(conn).get("matchmaking_open", "0") == "1"
                and region_server_ready(conn, lob["region"])
            )
            if not in_queue and not lob["guest"]:
                self.send_json({"error": "You are not in queue", "notQueued": True}, 409)
                return
            if is_host:
                conn.execute("UPDATE lobbies SET state='cancelled', updated_at=? WHERE id=?", (st, lob["id"]))
            else:
                conn.execute(
                    "UPDATE lobbies SET guest=NULL, guest_ready=0, host_ready=0, state='waiting', mode='solo', updated_at=? WHERE id=?",
                    (st, lob["id"]),
                )
        elif action == "start":
            if not is_host:
                self.send_json({"error": "only the host can start the search"}, 403)
                return
            cfg = get_settings(conn)
            if cfg.get("matchmaking_open", "0") != "1":
                self.send_json({
                    "error": "Matchmaking opens when an owner-configured game server is live.",
                    "serverReady": False,
                }, 409)
                return
            if not region_server_ready(conn, lob["region"]):
                self.send_json({
                    "error": "No game server is online for " + str(lob["region"] or "this region") + " yet.",
                    "serverReady": False,
                }, 409)
                return
            if not lob["host_ready"] or (lob["guest"] and not lob["guest_ready"]):
                self.send_json({"error": "all agents must be ready"}, 409)
                return
            conn.execute(
                "UPDATE lobbies SET state='finding', search_started_at=?, updated_at=? WHERE id=?",
                (st, st, lob["id"]),
            )
        elif action == "cancel":
            if not is_host:
                self.send_json({"error": "only the host can cancel"}, 403)
                return
            if lob["state"] == "found":
                live = live_match_for(conn, sid)
                if live and live["id"] == lob["match_id"]:
                    self.send_json({
                        "error": "Your match is already in progress", "inMatch": True, "matchId": live["id"],
                    }, 409)
                    return
            conn.execute(
                "UPDATE lobbies SET state='cancelled', updated_at=? WHERE id=?", (st, lob["id"])
            )
        elif action == "view":
            pass
        else:
            self.send_json({"error": "unknown action"}, 400)
            return
        conn.commit()
        updated = conn.execute("SELECT * FROM lobbies WHERE id=?", (lob["id"],)).fetchone()
        d = rowdict(updated)
        d.pop("code", None)
        d["hostAgent"] = agent_of(conn, d["host"])
        d["guestAgent"] = agent_of(conn, d["guest"]) if d["guest"] else None
        d["mapPrefs"] = json.loads(d.get("map_prefs") or "[]")
        self.send_json({"ok": True, "lobby": d})

    def friend_action(self, conn, sid, data):
        action = str(data.get("action", ""))
        st = now()
        if action == "add":
            if not rate_ok(sid, "friend-add", 20, 600):
                self.send_json({"error": "Too many friend requests. Try again later."}, 429)
                return
            ident = str(data.get("ident", "")).strip()
            target = resolve_user(conn, ident)
            if not target:
                self.send_json({"error": "no Queued agent matches that QID, vanity or SteamID64"}, 404)
                return
            if target == sid:
                self.send_json({"error": "that is your own account"}, 400)
                return
            if blocked_between(conn, sid, target):
                self.send_json({"error": "this player is blocked"}, 403)
                return
            a, b = pair(sid, target)
            row = conn.execute("SELECT status, requested_by FROM friends WHERE a=? AND b=?", (a, b)).fetchone()
            if row and row["status"] == "blocked":
                self.send_json({"error": "this player is blocked"}, 403)
                return
            if row and row["status"] == "accepted":
                self.send_json({"error": "friend request already exists"}, 409)
                return
            if row and row["status"] == "pending":
                if row["requested_by"] == sid:
                    self.send_json({"error": "friend request already exists"}, 409)
                    return
                new_status = "accepted"  # adding someone who already requested you accepts it
            else:
                new_status = "pending"
            conn.execute(
                """INSERT INTO friends (a, b, status, requested_by, created_at, updated_at)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(a,b) DO UPDATE SET
                     status=excluded.status, requested_by=excluded.requested_by, updated_at=excluded.updated_at""",
                (a, b, new_status, sid, st, st),
            )
            conn.commit()
            self.send_json({"ok": True, "status": new_status, "friend": agent_of(conn, target)})
            return
        target = resolve_user(conn, str(data.get("steamid64", data.get("ident", ""))))
        if not target:
            self.send_json({"error": "friend not found"}, 404)
            return
        if target == sid:
            self.send_json({"error": "that is your own account"}, 400)
            return
        if action == "block":
            block_player(conn, sid, target)
            conn.execute(
                "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                (sid, "block-player", target, now()),
            )
            conn.commit()
            self.send_json({"ok": True, "status": "blocked", "blockedPlayers": sorted(blocks_of(conn, sid))})
            return
        a, b = pair(sid, target)
        row = conn.execute("SELECT * FROM friends WHERE a=? AND b=?", (a, b)).fetchone()
        if not row:
            self.send_json({"error": "no friend record"}, 404)
            return
        if action == "accept":
            if blocked_between(conn, sid, target):
                self.send_json({"error": "this player is blocked"}, 403)
                return
            if row["status"] != "pending" or row["requested_by"] == sid:
                self.send_json({"error": "no incoming request from this agent"}, 409)
                return
            conn.execute("UPDATE friends SET status='accepted', updated_at=? WHERE a=? AND b=?", (st, a, b))
        elif action in ("decline", "remove"):
            status = {"decline": "declined", "remove": "removed"}[action]
            conn.execute("UPDATE friends SET status=?, updated_at=? WHERE a=? AND b=?", (status, st, a, b))
        else:
            self.send_json({"error": "unknown action"}, 400)
            return
        conn.commit()
        self.send_json({"ok": True, "status": action})

    def mark_messages_read(self, conn, sid, data):
        other = resolve_user(conn, str(data.get("with", "")))
        if not other:
            self.send_json({"error": "friend not found"}, 404)
            return
        if blocked_between(conn, sid, other):
            self.send_json({"ok": True})
            return
        conn.execute(
            "UPDATE messages SET read_at=? WHERE from_sid=? AND to_sid=? AND read_at=0",
            (now(), other, sid),
        )
        conn.commit()
        self.send_json({"ok": True})

    def send_message(self, conn, sid, data):
        if not rate_ok(sid, "message", 20, 60):
            self.send_json({"error": "Slow down a little"}, 429)
            return
        target = resolve_user(conn, str(data.get("to", "")))
        body = str(data.get("body", "")).strip()[:2000]
        if not target or not body:
            self.send_json({"error": "friend and message required"}, 400)
            return
        if target == sid:
            self.send_json({"error": "you cannot message yourself"}, 400)
            return
        if blocked_between(conn, sid, target):
            self.send_json({"error": "this player is blocked"}, 403)
            return
        a, b = pair(sid, target)
        fr = conn.execute("SELECT status FROM friends WHERE a=? AND b=?", (a, b)).fetchone()
        if not fr or fr["status"] != "accepted":
            self.send_json({"error": "accept this friend before messaging"}, 403)
            return
        mid = secrets.token_hex(8)
        conn.execute(
            "INSERT INTO messages (id, from_sid, to_sid, body, created_at) VALUES (?,?,?,?,?)",
            (mid, sid, target, body, now()),
        )
        conn.commit()
        self.send_json({"ok": True, "id": mid})

    def profile_update(self, conn, sid, data):
        allowed_str = (
            "vanity", "display_name", "bio", "title", "accent", "background",
            "frame", "badge", "theme", "region",
        )
        sets, vals = [], []
        sync_name_from_steam = False
        for field in allowed_str:
            if field in data:
                v = str(data[field]).strip()
                if field == "vanity":
                    if v and not re.fullmatch(r"[a-zA-Z0-9_\-]{3,24}", v):
                        self.send_json({"error": "vanity must be 3-24 letters, numbers, _ or -"}, 400)
                        return
                    if v.upper().startswith("Q") and v[1:].isdigit():
                        self.send_json({"error": "QID format is reserved"}, 400)
                        return
                    if v:
                        dup = conn.execute(
                            "SELECT 1 FROM users WHERE lower(vanity)=lower(?) AND steamid64!=?",
                            (v, sid),
                        ).fetchone()
                        if dup:
                            self.send_json({"error": "vanity URL already taken"}, 409)
                            return
                if field == "accent" and not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
                    continue
                if field == "region":
                    if v not in PLAY_REGIONS:
                        continue
                    conn.execute("UPDATE lobbies SET region=? WHERE host=? AND state='waiting'", (v, sid))
                if field == "theme" and v not in ("dark", "light", "black"):
                    continue
                if field in ("frame", "badge") and v:
                    cos = conn.execute(
                        "SELECT tier FROM cosmetics WHERE id=? AND kind=? AND active=1", (v, field)
                    ).fetchone()
                    if not cos:
                        continue
                    if cos["tier"] == "paid" and not owns_cosmetic(conn, sid, v):
                        continue
                    if cos["tier"] == "creator" and not is_creator(sid):
                        continue
                if field == "background":
                    if v.startswith("map:"):
                        if v[4:] not in {b["image"] for b in backdrops()}:
                            continue
                    elif v.startswith("upload:"):
                        if not conn.execute(
                            "SELECT 1 FROM profile_backgrounds WHERE id=? AND steamid64=?",
                            (v[7:], sid),
                        ).fetchone():
                            continue
                    elif not re.fullmatch(r"[a-z0-9\-]{1,40}", v):
                        continue
                    else:
                        cos = conn.execute(
                            "SELECT tier FROM cosmetics WHERE id=? AND kind='background' AND active=1", (v,)
                        ).fetchone()
                        if cos and cos["tier"] == "paid" and not owns_cosmetic(conn, sid, v):
                            continue
                limits = {"bio": 600, "title": 48, "display_name": 48,
                          "background": 120, "frame": 40, "badge": 40}
                v = v[:limits.get(field, 32)]
                if field == "display_name":
                    if not v:
                        sets.append("custom_name=0")
                        sync_name_from_steam = True
                        continue
                    sets.append("custom_name=1")
                sets.append(f"{field}=?")
                vals.append(v)
        if sync_name_from_steam:
            # Blank display name means "sync with Steam" (custom_name reset above).
            prof = fetch_steam_profile(sid)
            steam_name = str(prof.get("display_name") or "")[:64]
            sets.append("display_name=?")
            vals.append(steam_name)
            if not steam_name:
                threading.Thread(target=refresh_steam_user, args=(sid, 3), daemon=True).start()
        for field in ("show_rip", "show_stats"):
            if field in data:
                sets.append(f"{field}=?")
                vals.append(1 if data[field] else 0)
        if "socials" in data and isinstance(data["socials"], dict):
            cur = conn.execute("SELECT socials FROM users WHERE steamid64=?", (sid,)).fetchone()
            clean = json.loads((cur["socials"] if cur else "") or "{}")
            for k, v in data["socials"].items():
                if k not in ("twitch", "discord", "youtube", "steam"):
                    continue
                v = str(v).strip()[:120]
                if k in ("twitch", "youtube", "steam") and v:
                    if not v.startswith("https://"):
                        continue
                clean[k] = v
            sets.append("socials=?")
            vals.append(json.dumps(clean))
        if sets:
            sets.append("last_seen_at=?")
            vals.append(now())
            conn.execute(
                "UPDATE users SET " + ", ".join(sets) + " WHERE steamid64=?",
                (*vals, sid),
            )
            conn.commit()
        self.send_json({"ok": True, "user": user_public(conn, sid, private=True)})

    def rate_player(self, conn, sid, data):
        if not rate_ok(sid, "reputation", 5, 3600):
            self.send_json({"error": "Too many ratings. Try again later."}, 429)
            return
        target = resolve_user(conn, str(data.get("to", "")))
        if not target:
            self.send_json({"error": "player not found"}, 404)
            return
        if target == sid:
            self.send_json({"error": "you cannot rate yourself"}, 400)
            return
        if blocked_between(conn, sid, target):
            self.send_json({"error": "Unblock this player before rating them"}, 403)
            return
        if not has_shared_match(conn, sid, target):
            self.send_json({"error": "You can rate players after finishing a match with them"}, 403)
            return
        try:
            stars = int(data.get("stars", 0))
        except Exception:
            stars = 0
        if not 1 <= stars <= 5:
            self.send_json({"error": "stars must be 1 to 5"}, 400)
            return
        raw_tags = data.get("tags") or []
        tags = [t for t in raw_tags if t in REP_TAGS][:4] if isinstance(raw_tags, list) else []
        st = now()
        conn.execute(
            """INSERT INTO reputation (rater, target, stars, tags, created_at, updated_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(rater,target) DO UPDATE SET
                 stars=excluded.stars, tags=excluded.tags, updated_at=excluded.updated_at""",
            (sid, target, stars, json.dumps(tags), st, st),
        )
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
            (sid, "rate-player", target + " stars=" + str(stars) + " tags=" + ",".join(tags), st),
        )
        # Flag for owner review only. Ratings never auto-ban: brigading is easy
        # to weaponize, so a human decides after checking match history.
        recent_one_stars = conn.execute(
            "SELECT COUNT(*) FROM reputation WHERE target=? AND stars=1 AND updated_at>=?",
            (target, st - 600),
        ).fetchone()[0]
        if recent_one_stars >= 4:
            conn.execute(
                "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                ("system", "reputation-review", target + " received " + str(recent_one_stars) + " one-star ratings in 10 minutes", st),
            )
        conn.commit()
        out = reputation_summary(conn, target)
        out["mine"] = {"stars": stars, "tags": tags}
        self.send_json(out)

    def server_event(self):
        key = CFG.get("SERVER_API_KEY", "")
        if not key:
            self.send_json({"error": "server API is not configured"}, 503)
            return
        auth = self.headers.get("Authorization", "") or self.headers.get("X-Server-Key", "")
        given = auth[7:] if auth.lower().startswith("bearer ") else auth
        if not secrets.compare_digest(given, key):
            self.send_json({"error": "bad server key"}, 401)
            return
        length = self.content_length(1024 * 1024)
        if not length:
            self.send_json({"error": "bad body"}, 400)
            return
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self.send_json({"error": "bad json"}, 400)
            return
        import dathost
        if dathost.is_webhook(data):
            with connect() as conn:
                dathost.handle_webhook(conn, data)
            self.send_json({"ok": True, "result": "received"}, 200)
            return
        mid = str(data.get("matchId") or data.get("match_id") or "")
        kind = str(data.get("event") or data.get("kind") or "")
        if not mid or not kind:
            self.send_json({"error": "matchId and event are required"}, 400)
            return
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO server_events (match_id,kind,payload,created_at) VALUES (?,?,?,?)",
                (mid, kind[:40], raw.decode("utf-8", "ignore")[:1000000], now()),
            )
            if kind in ("match_end", "result"):
                msg, status = self.apply_server_result(conn, mid, data)
            else:
                msg, status = "stored", 200
            conn.execute("UPDATE server_events SET processed=? WHERE id=?",
                         (1 if status < 300 else 0, cur.lastrowid))
            conn.commit()
        self.send_json({"ok": status < 300, "result": msg}, status)

    def apply_server_result(self, conn, mid, data):
        match = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        if not match:
            return "match not found", 404
        if match["state"] == "finished":
            return "already finished", 200
        # Results are only accepted while the match is in play.
        if match["state"] != "active":
            return "match is not active", 409
        if match["mode"] not in ("solo", "duo"):
            return "stored; team rating is not implemented", 200
        payload = data.get("players")
        if not isinstance(payload, list) or not payload:
            return "no players", 400
        scores = data.get("teams") or data.get("teamScores") or {}
        winner, draw = "", False
        if isinstance(scores, dict) and len(scores) >= 2:
            vals = []
            for k, val in scores.items():
                try:
                    vals.append((str(k), int(val)))
                except Exception:
                    pass
            if len(vals) >= 2:
                vals.sort(key=lambda x: x[1], reverse=True)
                if vals[0][1] == vals[1][1]:
                    draw = True
                else:
                    winner = vals[0][0]
        updates, team_results = [], {}
        for p in payload:
            if not isinstance(p, dict):
                continue
            sid = str(p.get("steamid64", ""))
            mp = conn.execute(
                "SELECT * FROM match_players WHERE match_id=? AND steamid64=?", (mid, sid)
            ).fetchone()
            if not mp:
                continue
            pteam = str(p.get("team", ""))
            if draw:
                res = "D"
            elif winner and pteam:
                res = "W" if pteam == winner else "L"
            else:
                res = str(p.get("result", "")).upper()
                if res not in ("W", "L", "D"):
                    continue
            team = mp["team"] or (mp["pair_key"] or "") or (
                match["pair_key"] if match["mode"] == "duo" else "player:" + sid
            )
            if team_results.get(team, res) != res:
                return "team result conflict", 409
            team_results[team] = res
            ex = conn.execute(
                "SELECT result FROM match_results WHERE match_id=? AND team=?", (mid, team)
            ).fetchone()
            if ex and ex["result"] != res:
                return "team result conflict", 409

            def num(k, cast=int, hi=9999):
                try:
                    return max(0, min(hi, cast(p.get(k, 0))))
                except Exception:
                    return 0

            def known(k):
                val = p.get(k, True)
                if val is None:
                    return 1
                if isinstance(val, str):
                    return 0 if val.strip().lower() in ("0", "false", "no", "") else 1
                return 1 if val else 0

            updates.append((res, num("kills"), num("deaths"), num("assists"),
                            round(num("adr", float), 1), round(min(num("hs_pct", float), 100), 1),
                            round(min(num("kast", float), 100), 1), round(min(num("rating", float), 99), 2),
                            known("kast_known"), known("rating_known"), sid))
        if not updates:
            return "no valid players", 400
        for team, res in team_results.items():
            conn.execute(
                "INSERT OR IGNORE INTO match_results (match_id,team,result,reported_by,created_at) VALUES (?,?,?,'server',?)",
                (mid, team, res, now()),
            )
        for u in updates:
            conn.execute(
                """UPDATE match_players SET result=?, kills=?, deaths=?, assists=?, adr=?, hs_pct=?, kast=?, rating=?,
                   kast_known=?, rating_known=?, confirmed=1
                   WHERE match_id=? AND steamid64=?""",
                (*u[:10], mid, u[10]),
            )
        pending = conn.execute(
            "SELECT COUNT(*) FROM match_players WHERE match_id=? AND confirmed=0", (mid,)
        ).fetchone()[0]
        if pending == 0:
            self.finalize_match(conn, mid)
        return "applied", 200

    def save_voice_settings(self, conn, sid, data):
        mode = str(data.get("micMode", ""))
        key = str(data.get("pttKey", ""))[:40]
        device = str(data.get("micDevice", ""))[:200]
        output = str(data.get("audioOutput", ""))[:200]
        if mode not in ("open", "push"):
            self.send_json({"error": "micMode must be open or push"}, 400)
            return
        if key and not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", key):
            self.send_json({"error": "bad key"}, 400)
            return
        if device and not re.fullmatch(r"[A-Za-z0-9_\-+=/:. ]{1,200}", device):
            self.send_json({"error": "bad device"}, 400)
            return
        if output and not re.fullmatch(r"[A-Za-z0-9_\-+=/:. ]{1,200}", output):
            self.send_json({"error": "bad output device"}, 400)
            return
        row = conn.execute("SELECT mic_volume, output_volume FROM users WHERE steamid64=?", (sid,)).fetchone()
        cur_mic = clamp_volume(row["mic_volume"], 100) if row else 100
        cur_out = clamp_volume(row["output_volume"], 100) if row else 100

        def volume_value(raw):
            if isinstance(raw, bool):
                raise ValueError
            n = int(raw)
            if n < 0 or n > 200:
                raise ValueError
            return n

        try:
            mic_vol = volume_value(data["micVolume"]) if "micVolume" in data else cur_mic
            out_vol = volume_value(data["outputVolume"]) if "outputVolume" in data else cur_out
        except (TypeError, ValueError, KeyError):
            self.send_json({"error": "micVolume and outputVolume must be whole numbers from 0 to 200"}, 400)
            return
        conn.execute(
            "UPDATE users SET mic_mode=?, ptt_key=?, mic_device=?, audio_output=?, mic_volume=?, output_volume=? "
            "WHERE steamid64=?",
            (mode, key or "KeyV", device, output, mic_vol, out_vol, sid),
        )
        conn.commit()
        self.send_json({"ok": True, "micVolume": mic_vol, "outputVolume": out_vol})

    def save_voice_mute(self, conn, sid, data):
        if not rate_ok(sid, "voice-mute", 60, 60):
            self.send_json({"error": "Too many mute changes. Try again shortly."}, 429)
            return
        target = str(data.get("steamid64", data.get("ident", ""))).strip()
        muted = bool(data.get("muted", True))
        if not target or target == sid:
            self.send_json({"error": "invalid player"}, 400)
            return
        if not conn.execute("SELECT 1 FROM users WHERE steamid64=?", (target,)).fetchone():
            target = resolve_user(conn, target) or target
            if target == sid:
                self.send_json({"error": "invalid player"}, 400)
                return
            if not conn.execute("SELECT 1 FROM users WHERE steamid64=?", (target,)).fetchone():
                self.send_json({"error": "player not found"}, 404)
                return
        if muted:
            conn.execute(
                "INSERT OR IGNORE INTO voice_mutes (muter, muted, created_at) VALUES (?,?,?)",
                (sid, target, now()),
            )
        else:
            conn.execute("DELETE FROM voice_mutes WHERE muter=? AND muted=?", (sid, target))
        conn.commit()
        mutes = [
            r["muted"] for r in conn.execute(
                "SELECT muted FROM voice_mutes WHERE muter=? ORDER BY created_at, muted", (sid,)
            )
        ]
        self.send_json({"ok": True, "muted": muted, "steamid64": target, "voiceMutes": mutes})

    def player_block(self, conn, sid, data):
        if not rate_ok(sid, "player-block", 30, 60):
            self.send_json({"error": "Too many block changes. Try again shortly."}, 429)
            return
        raw = str(data.get("steamid64", data.get("ident", ""))).strip()
        target = resolve_user(conn, raw) if raw else None
        if not target:
            self.send_json({"error": "player not found"}, 404)
            return
        if target == sid:
            self.send_json({"error": "invalid player"}, 400)
            return
        blocked = bool(data.get("blocked", True))
        st = now()
        if blocked:
            block_player(conn, sid, target)
            action = "block-player"
        else:
            conn.execute("DELETE FROM player_blocks WHERE blocker=? AND blocked=?", (sid, target))
            action = "unblock-player"
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
            (sid, action, target, st),
        )
        conn.commit()
        self.send_json({
            "ok": True, "blocked": blocked, "steamid64": target,
            "player": agent_of(conn, target),
            "blockedPlayers": [
                r["blocked"] for r in conn.execute(
                    "SELECT blocked FROM player_blocks WHERE blocker=? ORDER BY created_at, blocked", (sid,)
                )
            ],
            "pending": pending_counts(conn, sid),
        })

    def voice_signal(self, conn, sid, data):
        # A 10-player pre-game lobby mesh can legitimately send >120 signals/min
        # during setup (hello/offer/answer/ICE to nine peers).
        if not rate_ok(sid, "voice-signal", 400, 60):
            self.send_json({"error": "Too many voice signals"}, 429)
            return
        to = str(data.get("to", "")).strip()
        kind = str(data.get("kind", ""))
        if kind not in ("offer", "answer", "ice", "hello"):
            self.send_json({"error": "bad signal kind"}, 400)
            return
        if to not in voice_peers(conn, sid):
            self.send_json({"error": "voice is not allowed with that player right now"}, 403)
            return
        try:
            sid_new = store_voice_signal(conn, sid, to, kind, data.get("payload"))
        except ValueError:
            self.send_json({"error": "bad payload"}, 400)
            return
        self.send_json({"ok": True, "id": sid_new})

    def redeem_referral(self, conn, sid, data):
        if (not rate_ok(sid, "referral", 10, 600)
                or not rate_ok("ip:" + self.client_ip(), "referral", 60, 600)):
            self.send_json({"error": "Too many code attempts. Try again later."}, 429)
            return
        code = str(data.get("code", "")).strip()
        if not code:
            self.send_json({"error": "Enter an access code"}, 400)
            return
        cur = conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (sid,)).fetchone()
        if has_full_access(sid) or (cur and (cur["invited_by"] or "").strip()):
            self.send_json({"error": "Your account already has queue access"}, 409)
            return
        target = resolve_invite_code(conn, code)
        if target and target != sid:
            conn.execute("UPDATE users SET invited_by=? WHERE steamid64=?", (target, sid))
            conn.execute(
                "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                (sid, "redeem-access-code", target, now()),
            )
            conn.commit()
            self.send_json({"ok": True, "user": user_public(conn, sid, private=True)})
            return
        beta = resolve_beta_code(conn, code)
        if not beta:
            self.send_json({"error": "That access code is not active. Use a code from a verified player's profile or an active beta code."}, 400)
            return
        inviter = beta_code_inviter(conn, beta)
        if not inviter or inviter == sid:
            self.send_json({"error": "That beta code is not linked to a valid inviter. Ask the owner to recreate it."}, 400)
            return
        st = now()
        cur = conn.execute(
            """UPDATE beta_access_codes SET uses=uses+1, last_used_at=?
               WHERE code=? AND active=1 AND uses < max_uses
                 AND (expires_at=0 OR expires_at > ?)""",
            (st, beta["code"], st),
        )
        if cur.rowcount != 1:
            conn.rollback()
            self.send_json({"error": "That beta code has expired or reached its use limit."}, 409)
            return
        conn.execute(
            """INSERT INTO beta_code_redemptions (steamid64, code, redeemed_at) VALUES (?,?,?)
               ON CONFLICT(steamid64) DO UPDATE SET code=excluded.code, redeemed_at=excluded.redeemed_at""",
            (sid, beta["code"], st),
        )
        conn.execute("UPDATE users SET invited_by=? WHERE steamid64=?", (inviter, sid))
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
            (sid, "redeem-beta-code", beta["code"], st),
        )
        conn.commit()
        self.send_json({"ok": True, "user": user_public(conn, sid, private=True), "beta": True})

    def beta_rsvp(self, conn, sid, data):
        """Public RSVP from /beta; stored for the private Owner Console only."""
        if not rate_ok("ip:" + self.client_ip(), "beta-rsvp", 10, 3600):
            self.send_json({"error": "Too many RSVP attempts. Try again later."}, 429)
            return
        # Hidden honeypot field: pretend success, store nothing.
        if clean_text_field(data.get("website"), 80):
            self.send_json({"ok": True})
            return
        name = clean_text_field(data.get("steam_name"), 64)
        contact = clean_text_field(data.get("contact"), 160)
        region = str(data.get("region") or "").strip().upper()
        window = str(data.get("window") or "").strip().lower()
        timezone = clean_text_field(data.get("timezone"), 60)
        source = clean_text_field(data.get("source"), 80)
        note = clean_text_field(data.get("note"), 500)
        has_gear = data.get("has_gear") in (True, 1, "1", "true", "on", "yes")
        if len(name) < 2:
            self.send_json({"error": "Enter your Steam display name."}, 400)
            return
        if not sid and len(contact) < 2:
            self.send_json({"error": "Add a Discord username or Steam profile link so we can send your beta code."}, 400)
            return
        if region not in BETA_REGIONS:
            self.send_json({"error": "Choose your region: NA, EU or Asia."}, 400)
            return
        if window not in BETA_WINDOWS:
            self.send_json({"error": "Choose which queue night you can attend."}, 400)
            return
        if not has_gear:
            self.send_json({"error": "Confirm you have CS2 and a working mic + headset."}, 400)
            return
        conn.execute(
            """INSERT INTO beta_signups
               (steam_name, contact, region, window_key, timezone, has_gear, source, note, user_steamid64, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (name, contact, region, window, timezone, 1, source, note, sid or "", now()),
        )
        conn.commit()
        self.send_json({"ok": True, "window": window})

    def create_cosmetic_checkout(self, conn, sid, data):
        if not stripe_webhooks_ready():
            self.send_json({"error": "Payments are not fully configured yet"}, 503)
            return
        cid = str(data.get("id", ""))
        cos = conn.execute("SELECT id FROM cosmetics WHERE id=? AND active=1", (cid,)).fetchone()
        if not cos:
            self.send_json({"error": "cosmetic not found"}, 404)
            return
        if owns_cosmetic(conn, sid, cid):
            self.send_json({"error": "you already own that"}, 409)
            return
        price = cosmetic_prices().get(cid, "")
        key = CFG.get("STRIPE_SECRET_KEY", "")
        if not key or not price:
            self.send_json({"error": "That item is not on sale yet"}, 503)
            return
        product = "cosmetic:" + cid
        form = urllib.parse.urlencode({
            "mode": "payment",
            "line_items[0][price]": price,
            "line_items[0][quantity]": "1",
            "client_reference_id": sid,
            "metadata[steamid64]": sid,
            "metadata[product]": product,
            "metadata[price_id]": price,
            "payment_intent_data[metadata][steamid64]": sid,
            "payment_intent_data[metadata][product]": product,
            "payment_intent_data[metadata][price_id]": price,
            "success_url": BASE + "/shop?checkout=success",
            "cancel_url": BASE + "/shop?checkout=cancel",
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.stripe.com/v1/checkout/sessions", data=form,
            headers={"Authorization": "Bearer " + key,
                     "Content-Type": "application/x-www-form-urlencoded",
                     "User-Agent": "Queued/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                d = json.loads(resp.read(65536).decode("utf-8"))
        except Exception:
            self.send_json({"error": "Stripe checkout could not be created"}, 502)
            return
        url = str(d.get("url", ""))
        if not url.startswith("https://"):
            self.send_json({"error": "Stripe did not return a checkout URL"}, 502)
            return
        self.send_json({"url": url})

    def create_plus_checkout(self, sid):
        """Stripe-hosted Checkout with the SteamID attached. No card data touches us."""
        if not stripe_webhooks_ready():
            self.send_json({"error": "Plus checkout is not configured yet"}, 503)
            return
        key = CFG.get("STRIPE_SECRET_KEY", "")
        price = CFG.get("STRIPE_PRICE_PLUS", "")
        if not key or not price:
            self.send_json({"error": "Plus checkout is not configured yet"}, 503)
            return
        form = urllib.parse.urlencode({
            "mode": "subscription",
            "line_items[0][price]": price,
            "line_items[0][quantity]": "1",
            "client_reference_id": sid,
            "metadata[steamid64]": sid,
            "metadata[product]": "duo",
            "metadata[price_id]": price,
            "subscription_data[metadata][steamid64]": sid,
            "subscription_data[metadata][product]": "duo",
            "subscription_data[metadata][price_id]": price,
            "success_url": BASE + "/upgrade?checkout=success",
            "cancel_url": BASE + "/upgrade?checkout=cancel",
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.stripe.com/v1/checkout/sessions",
            data=form,
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "Queued/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read(65536).decode("utf-8"))
        except Exception:
            self.send_json({"error": "Stripe checkout could not be created"}, 502)
            return
        url = str(data.get("url", ""))
        if not url.startswith("https://"):
            self.send_json({"error": "Stripe did not return a checkout URL"}, 502)
            return
        self.send_json({"url": url})

    def upload_avatar(self, conn, sid, data):
        if not rate_ok(sid, "avatar-upload", 10, 3600):
            self.send_json({"error": "Too many photo changes. Try again later."}, 429)
            return
        mime = str(data.get("mime", ""))
        if mime not in ("image/png", "image/jpeg", "image/webp"):
            self.send_json({"error": "only PNG, JPEG and WebP images are accepted"}, 400)
            return
        try:
            raw = base64.b64decode(str(data.get("data", "")), validate=True)
        except Exception:
            self.send_json({"error": "could not read the image"}, 400)
            return
        ext, magic = IMAGE_TYPES[mime]
        if not raw.startswith(magic) or len(raw) > MAX_ATTACH_BYTES or len(raw) < 16:
            self.send_json({"error": "invalid or oversized image (3 MB max)"}, 400)
            return
        for old in AVATAR_DIR.glob(sid + ".*"):
            try:
                old.unlink()
            except OSError:
                pass
        (AVATAR_DIR / (sid + ext)).write_bytes(raw)
        url = "/api/avatar/" + sid + "?v=" + str(now())
        conn.execute("UPDATE users SET avatar=?, custom_avatar=1 WHERE steamid64=?", (url, sid))
        conn.commit()
        self.send_json({"ok": True, "url": url, "user": user_public(conn, sid, private=True)})

    def reset_avatar(self, conn, sid, data):
        if not rate_ok(sid, "avatar-reset", 10, 3600):
            self.send_json({"error": "Too many photo changes. Try again later."}, 429)
            return
        for old in AVATAR_DIR.glob(sid + ".*"):
            try:
                old.unlink()
            except OSError:
                pass
        prof = fetch_steam_profile(sid)
        avatar = str(prof.get("avatar") or "")[:300]
        conn.execute("UPDATE users SET avatar=?, custom_avatar=0 WHERE steamid64=?", (avatar, sid))
        conn.commit()
        if not avatar:
            threading.Thread(target=refresh_steam_user, args=(sid, 3), daemon=True).start()
        self.send_json({"ok": True, "user": user_public(conn, sid, private=True)})

    def upload_background(self, conn, sid, data):
        if not has_full_access(sid):
            self.send_json({"error": "Background uploads are limited to the creator and staff"}, 403)
            return
        if not rate_ok(sid, "background-upload", 5, 3600):
            self.send_json({"error": "Too many uploads. Try again later."}, 429)
            return
        mime = str(data.get("mime", ""))
        if mime not in IMAGE_TYPES:
            self.send_json({"error": "only PNG, JPEG, WebP and GIF images are accepted"}, 400)
            return
        try:
            raw = base64.b64decode(str(data.get("data", "")), validate=True)
        except Exception:
            self.send_json({"error": "could not read the image"}, 400)
            return
        ext, magic = IMAGE_TYPES[mime]
        if not raw.startswith(magic) or len(raw) > MAX_ATTACH_BYTES or len(raw) < 16:
            self.send_json({"error": "invalid or oversized image (3 MB max)"}, 400)
            return
        count = conn.execute(
            "SELECT COUNT(*) FROM profile_backgrounds WHERE steamid64=?", (sid,)
        ).fetchone()[0]
        if count >= 8:
            self.send_json({"error": "you can keep up to 8 uploaded backgrounds; reuse or ask support to clear old ones"}, 409)
            return
        bid = secrets.token_hex(8)
        fname = bid + ext
        (BG_DIR / fname).write_bytes(raw)
        conn.execute(
            """INSERT INTO profile_backgrounds (id, steamid64, filename, mime, size, created_at)
               VALUES (?,?,?,?,?,?)""",
            (bid, sid, fname, mime, len(raw), now()),
        )
        conn.commit()
        self.send_json({"ok": True, "id": bid, "url": "/api/backgrounds/" + bid})

    def ticket_reply(self, conn, sid, tid, data):
        if not rate_ok(sid, "ticket-reply", 30, 600):
            self.send_json({"error": "Too many ticket replies. Try again later."}, 429)
            return
        row = conn.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
        if not row:
            self.send_json({"error": "ticket not found"}, 404)
            return
        staff = has_full_access(sid)
        if row["steamid64"] != sid and not staff:
            self.send_json({"error": "not allowed"}, 403)
            return
        body = str(data.get("body", "")).strip()[:4000]
        if not body:
            self.send_json({"error": "reply message is required"}, 400)
            return
        internal = bool(data.get("internal")) and staff
        st = now()
        rid = secrets.token_hex(8)
        conn.execute(
            """INSERT INTO ticket_replies (id, ticket_id, steamid64, body, is_staff, is_internal, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (rid, tid, sid, body, 1 if staff else 0, 1 if internal else 0, st),
        )
        status = row["status"] or "open"
        if not internal:
            if staff and status in ("open", "in_progress"):
                status = "answered"
            elif not staff and status in ("answered", "resolved"):
                status = "open"
        conn.execute(
            "UPDATE tickets SET status=?, updated_at=? WHERE id=?", (status, st, tid)
        )
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
            (sid, "ticket-note" if internal else "ticket-reply", tid + (" internal" if internal else ""), st),
        )
        conn.commit()
        self.send_json({
            "ok": True, "id": rid, "status": status, "updated_at": st,
            "internal": internal,
        })

    def ticket_status(self, conn, sid, tid, data):
        if not has_full_access(sid):
            self.send_json({"error": "only the creator or staff can update tickets"}, 403)
            return
        row = conn.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
        if not row:
            self.send_json({"error": "ticket not found"}, 404)
            return
        status = str(data.get("status", row["status"] or "open"))
        if status not in TICKET_STATUSES:
            self.send_json({"error": "invalid ticket status"}, 400)
            return
        priority = str(data.get("priority", row["priority"] or "normal"))
        if priority not in TICKET_PRIORITIES:
            self.send_json({"error": "invalid ticket priority"}, 400)
            return
        st = now()
        conn.execute(
            "UPDATE tickets SET status=?, priority=?, updated_at=? WHERE id=?",
            (status, priority, st, tid),
        )
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
            (sid, "ticket-status", tid + " -> " + status + " (" + priority + ")", st),
        )
        conn.commit()
        self.send_json({
            "ok": True, "id": tid, "status": status, "priority": priority, "updated_at": st,
        })

    def create_ticket(self, conn, sid, data):
        if not rate_ok(sid, "ticket", 3, 3600):
            self.send_json({"error": "Too many tickets. Try again later."}, 429)
            return
        subject = str(data.get("subject", "")).strip()[:120]
        body = str(data.get("body", "")).strip()[:4000]
        if len(subject) < 3 or len(body) < 5:
            self.send_json({"error": "subject and message are required"}, 400)
            return
        raw_att = data.get("attachments") or []
        if not isinstance(raw_att, list) or len(raw_att) > MAX_ATTACH_COUNT:
            self.send_json({"error": "attach at most " + str(MAX_ATTACH_COUNT) + " images"}, 400)
            return
        cleaned = []
        for item in raw_att:
            if not isinstance(item, dict):
                self.send_json({"error": "invalid attachment"}, 400)
                return
            mime = str(item.get("mime", ""))
            if mime not in IMAGE_TYPES:
                self.send_json({"error": "only PNG, JPEG, WebP and GIF images are accepted"}, 400)
                return
            try:
                raw = base64.b64decode(str(item.get("data", "")), validate=True)
            except Exception:
                self.send_json({"error": "could not read attached image"}, 400)
                return
            ext, magic = IMAGE_TYPES[mime]
            if not raw.startswith(magic) or len(raw) > MAX_ATTACH_BYTES or len(raw) < 16:
                self.send_json({"error": "invalid or oversized image"}, 400)
                return
            cleaned.append((mime, ext, raw))
        tid = secrets.token_hex(6)
        created = now()
        conn.execute(
            "INSERT INTO tickets (id, steamid64, subject, body, status, priority, created_at, updated_at) "
            "VALUES (?,?,?,?,'open','normal',?,?)",
            (tid, sid, subject, body, created, created),
        )
        for mime, ext, raw in cleaned:
            aid = secrets.token_hex(8)
            fname = aid + ext
            (ATTACH_DIR / fname).write_bytes(raw)
            conn.execute(
                """INSERT INTO ticket_attachments (id, ticket_id, steamid64, filename, mime, size, created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (aid, tid, sid, fname, mime, len(raw), now()),
            )
        conn.commit()
        threading.Thread(
            target=send_ticket_mail, args=(subject, body, sid, tid), daemon=True
        ).start()
        self.send_json({"ok": True, "id": tid})

    def create_thread(self, conn, sid, data):
        if not rate_ok(sid, "forum-thread", 3, 600):
            self.send_json({"error": "Too many threads. Try again later."}, 429)
            return
        title = str(data.get("title", "")).strip()[:120]
        body = str(data.get("body", "")).strip()[:5000]
        cat = str(data.get("category", "general"))
        if cat not in FORUM_CATEGORIES:
            cat = "general"
        if len(title) < 5 or len(body) < 10:
            self.send_json({"error": "title (5+ chars) and post (10+ chars) are required"}, 400)
            return
        tid = secrets.token_hex(8)
        st = now()
        conn.execute(
            """INSERT INTO forum_threads (id, steamid64, category, title, body, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?)""",
            (tid, sid, cat, title, body, st, st),
        )
        conn.commit()
        self.send_json({"ok": True, "id": tid})

    def reply_thread(self, conn, sid, tid, data):
        if not rate_ok(sid, "forum-reply", 10, 600):
            self.send_json({"error": "Too many replies. Try again later."}, 429)
            return
        row = conn.execute("SELECT * FROM forum_threads WHERE id=?", (tid,)).fetchone()
        if not row:
            self.send_json({"error": "thread not found"}, 404)
            return
        if row["locked"]:
            self.send_json({"error": "this thread is locked"}, 403)
            return
        body = str(data.get("body", "")).strip()[:3000]
        if len(body) < 2:
            self.send_json({"error": "reply is too short"}, 400)
            return
        st = now()
        conn.execute(
            "INSERT INTO forum_posts (id, thread_id, steamid64, body, created_at) VALUES (?,?,?,?,?)",
            (secrets.token_hex(8), tid, sid, body, st),
        )
        conn.execute("UPDATE forum_threads SET updated_at=? WHERE id=?", (st, tid))
        conn.commit()
        self.send_json({"ok": True})

    def match_veto_action(self, conn, sid, mid, data):
        match = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        if not match:
            self.send_json({"error": "match not found"}, 404)
            return
        if match["state"] != "veto":
            self.send_json({"error": "map veto is not open for this match"}, 409)
            return
        mp = conn.execute(
            "SELECT * FROM match_players WHERE match_id=? AND steamid64=?", (mid, sid)
        ).fetchone()
        if not mp:
            self.send_json({"error": "you were not in this match"}, 403)
            return
        v = veto_state(conn, mid, sid)
        if not v["available"]:
            self.send_json({"error": v.get("reason") or "veto unavailable"}, 409)
            return
        if v["complete"]:
            self.send_json({"error": "veto already finished"}, 409)
            return
        if not v["yourTurn"]:
            self.send_json({"error": "not your team's veto turn"}, 403)
            return
        if not v.get("canAct"):
            self.send_json({"error": "only the team captain can ban or pick"}, 403)
            return
        is_pick = v["phase"] == "pick"
        action = "pick" if is_pick else "ban"
        map_name = str(data.get("map", ""))
        if map_name not in v["remaining"]:
            self.send_json({"error": "map is not available"}, 400)
            return
        cur = conn.execute(
            """INSERT INTO match_veto (match_id, steamid64, team, action, map, created_at)
               SELECT ?,?,?,?,?,?
               WHERE NOT EXISTS (SELECT 1 FROM match_veto WHERE match_id=? AND map=?)
                 AND (SELECT COUNT(*) FROM match_veto WHERE match_id=?)=?""",
            (mid, sid, mp["team"], action, map_name, now(), mid, map_name, mid, len(v["actions"])),
        )
        if cur.rowcount == 0:
            conn.rollback()
            self.send_json({"error": "Veto changed. Refresh and try again."}, 409)
            return
        left = list(v["remaining"]) if is_pick else [m for m in v["remaining"] if m != map_name]
        provision = ""
        push_mid = ""
        # Alternating bans leave two maps; the next captain picks the final map.
        # The picking team starts on the T side.
        finalize = is_pick or len(left) <= 1
        if finalize:
            region = str(match["region"] or "").strip().upper()
            if region not in PLAY_REGIONS:
                region = match_region(conn, mid, "NA")
            srv = reserved_server(conn, match["server_id"] or "") or assign_server(conn, region)
            if not srv:
                conn.rollback()
                self.send_json({
                    "error": "No game server is online for this match right now. Try again once a server is available.",
                    "serverReady": False,
                }, 409)
                return
            chosen_map = map_name if is_pick else (left[0] if left else "")
            if not chosen_map:
                conn.rollback()
                self.send_json({"error": "no map selected"}, 409)
                return
            t_start_team = mp["team"] if is_pick else (mp["team"] or "")
            if srv.get("provider") == "dathost":
                # The cloud server is created after the veto; the worker fills in
                # server_addr/connect_url once DatHost reports it ready.
                conn.execute(
                    """UPDATE matches SET map=?, state='active', region=?, server_id=?, server_addr='', connect_url='',
                       t_start_team=?, provision_state='queued', provision_error='', cancel_reason='',
                       provision_updated_at=?, active_deadline=0 WHERE id=?""",
                    (chosen_map, region, srv["id"], t_start_team, now(), mid),
                )
                provision = mid
            else:
                cu = srv["connect_url"] or (("steam://connect/" + srv["addr"]) if srv["addr"] else "")
                import matchmaker
                conn.execute(
                    """UPDATE matches SET map=?, state='active', region=?, server_id=?, server_addr=?, connect_url=?,
                       t_start_team=?, provision_state='', active_deadline=? WHERE id=?""",
                    (chosen_map, region, srv["id"], srv["addr"], cu, t_start_team, now() + matchmaker.ACTIVE_WINDOW, mid),
                )
                push_mid = mid
        conn.commit()
        if provision:
            import dathost
            dathost.wake()
        if push_mid:
            import cs2_rcon
            threading.Thread(target=cs2_rcon.push_match_start, args=(push_mid,), daemon=True).start()
        self.send_json({"ok": True, "veto": veto_state(conn, mid, sid)})

    def match_report(self, conn, sid, mid, data):
        row = conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        if not row:
            self.send_json({"error": "match not found"}, 404)
            return
        if row["state"] != "active":
            self.send_json({"error": "match is not in play"}, 409)
            return
        mp = conn.execute(
            "SELECT * FROM match_players WHERE match_id=? AND steamid64=?", (mid, sid)
        ).fetchone()
        if not mp:
            self.send_json({"error": "you were not in this match"}, 403)
            return
        if mp["confirmed"]:
            self.send_json({"error": "already submitted"}, 409)
            return
        def num(key, cast=float, lo=0, hi=9999):
            try:
                v = cast(data.get(key, 0))
                return max(lo, min(hi, v))
            except Exception:
                return 0
        res = str(data.get("result", "")).upper()
        if res not in ("W", "L", "D"):
            self.send_json({"error": "result must be W, L or D"}, 400)
            return
        team = mp["team"] or (mp["pair_key"] or "") or (
            row["pair_key"] if row["mode"] == "duo" and row["pair_key"] else "player:" + sid
        )
        # Player reports are stat claims only. They never write team results or
        # move ELO; only the authenticated game server result is authoritative.
        agreed = conn.execute(
            "SELECT result FROM match_results WHERE match_id=? AND team=? AND reported_by='server'", (mid, team)
        ).fetchone()
        if agreed and agreed["result"] != res:
            self.send_json({"error": "Result conflicts with the server result"}, 409)
            return
        conn.execute(
            """UPDATE match_players SET result=?, kills=?, deaths=?, assists=?, adr=?,
               hs_pct=?, kast=?, rating=?, confirmed=1 WHERE match_id=? AND steamid64=?""",
            (
                res, num("kills", int), num("deaths", int), num("assists", int),
                round(num("adr"), 1), round(min(num("hs_pct"), 100), 1),
                round(min(num("kast"), 100), 1), round(min(num("rating"), 99), 2), mid, sid,
            ),
        )
        conn.commit()
        pending = conn.execute(
            "SELECT COUNT(*) FROM match_players WHERE match_id=? AND confirmed=0", (mid,)
        ).fetchone()[0]
        if pending == 0:
            # A late player report can complete a match whose server result is ready.
            self.finalize_match(conn, mid)
        finalized = conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()["state"] == "finished"
        self.send_json({"ok": True, "finalized": finalized})

    def finalize_match(self, conn, mid):
        rows = conn.execute("SELECT * FROM match_players WHERE match_id=?", (mid,)).fetchall()
        if not rows:
            return
        match = conn.execute("SELECT mode, pair_key FROM matches WHERE id=?", (mid,)).fetchone()
        if not match:
            return
        # Only game-server results can finalize a match. Every player must hold
        # the server result for their team, so self-reported rows cannot move ELO.
        server_results = {
            r["team"]: r["result"] for r in conn.execute(
                "SELECT team, result FROM match_results WHERE match_id=? AND reported_by='server'", (mid,)
            )
        }
        if not server_results:
            return
        for r in rows:
            qm, pk = match_player_elo_mode(r, match)
            pair_key = pk if qm == "duo" else ""
            if qm == "" and match["mode"] == "duo" and match["pair_key"]:
                pair_key = match["pair_key"]
            key = r["team"] or pair_key or ("player:" + r["steamid64"])
            expected = server_results.get(pair_key) if (pair_key and pair_key in server_results) else server_results.get(key)
            if expected != r["result"]:
                return
        st = now()
        # Claim the finalization atomically. A second caller sees zero rows and stops,
        # so ELO is never applied twice.
        claimed = conn.execute(
            "UPDATE matches SET state='finished', ended_at=? WHERE id=? AND state<>'finished'",
            (st, mid),
        )
        if claimed.rowcount == 0:
            return
        # The match is over: release formed lobbies so players can queue again cleanly.
        import matchmaker
        matchmaker.release_lobbies(conn, mid)

        # Pre-match registration decides each player's queue type and locked delta.
        # ONE unified ELO per player: every confirmed match moves users.elo.
        #   solo-registered -> +35 win / -35 loss
        #   duo-registered  -> +20 win / -50 loss
        # Each player only moves their own ELO; other lobby players use their own rule.
        for r in rows:
            sid = r["steamid64"]
            qm, pk = match_player_elo_mode(r, match)
            if qm == "":
                # Legacy unregistered mode='duo' match without a pair key stays unrated.
                continue
            result = r["result"]
            if result not in ("W", "L", "D"):
                continue
            before = conn.execute(
                "SELECT elo, peak_elo FROM users WHERE steamid64=?", (sid,)
            ).fetchone()
            if not before:
                continue
            win_delta, loss_delta = match_player_deltas(r, qm)
            delta = win_delta if result == "W" else (loss_delta if result == "L" else 0)
            after = max(ELO_FLOOR, before["elo"] + delta)
            conn.execute(
                "UPDATE users SET elo=?, peak_elo=?, last_seen_at=? WHERE steamid64=?",
                (after, max(before["peak_elo"], after), st, sid),
            )
            conn.execute(
                "UPDATE match_players SET elo_before=?, elo_after=? WHERE match_id=? AND steamid64=?",
                (before["elo"], after, mid, sid),
            )
            conn.execute(
                "INSERT INTO elo_history (steamid64, match_id, mode, pair_key, elo, recorded_at) VALUES (?,?,?,?,?,?)",
                (sid, mid, qm, (pk if qm == "duo" else ""), after, st),
            )
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
            ("system", "match-finalized", mid + " mode=" + (match["mode"] or ""), st),
        )
        conn.commit()


def cleanup_storage():
    """Remove old orphaned files; never touches rows or recent uploads."""
    try:
        cutoff = now() - 30 * 86400
        with connect() as conn:
            known_bg = {r["filename"] for r in conn.execute("SELECT filename FROM profile_backgrounds")}
            known_att = {r["filename"] for r in conn.execute("SELECT filename FROM ticket_attachments")}
        for directory, known in ((BG_DIR, known_bg), (ATTACH_DIR, known_att)):
            for f in directory.iterdir():
                try:
                    if f.is_file() and f.name not in known and f.stat().st_mtime < cutoff:
                        f.unlink()
                except OSError:
                    pass
        prune_dir(STEAM_IMG_DIR, 250, 120 * 1024 * 1024)
    except Exception:
        pass


def send_ticket_mail(subject: str, body: str, steamid: str, ticket_id: str):
    ok = support_ticket_mail(subject, body, steamid, ticket_id)
    if not ok:
        ok = support_ticket_mail(subject, body, steamid, ticket_id)
    if not ok:
        try:
            with connect() as conn:
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                    ("system", "ticket-email-failed", ticket_id, now()),
                )
                conn.commit()
        except Exception:
            pass


def housekeeping():
    while True:
        try:
            with connect() as conn:
                conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))
                conn.execute("DELETE FROM voice_signals WHERE created_at < ?", (now() - 120,))
                conn.execute("DELETE FROM openid_nonces WHERE created_at < ?", (now() - 900,))
                conn.commit()
        except Exception:
            pass
        cleanup_storage()
        time.sleep(6 * 3600)


def main():
    host = CFG["HOST"]
    port = int(CFG["PORT"])
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    cleanup_storage()
    threading.Thread(target=refresh_steam_names, daemon=True).start()
    threading.Thread(target=steam_sync_loop, daemon=True).start()
    threading.Thread(target=housekeeping, daemon=True).start()
    import dathost
    import matchmaker
    threading.Thread(target=matchmaker.loop, daemon=True).start()
    threading.Thread(target=dathost.worker_loop, daemon=True).start()
    sys.stderr.write(f"[queued] listening on {host}:{port} public={BASE}\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
