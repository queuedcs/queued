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
    for i, (sid, name) in enumerate([(A, "Alpha"), (B, "Bravo"), (C, "Charlie"), (D, "Opponent"),
                                     ("76561198000000005", "Echo Zero")], 1):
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
    print("solo-only breakdown:", {k: solo[k] for k in ("matches", "wins", "losses", "winrate", "duoPct")})
    assert solo["matches"] == 2 and solo["duoPct"] == 0
    overall = app.player_stats(conn, A)
    print("overall unified stats:", {k: overall[k] for k in ("matches", "wins", "losses", "winrate", "duoPct", "duoMatches", "soloMatches")})
    assert overall["matches"] == 5 and overall["wins"] == 3 and overall["losses"] == 2
    assert overall["soloMatches"] == 2 and overall["duoMatches"] == 3 and overall["duoPct"] == 60.0

    duos = app.duo_partnerships(conn, A)
    print("duo partners (most played first):", [(d["partner"]["display_name"], d["matches"], d["wins"], d["winrate"], d["kd"]) for d in duos])
    assert len(duos) == 2, duos
    assert duos[0]["partner"]["steamid64"] == B, "most played duo partner must be first"
    by = {d["partner"]["steamid64"]: d for d in duos}
    assert by[B]["matches"] == 2 and by[B]["wins"] == 1
    assert by[C]["matches"] == 1 and by[C]["wins"] == 1
    assert "elo" not in by[B] and "rank" not in by[B], "duo partner records must not carry a separate duo ELO"

    ua = conn.execute("SELECT * FROM users WHERE steamid64=?", (A,)).fetchone()
    earned = {b["id"]: b["earned"] for b in badges.compute_badges(conn, A, ua)}
    print("badges from unified matches:", {k: earned[k] for k in ("first-match", "matches-10", "first-100")})
    assert earned["first-match"] is True
    assert earned["matches-10"] is False

    h = object.__new__(app.Handler)
    h.current_user = lambda conn: (None, None)
    captured = {}
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)

    # These rows are finished for stats checks above; reopen them as active so
    # finalize_match can claim them once.
    conn.execute("UPDATE matches SET state='active', ended_at=0 WHERE id IN ('solo1','duo1')")
    # Matchmaker solo rows use T1/T2 teams. Give the fixture the same shape.
    conn.execute("UPDATE match_players SET team='T1' WHERE match_id='solo1' AND steamid64=?", (A,))
    conn.execute("UPDATE match_players SET team='T2' WHERE match_id='solo1' AND steamid64=?", (D,))
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES ('solo1','T1','W','server',?)", (now,))
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES ('solo1','T2','L','server',?)", (now,))
    conn.execute("INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES ('duo1',?,'W','server',?)", (":".join(sorted([A, B])), now))
    conn.commit()
    h.finalize_match(conn, "solo1")
    elo_after_solo = conn.execute("SELECT elo, peak_elo FROM users WHERE steamid64=?", (A,)).fetchone()
    print("after solo finalize:", dict(elo_after_solo))
    assert elo_after_solo["elo"] == 3535
    h.finalize_match(conn, "duo1")
    elo_a_duo = conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"]
    elo_b_duo = conn.execute("SELECT elo FROM users WHERE steamid64=?", (B,)).fetchone()["elo"]
    print("after duo finalize on the SAME ELO ladder: A =", elo_a_duo, "B =", elo_b_duo)
    assert elo_a_duo == 3555 and elo_b_duo == 3520, "duo win = +20 on each duo player's own ELO"
    assert conn.execute("SELECT COUNT(*) FROM duo_pairs").fetchone()[0] == 0, "no separate duo-pair ELO rows"
    mp_duo = {r["steamid64"]: dict(r) for r in conn.execute("SELECT * FROM match_players WHERE match_id='duo1'")}
    assert mp_duo[A]["elo_before"] == 3535 and mp_duo[A]["elo_after"] == 3555
    assert mp_duo[B]["elo_before"] == 3500 and mp_duo[B]["elo_after"] == 3520

    # Double-finalize is a no-op: ELO and history do not move twice.
    hist_before = conn.execute("SELECT COUNT(*) FROM elo_history").fetchone()[0]
    h.finalize_match(conn, "solo1")
    h.finalize_match(conn, "duo1")
    assert conn.execute("SELECT COUNT(*) FROM elo_history").fetchone()[0] == hist_before
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"] == 3555
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (B,)).fetchone()["elo"] == 3520
    print("double finalize: no extra ELO")

    # One unified leaderboard: no solo/duo toggle; mode param is ignored for compatibility.
    h.api_get("/api/leaderboard", {"region": ["ALL"], "mode": ["duo"]})
    assert captured["obj"]["mode"] == "all" and "pairs" not in captured["obj"]
    assert len(captured["obj"]["players"]) >= 4

    captured.clear()
    h.api_get("/api/leaderboard", {"region": ["ALL"]})
    ladder = captured["obj"]
    assert ladder["mode"] == "all" and "pairs" not in ladder and len(ladder["rewards"]) == 10
    by_sid = {p["steamid64"]: p for p in ladder["players"]}
    alpha = by_sid[A]
    print("unified ladder Alpha:", {k: alpha[k] for k in ("elo", "matches", "wins", "winrate", "reward")})
    assert alpha["elo"] == 3555 and alpha["matches"] == 5 and alpha["wins"] == 3, alpha
    assert alpha["reward"] == "Survival Knife | Fade (Factory New)"
    bravo = by_sid[B]
    assert bravo["elo"] == 3520 and bravo["matches"] == 2 and bravo["wins"] == 1, bravo
    ladder_names = [p["display_name"] for p in ladder["players"]]
    print("zero-match players excluded:", "Echo Zero" not in ladder_names, ladder_names)
    assert "Echo Zero" not in ladder_names
    assert all(p["matches"] > 0 for p in ladder["players"])
    assert [r["holder"]["display_name"] for r in ladder["rewards"][:2]] == ["Alpha", "Bravo"]

    hist = conn.execute("SELECT mode, COUNT(*) c FROM elo_history GROUP BY mode ORDER BY mode").fetchall()
    print("elo history by mode:", [dict(r) for r in hist])
    assert {r["mode"]: r["c"] for r in hist} == {"duo": 2, "solo": 2}

    # Queueing trigger: only the owner's matchmaking_open setting + a live server for the
    # lobby's region allow Queue up. Season dates are display-only and never block queueing.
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
    row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='L1'").fetchone()
    print("queue while owner trigger closed:", cap2["status"], cap2["obj"].get("error"), dict(row))
    assert cap2["status"] == 409 and cap2["obj"].get("queueClosed") is True
    assert cap2["obj"].get("serverReady") is False and row["host_ready"] == 0 and row["state"] == "waiting"
    assert app.public_config(conn, False)["matchmakingOpen"] is False
    assert app.public_config(conn, False)["openRegions"] == []
    # Owner turns the trigger on, but no server is registered for the region yet.
    conn.execute("UPDATE settings SET value='1' WHERE key='matchmaking_open'")
    conn.execute("UPDATE settings SET value='1.2.3.4:27015' WHERE key='server_addr'")
    conn.commit()
    cap2.clear()
    h2.lobby_action(conn, A, "L1", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='L1'").fetchone()
    print("queue with trigger on but no server:", cap2["status"], cap2["obj"].get("error"), dict(row))
    assert cap2["status"] == 409 and cap2["obj"].get("serverReady") is False
    assert "No game server" in cap2["obj"]["error"] and row["host_ready"] == 0 and row["state"] == "waiting"
    # Live server + owner trigger: Queue up works even though the season date is in the future.
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv-sep','Sep NA','NA','manual','','1.2.3.4:27015','127.0.0.1:27015','steam://connect/1.2.3.4:27015','online',1,?,?)",
        (now, now),
    )
    conn.commit()
    cap2.clear()
    h2.lobby_action(conn, A, "L1", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready, state, search_started_at FROM lobbies WHERE id='L1'").fetchone()
    print("queued with owner trigger + live server:", dict(row))
    assert cap2["status"] == 200 and row["host_ready"] == 1 and row["state"] == "finding" and row["search_started_at"]
    cfg_open = app.public_config(conn, False)
    assert cfg_open["matchmakingOpen"] is True and cfg_open["openRegions"] == ["NA"]
    # Server goes offline: queue closes immediately in config and the next Queue up is rejected.
    conn.execute("UPDATE servers SET status='offline' WHERE id='srv-sep'")
    conn.execute("UPDATE lobbies SET host_ready=0, state='waiting', search_started_at=NULL WHERE id='L1'")
    conn.commit()
    assert app.public_config(conn, False)["matchmakingOpen"] is False
    assert app.public_config(conn, False)["openRegions"] == []
    # Region gate: server online in EU only; an NA lobby cannot queue or start.
    conn.execute("UPDATE servers SET status='online', region='EU' WHERE id='srv-sep'")
    conn.commit()
    assert app.public_config(conn, False)["openRegions"] == ["EU"]
    cap2.clear()
    h2.lobby_action(conn, A, "L1", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='L1'").fetchone()
    print("queue with no NA server:", cap2["status"], cap2["obj"].get("error"), dict(row))
    assert cap2["status"] == 409 and cap2["obj"].get("serverReady") is False
    assert row["host_ready"] == 0 and row["state"] == "waiting"
    cap2.clear()
    h2.lobby_action(conn, A, "L1", {"action": "start"})
    print("start with no NA server:", cap2["status"], cap2["obj"].get("error"))
    assert cap2["status"] == 409 and cap2["obj"].get("serverReady") is False
    # The owner trigger still works when no season metadata is configured.
    conn.execute("UPDATE servers SET region='NA' WHERE id='srv-sep'")
    conn.commit()
    app.season_info = lambda: {}
    cap2.clear()
    h2.lobby_action(conn, A, "L1", {"action": "ready", "ready": True})
    row = conn.execute("SELECT host_ready, state FROM lobbies WHERE id='L1'").fetchone()
    print("queued with no season configured:", dict(row))
    assert cap2["status"] == 200 and row["host_ready"] == 1 and row["state"] == "finding"
    app.season_info = real_season

    # Player reports are stats claims only. They never write team results or move ELO.
    conn.execute("INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES ('M1','NA','solo','','Mirage','active',?)", (now,))
    for sid, team in ((A, "T1"), (B, "T2")):
        conn.execute(
            """INSERT INTO match_players
               (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
               VALUES ('M1',?,?,'',1000,1000,0,0,0,0,0,0,0,0)""",
            (sid, team),
        )
    conn.commit()
    elo_before_report = conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"]
    h3 = object.__new__(app.Handler)
    cap3 = {}
    h3.send_json = lambda obj, status=200, headers=None: cap3.update(obj=obj, status=status)
    h3.match_report(conn, A, "M1", {"result": "W", "kills": 20})
    print("player report:", cap3["status"], cap3["obj"].get("finalized"))
    assert cap3["status"] == 200 and cap3["obj"].get("finalized") is False
    assert conn.execute("SELECT COUNT(*) FROM match_results WHERE match_id='M1'").fetchone()[0] == 0
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"] == elo_before_report
    assert conn.execute("SELECT state FROM matches WHERE id='M1'").fetchone()["state"] == "active"
    cap3.clear(); h3.match_report(conn, C, "M1", {"result": "W"})
    print("non-participant report:", cap3["status"])
    assert cap3["status"] == 403

    # Both players report stats, but a partial server event (one team only) must
    # not finalize the match or move ELO.
    cap3.clear(); h3.match_report(conn, B, "M1", {"result": "L"})
    assert cap3["status"] == 200
    msg_p, status_p = h3.apply_server_result(conn, "M1", {
        "teams": {"T1": 16, "T2": 12},
        "players": [{"steamid64": A, "team": "T1", "kills": 20}],
    })
    conn.commit()
    st_p = conn.execute("SELECT state FROM matches WHERE id='M1'").fetchone()["state"]
    elo_p = conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"]
    print("partial server result:", msg_p, status_p, st_p, elo_p)
    assert status_p == 200 and st_p == "active" and elo_p == elo_before_report

    # Only the authenticated game server result finalizes the match and moves ELO.
    msg, status = h3.apply_server_result(conn, "M1", {
        "teams": {"T1": 16, "T2": 12},
        "players": [
            {"steamid64": A, "team": "T1", "kills": 21, "deaths": 10, "assists": 4, "adr": 95, "hs_pct": 50, "kast": 75, "rating": 1.3},
            {"steamid64": B, "team": "T2", "kills": 10, "deaths": 21, "assists": 2, "adr": 60, "hs_pct": 40, "kast": 60, "rating": 0.7},
        ],
    })
    conn.commit()
    elo_a = conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"]
    elo_b = conn.execute("SELECT elo FROM users WHERE steamid64=?", (B,)).fetchone()["elo"]
    state = conn.execute("SELECT state FROM matches WHERE id='M1'").fetchone()["state"]
    print("server result:", msg, status, "state", state, "elo", elo_a, elo_b)
    assert status == 200 and state == "finished"
    assert elo_a == elo_before_report + 35 and elo_b == 3485

    # A repeated server result cannot finalize twice.
    msg2, status2 = h3.apply_server_result(conn, "M1", {
        "teams": {"T1": 16, "T2": 12},
        "players": [{"steamid64": A, "team": "T1"}, {"steamid64": B, "team": "T2"}],
    })
    assert status2 == 200 and msg2 == "already finished"
    assert conn.execute("SELECT elo FROM users WHERE steamid64=?", (A,)).fetchone()["elo"] == elo_a

    # Server results are rejected before the match is active (for example in veto).
    conn.execute("INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES ('M0','NA','solo','','Mirage','veto',?)", (now,))
    conn.execute(
        """INSERT INTO match_players
           (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
           VALUES ('M0',?,'T1','',1000,1000,0,0,0,0,0,0,0,0)""",
        (A,),
    )
    conn.commit()
    msg0, status0 = h3.apply_server_result(conn, "M0", {
        "teams": {"T1": 16, "T2": 12},
        "players": [{"steamid64": A, "team": "T1"}],
    })
    print("server result before active:", msg0, status0)
    assert status0 == 409 and conn.execute("SELECT state FROM matches WHERE id='M0'").fetchone()["state"] == "veto"

    # Manual duo matches use T1/T2 team labels. The pair still gets its server result.
    cd = ":".join(sorted([C, D]))
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES ('DUO-M','NA','duo',?,'Nuke','active',?)",
        (cd, now),
    )
    for sid in (C, D):
        conn.execute(
            """INSERT INTO match_players
               (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
               VALUES ('DUO-M',?,'T1','W',1000,1000,0,0,0,0,0,0,0,1)""",
            (sid,),
        )
    conn.execute(
        "INSERT INTO match_results (match_id,team,result,reported_by,created_at) VALUES ('DUO-M','T1','W','server',?)",
        (now,),
    )
    conn.commit()
    h.finalize_match(conn, "DUO-M")
    elo_c = conn.execute("SELECT elo FROM users WHERE steamid64=?", (C,)).fetchone()["elo"]
    elo_d = conn.execute("SELECT elo FROM users WHERE steamid64=?", (D,)).fetchone()["elo"]
    print("manual duo server result on unified ELO: C =", elo_c, "D =", elo_d)
    assert elo_c == 3520 and elo_d == 3485, (elo_c, elo_d)
    assert conn.execute("SELECT COUNT(*) FROM duo_pairs").fetchone()[0] == 0

    # A late player report completes a match when the server result is ready
    # for every team and the late report matches its team result.
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES ('M2','NA','solo','','Inferno','active',?)",
        (now,),
    )
    for sid, team in ((A, "T1"), (B, "T2"), (C, "T2")):
        conn.execute(
            """INSERT INTO match_players
               (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
               VALUES ('M2',?,?,'',1000,1000,0,0,0,0,0,0,0,0)""",
            (sid, team),
        )
    conn.commit()
    msg_s, st_s = h3.apply_server_result(conn, "M2", {
        "teams": {"T1": 16, "T2": 12},
        "players": [
            {"steamid64": A, "team": "T1", "kills": 20, "deaths": 10},
            {"steamid64": B, "team": "T2", "kills": 10, "deaths": 20},
        ],
    })
    conn.commit()
    st_m2 = conn.execute("SELECT state FROM matches WHERE id='M2'").fetchone()["state"]
    print("server result before late report:", msg_s, st_s, st_m2)
    assert st_s == 200 and st_m2 == "active"
    cap3.clear()
    h3.match_report(conn, C, "M2", {"result": "L", "kills": 8})
    st_m2 = conn.execute("SELECT state FROM matches WHERE id='M2'").fetchone()["state"]
    print("late report finalizes:", cap3["status"], cap3["obj"].get("finalized"), st_m2)
    assert cap3["status"] == 200 and cap3["obj"].get("finalized") is True and st_m2 == "finished"

print("SEPARATION TEST: ALL PASS")
