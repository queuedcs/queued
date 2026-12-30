#!/usr/bin/env python3
"""Owner-only: save optional integration credentials with hidden prompts.

Run on the Linux host with a TTY so secrets never echo:
  ssh -t agentbox "python3 ~/queued/owner/set_integrations.py"
  python3 owner/set_integrations.py --status

Secrets go to the encrypted vault owner/secrets.cred (systemd-creds, user+host
bound, chmod 600) and never print. Blank input keeps the existing value. Nothing
is sent anywhere except optional verification calls to Stripe / Discord / SMTP /
CSST / Steam APIs. A plaintext .json path still works for tests/dev.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import smtplib
import ssl
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import secretstore  # noqa: E402
DEFAULT_SECRETS = ROOT / "owner" / "secrets.cred"

SECRET_KEYS = (
    "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_PRICE_PLUS",
    "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "DISCORD_REDIRECT_URI",
    "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_APP_PASSWORD", "SUPPORT_EMAIL",
    "CSST_API_KEY", "STEAM_API_KEY",
)


def load_secrets(path: Path) -> dict:
    """Read the encrypted vault (.cred) or a legacy plaintext JSON file (.json)."""
    return secretstore.load(Path(path))


def effective_secrets(data: dict) -> dict:
    """Merge secrets.json with effective config/env values for display + defaults."""
    out = dict(data)
    try:
        from config import CFG
    except Exception:
        CFG = {}
    for key in SECRET_KEYS:
        if not str(out.get(key) or "").strip() and str(CFG.get(key) or "").strip():
            out[key] = str(CFG.get(key))
    return out


def save_secrets(path: Path, updates: dict) -> list[str]:
    """Merge updates into the encrypted vault (or legacy .json), mode 600; returns changed key names."""
    path = Path(path)
    data = load_secrets(path)
    changed = []
    for key, value in updates.items():
        if key not in SECRET_KEYS:
            continue
        value = str(value or "").strip()
        if not value:
            continue
        if data.get(key) != value:
            data[key] = value
            changed.append(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    secretstore.save(path, data)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return sorted(changed)


def mask_status(data: dict, key: str) -> str:
    return "SET" if str(data.get(key) or "").strip() else "missing"


def print_status(data: dict) -> None:
    print("Stripe secret key:      " + mask_status(data, "STRIPE_SECRET_KEY"))
    print("Stripe webhook secret:  " + mask_status(data, "STRIPE_WEBHOOK_SECRET"))
    print("Stripe Plus price:      " + mask_status(data, "STRIPE_PRICE_PLUS"))
    print("Discord client ID:      " + mask_status(data, "DISCORD_CLIENT_ID"))
    print("Discord client secret:  " + mask_status(data, "DISCORD_CLIENT_SECRET"))
    print("Discord redirect URI:   " + (str(data.get("DISCORD_REDIRECT_URI") or "").strip() or "default (BASE/api/auth/discord/callback)"))
    print("SMTP user:              " + mask_status(data, "SMTP_USER"))
    print("SMTP app password:      " + mask_status(data, "SMTP_APP_PASSWORD"))
    print("SMTP host/port:         " + str(data.get("SMTP_HOST") or "smtp.gmail.com") + ":" + str(data.get("SMTP_PORT") or "587"))
    print("Support email:          " + (str(data.get("SUPPORT_EMAIL") or "").strip() or "default"))
    print("CSST API key:           " + mask_status(data, "CSST_API_KEY"))
    print("Steam Web API key:      " + mask_status(data, "STEAM_API_KEY"))


def ask_text(label: str, current: str = "") -> str:
    shown = (" [" + current + "]") if current else ""
    try:
        value = input(label + shown + ": ").strip()
    except EOFError:
        return ""
    return value or current


def ask_secret(label: str, has_current: bool) -> str:
    suffix = " (leave blank to keep existing)" if has_current else " (leave blank to skip)"
    try:
        return getpass.getpass(label + suffix + ": ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def confirm(label: str) -> bool:
    try:
        return input(label + " [y/N]: ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def verify_stripe(key: str, price: str) -> tuple[bool, str]:
    if not key or not price:
        return False, "secret key or price missing"
    url = "https://api.stripe.com/v1/prices/" + urllib.parse.quote(price, safe="")
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + key, "User-Agent": "Queued/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read(65536).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return False, "Stripe HTTP " + str(exc.code)
    except Exception as exc:
        return False, type(exc).__name__
    if data.get("id") != price:
        return False, "price lookup returned a different id"
    rec = data.get("recurring") or {}
    return True, "price " + price + " " + str(data.get("currency", "")) + " " + str(data.get("unit_amount", "")) + " interval=" + str(rec.get("interval", ""))


def verify_smtp(host: str, port: str, user: str, password: str) -> tuple[bool, str]:
    if not user or not password:
        return False, "SMTP user/password missing"
    try:
        from mailer import smtp_connect
        with smtp_connect(host, int(port or "587"), timeout=15) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(user, password)
        return True, "SMTP login OK"
    except Exception as exc:
        return False, type(exc).__name__ + ": " + str(exc)[:120]


def verify_discord(cid: str) -> tuple[bool, str]:
    if not cid:
        return False, "client id missing"
    if not cid.isdigit():
        return False, "client id should be numeric"
    return True, "client id format OK"


def verify_csst(key: str) -> tuple[bool, str]:
    if not key:
        return False, "key missing"
    return True, "saved (API key will be checked on first .rip request)"


def verify_steam(key: str) -> tuple[bool, str]:
    if not key:
        return False, "key missing"
    if len(key) < 20:
        return False, "key looks too short"
    return True, "saved (Steam API key will be checked on first profile lookup)"


def configure_stripe(data: dict) -> dict:
    print("\nStripe payments — Payment Links only need the webhook signing secret.")
    print("The restricted secret key is optional (only needed for server-side Checkout).")
    price_cur = str(data.get("STRIPE_PRICE_PLUS") or "")
    key = ask_secret("Stripe restricted secret key (optional — leave blank to keep current)", bool(data.get("STRIPE_SECRET_KEY")))
    price = ask_text("Stripe recurring Plus price ID (price_...; optional)", price_cur).strip()
    webhook = ask_secret("Stripe webhook signing secret (whsec_...; required to fulfill payments)", bool(data.get("STRIPE_WEBHOOK_SECRET")))
    updates = {}
    if price:
        updates["STRIPE_PRICE_PLUS"] = price
    if key:
        updates["STRIPE_SECRET_KEY"] = key
    if webhook:
        if all(part.strip().startswith("whsec_") for part in webhook.split(",") if part.strip()):
            updates["STRIPE_WEBHOOK_SECRET"] = webhook
        else:
            print("Webhook secret must start with whsec_...; not saved.")
    candidate_price = updates.get("STRIPE_PRICE_PLUS", str(data.get("STRIPE_PRICE_PLUS") or ""))
    if key and price:
        ok, msg = verify_stripe(key, price)
        print("Stripe check:", msg)
        if not ok and not confirm("Stripe check failed — save key/price anyway?"):
            updates.pop("STRIPE_SECRET_KEY", None)
            updates.pop("STRIPE_PRICE_PLUS", None)
    elif key and not candidate_price:
        print("Saved Stripe secret key; add a price ID later if using server-side Checkout.")
    has_webhook = bool(updates.get("STRIPE_WEBHOOK_SECRET") or str(data.get("STRIPE_WEBHOOK_SECRET") or "").strip())
    if not has_webhook:
        print("Reminder: purchase links stay hidden and webhooks fail until the whsec_... signing secret is saved.")
    return updates


def configure_discord(data: dict) -> dict:
    print("\nDiscord OAuth — create an application at https://discord.com/developers/applications")
    print("Add redirect URL: https://www.queuedcs.com/api/auth/discord/callback")
    cid = ask_text("Discord Client ID", str(data.get("DISCORD_CLIENT_ID") or ""))
    secret = ask_secret("Discord Client Secret", bool(data.get("DISCORD_CLIENT_SECRET")))
    uri = ask_text("Discord Redirect URI", str(data.get("DISCORD_REDIRECT_URI") or "https://www.queuedcs.com/api/auth/discord/callback"))
    updates = {"DISCORD_CLIENT_ID": cid, "DISCORD_REDIRECT_URI": uri}
    if secret:
        updates["DISCORD_CLIENT_SECRET"] = secret
    if cid:
        ok, msg = verify_discord(cid)
        print("Discord check:", msg)
        if not ok and not confirm("Discord ID looks odd — save anyway?"):
            updates.pop("DISCORD_CLIENT_ID", None)
    return updates


def configure_smtp(data: dict) -> dict:
    print("\nSupport email — Gmail requires 2-Step Verification and an App Password (not your Google password).")
    host = ask_text("SMTP host", str(data.get("SMTP_HOST") or "smtp.gmail.com"))
    port = ask_text("SMTP port", str(data.get("SMTP_PORT") or "587"))
    user = ask_text("SMTP user (Gmail address)", str(data.get("SMTP_USER") or "queuedcs@gmail.com"))
    pwd = ask_secret("Gmail App Password", bool(data.get("SMTP_APP_PASSWORD")))
    support = ask_text("Support recipient email", str(data.get("SUPPORT_EMAIL") or "queuedcs@gmail.com"))
    updates = {"SMTP_HOST": host, "SMTP_PORT": port, "SMTP_USER": user, "SUPPORT_EMAIL": support}
    candidate_pwd = pwd or str(data.get("SMTP_APP_PASSWORD") or "")
    if user and candidate_pwd:
        ok, msg = verify_smtp(host, port, user, candidate_pwd)
        print("SMTP check:", msg)
        if ok:
            if pwd:
                updates["SMTP_APP_PASSWORD"] = pwd
        else:
            if not confirm("SMTP login failed — save anyway?"):
                updates.pop("SMTP_USER", None)
                updates.pop("SMTP_APP_PASSWORD", None)
            elif pwd:
                updates["SMTP_APP_PASSWORD"] = pwd
    elif pwd:
        updates["SMTP_APP_PASSWORD"] = pwd
    return updates


def configure_csst(data: dict) -> dict:
    print("\nCSST API key — optional; adds per-source (.rip steam/FACEIT/Leetify) detail.")
    key = ask_secret("CSST API key", bool(data.get("CSST_API_KEY")))
    return {"CSST_API_KEY": key} if key else {}


def configure_steam(data: dict) -> dict:
    print("\nSteam Web API key — optional; adds Steam country/profile URL enrichment.")
    print("Create at https://steamcommunity.com/dev/apikey")
    key = ask_secret("Steam Web API key", bool(data.get("STEAM_API_KEY")))
    if key:
        ok, msg = verify_steam(key)
        print("Steam key check:", msg)
        if not ok and not confirm("Steam key looks odd — save anyway?"):
            return {}
    return {"STEAM_API_KEY": key} if key else {}


def restart_queued() -> None:
    unit = Path.home() / ".config" / "systemd" / "user" / "queued.service"
    if not unit.exists():
        print("queued.service not found; restart it manually.")
        return
    res = subprocess.run(["systemctl", "--user", "restart", "queued.service"], capture_output=True, text=True)
    if res.returncode == 0:
        print("Restarted queued.service.")
    else:
        print("Could not restart queued.service:", (res.stderr or res.stdout).strip()[:200])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true", help="show configured integration status and exit")
    ap.add_argument("--secrets", default=str(DEFAULT_SECRETS), help="path to the secrets vault (.cred) or legacy secrets.json")
    ap.add_argument("--no-restart", action="store_true", help="do not restart queued.service")
    args = ap.parse_args()
    path = Path(args.secrets)
    try:
        data = effective_secrets(load_secrets(path))
    except RuntimeError as exc:
        print("Cannot open secrets vault:", str(exc)[:160], file=sys.stderr)
        sys.exit(2)
    if args.status:
        print_status(data)
        return
    if not sys.stdin.isatty():
        print("Run with a TTY so hidden prompts work: ssh -t agentbox \"python3 ~/queued/owner/set_integrations.py\"", file=sys.stderr)
        sys.exit(2)
    changed: list[str] = []
    while True:
        print("\nQueued integrations:")
        print(" 1) Stripe Plus / webhook settings")
        print(" 2) Discord OAuth")
        print(" 3) Support email / Gmail SMTP")
        print(" 4) CSST API key")
        print(" 5) Steam Web API key (optional)")
        print(" 6) Show status")
        print(" 7) Save changes, restart service and exit")
        print(" 0) Exit without saving")
        choice = input("Choose: ").strip()
        updates: dict = {}
        if choice == "1":
            updates = configure_stripe(data)
        elif choice == "2":
            updates = configure_discord(data)
        elif choice == "3":
            updates = configure_smtp(data)
        elif choice == "4":
            updates = configure_csst(data)
        elif choice == "5":
            updates = configure_steam(data)
        elif choice == "6":
            print_status(data)
            continue
        elif choice == "7":
            break
        elif choice == "0":
            print("No changes saved.")
            return
        else:
            continue
        if updates:
            done = save_secrets(path, updates)
            if done:
                changed.extend(done)
                data = effective_secrets(load_secrets(path))
                print("Saved keys:", ", ".join(sorted(set(done))))
            else:
                print("Nothing changed.")
    if not changed:
        print("No changes to save.")
        return
    print("\nSaved integration keys:", ", ".join(sorted(set(changed))))
    print_status(data)
    if not args.no_restart:
        restart_queued()
    print("Next: check https://www.queuedcs.com/api/config and the account/upgrade/support pages.")


if __name__ == "__main__":
    main()
