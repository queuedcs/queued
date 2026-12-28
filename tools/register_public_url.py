#!/usr/bin/env python3
"""Add the queued tunnel URL to agent-office/refresh_public_urls.py (idempotent)."""
from pathlib import Path

p = Path.home() / "agent-office" / "refresh_public_urls.py"
text = p.read_text(encoding="utf-8")
if "'queued'" not in text:
    text = text.replace(
        "  'client': get_url('tunnel-client.service'),",
        "  'client': get_url('tunnel-client.service'),\n"
        "  'queued': get_url('tunnel-queued.service'),",
    )
    p.write_text(text, encoding="utf-8")
    print("registered queued tunnel in refresh_public_urls.py")
else:
    print("already registered")
