#!/usr/bin/env python3
"""Owner-only: register CS2 servers for match assignment.

Examples:
  python3 owner/add_server.py --region NA --addr 1.2.3.4:27015 --label "Dallas 1"
  python3 owner/add_server.py --region NA --provider dathost --provider-ref <template_id> --label "DatHost NA"
  python3 owner/add_server.py --list
  python3 owner/add_server.py --remove <id>
"""
import argparse
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config import PLAY_REGIONS  # noqa: E402
from db import connect, now  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", choices=PLAY_REGIONS)
    ap.add_argument("--addr", default="")
    ap.add_argument("--rcon-addr", default="", help="local/LAN RCON target (default: --addr); use 127.0.0.1:27015 for a same-box server")
    ap.add_argument("--label", default="")
    ap.add_argument("--connect-url", default="")
    ap.add_argument("--provider", default="manual", choices=["manual", "dathost"])
    ap.add_argument("--provider-ref", default="")
    ap.add_argument("--max-matches", type=int, default=1)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--remove", default="")
    args = ap.parse_args()
    with connect() as conn:
        if args.list:
            for r in conn.execute("SELECT * FROM servers ORDER BY region, created_at"):
                print(dict(r))
            return
        if args.remove:
            conn.execute("DELETE FROM servers WHERE id=?", (args.remove,))
            conn.commit()
            print("removed", args.remove)
            return
        if not args.region:
            print("--region is required")
            sys.exit(1)
        addr = (args.addr or "").strip()
        if args.provider == "dathost":
            if not args.provider_ref.strip():
                print("--provider-ref <template_id> is required for DatHost pool rows")
                sys.exit(1)
        elif not addr:
            print("--addr is required for manual servers")
            sys.exit(1)
        if addr and not re.fullmatch(r"[^\s:]+:\d{2,5}", addr):
            print("addr must look like IP:PORT or host:PORT")
            sys.exit(1)
        rcon_addr = (args.rcon_addr or "").strip()
        if rcon_addr and not re.fullmatch(r"[^\s:]+:\d{2,5}", rcon_addr):
            print("--rcon-addr must look like IP:PORT or host:PORT")
            sys.exit(1)
        sid = secrets.token_hex(6)
        connect_url = args.connect_url or (("steam://connect/" + addr) if addr else "")
        conn.execute(
            """INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at)
               VALUES (?,?,?,?,?,?,?,?,'online',?,?,?)""",
            (sid, args.label[:60], args.region, args.provider, args.provider_ref[:80],
             addr[:80], rcon_addr[:80], connect_url[:200], max(1, min(100, args.max_matches)), now(), now()),
        )
        conn.commit()
        print("added", sid, args.region, args.addr)


if __name__ == "__main__":
    main()
