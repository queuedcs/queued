#!/usr/bin/env python3
"""Save DatHost account email + password for the API (hidden prompt, chmod 600).

Run on the Linux host (allocate a TTY so the password prompt is hidden):
  ssh -t agentbox "python3 ~/queued/owner/set_dathost.py"

DatHost's API uses HTTP Basic auth with the DatHost account email and password.
Email/password login must exist on the DatHost account (social/Steam-only signup
has no API password until an email/password login is set). Nothing is printed
except the account email, credit balance, and saved key names.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DEFAULT_SECRETS = ROOT / "owner" / "secrets.json"


def save_credentials(path: Path, email: str, password: str) -> None:
    existing: dict = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}
    existing["DATHOST_EMAIL"] = email
    existing["DATHOST_PASSWORD"] = password
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def restart_queued() -> bool:
    """Restart the app so its in-memory config picks up the new DatHost credentials."""
    unit = Path.home() / ".config" / "systemd" / "user" / "queued.service"
    if not unit.exists():
        print("queued.service is not installed as a user unit; restart it manually so it loads the new credentials.")
        return False
    res = subprocess.run(["systemctl", "--user", "restart", "queued.service"], capture_output=True, text=True)
    if res.returncode != 0:
        print("Could not restart queued.service:", (res.stderr or res.stdout).strip()[:200])
        return False
    print("Restarted queued.service with the new DatHost credentials.")
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", default="", help="DatHost account email (prompted if omitted)")
    ap.add_argument("--secrets", default=str(DEFAULT_SECRETS), help="path to secrets.json")
    ap.add_argument("--no-verify", action="store_true", help="save without calling the DatHost API")
    ap.add_argument("--no-restart", action="store_true", help="do not restart queued.service after saving")
    args = ap.parse_args()

    email = args.email.strip()
    if not email:
        if sys.stdin.isatty():
            email = input("DatHost account email: ").strip()
        else:
            email = sys.stdin.readline().strip()
    if not email or "@" not in email:
        print("A DatHost account email is required.", file=sys.stderr)
        sys.exit(1)

    if sys.stdin.isatty():
        password = getpass.getpass("DatHost password (hidden): ")
    else:
        password = sys.stdin.readline().strip()
    if not password:
        print("DatHost password is required.", file=sys.stderr)
        sys.exit(1)

    if not args.no_verify:
        import dathost
        try:
            acct = dathost.verify_credentials(email, password)
        except Exception as exc:
            print("DatHost did not accept that email/password:", str(exc)[:200], file=sys.stderr)
            print("If you signed in with Steam, set an email + password login on DatHost first "
                  "(Account settings or 'Forgot password'), then run this again.", file=sys.stderr)
            sys.exit(1)
        print("Verified DatHost account:", acct.get("email") or email,
              "| credits:", acct.get("credits", 0))

    path = Path(args.secrets).expanduser()
    save_credentials(path, email, password)
    print("Saved DatHost credentials to", path, "(chmod 600).")
    print("Saved keys: DATHOST_EMAIL, DATHOST_PASSWORD")
    # Only touch the live service for the real default secrets file (never in tests).
    if path.resolve() == DEFAULT_SECRETS.resolve() and not args.no_restart:
        restart_queued()


if __name__ == "__main__":
    main()
