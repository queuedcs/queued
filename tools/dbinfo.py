#!/usr/bin/env python3
"""Read-only diagnostic: print real Queued DB identity and table counts. No secrets."""
import sqlite3
from pathlib import Path

db = Path(__file__).resolve().parent.parent / "data" / "queued.db"
with sqlite3.connect(str(db)) as c:
    c.row_factory = sqlite3.Row
    for u in c.execute("SELECT steamid64, qid, invite_code, display_name, avatar, custom_name, membership, elo FROM users"):
        print("user:", dict(u))
    for t in ("users", "sessions", "lobbies", "matches", "tickets", "friends", "messages",
              "lobby_invites", "forum_threads", "forum_posts", "ticket_attachments",
              "stripe_events", "subscriptions", "cosmetics"):
        print(f"{t}: {c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}")
