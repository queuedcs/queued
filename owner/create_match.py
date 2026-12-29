#!/usr/bin/env python3
"""Owner-only: create a match manually for a 5v5 test.

  python3 owner/create_match.py --team1 id1,id2,id3,id4,id5 --team2 id6,... --region NA
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from config import CFG  # noqa: E402
from db import connect  # noqa: E402
from match_admin import create_manual_match  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--team1", required=True, help="comma separated SteamID64s")
    ap.add_argument("--team2", required=True)
    ap.add_argument("--region", default="NA", choices=["NA", "EU", "ASIA"])
    ap.add_argument("--mode", default="solo", choices=["solo", "duo", "team"])
    ap.add_argument("--map", default="")
    ap.add_argument("--state", default="veto")
    ap.add_argument("--pair-key", default="", help="duo pair(s): steamidA:steamidB (comma-separated for several pairs); all other players are solo")
    args = ap.parse_args()
    t1 = [x.strip() for x in args.team1.split(",") if x.strip()]
    t2 = [x.strip() for x in args.team2.split(",") if x.strip()]
    with connect() as conn:
        try:
            mid = create_manual_match(conn, t1, t2, args.region, args.mode, args.map, args.state, args.pair_key)
        except ValueError as e:
            print(e)
            sys.exit(1)
    base = CFG.get("PUBLIC_BASE", "").rstrip("/")
    print("match:", mid)
    print("room:", base + "/match/" + mid)


if __name__ == "__main__":
    main()
