"""Duo queue (un-paused): lobby readiness, 10-seat matchmaking with solo + duo units,
duo pairs kept on one team, duo ELO registration (+20/-50) and solo players (+35/-35)."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import db  # noqa: E402
import matchmaker  # noqa: E402

TMP = Path("/tmp/qduotest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()


def sid(n):
    return "7656119800005" + f"{n:04d}"


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


# ---------- Static / copy checks ----------
lobby_html = text("static/lobby.html")
assert "No download or EXE — opens in its own window in any browser.</p>" in lobby_html, "web app note should end after browser"
assert "same Steam sign-in and access-code gate" not in lobby_html
assert 'id="server-addr"' not in lobby_html and "<span>Game server</span>" not in lobby_html, "Game server / DatHost row should be removed"
lobby_js = text("static/js/lobby.js")
assert "Closed by host" in lobby_js and "Closed by owner" not in lobby_js
assert "Duo queue paused" not in lobby_js and "Waiting for friend" in lobby_js
assert "server-addr" not in lobby_js and "DatHost cloud (NA/EU/ASIA)" not in lobby_js
assert "same Steam sign-in and access-code gate" not in lobby_js and "You are in the Queued web app window.'" in lobby_js
assert "in any browser.'" in lobby_js
css = text("static/css/app.css")
assert ".scene-bar { display: flex; align-items: center; justify-content: center;" in css, "scene picker should be centered in the lobby container"
assert ".lobby-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: center;" in css, "lobby buttons + voice controls should be centered"
print("duo queue static copy + centered lobby bar: ok")

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('matchmaking_open','1'), ('server_addr','203.0.113.50:27015')")
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv-duo','Duo NA','NA','manual','','203.0.113.50:27015','','steam://connect/203.0.113.50:27015','online',20,?,?)",
        (now, now),
    )

    def add_user(conn, n, elo):
        s = sid(n)
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,elo,peak_elo,region) "
            "VALUES (?,?,?,?,?,?,?,?,?, 'NA')",
            (s, n, "DUOCODE" + str(n).zfill(3), "creator", "D" + str(n), now, now, elo, elo),
        )
        return s

    def add_solo(conn, lobby_no, host, wait=0):
        conn.execute(
            "INSERT INTO lobbies (id,code,region,mode,host,guest,state,map_prefs,host_ready,guest_ready,search_started_at,created_at,updated_at) "
            "VALUES (?,?, 'NA','solo',?,NULL,'finding','[]',1,0,?,?,?)",
            ("LS" + str(lobby_no), "SC" + str(lobby_no), host, now + wait, now + wait, now + wait),
        )

    def add_duo(conn, lobby_no, host, guest, wait=0, state="finding", hr=1, gr=1):
        conn.execute(
            "INSERT INTO lobbies (id,code,region,mode,host,guest,state,map_prefs,host_ready,guest_ready,search_started_at,created_at,updated_at) "
            "VALUES (?,?, 'NA','duo',?,?,?,'[]',?,?,?,?,?)",
            ("LD" + str(lobby_no), "DC" + str(lobby_no), host, guest, state, hr, gr, now + wait, now + wait, now + wait),
        )

    def reset_play(conn):
        conn.execute("DELETE FROM match_results")
        conn.execute("DELETE FROM match_players")
        conn.execute("DELETE FROM matches")
        conn.execute("DELETE FROM lobbies")
        conn.commit()

    # ---------- 1. Lobby flow: both host and friend must Queue up before searching ----------
    H = add_user(conn, 1, 1000)
    G = add_user(conn, 2, 1000)
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,guest,state,map_prefs,host_ready,guest_ready,created_at,updated_at) "
        "VALUES ('LFLOW','FLOW1','NA','duo',?,?,'ready','[]',0,0,?,?)",
        (H, G, now, now),
    )
    conn.commit()
    cap = {}
    h = object.__new__(app.Handler)
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)

    cap.clear()
    h.lobby_action(conn, H, "LFLOW", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready, guest_ready, state, search_started_at FROM lobbies WHERE id='LFLOW'").fetchone()
    print("duo host ready only:", cap.get("status"), dict(row))
    assert cap["status"] == 200 and row["host_ready"] == 1 and row["guest_ready"] == 0
    assert row["state"] == "ready" and not row["search_started_at"], "duo must not start searching on host ready alone"

    cap.clear()
    h.lobby_action(conn, G, "LFLOW", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready, guest_ready, state, search_started_at FROM lobbies WHERE id='LFLOW'").fetchone()
    print("duo guest ready too:", cap.get("status"), dict(row))
    assert cap["status"] == 200 and row["host_ready"] == 1 and row["guest_ready"] == 1
    assert row["state"] == "finding" and row["search_started_at"], "both ready must start the duo search"

    # Guests without queue access cannot ready a duo lobby.
    blocked_guest = add_user(conn, 3, 1000)
    conn.execute("UPDATE users SET invited_by='' WHERE steamid64=?", (blocked_guest,))
    conn.execute("UPDATE lobbies SET guest=?, guest_ready=0, state='ready' WHERE id='LFLOW'", (blocked_guest,))
    conn.commit()
    cap.clear()
    h.lobby_action(conn, blocked_guest, "LFLOW", {"action": "ready", "ready": True})
    print("guest without access:", cap.get("status"), cap.get("obj", {}).get("error"))
    assert cap.get("status") == 403 and cap["obj"].get("accessRequired") is True
    row = conn.execute("SELECT guest_ready, state FROM lobbies WHERE id='LFLOW'").fetchone()
    assert row["guest_ready"] == 0 and row["state"] == "ready"

    # Friend leaves: lobby returns to a solo waiting lobby for the host (ready flags cleared).
    conn.execute("UPDATE lobbies SET guest=?, guest_ready=0, state='finding' WHERE id='LFLOW'", (G,))
    conn.commit()
    cap.clear()
    h.lobby_action(conn, G, "LFLOW", {"action": "leave"})
    row = conn.execute("SELECT guest, guest_ready, host_ready, state, mode FROM lobbies WHERE id='LFLOW'").fetchone()
    print("duo guest leaves:", cap.get("status"), dict(row))
    assert cap["status"] == 200 and row["guest"] is None and row["mode"] == "solo"
    assert row["state"] == "waiting" and row["host_ready"] == 0 and row["guest_ready"] == 0

    # Host leaving a duo lobby cancels it.
    conn.execute("UPDATE lobbies SET guest=?, mode='duo', state='finding', host_ready=1, guest_ready=1 WHERE id='LFLOW'", (G,))
    conn.commit()
    cap.clear()
    h.lobby_action(conn, H, "LFLOW", {"action": "leave"})
    assert cap["status"] == 200 and conn.execute("SELECT state FROM lobbies WHERE id='LFLOW'").fetchone()["state"] == "cancelled"
    print("duo lobby readiness flow: ok")

    # ---------- 2. 4 duos + 2 solos = 10 seats: pairs stay together, duo ELO registered ----------
    reset_play(conn)
    n = 10
    pairs = []
    for i, (he, ge) in enumerate(((1010, 1000), (1200, 1180), (1400, 1390), (1600, 1580))):
        hs, gs = add_user(conn, n, he), add_user(conn, n + 1, ge)
        n += 2
        add_duo(conn, i, hs, gs, wait=i)
        pairs.append((hs, gs))
    solos = [add_user(conn, n, 1100), add_user(conn, n + 1, 1500)]
    add_solo(conn, 101, solos[0], wait=10)
    add_solo(conn, 102, solos[1], wait=11)
    conn.commit()
    made = matchmaker.form_matches(conn)
    print("4 duos + 2 solos ->", made)
    assert len(made) == 1, made
    mid = made[0]
    mrow = conn.execute("SELECT mode, pair_key, state FROM matches WHERE id=?", (mid,)).fetchone()
    rows = {r["steamid64"]: dict(r) for r in conn.execute("SELECT * FROM match_players WHERE match_id=?", (mid,))}
    assert len(rows) == 10 and mrow["state"] == "accepting" and mrow["mode"] == "duo"
    teams = {}
    for s, r in rows.items():
        teams.setdefault(r["team"], []).append(s)
    print("teams:", {k: len(v) for k, v in teams.items()})
    assert len(teams.get("T1", [])) == 5 and len(teams.get("T2", [])) == 5
    pk_list = mrow["pair_key"].split(",")
    assert len(pk_list) == 4, mrow["pair_key"]
    for hs, gs in pairs:
        assert rows[hs]["team"] == rows[gs]["team"], "duo partners must be on the same team"
        pk = ":".join(sorted((hs, gs)))
        assert rows[hs]["pair_key"] == rows[gs]["pair_key"] == pk
        assert rows[hs]["queue_mode"] == "duo" and rows[gs]["queue_mode"] == "duo"
        assert rows[hs]["elo_win"] == 20 and rows[hs]["elo_loss"] == -50
        assert rows[gs]["elo_win"] == 20 and rows[gs]["elo_loss"] == -50
        assert pk in pk_list
    for s in solos:
        assert rows[s]["queue_mode"] == "solo" and rows[s]["pair_key"] == ""
        assert rows[s]["elo_win"] == 35 and rows[s]["elo_loss"] == -35
    elo_sum = {t: sum(conn.execute("SELECT elo FROM users WHERE steamid64=?", (s,)).fetchone()[0] for s in members) for t, members in teams.items()}
    print("team elo sums:", elo_sum)
    assert abs(elo_sum["T1"] - elo_sum["T2"]) <= 500
    assert matchmaker.form_matches(conn) == [], "found lobbies must not form a second match"
    # All 10 players (hosts, guests, solos) accept; the 10th accept starts veto.
    all_ids = list(rows)
    for s in all_ids[:-1]:
        matchmaker.accept_match(conn, mid, s)
    assert conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()["state"] == "accepting"
    matchmaker.accept_match(conn, mid, all_ids[-1])
    assert conn.execute("SELECT state FROM matches WHERE id=?", (mid,)).fetchone()["state"] == "veto"
    print("duo matchmaking: 4 duos + 2 solos teams + ELO registration + 10 accepts: ok")

    # ---------- 3. Five duos (no solos) cannot make two legal 5v5 teams ----------
    reset_play(conn)
    for i in range(5):
        hs, gs = add_user(conn, 30 + 2 * i, 1000 + 50 * i), add_user(conn, 31 + 2 * i, 1010 + 50 * i)
        add_duo(conn, 10 + i, hs, gs, wait=i)
    conn.commit()
    assert matchmaker.form_matches(conn) == [], "five duos cannot be split into two 5-player teams"
    assert conn.execute("SELECT COUNT(*) FROM lobbies WHERE state='finding'").fetchone()[0] == 5
    # Two solo players join later: the earliest four duos + both solos form (backtracking picks 10 seats).
    sa, sb = add_user(conn, 50, 1000), add_user(conn, 51, 1000)
    add_solo(conn, 201, sa, wait=20)
    add_solo(conn, 202, sb, wait=21)
    conn.commit()
    made = matchmaker.form_matches(conn)
    print("5 duos + 2 solos ->", made)
    assert len(made) == 1, made
    mrow = conn.execute("SELECT mode, pair_key FROM matches WHERE id=?", (made[0],)).fetchone()
    assert mrow["mode"] == "duo" and len(mrow["pair_key"].split(",")) == 4, mrow["pair_key"]
    assert conn.execute("SELECT COUNT(*) FROM lobbies WHERE state='finding' AND mode='duo'").fetchone()[0] == 1, "the newest duo keeps searching"
    print("five duos wait; adding two solos forms with the earliest four duos: ok")

    # ---------- 4. 1 duo + 8 solos = 10 seats ----------
    reset_play(conn)
    hs, gs = add_user(conn, 60, 2000), add_user(conn, 61, 1950)
    add_duo(conn, 20, hs, gs, wait=0)
    solos8 = []
    for i in range(8):
        s = add_user(conn, 62 + i, 1900 - i * 120)
        add_solo(conn, 300 + i, s, wait=1 + i)
        solos8.append(s)
    conn.commit()
    made = matchmaker.form_matches(conn)
    print("1 duo + 8 solos ->", made)
    assert len(made) == 1, made
    rows = {r["steamid64"]: dict(r) for r in conn.execute("SELECT * FROM match_players WHERE match_id=?", (made[0],))}
    assert len(rows) == 10 and rows[hs]["team"] == rows[gs]["team"]
    assert rows[hs]["queue_mode"] == "duo" and rows[gs]["queue_mode"] == "duo"
    assert all(rows[s]["queue_mode"] == "solo" for s in solos8)
    t1 = [s for s, r in rows.items() if r["team"] == "T1"]
    assert len(t1) == 5
    print("1 duo + 8 solos: pair together, 8 solos registered solo: ok")

    # ---------- 5. ELO window covers both duo members ----------
    reset_play(conn)
    hs, gs = add_user(conn, 80, 1000), add_user(conn, 81, 2001)
    add_duo(conn, 30, hs, gs, wait=0)
    for i in range(9):
        add_solo(conn, 400 + i, add_user(conn, 82 + i, 1000), wait=1 + i)
    conn.commit()
    assert matchmaker.form_matches(conn) == [], "guest at 2,001 ELO is outside the 1,000 window"
    conn.execute("UPDATE users SET elo=2000 WHERE steamid64=?", (gs,))
    conn.commit()
    made = matchmaker.form_matches(conn)
    assert len(made) == 1, "exactly 1,000 apart across host+guest is allowed"
    print("duo ELO window includes the guest: ok")

    # ---------- 6. Blocked guest is never matched with the blocker ----------
    reset_play(conn)
    hs, gs = add_user(conn, 100, 1000), add_user(conn, 101, 1000)
    blocker = add_user(conn, 102, 1000)
    add_duo(conn, 40, hs, gs, wait=0)
    add_solo(conn, 500, blocker, wait=1)
    for i in range(7):
        add_solo(conn, 501 + i, add_user(conn, 103 + i, 1000), wait=2 + i)
    conn.execute("INSERT INTO player_blocks (blocker,blocked,created_at) VALUES (?,?,?)", (blocker, gs, now))
    conn.commit()
    assert matchmaker.form_matches(conn) == [], "blocked guest must keep the group from forming"
    conn.execute("DELETE FROM player_blocks")
    conn.commit()
    assert len(matchmaker.form_matches(conn)) == 1, "after unblocking the same 10 form a match"
    print("blocked duo guest excluded from matches: ok")

    # ---------- 7. Closing queue pauses duo searches too; guest decline returns the duo lobby to waiting ----------
    reset_play(conn)
    hs, gs = add_user(conn, 120, 1000), add_user(conn, 121, 1000)
    add_duo(conn, 50, hs, gs, wait=0)
    solos8 = []
    for i in range(8):
        s = add_user(conn, 122 + i, 1000)
        add_solo(conn, 600 + i, s, wait=1 + i)
        solos8.append(s)
    conn.execute("UPDATE settings SET value='0' WHERE key='matchmaking_open'")
    conn.commit()
    assert matchmaker.form_matches(conn) == []
    row = conn.execute("SELECT state, host_ready, guest_ready, guest, mode FROM lobbies WHERE id='LD50'").fetchone()
    print("closed queue duo lobby:", dict(row))
    assert row["state"] == "waiting" and row["host_ready"] == 0 and row["guest_ready"] == 0
    assert row["guest"] == gs and row["mode"] == "duo"
    conn.execute("UPDATE settings SET value='1' WHERE key='matchmaking_open'")
    conn.execute("UPDATE lobbies SET state='finding', host_ready=1, guest_ready=1 WHERE state='waiting'")
    conn.commit()
    made = matchmaker.form_matches(conn)
    assert len(made) == 1, made
    mid = made[0]
    # The invited friend declines the accept: their duo lobby returns to waiting, solos keep searching.
    msg, code = matchmaker.decline_match(conn, mid, gs)
    assert code == 200 and msg == "declined"
    row = conn.execute("SELECT state, host_ready, guest_ready, guest FROM lobbies WHERE id='LD50'").fetchone()
    print("after guest decline:", dict(row))
    assert row["state"] == "waiting" and row["host_ready"] == 0 and row["guest_ready"] == 0 and row["guest"] == gs
    finding = conn.execute("SELECT COUNT(*) FROM lobbies WHERE state='finding' AND mode='solo'").fetchone()[0]
    assert finding == 8, finding
    print("queue close + guest decline handling: ok")

print("DUO QUEUE TEST: ALL PASS")
