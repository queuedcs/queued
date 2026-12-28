#!/usr/bin/env python3
"""Owner-only: mark an account as a client member (or revoke it).

Use this when a trusted player is stuck because their inviter never used the client.
  python3 owner/grant_client.py --steamid 7656119...
  python3 owner/grant_client.py --steamid 7656119... --off
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from db import connect  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steamid", required=True)
    ap.add_argument("--off", action="store_true")
    args = ap.parse_args()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE users SET client_member=? WHERE steamid64=?",
            (0 if args.off else 1, args.steamid),
        )
        conn.commit()
        row = conn.execute(
            "SELECT steamid64, display_name, client_member FROM users WHERE steamid64=?",
            (args.steamid,),
        ).fetchone()
        if cur.rowcount == 0 or not row:
            print("no such user")
            return
        print(dict(row))


if __name__ == "__main__":
    main()
