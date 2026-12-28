#!/usr/bin/env python3
"""Read-only live DB inspection (does not print secrets)."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DB_FILE

with sqlite3.connect(str(DB_FILE)) as c:
    c.row_factory = sqlite3.Row
    print("TABLES:", [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")])
    for t in ("users", "sessions", "lobbies", "matches", "tickets", "stripe_events"):
        rows = [dict(r) for r in c.execute(f"SELECT * FROM {t} LIMIT 5")]
        print(f"{t} ({c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}):",
              [{k: ("<set>" if k in ("token_hash",) else v) for k, v in r.items()} for r in rows])
