#!/usr/bin/env python3
"""Consistent owner-only SQLite backup for Queued with retention.

Usage: python3 tools/backup_db.py [--keep N]
Creates data/queued.db.bak-YYYYmmdd-HHMMSS (mode 600) using SQLite's online
backup API, then prunes older dated backups down to N (default 14, env
QUEUED_BACKUP_KEEP).
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("QUEUED_ROOT") or Path(__file__).resolve().parent.parent)
DATA = ROOT / "data"
SRC = DATA / "queued.db"


def backup(keep: int = 14) -> Path:
    os.umask(0o077)
    if not SRC.exists():
        raise SystemExit(f"database not found: {SRC}")
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(DATA, 0o700)
    except OSError:
        pass
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = DATA / f"queued.db.bak-{stamp}"
    n = 1
    while dst.exists():
        dst = DATA / f"queued.db.bak-{stamp}-{n}"
        n += 1
    src = sqlite3.connect(str(SRC), timeout=15)
    out = sqlite3.connect(str(dst))
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()
    os.chmod(dst, 0o600)
    backups = sorted(DATA.glob("queued.db.bak-*"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in backups[max(1, keep):]:
        try:
            old.unlink()
        except OSError:
            pass
    for path in DATA.glob("queued.db.bak-*"):
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return dst


def main() -> None:
    keep = int(os.environ.get("QUEUED_BACKUP_KEEP", "14"))
    args = sys.argv[1:]
    if args:
        if len(args) == 2 and args[0] == "--keep" and args[1].isdigit():
            keep = max(1, int(args[1]))
        else:
            raise SystemExit("usage: backup_db.py [--keep N]")
    print(backup(keep))


if __name__ == "__main__":
    main()
