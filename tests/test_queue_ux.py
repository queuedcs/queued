"""Queue UX + owner trigger: one Queue up -> QUEUED button, month-level season
labels (January 2027) and queueing gated only by the owner's matchmaking trigger + live region server."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import matchmaker  # noqa: E402

TMP = Path("/tmp/qqueuetest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

SID = "76561198000090001"
NAME = "Queue Tester"
now = db.now()


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# 1. Single queue button: old queue-btn / Ready up step is gone; button flips to branded QUEUED.
lobby_html = text("static/lobby.html")
assert 'id="queue-btn"' not in lobby_html
assert 'id="ready-btn"' in lobby_html and ">Queue up</button>" in lobby_html
for bad in ("Ready up", "readying up"):
    assert bad not in lobby_html, "lobby.html still says " + bad
lobby_js = text("static/js/lobby.js")
for needle in (
    "ensureLobby()", "queueOpen(state.lobby.region)", "queue-brand",
    "q-brand-mark", "UEUED", "setAttribute('aria-label', 'Queued')",
    "Array.isArray(cfg.openRegions)", "matchmakingOpen",
    "Queueing is closed until the owner opens servers.",
    "if (!locked && !state.lobby) await ensureLobby();",
    "return { inQueue: queued, inMatch: inMatch, guestInLobby: guestInLobby };",
    "const leaveBtn = $('leave-btn');",
    "const canLeave = !!l && !qs.inMatch && (qs.inQueue || qs.guestInLobby);",
    "leaveBtn.hidden = !canLeave;",
    "leaveBtn.disabled = !canLeave;",
    "leaveBtn.textContent = qs.guestInLobby ? 'Leave lobby' : 'Leave queue';",
):
    assert needle in lobby_js, "lobby.js missing " + needle
for bad in ("queue-btn", "Ready up", "Queued up"):
    assert bad not in lobby_js, "lobby.js still has " + bad
css = text("static/css/app.css")
for needle in (
    ".lobby-bar .queue-brand", ".queue-brand .q-brand-mark",
    "@keyframes queueBrandGlow",
    "prefers-reduced-motion: reduce) { .lobby-bar .queue-brand { animation: none; } }",
):
    assert needle in css, "app.css missing " + needle
print("single Queue up -> QUEUED button flow: ok")

# 2. Copy/navigation uses Queue up (not Ready up) consistently.
for rel in ("static/index.html", "static/how-it-works.html", "static/signin.html", "static/js/app.js", "static/js/profile.js", "README.md"):
    body = text(rel)
    assert "Ready up" not in body and "ready up" not in body and "readying up" not in body, rel + " still has old Ready up wording"
assert "Queue up one match" in text("static/index.html") and "earn your own access code to share with friends" in text("static/index.html")
print("queue wording consistency: ok")

# 3. Season display is month-level (January 2027) and has no ticking exact-date countdown.
app_js = text("static/js/app.js")
for needle in (
    "startsLabel", "endsLabel", "January 2027", "March 2027", "Season starts ",
    "label = s.state === 'upcoming' ? 'Starts' : s.state === 'active' ? 'Ends' : 'Status'",
):
    assert needle in app_js, "app.js missing " + needle
for bad in ("Starts in", "Ends in", "seasonSeq", "setInterval(tick", "getElementById(id)"):
    assert bad not in app_js, "app.js still has exact countdown " + bad
season = config.season_info()
assert season["startsLabel"] == "January 2027", season
assert season["endsLabel"] == "March 2027", season
assert season["startsAt"] and season["endsAt"], season
print("month-level season labels (January 2027): ok")

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region,elo,peak_elo) "
        "VALUES (?,?,?,?,?,?,?, 'NA',1000,1000)",
        (SID, 1, "QUEUETEST1", "creator", NAME, now, now),
    )
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at) "
        "VALUES ('LQ1','QCODE1','NA','solo',?,'waiting',?,?)",
        (SID, now, now),
    )
    conn.execute("INSERT INTO settings (key,value) VALUES ('matchmaking_open','0'), ('server_addr','')")
    conn.commit()
    cap = {}
    h = object.__new__(app.Handler)
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
    real_season = app.season_info
    orig_current_user = app.Handler.current_user
    try:
        # Not in queue yet: leave is rejected server-side and the waiting lobby is untouched.
        h.lobby_action(conn, SID, "LQ1", {"action": "leave"})
        row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='LQ1'").fetchone()
        print("leave while not queued:", cap["status"], cap["obj"].get("error"))
        assert cap["status"] == 409 and cap["obj"].get("notQueued") is True
        assert row["state"] == "waiting" and row["host_ready"] == 0
        cap.clear()
        app.season_info = lambda: {**season, "state": "upcoming", "name": "Season One"}
        # Owner trigger OFF: Queue up rejected even though the season date is the only other gate.
        h.lobby_action(conn, SID, "LQ1", {"action": "ready", "ready": True})
        row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='LQ1'").fetchone()
        print("queue while owner trigger closed:", cap["status"], cap["obj"].get("error"))
        assert cap["status"] == 409 and cap["obj"].get("queueClosed") is True
        assert cap["obj"].get("serverReady") is False and row["host_ready"] == 0 and row["state"] == "waiting"
        # Owner trigger ON but no live server: Queue up still rejected.
        conn.execute("UPDATE settings SET value='1' WHERE key='matchmaking_open'")
        conn.commit()
        cap.clear()
        h.lobby_action(conn, SID, "LQ1", {"action": "ready", "ready": True})
        row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='LQ1'").fetchone()
        print("queue with trigger on, no server:", cap["status"], cap["obj"].get("error"))
        assert cap["status"] == 409 and cap["obj"].get("serverReady") is False
        assert row["host_ready"] == 0 and row["state"] == "waiting"
        cfg = app.public_config(conn, False)
        assert cfg["matchmakingOpen"] is False and cfg["openRegions"] == []
        # Owner trigger ON + live NA server: Queue up succeeds even though Season One starts later.
        conn.execute("UPDATE settings SET value='1.1.1.1:27015' WHERE key='server_addr'")
        conn.execute(
            "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
            "VALUES ('srv-qx','QX NA','NA','manual','','1.1.1.1:27015','','steam://connect/1.1.1.1:27015','online',1,?,?)",
            (now, now),
        )
        conn.commit()
        cfg = app.public_config(conn, False)
        print("open regions / season labels:", cfg["openRegions"], cfg["season"].get("startsLabel"))
        assert cfg["matchmakingOpen"] is True and cfg["openRegions"] == ["NA"]
        assert cfg["season"]["state"] == "upcoming" and cfg["season"]["startsLabel"] == "January 2027"
        assert "startsAt" not in cfg["season"] and "endsAt" not in cfg["season"]
        cap.clear()
        h.lobby_action(conn, SID, "LQ1", {"action": "ready", "ready": True})
        row = conn.execute("SELECT host_ready, state, search_started_at FROM lobbies WHERE id='LQ1'").fetchone()
        print("queued with owner trigger + live server:", dict(row))
        assert cap["status"] == 200 and row["host_ready"] == 1 and row["state"] == "finding" and row["search_started_at"]
        # Owner closes the trigger: form_matches pauses the search and the API reports closed.
        conn.execute("UPDATE settings SET value='0' WHERE key='matchmaking_open'")
        conn.commit()
        assert matchmaker.form_matches(conn) == []
        row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='LQ1'").fetchone()
        assert row["host_ready"] == 0 and row["state"] == "waiting"
        cfg = app.public_config(conn, False)
        assert cfg["matchmakingOpen"] is False and cfg["openRegions"] == []
        cap.clear()
        h.lobby_action(conn, SID, "LQ1", {"action": "ready", "ready": True})
        assert cap["status"] == 409 and cap["obj"].get("queueClosed") is True
        # /api/config and /api/lobby expose openRegions + matchmakingOpen so the Play UI can gate Queue up.
        app.Handler.current_user = lambda self, c: (SID, "tok")
        cap.clear()
        h.api_get("/api/config", {})
        assert cap["status"] == 200 and cap["obj"]["openRegions"] == [] and cap["obj"]["matchmakingOpen"] is False
        assert cap["obj"]["season"]["startsLabel"] == "January 2027"
        assert "startsAt" not in cap["obj"]["season"] and "endsAt" not in cap["obj"]["season"]
        cap.clear()
        h.api_get("/api/lobby", {})
        assert cap["status"] == 200 and cap["obj"]["openRegions"] == [] and cap["obj"]["matchmakingOpen"] is False
        assert cap["obj"]["lobby"]["id"] == "LQ1"
        # Leave is allowed once actually queued (finding), and cancels the search lobby.
        cap.clear()
        h.lobby_action(conn, SID, "LQ1", {"action": "leave"})
        assert cap["status"] == 409 and cap["obj"].get("notQueued") is True
        conn.execute("UPDATE settings SET value='1' WHERE key='matchmaking_open'")
        conn.execute("UPDATE lobbies SET state='finding', host_ready=1, search_started_at=? WHERE id='LQ1'", (now,))
        conn.commit()
        cap.clear()
        h.lobby_action(conn, SID, "LQ1", {"action": "leave"})
        row = conn.execute("SELECT state FROM lobbies WHERE id='LQ1'").fetchone()
        print("leave while queued:", cap["status"], row["state"])
        assert cap["status"] == 200 and row["state"] == "cancelled"
    finally:
        app.season_info = real_season
        app.Handler.current_user = orig_current_user

print("owner-only queue trigger + server gate: ok")

# Verified players stat (home page "Verified players" container) counts accounts created
# through Steam OpenID sign-in (valid SteamID64 rows) regardless of queue codes/access/ready state.
with db.connect() as conn:
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region) "
        "VALUES (?,?,?,?,?,?,?,'NA')",
        ("76561198000090002", 2, "QUEUETEST2", "", "Steam Signin No Code", now, now),
    )
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region) "
        "VALUES (?,?,?,?,?,?,?,'NA')",
        ("not-a-steamid", 3, "NOTSTEAM1", "", "Not Steam", now, now),
    )
    conn.commit()
    cfg = app.public_config(conn, False)
    print("verified players count:", cfg["counts"].get("verifiedPlayers"), cfg["counts"])
    assert cfg["counts"]["verifiedPlayers"] == 2, cfg["counts"]
    assert "players" not in cfg["counts"]
    # Queue access is separate: the second Steam account has no code/access/ready yet still counts.
    row = conn.execute("SELECT invited_by, readied_at FROM users WHERE steamid64='76561198000090002'").fetchone()
    assert (row["invited_by"] or "") == "" and not row["readied_at"]
    assert app.has_queue_access(conn, "76561198000090002") is False
    assert app.steam_verified_accounts(conn) == 2
print("verified players stat = Steam-verified accounts (not queue access): ok")
print("QUEUE UX TEST: ALL PASS")
