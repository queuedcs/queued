#!/usr/bin/env python3
"""Pre-deploy checks for Queued. No test/demo/sample data is ever created."""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
failures: list[str] = []

def check(cond: bool, msg: str):
    if not cond:
        failures.append(msg)

for py in sorted(ROOT.glob("*.py")) + sorted((ROOT / "owner").glob("*.py")) + [ROOT / "tools" / "check.py"]:
    try:
        ast.parse(py.read_text(encoding="utf-8"))
    except SyntaxError as e:
        failures.append(f"python syntax {py.name}:{e.lineno}: {e.msg}")

assets = {str(p.relative_to(STATIC)).replace("\\", "/") for p in STATIC.rglob("*") if p.is_file()}
for html in sorted(STATIC.glob("*.html")):
    text = html.read_text(encoding="utf-8")
    check('data-theme="dark"' in text, f"{html.name}: dark default missing")
    check("\\n" not in text, f"{html.name}: literal backslash-n found")
    check(not re.search(r"<script(?![^>]*\bsrc=)[^>]*>.+?</script>", text, re.S),
          f"{html.name}: inline script blocked by CSP")
    for ref in re.findall(r'(?:href|src)="(/(?:css|js|favicon\.svg)[^"]*)"', text):
        check(ref.lstrip("/") in assets, f"{html.name}: missing asset {ref}")
    for ref in re.findall(r'href="(/[a-z0-9\-/]*)"', text):
        if ref.startswith(("/api/", "/css/", "/js/")):
            continue
        check(ref == "/" or (ref.lstrip("/") + ".html") in assets, f"{html.name}: broken page link {ref}")

css = (STATIC / "css" / "theme.css").read_text(encoding="utf-8")
check("#101722" in css and "#7fb6f0" in css and "#f6f2e9" in css and "#2f7fcf" in css, "blue + cream palette tokens missing")
app_css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
check("color-mix" in app_css and ".tabs" in app_css and ".creator-chip" in app_css, "app.css missing")
check((STATIC / "assets" / "steam.svg").is_file(), "official Steam logo asset missing")
lobby_html = (STATIC / "lobby.html").read_text(encoding="utf-8").lower()
check('id="lobby-code"' not in lobby_html and "join by code" not in lobby_html, "lobby code join UI still present")
home = (STATIC / "index.html").read_text(encoding="utf-8")
home_body = home.split("</head>", 1)[-1]
check("<title>Queued" in home and "cs2" not in home_body.split('<section class="section"')[0].lower(),
      "brand/hero should say Queued, not CS2")
check("steam.svg" in (STATIC / "js" / "app.js").read_text(encoding="utf-8"), "Steam button missing official mark")
check((STATIC / "upgrade.html").is_file() and (STATIC / "js" / "upgrade.js").is_file(), "upgrade page missing")
check("btn-upgrade" in (STATIC / "js" / "app.js").read_text(encoding="utf-8"), "header Upgrade button missing")
check((ROOT / "badges.py").is_file() and "First Blood" in (ROOT / "badges.py").read_text(encoding="utf-8"), "badge catalog missing")
check("hero-slides" in (STATIC / "index.html").read_text(encoding="utf-8"), "home backdrop slideshow missing")
check("['/shop', 'Shop']" in (STATIC / "js" / "app.js").read_text(encoding="utf-8"), "Shop nav link missing")
check("frame-creator-smoke" in (ROOT / "db.py").read_text(encoding="utf-8"), "creator frame missing")
check("steam_inventory" in (ROOT / "app.py").read_text(encoding="utf-8"), "Steam inventory endpoint missing")
check("compressImage" in (STATIC / "js" / "profile.js").read_text(encoding="utf-8"), "background compression missing")
bd_file = ROOT / "owner" / "backdrops.json"
if bd_file.exists():
    import json as _json
    try:
        for _b in _json.loads(bd_file.read_text(encoding="utf-8")):
            _img = str(_b.get("image", "")).lstrip("/")
            if _img:
                check((STATIC / _img).is_file(), f"backdrop image missing: {_img}")
    except Exception as _e:
        failures.append(f"owner/backdrops.json invalid: {_e}")
check("tickets" in (STATIC / "js" / "support.js").read_text(encoding="utf-8") and "attachments" in (STATIC / "js" / "support.js").read_text(encoding="utf-8"), "support photo attach missing")

for js in sorted((STATIC / "js").glob("*.js")):
    text = js.read_text(encoding="utf-8")
    check(text.count("{") == text.count("}"), f"{js.name}: unbalanced braces")
    check(text.count("(") == text.count(")"), f"{js.name}: unbalanced parens")

# Real data only: no seeded users/matches/revenue
db = ROOT / "data" / "queued.db"
if db.exists():
    import sqlite3
    with sqlite3.connect(str(db)) as conn:
        for table in ("users", "matches", "stripe_events", "subscriptions", "tickets"):
            try:
                c = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                print(f"db {table}: {c} (real rows only)")
            except sqlite3.Error as e:
                failures.append(f"db {table}: {e}")

exe_files = [p for p in ROOT.rglob("*") if p.is_file() and p.suffix.lower() == ".exe" and ".git" not in p.parts]
check(not exe_files, "exe files present: " + ", ".join(str(p.relative_to(ROOT)) for p in exe_files[:5]))
for _gone in ("desktop", ".github/workflows/build-client.yml", "static/client.html",
              "static/client-login.html", "static/js/client.js", "static/js/client-login.js",
              "static/manifest.webmanifest", "static/sw.js", "static/assets/Queued-Client.bat",
              "static/assets/launchers", "owner/grant_client.py"):
    check(not (ROOT / _gone).exists(), f"client artifact should be removed: {_gone}")
for _rel in ("app.py", "static/js/app.js", "static/js/signin.js", "static/js/lobby.js"):
    _body = (ROOT / _rel).read_text(encoding="utf-8")
    for _needle in ("/api/client/", "/client-auth", "q_client", "Q.isClient", "Q.inElectron",
                    "Q.openAppWindow", "manifest.webmanifest", "/sw.js"):
        check(_needle not in _body, f"{_rel}: stale client reference {_needle}")

if failures:
    print("RESULT: FAIL")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("RESULT: ALL PASS")
