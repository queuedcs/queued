"""Regression tests for the audit priority fixes (low -> medium -> high)."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402

TMP = Path("/tmp/qauditfixes")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

A = "76561198000030001"  # creator-style host (invited_by set)
B = "76561198000030002"
C = "76561198000030003"
now = db.now()


def new_handler():
    h = app.Handler.__new__(app.Handler)
    cap = {}
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
    return h, cap


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    for i, sid in enumerate((A, B, C), 1):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region) "
            "VALUES (?,?,?,?,?,?,?, 'NA')",
            (sid, i, f"AUD{i:02d}", "creator", f"Audit{i}", now, now),
        )
    conn.commit()

    # ---------------- LOW ----------------
    # L1 presence: accepting / veto matches report match state; lobby states still work.
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at) VALUES ('m-pres','NA','solo','','accepting',?)", (now,))
    conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES ('m-pres',?,'T1','',1000,1000,0)", (A,))
    conn.commit()
    p = app.presence_of(conn, A)
    print("presence accepting:", p)
    assert p["state"] == "Match found" and p["matchId"] == "m-pres" and p["online"] is True
    conn.execute("UPDATE matches SET state='veto' WHERE id='m-pres'")
    conn.commit()
    assert app.presence_of(conn, A)["state"] == "In match"
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at) VALUES ('lp','LPC','NA','solo',?,'found',?,?)", (B, now, now))
    conn.commit()
    # B has only an old found lobby (no live match): must not be reported as in a lobby.
    assert app.presence_of(conn, B)["state"] == "Online"
    conn.execute("UPDATE lobbies SET state='finding' WHERE id='lp'")
    conn.commit()
    assert app.presence_of(conn, B)["state"] == "Searching for match"
    print("L1 presence: ok")

    # L2 pending lobby invite count only counts live waiting/ready lobbies.
    conn.execute("UPDATE lobbies SET state='waiting' WHERE id='lp'")
    conn.execute("INSERT INTO lobby_invites (id,lobby_id,from_sid,to_sid,status,created_at) VALUES ('inv1','lp',?,?,'pending',?)", (B, C, now))
    conn.commit()
    assert app.pending_counts(conn, C)["lobbyInvites"] == 1
    conn.execute("UPDATE lobbies SET state='cancelled' WHERE id='lp'")
    conn.commit()
    assert app.pending_counts(conn, C)["lobbyInvites"] == 0
    print("L2 pending invite count: ok")

    # L3 signin next param is validated as a local path on the client.
    signin = text("static/js/signin.js")
    assert "raw.charAt(0) !== '/'" in signin and "raw.charAt(1) === '/'" in signin
    assert "Q.esc(next)" in signin
    print("L3 signin next validation: ok")

    # L4 Plus price label is configurable and no longer hardcoded in upgrade.js.
    saved_label = config.CFG.get("PLUS_PRICE_LABEL")
    config.CFG["PLUS_PRICE_LABEL"] = "$4.99/mo"
    try:
        assert app.public_config(conn, False)["plusPriceLabel"] == "$4.99/mo"
    finally:
        if saved_label is None:
            config.CFG.pop("PLUS_PRICE_LABEL", None)
        else:
            config.CFG["PLUS_PRICE_LABEL"] = saved_label
    up = text("static/js/upgrade.js")
    assert "cfg.plusPriceLabel" in up and "$3.99/MO" not in up
    print("L4 Plus price label: ok")

    # L5 serverMode tells the UI when DatHost pools (with no serverAddr) make matchmaking usable.
    assert app.public_config(conn, False)["serverMode"] == ""
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('dh-na','DatHost NA','NA','dathost','tmpl','','','','online',25,?,?)", (now, now),
    )
    conn.commit()
    assert app.public_config(conn, False)["serverMode"] == "dathost"
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('man-na','Manual NA','NA','manual','','1.2.3.4:27015','','steam://connect/1.2.3.4:27015','online',1,?,?)", (now, now),
    )
    conn.commit()
    assert app.public_config(conn, False)["serverMode"] == "mixed"
    assert "serverMode" in text("static/js/lobby.js") and "serverMode" in text("static/js/home.js")
    conn.execute("DELETE FROM servers WHERE id IN ('dh-na','man-na')")
    conn.commit()
    print("L5 serverMode: ok")

    # L6 invite action refuses a lobby already in a match (found state).
    conn.execute("UPDATE lobbies SET state='found' WHERE id='lp'")
    conn.commit()
    h, cap = new_handler()
    h.lobby_action(conn, B, "lp", {"action": "invite", "to": C})
    print("L6 invite on found lobby:", cap)
    assert cap["status"] == 409 and "already in a match" in cap["obj"].get("error", "")
    lobby_js = text("static/js/lobby.js")
    assert "['waiting', 'ready'].indexOf(l.state) < 0" in lobby_js
    print("L6 found-lobby invite guard: ok")

print("AUDIT FIXES TEST: LOW PASS")
