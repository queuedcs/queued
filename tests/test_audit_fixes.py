"""Regression tests for the audit priority fixes (low -> medium -> high)."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import matchmaker  # noqa: E402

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
    assert "serverMode" in text("static/js/lobby.js")
    assert "srv-state" not in text("static/js/home.js") and "live-strip" not in text("static/index.html")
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

with db.connect() as conn:
    # ---------------- MEDIUM ----------------
    # M1: veto end uses the match/lobby region, not the players' profile regions.
    conn.execute("UPDATE users SET region='EU' WHERE steamid64 IN (?,?)", (A, B))
    conn.execute("UPDATE matches SET state='finished' WHERE id='m-pres'")
    conn.execute("UPDATE lobbies SET state='cancelled' WHERE id='lp'")
    conn.execute("INSERT INTO matches (id,region,mode,map,state,server_id,created_at) VALUES ('m-reg','NA','solo','','veto','',?)", (now,))
    conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES ('m-reg',?,'T1','',1000,1000,0)", (A,))
    conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES ('m-reg',?,'T2','',1000,1000,0)", (B,))
    for i, banned in enumerate(app.MAP_POOL[:-2]):
        conn.execute("INSERT INTO match_veto (match_id,steamid64,team,action,map,created_at) VALUES ('m-reg',?,?,?,?,?)",
                     (A if i % 2 == 0 else B, "T1" if i % 2 == 0 else "T2", "ban", banned, now + i))
    conn.execute("INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
                 "VALUES ('srv-eu','EU','EU','manual','','2.2.2.2:27015','','steam://connect/2.2.2.2:27015','online',1,?,?)", (now, now))
    conn.execute("INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
                 "VALUES ('srv-na','NA','NA','manual','','1.1.1.1:27015','','steam://connect/1.1.1.1:27015','online',1,?,?)", (now, now))
    conn.commit()
    h, cap = new_handler()
    h.match_veto_action(conn, A, "m-reg", {"map": app.MAP_POOL[-2]})
    assert cap["status"] == 200, cap
    row = conn.execute("SELECT region, server_id, state, map, t_start_team FROM matches WHERE id='m-reg'").fetchone()
    print("M1 region after veto:", dict(row))
    assert row["region"] == "NA" and row["server_id"] == "srv-na" and row["state"] == "active"
    assert row["map"] == app.MAP_POOL[-2] and row["t_start_team"] == "T1"
    # M6 active deadline was set on manual activation.
    assert conn.execute("SELECT active_deadline FROM matches WHERE id='m-reg'").fetchone()["active_deadline"] > now
    conn.execute("UPDATE matches SET state='finished' WHERE id='m-reg'")
    conn.execute("DELETE FROM servers WHERE id IN ('srv-eu','srv-na')")
    conn.commit()
    print("M1 match region stable: ok")

    # M2: lobby voice mute targets the other participant (guest can mute host).
    lobby_js = text("static/js/lobby.js")
    assert "function lobbyVoicePeer(l)" in lobby_js
    assert "if (l.host === hostId()) return l.guestAgent || null;" in lobby_js
    assert "if (l.guest === hostId()) return l.hostAgent || null;" in lobby_js
    assert "const target = lobbyVoicePeer(l);" in lobby_js
    assert "mb.dataset.name = target.display_name" in lobby_js
    print("M2 lobby mute target: ok")

    # M3: PTT capture cleans up on modal close / Escape.
    prof = text("static/js/profile.js")
    assert "let pttCleanup = null;" in prof and "function () { if (pttCleanup) pttCleanup(); }" in prof
    assert "if (Q.ptt.capture) return;" in prof and "e.code === 'Escape'" in prof
    print("M3 PTT capture cleanup: ok")

    # M4: show_stats/show_rip are enforced server-side (and still returned to the owner).
    D = "76561198000030010"
    E = "76561198000030011"
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,show_stats,show_rip) "
                 "VALUES (?,?,?,?,?,?, 'NA',0,0)", (D, 50, "AUDD50", "PrivatePlayer", now, now))
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) "
                 "VALUES (?,?,?,?,?,?, 'NA')", (E, 51, "AUDE51", "Viewer", now, now))
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at,ended_at) VALUES ('m-priv','NA','solo','Mirage','finished',?,?)", (now, now))
    conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed) "
                 "VALUES ('m-priv',?,'T1','W',1000,1018,20,10,3,90.0,50.0,70.0,1.2,1)", (D,))
    conn.commit()
    orig_current_user = app.Handler.current_user
    try:
        app.Handler.current_user = lambda self, c: (E, "tok")
        hv, capv = new_handler()
        hv.headers = {}
        hv.client_address = ("127.0.0.1", 12345)
        hv.api_get("/api/profile/" + D, {})
        assert capv["status"] == 200, capv
        assert capv["obj"]["profile"]["stats"] is None
        assert capv["obj"]["profile"]["duoPartners"] == [] and capv["obj"]["profile"]["eloHistory"] == []
        capv.clear()
        hv.api_get("/api/rip/" + D, {})
        assert capv["status"] == 200 and capv["obj"]["sources"] == {} and "private" in capv["obj"].get("note", "")
        app.Handler.current_user = lambda self, c: (D, "tok")
        hd, capd = new_handler()
        hd.headers = {}
        hd.client_address = ("127.0.0.1", 12345)
        hd.api_get("/api/profile/" + D, {})
        assert capd["obj"]["profile"]["stats"] and capd["obj"]["profile"]["stats"]["matches"] == 1
    finally:
        app.Handler.current_user = orig_current_user
    print("M4 hidden stats enforced server-side: ok")

    # M5: closing matchmaking pauses finding lobbies and blocks match formation.
    U = [f"7656119800004{i:04d}" for i in range(10)]
    for i, sid in enumerate(U):
        conn.execute("INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region) "
                     "VALUES (?,?,?,?,?,?,?, 'NA')", (sid, 100 + i, f"AUDF{i:02d}", "creator", f"F{i}", now, now))
        conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at,search_started_at) "
                     "VALUES (?,?, 'NA','solo',?,'finding',?,?,?)", (f"Lf{i}", f"LFC{i}", sid, now, now, now))
    conn.execute("INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
                 "VALUES ('srv-m5','M5','NA','manual','','3.3.3.3:27015','','steam://connect/3.3.3.3:27015','online',1,?,?)", (now, now))
    conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('matchmaking_open','0')")
    conn.commit()
    print("M5 closed form_matches:", matchmaker.form_matches(conn))
    assert matchmaker.form_matches(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM lobbies WHERE id LIKE 'Lf%' AND state='waiting'").fetchone()[0] == 10
    conn.execute("UPDATE settings SET value='1' WHERE key='matchmaking_open'")
    for i in range(10):
        conn.execute("UPDATE lobbies SET state='finding', search_started_at=? WHERE id=?", (now, f"Lf{i}"))
    conn.commit()
    made_m5 = matchmaker.form_matches(conn)
    assert len(made_m5) == 1, made_m5
    print("M5 matchmaking_open gate: ok")

    # M6: veto and manual active deadlines cancel, release lobbies, and leave DatHost matches to the DatHost worker.
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,match_id,host_ready,created_at,updated_at) "
                 "VALUES ('Lf-time','LFT','NA','solo',?,'found','vt',1,?,?)", (U[0], now, now))
    conn.execute("INSERT INTO matches (id,region,mode,map,state,accept_deadline,veto_deadline,created_at) "
                 "VALUES ('vt','NA','solo','','veto',?, ?,?)", (now + 30, now - 5, now))
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,match_id,host_ready,created_at,updated_at) "
                 "VALUES ('Lf-act','LFA','NA','solo',?,'found','at',1,?,?)", (U[1], now, now))
    conn.execute("INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
                 "VALUES ('srv-t','T','NA','manual','','4.4.4.4:27015','','steam://connect/4.4.4.4:27015','online',1,?,?)", (now, now))
    conn.execute("INSERT INTO matches (id,region,mode,map,state,server_id,active_deadline,created_at) "
                 "VALUES ('at','NA','solo','Mirage','active','srv-t',?,?)", (now - 5, now))
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,match_id,host_ready,created_at,updated_at) "
                 "VALUES ('Lf-dh','LFD','NA','solo',?,'found','dh-at',1,?,?)", (U[2], now, now))
    conn.execute("INSERT INTO matches (id,region,mode,map,state,server_id,provider_server_id,provider_match_id,active_deadline,created_at) "
                 "VALUES ('dh-at','NA','solo','Mirage','active','srv-dh','dup-x','dh-match',?,?)", (now - 5, now))
    conn.commit()
    assert matchmaker.expire_veto(conn) == 1
    row = conn.execute("SELECT state, cancel_reason FROM matches WHERE id='vt'").fetchone()
    lob = conn.execute("SELECT state, match_id, host_ready FROM lobbies WHERE id='Lf-time'").fetchone()
    print("M6 veto timeout:", dict(row), dict(lob))
    assert row["state"] == "cancelled" and "timed out" in row["cancel_reason"]
    assert lob["state"] == "waiting" and lob["match_id"] is None and lob["host_ready"] == 0
    assert matchmaker.expire_active(conn) == 1
    row = conn.execute("SELECT state, cancel_reason FROM matches WHERE id='at'").fetchone()
    assert row["state"] == "cancelled" and "timed out" in row["cancel_reason"]
    assert conn.execute("SELECT state FROM matches WHERE id='dh-at'").fetchone()["state"] == "active"
    print("M6 veto/active timeouts: ok")

    # M7: match room hides connect UI on finished/cancelled matches.
    mjs = text("static/js/match.js")
    assert "if (!m.server_addr || m.state === 'finished' || m.state === 'cancelled') return '';" in mjs
    assert "m.connect_url && m.state !== 'finished' && m.state !== 'cancelled'" in mjs
    print("M7 hide connect on finished/cancelled: ok")

    # M8: voice signals are scoped to the current voice session; stale signals are filtered and cursor advances.
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,guest,state,created_at,updated_at) "
                 "VALUES ('lv','LVC','NA','duo',?,?,'ready',?,?)", (A, B, now, now))
    conn.commit()
    a1 = app.new_voice_session(conn, A)
    b1 = app.new_voice_session(conn, B)
    old_id = app.store_voice_signal(conn, A, B, "offer", {"sdp": "old"})
    b2 = app.new_voice_session(conn, B)
    res = app.voice_signals_for(conn, B, 0)
    print("M8 after B rejoins, stale signals:", res["signals"], "latest:", res["latest"])
    assert all(s["id"] != old_id for s in res["signals"])
    assert res["latest"] >= old_id
    a2 = app.new_voice_session(conn, A)
    new_id = app.store_voice_signal(conn, A, B, "offer", {"sdp": "new"})
    res2 = app.voice_signals_for(conn, B, res["latest"])
    assert [s["id"] for s in res2["signals"]] == [new_id], res2
    # 100+ stale signals must not stall the cursor for a fresh session.
    for i in range(105):
        app.store_voice_signal(conn, A, B, "ice", {"i": i})
    b3 = app.new_voice_session(conn, B)
    res3 = app.voice_signals_for(conn, B, 0)
    assert res3["signals"] == [] and res3["latest"] > 0
    newest = app.store_voice_signal(conn, A, B, "answer", {"sdp": "fresh"})
    res4 = app.voice_signals_for(conn, B, res3["latest"])
    assert [s["id"] for s in res4["signals"]] == [newest], res4
    assert "Q.voice.session = '';" in text("static/js/voice.js") and "Q.ensureVoiceSession" in text("static/js/voice.js")
    print("M8 voice session-scoped signals: ok")

    # M9: DatHost waits for finished/gotv or the grace window instead of deleting on the raw match_ended event.
    import time as _time
    import dathost as _dh
    _dh._ended_seen.clear()
    ended = {"events": [{"event": "match_ended"}], "finished": False, "cancel_reason": None}
    assert _dh._is_finished(ended) is False
    assert _dh._ended_grace_elapsed("m9", ended) is False
    assert _dh._ended_grace_elapsed("m9", ended) is False
    _dh._ended_seen["m9"] = _time.monotonic() - _dh.END_GRACE_SECONDS - 1
    assert _dh._ended_grace_elapsed("m9", ended) is True
    assert _dh._is_finished({"events": [{"event": "match_ended"}], "finished": True, "cancel_reason": None}) is True
    _dh._ended_seen.clear()
    print("M9 DatHost end grace: ok")

with db.connect() as conn:
    # ---------------- HIGH ----------------
    # H1: DatHost credentials are applied without relying on a manual restart, and gating requires configured creds.
    set_dh = text("owner/set_dathost.py")
    setup_dh = text("owner/dathost_setup.py")
    assert "def restart_queued" in set_dh and "DEFAULT_SECRETS.resolve()" in set_dh and "--no-restart" in set_dh
    assert "Cannot enable DatHost pools" in setup_dh and "SERVER_API_KEY" in setup_dh and "PUBLIC_BASE" in setup_dh
    assert "import dathost\n        return dathost.configured()" in text("app.py")
    saved_dh = (config.CFG.get("DATHOST_EMAIL"), config.CFG.get("DATHOST_PASSWORD"))
    try:
        config.CFG["DATHOST_EMAIL"] = ""
        config.CFG["DATHOST_PASSWORD"] = ""
        conn.execute("INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
                     "VALUES ('srv-dh-gate','DH ASIA','ASIA','dathost','tmpl','','','','online',5,?,?)", (now, now))
        conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('matchmaking_open','1')")
        conn.commit()
        assert app.region_server_ready(conn, "ASIA") is False
        assert app.public_config(conn, False)["matchmakingOpen"] is False
        config.CFG["DATHOST_EMAIL"], config.CFG["DATHOST_PASSWORD"] = "owner@example.test", "pw"
        assert app.region_server_ready(conn, "ASIA") is True
        assert app.public_config(conn, False)["matchmakingOpen"] is True
    finally:
        config.CFG["DATHOST_EMAIL"], config.CFG["DATHOST_PASSWORD"] = saved_dh
        conn.execute("DELETE FROM servers WHERE id='srv-dh-gate'")
        conn.commit()
    print("H1 DatHost onboarding/gating: ok")

    # H2: match room polls accepting/veto/active (and keeps polling active matches after ready).
    mjs = text("static/js/match.js")
    assert "if (state === 'accepting') delay = 2000;" in mjs
    assert "else if (state === 'active') delay = m.server_addr ? 5000 : 2000;" in mjs
    assert "else if (state === 'veto') delay = 2000;" in mjs
    assert "knife" not in mjs.lower()
    print("H2 match room polling: ok")

    # H3: finishing a match releases its lobby; /api/lobby never returns stale found lobbies.
    G = "76561198000030020"
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region,elo,peak_elo) "
                 "VALUES (?,?,?,?,?,?, 'NA',1000,1000)", (G, 60, "AUDG60", "Finisher", now, now))
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,match_id,host_ready,created_at,updated_at) "
                 "VALUES ('L-fin','LFIN','NA','solo',?,'found','m-fin',1,?,?)", (G, now, now))
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at) VALUES ('m-fin','NA','solo','Mirage','active',?)", (now,))
    conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,accepted,confirmed) "
                 "VALUES ('m-fin',?,'T1','',1000,1000,1,0)", (G,))
    conn.commit()
    h, cap = new_handler()
    msg, status = h.apply_server_result(conn, "m-fin", {
        "matchId": "m-fin", "event": "match_end", "teams": {"T1": 13, "T2": 9},
        "players": [{"steamid64": G, "team": "T1", "kills": 20, "deaths": 10, "assists": 4,
                     "adr": 90.0, "hs_pct": 50.0, "kast": 72.0, "rating": 1.2}],
    })
    assert status == 200, (msg, status)
    mfin = conn.execute("SELECT state FROM matches WHERE id='m-fin'").fetchone()
    lfin = conn.execute("SELECT state, match_id, host_ready FROM lobbies WHERE id='L-fin'").fetchone()
    print("H3 finish release:", dict(mfin), dict(lfin))
    assert mfin["state"] == "finished" and lfin["state"] == "waiting" and lfin["match_id"] is None and lfin["host_ready"] == 0
    # A stale found lobby from an already-finished match must not be returned by /api/lobby.
    H = "76561198000030021"
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) "
                 "VALUES (?,?,?,?,?,?, 'NA')", (H, 61, "AUDH61", "StaleHost", now, now))
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at,ended_at) VALUES ('m-old','NA','solo','Mirage','finished',?,?)", (now, now))
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,match_id,created_at,updated_at) VALUES ('L-old','LOLD','NA','solo',?,'found','m-old',?,?)", (H, now, now))
    conn.commit()
    orig_cu = app.Handler.current_user
    try:
        app.Handler.current_user = lambda self, c: (H, "tok")
        hs, caps = new_handler()
        hs.headers = {}
        hs.client_address = ("127.0.0.1", 12345)
        hs.api_get("/api/lobby", {})
        assert caps["status"] == 200 and caps["obj"]["lobby"] is None, caps
    finally:
        app.Handler.current_user = orig_cu
    lobby_js = text("static/js/lobby.js")
    assert "const inMatch = l.state === 'found' && !!l.match_id;" in lobby_js
    assert "inMatch && l.matchState === 'accepting'" in lobby_js
    assert "const canLeave = !!l && !qs.inMatch && (qs.inQueue || qs.guestInLobby);" in lobby_js
    assert "leaveBtn.hidden = !canLeave;" in lobby_js and "leaveBtn.disabled = !canLeave;" in lobby_js
    print("H3 finished-match lobby release + stale filter: ok")

    # H4: no new lobby / ready / leave while in a live match; matchmaker skips live-match hosts.
    V = [f"7656119800006{i:04d}" for i in range(10)]
    for i, sid in enumerate(V):
        conn.execute("INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region) "
                     "VALUES (?,?,?,?,?,?,?, 'NA')", (sid, 200 + i, f"AUDV{i:02d}", "creator", f"V{i}", now, now))
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at) VALUES ('m-v0','NA','solo','Mirage','active',?)", (now,))
    conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,accepted,confirmed) VALUES ('m-v0',?,'T1','',1000,1000,1,0)", (V[0],))
    conn.commit()
    h, cap = new_handler()
    h.lobby_create(conn, V[0], {"region": "NA", "mode": "solo"})
    print("H4 lobby_create while live:", cap)
    assert cap["status"] == 409 and cap["obj"].get("inMatch") is True
    # ready/start on a waiting lobby while in another live match is refused.
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at) VALUES ('m-v1','NA','solo','Mirage','active',?)", (now,))
    conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,accepted,confirmed) VALUES ('m-v1',?,'T1','',1000,1000,1,0)", (V[1],))
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at) VALUES ('L-v1','LV1','NA','solo',?,'waiting',?,?)", (V[1], now, now))
    conn.commit()
    cap.clear()
    h.lobby_action(conn, V[1], "L-v1", {"action": "ready", "ready": True})
    print("H4 ready while live:", cap)
    assert cap["status"] == 409 and cap["obj"].get("inMatch") is True
    # leave on a found lobby tied to a live match is refused; match/lobby stay intact.
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at) VALUES ('m-v2','NA','solo','Mirage','active',?)", (now,))
    conn.execute("INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,accepted,confirmed) VALUES ('m-v2',?,'T1','',1000,1000,1,0)", (V[2],))
    conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,match_id,created_at,updated_at) VALUES ('L-v2','LV2','NA','solo',?,'found','m-v2',?,?)", (V[2], now, now))
    conn.commit()
    cap.clear()
    h.lobby_action(conn, V[2], "L-v2", {"action": "leave"})
    print("H4 leave live found lobby:", cap)
    assert cap["status"] == 409 and cap["obj"].get("inMatch") is True
    assert conn.execute("SELECT state FROM lobbies WHERE id='L-v2'").fetchone()["state"] == "found"
    assert conn.execute("SELECT state FROM matches WHERE id='m-v2'").fetchone()["state"] == "active"
    # matchmaker excludes finding lobbies whose host is already in a live match.
    conn.execute("INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
                 "VALUES ('srv-h4','H4','NA','manual','','5.5.5.5:27015','','steam://connect/5.5.5.5:27015','online',5,?,?)", (now, now))
    for i, sid in enumerate(V):
        conn.execute("INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at,search_started_at) "
                     "VALUES (?,?, 'NA','solo',?,'finding',?,?,?)", (f"Lv{i}", f"LVC{i}", sid, now, now, now))
    conn.commit()
    assert matchmaker.form_matches(conn) == []
    conn.execute("UPDATE matches SET state='finished', ended_at=? WHERE id IN ('m-v0','m-v1','m-v2')", (now,))
    conn.commit()
    made_h4 = matchmaker.form_matches(conn)
    assert len(made_h4) == 1, made_h4
    print("H4 no second match while live + matchmaker filter: ok")

print("AUDIT FIXES TEST: LOW + MEDIUM + HIGH PASS")
