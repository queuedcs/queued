"""Chrome/Edge/Firefox browser app-window experience (no EXE)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# Launchers are plain browser shortcuts, not executables.
bat = text("static/assets/launchers/Queued-App-Window.bat")
mac = text("static/assets/launchers/Queued-App-Window.command")
linux = text("static/assets/launchers/Queued-App-Window.sh")
for name, body in (("bat", bat), ("command", mac), ("sh", linux)):
    assert "https://www.queuedcs.com" in body, name
    assert "firefox" in body.lower(), name
assert "--app=" in bat and "msedge.exe" in bat and "chrome.exe" in bat
assert "--app=" in mac and "--args" in mac
assert "--app=" in linux and "xdg-open" in linux and "firefox" in linux

# Manifest supports installable Chrome/Edge app windows.
man = json.loads(text("static/manifest.webmanifest"))
assert man["display"] == "standalone" and man["start_url"] == "/" and man["scope"] == "/"
assert man["theme_color"] == "#101722" and man["background_color"] == "#101722"
assert len(man["icons"]) >= 2 and any(s.get("url") == "/lobby" for s in man.get("shortcuts", []))

# Shared opener handles Chrome/Edge/Firefox popups, centers, and falls back if blocked.
app_js = text("static/js/app.js")
for needle in ("Q.openAppWindow", "popup=yes", "queued-client", "Popup blocked", "q-app-btn", "app-window"):
    assert needle in app_js, needle
assert "app-window .site-header" in text("static/css/app.css")

# Client page offers the app window, install flow, and downloadable launchers.
client_html = text("static/client.html")
for needle in ("id=\"open-window\"", "id=\"install-btn\"", "id=\"browser-note\"",
               "/assets/launchers/Queued-App-Window.bat",
               "/assets/launchers/Queued-App-Window.command",
               "/assets/launchers/Queued-App-Window.sh"):
    assert needle in client_html, needle
client_js = text("static/js/client.js")
for needle in ("browserKind", "beforeinstallprompt", "appinstalled", "Q.openAppWindow()",
               "display-mode: standalone", "Firefox has no installable"):
    assert needle in client_js, needle
assert "Q.openAppWindow()" in text("static/js/lobby.js")

# No EXE-era references returned.
for rel in ("static/client.html", "static/js/client.js", "static/js/app.js"):
    body = text(rel)
    for needle in ("Queued-Client-win.exe", "/api/client/download", "/api/client/info", "client-hash"):
        assert needle not in body, f"{rel}: {needle}"

print("APP WINDOW TEST: ALL PASS")
