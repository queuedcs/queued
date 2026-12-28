import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import app  # noqa: E402
import badges  # noqa: E402

TMP = Path("/tmp/qseptest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

A = "76561198000000001"
B = "76561198000000002"
C = "76561198000000003"
D = "76561198000000004"
now = db.now()


def match(conn, mid, mode, pair, players):
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at,ended_at) VALUES (?,?,?,?,?, 'finished',?,?)",
        (mid, "NA", mode, pair, "Mirage", now, now),
    )
    for sid, result, kills, deaths, adr, rating in players:
        conn.execute(
            """INSERT INTO match_players
               (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
               VALUES (?,?,?,?,1000,1000,?,?,0,?,50,70,?,1)""",
            (mid, sid, "A", result, kills, deaths, adr, rating),
        )


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    for i, (sid, name) in enumerate([(A, "Alpha"), (B, "Bravo"), (C, "Charlie"), (D, "Opponent")], 1):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) VALUES (?,?,?,?,?,?, 'NA')",
            (sid, i, "CODE000" + str(i), name, now, now),
        )
    match(conn, "solo1", "solo", "", [(A, "W", 20, 10, 90, 1.2), (D, "L", 10, 20, 60, 0.7)])
    match(conn, "solo2", "solo", "", [(A, "L", 12, 16, 70, 0.9), (D, "W", 16, 12, 80, 1.1)])
    match(conn, "duo1", "duo", ":".join(sorted([A, B])), [(A, "W", 18, 12, 85, 1.15), (B, "W", 15, 14, 80, 1.05)])
    match(conn, "duo2", "duo", ":".join(sorted([A, B])), [(A, "L", 10, 18, 55, 0.6), (B, "L", 9, 17, 50, 0.55)])
    match(conn, "duo3", "duo", ":".join(sorted([A, C])), [(A, "W", 22, 11, 95, 1.3), (C, "W", 19, 13, 82, 1.1)])
    conn.commit()

    solo = app.player_stats(conn, A, "solo")
    print("solo stats:", {k: solo[k] for k in ("matches", "wins", "losses", "winrate")})
    assert solo["matches"] == 2, solo["matches"]

    duos = app.duo_partnerships(conn, A)
    print("duo partners:", [(d["partner"]["display_name"], d["matches"], d["wins"], d["winrate"], d["kd"]) for d in duos])
    assert len(duos) == 2, duos
    by = {d["partner"]["steamid64"]: d for d in duos}
    assert by[B]["matches"] == 2 and by[B]["wins"] == 1
    assert by[C]["matches"] == 1 and by[C]["wins"] == 1

    ua = conn.execute("SELECT * FROM users WHERE steamid64=?", (A,)).fetchone()
    earned = {b["id"]: b["earned"] for b in badges.compute_badges(conn, A, ua)}
    print("badges from solo only:", {k: earned[k] for k in ("first-match", "matches-10", "first-100")})
    assert earned["first-match"] is True
    assert earned["matches-10"] is False

    h = object.__new__(app.Handler)
    h.current_user = lambda conn: (None, None)
    captured = {}
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)

    h.finalize_match(conn, "solo1")
    elo_after_solo = conn.execute("SELECT elo, peak_elo FROM users WHERE steamid64=?", (A,)).fetchone()
    print("after solo finalize:", dict(elo_after_solo))
    assert elo_after_solo["elo"] == 1018
    h.finalize_match(conn, "duo1")
    elo_after_duo = conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"]
    pair = conn.execute("SELECT * FROM duo_pairs").fetchone()
    print("after duo finalize: user elo", elo_after_duo, "pair", dict(pair))
    assert elo_after_duo == 1018
    assert pair["elo"] == 1018

    h.api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["duo"]})
    print("duo ladder:", [(p["a"]["display_name"], p["b"]["display_name"], p["elo"], p["matches"], p["wins"]) for p in captured["obj"]["pairs"]])
    assert len(captured["obj"]["pairs"]) == 1

    captured.clear()
    h.api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["solo"]})
    alpha = [p for p in captured["obj"]["players"] if p["steamid64"] == A][0]
    print("solo ladder Alpha:", {k: alpha[k] for k in ("elo", "matches", "wins")})
    assert alpha["matches"] == 2, alpha["matches"]
    ladder_names = [p["display_name"] for p in captured["obj"]["players"]]
    print("zero-match players excluded:", "Bravo" not in ladder_names, ladder_names)
    assert "Bravo" not in ladder_names
    assert all(p["matches"] > 0 for p in captured["obj"]["players"])

    hist = conn.execute("SELECT mode, COUNT(*) c FROM elo_history GROUP BY mode ORDER BY mode").fetchall()
    print("elo history by mode:", [dict(r) for r in hist])
    assert {r["mode"]: r["c"] for r in hist} == {"duo": 2, "solo": 2}

    # Ready gating: season must be active, and all-ready auto-starts search when the server is live.
    conn.execute("UPDATE users SET invited_by=? WHERE steamid64=?", (D, A))
    conn.execute("INSERT INTO settings (key,value) VALUES ('matchmaking_open','0'), ('server_addr','')")
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at) VALUES ('L1','C1','NA','solo',?,'waiting',?,?)",
                 (A, now, now))
    conn.commit()
    h2 = object.__new__(app.Handler)
    cap2 = {}
    h2.send_json = lambda obj, status=200, headers=None: cap2.update(obj=obj, status=status)
    real_season = app.season_info
    app.season_info = lambda: {"state": "upcoming", "name": "Season One"}
    cap2.clear()
    h2.lobby_action(conn, A, "L1", {"action": "ready", "ready": True})
    print("ready before season:", cap2["status"], cap2["obj"].get("error"))
    assert cap2["status"] == 409
    app.season_info = lambda: {"state": "active", "name": "Season One"}
    cap2.clear()
    h2.lobby_action(conn, A, "L1", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='L1'").fetchone()
    print("ready with no server:", dict(row))
    assert row["host_ready"] == 1 and row["state"] != "finding"
    conn.execute("UPDATE settings SET value='1' WHERE key='matchmaking_open'")
    conn.execute("UPDATE settings SET value='1.2.3.4:27015' WHERE key='server_addr'")
    conn.execute("UPDATE lobbies SET host_ready=0 WHERE id='L1'")
    conn.commit()
    cap2.clear()
    h2.lobby_action(conn, A, "L1", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready, state, search_started_at FROM lobbies WHERE id='L1'").fetchone()
    print("ready with live server:", dict(row))
    assert row["host_ready"] == 1 and row["state"] == "finding" and row["search_started_at"]
    app.season_info = lambda: {}
    conn.execute("UPDATE lobbies SET host_ready=0, state='waiting' WHERE id='L1'")
    conn.commit()
    h2.lobby_action(conn, A, "L1", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready FROM lobbies WHERE id='L1'").fetchone()
    print("ready with no season configured:", dict(row))
    assert row["host_ready"] == 1
    app.season_info = real_season

    # Team result agreement: partners must agree, and two teams cannot both win.
    conn.execute("INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES ('M1','NA','duo','A:B','Mirage','active',?)", (now,))
    for sid, team in ((A, "T1"), (B, "T1"), (C, "T2")):
        conn.execute(
            """INSERT INTO match_players
               (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
               VALUES ('M1',?,?,'',1000,1000,0,0,0,0,0,0,0,0)""",
            (sid, team),
        )
    conn.commit()
    h3 = object.__new__(app.Handler)
    cap3 = {}
    h3.send_json = lambda obj, status=200, headers=None: cap3.update(obj=obj, status=status)
    h3.match_report(conn, A, "M1", {"result": "W"})
    print("first team report:", cap3["status"])
    cap3.clear(); h3.match_report(conn, B, "M1", {"result": "L"})
    print("partner disagrees:", cap3["status"], cap3["obj"].get("error"))
    assert cap3["status"] == 409
    cap3.clear(); h3.match_report(conn, C, "M1", {"result": "W"})
    print("other team also wins:", cap3["status"], cap3["obj"].get("error"))
    assert cap3["status"] == 409
    cap3.clear(); h3.match_report(conn, C, "M1", {"result": "L"})
    print("other team loses:", cap3["status"])
    assert cap3["status"] == 200
    stored = {r["team"]: r["result"] for r in conn.execute("SELECT team,result FROM match_results WHERE match_id='M1'")}
    print("stored team results:", stored)
    assert stored == {"T1": "W", "T2": "L"}

print("SEPARATION TEST: ALL PASS")
