#!/usr/bin/env python3
"""Write Queued owner secrets from stdin JSON into the encrypted vault (chmod 600). Prints only key names."""
import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import secretstore  # noqa: E402

OUT = ROOT / "owner" / "secrets.cred"
ALLOWED = {
    "STEAM_API_KEY", "CSST_API_KEY", "STRIPE_WEBHOOK_SECRET",
    "STRIPE_SECRET_KEY", "STRIPE_PRICE_PLUS",
    "DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "DISCORD_REDIRECT_URI",
    "DATHOST_EMAIL", "DATHOST_PASSWORD", "SERVER_API_KEY", "CS2_RCON_PASSWORD",
    "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_APP_PASSWORD", "SUPPORT_EMAIL",
    "STRIPE_PAYMENT_LINK_DUO", "STRIPE_PAYMENT_LINK_PLUS", "STRIPE_PAYMENT_LINK_COSMETICS",
}

def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        print("invalid JSON", file=sys.stderr)
        sys.exit(1)
    if not isinstance(data, dict):
        print("expected JSON object", file=sys.stderr)
        sys.exit(1)
    existing = secretstore.load(OUT)
    clean = {k: str(v).strip() for k, v in existing.items() if k in ALLOWED and str(v).strip()}
    for k, v in data.items():
        if k in ALLOWED and str(v).strip():
            clean[k] = str(v).strip()
    secretstore.save(OUT, clean)
    os.chmod(OUT, stat.S_IRUSR | stat.S_IWUSR)
    print("saved keys:", ", ".join(sorted(clean)) or "(none)")

if __name__ == "__main__":
    main()
