"""Steam OpenID 2.0 sign-in (real SteamID64 only; no passwords, no Google)."""
from __future__ import annotations

import json
import re
import secrets
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from config import CFG

OPENID_URL = "https://steamcommunity.com/openid/login"
STEAM_ID_RE = re.compile(r"^https?://steamcommunity\.com/openid/id/(\d{17})$")
SESSION_COOKIE = "q_session"


def login_redirect(base: str, next_path: str = "/lobby") -> str:
    params = {
        "openid.ns": "http://specs.openid.net/auth/2.0",
        "openid.mode": "checkid_setup",
        "openid.return_to": f"{base}/api/auth/steam/callback?next={urllib.parse.quote(next_path, safe='')}",
        "openid.realm": base,
        "openid.identity": "http://specs.openid.net/auth/2.0/identifier_select",
        "openid.claimed_id": "http://specs.openid.net/auth/2.0/identifier_select",
    }
    return OPENID_URL + "?" + urllib.parse.urlencode(params)


def verify_openid(query: dict[str, str], base: str) -> str | None:
    """Validate with Steam's check_authentication endpoint; return SteamID64 or None."""
    required = (
        "openid.ns",
        "openid.mode",
        "openid.op_endpoint",
        "openid.claimed_id",
        "openid.identity",
        "openid.return_to",
        "openid.response_nonce",
        "openid.assoc_handle",
        "openid.signed",
        "openid.sig",
    )
    if any(not query.get(k) for k in required):
        return None
    if query.get("openid.ns") != "http://specs.openid.net/auth/2.0":
        return None
    if query.get("openid.mode") != "id_res":
        return None
    if query.get("openid.op_endpoint") != OPENID_URL:
        return None
    m = STEAM_ID_RE.match(query.get("openid.claimed_id", ""))
    if not m or query.get("openid.identity") != query.get("openid.claimed_id"):
        return None
    return_to = query.get("openid.return_to", "")
    if not return_to.startswith(base + "/api/auth/steam/callback"):
        return None

    verification = {k: v for k, v in query.items() if k.startswith("openid.")}
    verification["openid.mode"] = "check_authentication"
    body = urllib.parse.urlencode(verification).encode("utf-8")
    req = urllib.request.Request(
        OPENID_URL,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Queued/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            text = resp.read(4096).decode("utf-8", "replace")
    except Exception:
        return None
    fields = dict(line.split(":", 1) for line in text.splitlines() if ":" in line)
    if fields.get("is_valid", "").strip().lower() != "true":
        return None
    return m.group(1)


def fetch_steam_profile(steamid64: str) -> dict:
    """Fetch real public Steam profile info (name, avatar) with no key required.

    STEAM_API_KEY is optional enrichment for country and profile URL; Steam's
    public profile XML provides the real display name and avatar for public
    profiles even when no API key is configured.
    """
    import xml.etree.ElementTree as ET

    out: dict[str, str] = {}
    key = CFG.get("STEAM_API_KEY", "")
    if key:
        url = (
            "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/?"
            + urllib.parse.urlencode({"key": key, "steamids": steamid64})
        )
        try:
            with urllib.request.urlopen(url, timeout=6) as resp:
                data = json.loads(resp.read(65536).decode("utf-8"))
            players = data.get("response", {}).get("players", [])
            if players:
                p = players[0]
                out = {
                    "display_name": str(p.get("personaname", ""))[:64],
                    "avatar": str(p.get("avatarfull", ""))[:300],
                    "country": str(p.get("loccountrycode", ""))[:8],
                    "steam_profile_url": str(p.get("profileurl", ""))[:300],
                }
        except Exception:
            pass

    # The public XML profile can briefly time out or rate-limit during sign-in
    # bursts; retry once so new accounts still get their real name/avatar.
    for attempt in range(2):
        try:
            req = urllib.request.Request(
                f"https://steamcommunity.com/profiles/{steamid64}/?xml=1",
                headers={"User-Agent": "Queued/1.0"},
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                root = ET.fromstring(resp.read(131072))
            name = (root.findtext("steamID") or "").strip()
            avatar = (
                (root.findtext("avatarFull") or root.findtext("avatarMedium") or root.findtext("avatarIcon") or "")
            ).strip()
            vanity = (root.findtext("customURL") or "").strip()
            if name and not out.get("display_name"):
                out["display_name"] = name[:64]
            if avatar.startswith("https://") and not out.get("avatar"):
                out["avatar"] = avatar[:300]
            if vanity and not out.get("steam_profile_url"):
                out["steam_profile_url"] = "https://steamcommunity.com/id/" + urllib.parse.quote(vanity, safe="")
            if out.get("display_name") and out.get("avatar"):
                break
        except Exception:
            if attempt == 0:
                time.sleep(0.4)
    return out


def new_session() -> str:
    return secrets.token_urlsafe(32)


def cookie_header(token: str, max_age: int, secure: bool) -> str:
    parts = [
        f"{SESSION_COOKIE}={token}",
        "Path=/",
        "HttpOnly",
        "SameSite=Lax",
        f"Max-Age={max_age}",
    ]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)
