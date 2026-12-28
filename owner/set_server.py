#!/usr/bin/env python3
"""Owner-only: configure the real CS2 server and open/close matchmaking.

Usage:
  python3 owner/set_server.py --addr 123.45.67.89:27015 --open
  python3 owner/set_server.py --close
No fake servers or simulated matches are ever created.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from db import connect  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default="", help="real server IP:PORT (empty to clear)")
    ap.add_argument("--open", action="store_true", help="open match search")
    ap.add_argument("--close", action="store_true", help="close match search")
    args = ap.parse_args()
    with connect() as conn:
        if args.addr:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('server_addr', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (args.addr.strip(),),
            )
        if args.open or args.close:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('matchmaking_open', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("1" if args.open else "0",),
            )
        conn.commit()
        for k in ("server_addr", "matchmaking_open"):
            r = conn.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
            print(f"{k}: {r['value'] if r else ''}")


if __name__ == "__main__":
    main()
