#!/usr/bin/env python3
"""Generate a private site access key and save it to owner/queued.env.

Run on the server: python3 owner/set_access_key.py
The access link is printed to your terminal only. Restart queued.service after.
"""
import os
import secrets
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / "owner" / "queued.env"

key = secrets.token_urlsafe(24)
lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
out, found = [], False
for line in lines:
    if line.strip().startswith("PRIVATE_ACCESS_KEY="):
        out.append("PRIVATE_ACCESS_KEY=" + key)
        found = True
    else:
        out.append(line)
if not found:
    out.append("PRIVATE_ACCESS_KEY=" + key)
ENV.parent.mkdir(parents=True, exist_ok=True)
ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
os.chmod(ENV, stat.S_IRUSR | stat.S_IWUSR)

print("Saved to", ENV)
print("Private access link (share only with people you trust):")
print("  /enter?key=" + key)
print("Restart queued.service to apply.")
