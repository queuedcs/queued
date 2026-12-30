"""Queued configuration. Secrets are read from owner/queued.env (never from source)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OWNER = ROOT / "owner"
DATA = ROOT / "data"
STATIC = ROOT / "static"
ENV_FILE = OWNER / "queued.env"
DB_FILE = DATA / "queued.db"
SECRETS_FILE = OWNER / "secrets.json"

DEFAULTS = {
    "HOST": "127.0.0.1",
    "PORT": "8798",
    "PUBLIC_BASE": "http://127.0.0.1:8798",
    "STEAM_API_KEY": "",
    "CSST_API_KEY": "",
    "STRIPE_WEBHOOK_SECRET": "",
    "STRIPE_SECRET_KEY": "",
    "STRIPE_PRICE_PLUS": "",
    "DISCORD_CLIENT_ID": "",
    "DISCORD_CLIENT_SECRET": "",
    "DISCORD_REDIRECT_URI": "",
    "DATHOST_EMAIL": "",
    "DATHOST_PASSWORD": "",
    "DATHOST_API_BASE": "https://dathost.com/api/0.1",
    "DATHOST_LOCATION_NA": "dallas",
    "DATHOST_LOCATION_EU": "dusseldorf",
    "DATHOST_LOCATION_ASIA": "singapore",
    "DATHOST_SLOTS": "11",
    "DATHOST_POOL_MAX_MATCHES": "25",
    "DATHOST_AUTOSTOP_MINUTES": "15",
    "DATHOST_CONNECT_TIME": "300",
    "DATHOST_START_COUNTDOWN": "20",
    "SERVER_API_KEY": "",
    "CS2_RCON_PASSWORD": "",
    "SMTP_HOST": "smtp.gmail.com",
    "SMTP_PORT": "587",
    "SMTP_USER": "",
    "SMTP_APP_PASSWORD": "",
    "SUPPORT_EMAIL": "queuedcs@gmail.com",
    "STRIPE_PAYMENT_LINK_DUO": "",
    "STRIPE_PAYMENT_LINK_PLUS": "",
    "STRIPE_PAYMENT_LINK_COSMETICS": "",
    "PLUS_PRICE_LABEL": "$3.99/mo",
    "PLUS_PRICE_CENTS": "399",
    "GOOGLE_SITE_VERIFICATION": "",
    "BING_SITE_VERIFICATION": "",
    "SEARCH_INTERVAL_SECONDS": "4",
    "SESSION_DAYS": "90",
    "PRIVATE_ACCESS_KEY": "",
    "CREATOR_STEAMID64": "",
    "STAFF_STEAMID64": "",
    "STAFF_TITLE": "Staff",
}


SECRET_KEYS = (
    "STEAM_API_KEY",
    "CSST_API_KEY",
    "STRIPE_WEBHOOK_SECRET",
    "STRIPE_SECRET_KEY",
    "STRIPE_PRICE_PLUS",
    "DISCORD_CLIENT_ID",
    "DISCORD_CLIENT_SECRET",
    "DISCORD_REDIRECT_URI",
    "DATHOST_EMAIL", "DATHOST_PASSWORD", "SERVER_API_KEY", "CS2_RCON_PASSWORD",
    "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_APP_PASSWORD", "SUPPORT_EMAIL",
    "STRIPE_PAYMENT_LINK_DUO",
    "STRIPE_PAYMENT_LINK_PLUS",
    "STRIPE_PAYMENT_LINK_COSMETICS",
    "COFOUNDER_STEAMID64",
)


def _secrets_data() -> dict | None:
    """Owner secrets, in priority order; None when nothing is available.

    1. $CREDENTIALS_DIRECTORY/queued-secrets - plaintext delivered by systemd
       from the encrypted vault (owner/secrets.cred) to queued.service only.
    2. SECRETS_FILE (owner/secrets.json) - legacy plaintext, dev and tests.
    3. Encrypted vault next to SECRETS_FILE (owner/secrets.cred) decrypted on
       demand for owner tooling running outside systemd (e.g. Owner Console).
    """
    import json
    cred_dir = os.environ.get("CREDENTIALS_DIRECTORY", "")
    if cred_dir:
        try:
            cred = Path(cred_dir) / "queued-secrets"
            if cred.is_file():
                data = json.loads(cred.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    if SECRETS_FILE.exists():
        try:
            data = json.loads(SECRETS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    vault = SECRETS_FILE.with_suffix(".cred")
    if vault.exists():
        try:
            import secretstore
            return secretstore.load(vault)
        except Exception:
            pass
    return None


def load_env() -> dict[str, str]:
    """Parse owner/queued.env (KEY=VALUE lines). No secrets are ever logged."""
    cfg = {k: v for k, v in DEFAULTS.items() if " " not in k}
    if ENV_FILE.exists():
        for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            cfg[key.strip()] = val.strip().strip('"').strip("'")
    # Encrypted vault (or legacy secrets.json) written by the owner helpers.
    data = _secrets_data()
    if isinstance(data, dict):
        for key in SECRET_KEYS:
            if data.get(key):
                cfg[key] = str(data[key]).strip()
    # Compatibility: older deployments used COFOUNDER_STEAMID64 for operations
    # staff. Read it once and keep only the neutral STAFF_STEAMID64 key in CFG.
    legacy_staff = cfg.pop("COFOUNDER_STEAMID64", "")
    if not cfg.get("STAFF_STEAMID64") and legacy_staff:
        cfg["STAFF_STEAMID64"] = legacy_staff
    for key in ("HOST", "PUBLIC_BASE", "PRIVATE_ACCESS_KEY"):
        if key in os.environ:
            cfg[key] = os.environ[key]
    # A valid PORT environment value wins. Ignore empty or out-of-range values
    # such as PORT=0, so the configured port is never replaced by a random one.
    if "PORT" in os.environ:
        try:
            env_port = int(str(os.environ["PORT"]).strip())
        except ValueError:
            env_port = 0
        if 1 <= env_port <= 65535:
            cfg["PORT"] = str(env_port)
    return cfg


CFG = load_env()

SEASONS = [
    {"id": 1, "name": "Season One", "start": "2027-01-01T00:00:00+00:00", "end": "2027-03-30T23:59:59+00:00"},
]


def season_info() -> dict:
    from datetime import datetime, timezone
    nowd = datetime.now(timezone.utc)
    chosen = None
    for s in SEASONS:
        start = datetime.fromisoformat(s["start"])
        end = datetime.fromisoformat(s["end"])
        state = "upcoming" if nowd < start else ("ended" if nowd > end else "active")
        info = {
            **s, "state": state, "startsAt": s["start"], "endsAt": s["end"],
            "startsLabel": start.strftime("%B %Y"),
            "endsLabel": end.strftime("%B %Y"),
        }
        if state == "active":
            return info
        if state == "upcoming" and (chosen is None or chosen["state"] != "upcoming"):
            chosen = info
        elif chosen is None:
            chosen = info
    return chosen or {}


PLAY_REGIONS = ["NA", "EU", "ASIA"]
REGIONS = ["NA", "EU", "ASIA", "ALL"]
MODES = ["solo", "duo"]
MAP_POOL = ["Mirage", "Inferno", "Nuke", "Ancient", "Anubis", "Dust II", "Train", "Overpass", "Cache", "Cobblestone"]

# Season rank reward catalog (configuration, not player-owned inventory).
# Owner can override by editing owner/rewards.json; rewards are only shown as
# earned when a real player has confirmed matches AND holds that ladder place.
REWARD_FILE = OWNER / "rewards.json"
# Field-Tested skins with Steam Community Market lows checked Dec 2026, so the
# ladder descends realistically from ~$21 to ~$2. Values are snapshots, not
# live quotes: the owner rechecks the real price before awarding at season end.
DEFAULT_REWARDS = [
    {"place": 1, "skin": "Glock-18 | Water Elemental (FT)", "value": "~$21", "image": "/assets/rewards/glock-water-elemental.png"},
    {"place": 2, "skin": "Desert Eagle | Kumicho Dragon (FT)", "value": "~$18", "image": "/assets/rewards/deagle-kumicho-dragon.png"},
    {"place": 3, "skin": "AK-47 | Frontside Misty (FT)", "value": "~$16", "image": "/assets/rewards/ak-frontside-misty.png"},
    {"place": 4, "skin": "M4A4 | Desolate Space (FT)", "value": "~$15", "image": "/assets/rewards/m4a4-desolate-space.png"},
    {"place": 5, "skin": "AK-47 | Point Disarray (FT)", "value": "~$13", "image": "/assets/rewards/ak-point-disarray.png"},
    {"place": 6, "skin": "AWP | Fever Dream (FT)", "value": "~$12", "image": "/assets/rewards/awp-fever-dream.png"},
    {"place": 7, "skin": "M4A1-S | Nightmare (FT)", "value": "~$10", "image": "/assets/rewards/m4a1s-nightmare.png"},
    {"place": 8, "skin": "AK-47 | Phantom Disruptor (FT)", "value": "~$6", "image": "/assets/rewards/ak-phantom-disruptor.png"},
    {"place": 9, "skin": "AK-47 | Slate (FT)", "value": "~$5", "image": "/assets/rewards/ak-slate.png"},
    {"place": 10, "skin": "AWP | Worm God (FT)", "value": "~$2", "image": "/assets/rewards/awp-worm-god.png"},
]


def rank_rewards() -> list[dict]:
    # Values are owner-set targets, not live market prices. Confirm the real
    # price (Steam Community Market / CSFloat) at award time before gifting.
    import json
    rows = list(DEFAULT_REWARDS)
    if REWARD_FILE.exists():
        try:
            data = json.loads(REWARD_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                custom = [r for r in data if isinstance(r, dict) and r.get("place") and r.get("skin")]
                by_place = {int(r["place"]): r for r in rows}
                for c in custom:
                    place = int(c["place"])
                    merged = dict(by_place.get(place, {}))
                    merged.update(c)
                    merged["place"] = place
                    by_place[place] = merged
                rows = [by_place[p] for p in sorted(by_place)]
        except Exception:
            pass
    out = []
    for r in rows:
        img = str(r.get("image", "")).strip()
        out.append({
            "place": int(r["place"]), "skin": str(r["skin"])[:80],
            "value": str(r.get("value", ""))[:40],
            "image": img if img.startswith("/assets/rewards/") else "",
        })
    return out


# ---- ELO rules (single source of truth for server, UI and owner console) ----
ELO_START = 1000            # every account starts at 1,000 ELO (Tier 1)
ELO_FLOOR = 100             # ELO can never drop below 100
ELO_RANGE = 3000            # queue only matches individuals within 3,000 ELO of each other
SOLO_WIN = 35               # solo-queued player: flat +35 win / -35 loss on their ELO
SOLO_LOSS = -35
DUO_WIN = 20                # players queued as a duo: +20 win / -50 loss on the same player ELO
DUO_LOSS = -50
STREAK_MIN = 3              # wins or losses in a row before a profile streak is shown
RANK_STEP = 1000            # rank design advances every 1,000 ELO
RANK_TIERS = 15             # 15 tiers: 1K .. 15K (one design per 1,000 ELO)

# Rank designs are computed from live ELO at read time. One design per 1,000 ELO
# from 1,000 (Tier 1) through 15,000 (Tier 15); below 1,000 is Unranked.
# Colourway matches the home ELO ladder example: greyish light blue -> light blue ->
# dark blue -> gold at the top. Rank badges glow from Tier 8 (mid ladder) upward.
RANKS = [
    (0, "Unranked", "#7f95b3"),
    (1000, "Recruit", "#9aa9bd"),
    (2000, "Contender", "#93a8c6"),
    (3000, "Challenger", "#8ba7cf"),
    (4000, "Elite", "#83a9dc"),
    (5000, "Master", "#7fb6f0"),
    (6000, "Apex", "#6cb4ff"),
    (7000, "Veteran", "#5aa6f4"),
    (8000, "Vanguard", "#4898e6"),
    (9000, "Legend", "#3989d8"),
    (10000, "Mythic", "#2f78c8"),
    (11000, "Ascendant", "#2567b0"),
    (12000, "Immortal", "#1e5896"),
    (13000, "Paragon", "#a07d38"),
    (14000, "Sovereign", "#c8a55e"),
    (15000, "Supreme", "#efd48a"),
]


def _load_json_list(filename: str, defaults: list) -> list:
    import json
    rows = defaults
    p = OWNER / filename
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                rows = [r for r in data if isinstance(r, dict)]
        except Exception:
            pass
    return rows


DEFAULT_BACKDROPS = [
    {"city": "Mirage", "site": "A", "image": "", "credit": ""},
    {"city": "Inferno", "site": "B", "image": "", "credit": ""},
    {"city": "Nuke", "site": "A", "image": "", "credit": ""},
    {"city": "Ancient", "site": "B", "image": "", "credit": ""},
    {"city": "Anubis", "site": "A", "image": "", "credit": ""},
    {"city": "Dust II", "site": "A", "image": "", "credit": ""},
    {"city": "Train", "site": "B", "image": "", "credit": ""},
    {"city": "Overpass", "site": "A", "image": "", "credit": ""},
    {"city": "Cache", "site": "B", "image": "", "credit": ""},
    {"city": "Cobblestone", "site": "A", "image": "", "credit": ""},
]


def cosmetic_prices() -> dict:
    """Stripe price IDs per cosmetic, from owner/cosmetic_prices.json."""
    import json
    p = OWNER / "cosmetic_prices.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if str(v).startswith("price_")}


def cosmetic_links() -> dict:
    """Optional per-cosmetic Stripe Payment Links from owner/cosmetic_links.json."""
    import json
    p = OWNER / "cosmetic_links.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if str(v).startswith("https://")}


def backdrops() -> list[dict]:
    out = []
    for r in _load_json_list("backdrops.json", DEFAULT_BACKDROPS):
        img = str(r.get("image", "")).strip()
        if not img or not (img.startswith("/assets/backdrops/") or img.startswith("https://")):
            continue
        out.append({"city": str(r.get("city", "Map"))[:40], "site": str(r.get("site", ""))[:40],
                    "image": img, "credit": str(r.get("credit", ""))[:120]})
    return out


def rank_index(elo) -> int:
    """Tier index for an ELO value: 0 = Unranked, 1..15 = one design per 1,000 ELO (1K..15K)."""
    try:
        value = float(elo or 0)
    except (TypeError, ValueError):
        value = 0.0
    tier = 0
    for i, (threshold, _label, _tint) in enumerate(RANKS):
        if value >= threshold:
            tier = i
    return tier


def rank_for(elo: int) -> tuple[str, str]:
    _threshold, name, color = RANKS[rank_index(elo)]
    return name, color


def rank_ladder() -> list[dict]:
    """Public rank ladder (tier 0 = Unranked, tiers 1..15 at 1,000 ELO steps up to 15,000)."""
    return [
        {"tier": i, "threshold": threshold, "name": label, "color": tint}
        for i, (threshold, label, tint) in enumerate(RANKS)
    ]


def elo_delta(mode: str, result: str) -> int:
    """Flat ELO movement for a confirmed result: solo +35/-35, duo-queued +20/-50, draw 0."""
    res = str(result or "").upper()
    if res == "W":
        return DUO_WIN if mode == "duo" else SOLO_WIN
    if res == "L":
        return DUO_LOSS if mode == "duo" else SOLO_LOSS
    return 0
