"""Voice output settings, headset routing hooks, and friend/teammate scoping."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import app  # noqa: E402

TMP = Path("/tmp/qvoicetest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()

A = "76561198000000201"
B = "76561198000000202"
C = "76561198000000203"
D = "76561198000000204"

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    assert "audio_output" in cols
    for i, sid in enumerate((A, B, C, D), 1):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) "
            "VALUES (?,?,?,?,?,?, 'NA')",
            (sid, i, "VOICE00" + str(i), "Player" + str(i), now, now),
        )
    conn.commit()

    captured = {}
    h = object.__new__(app.Handler)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)

    # Persist a headset/output device alongside the mic device.
    captured.clear()
    h.save_voice_settings(conn, A, {
        "micMode": "push", "pttKey": "Mouse5", "micDevice": "mic-abc", "audioOutput": "headset-xyz",
    })
    assert captured.get("status") == 200
    row = conn.execute("SELECT mic_mode,ptt_key,mic_device,audio_output FROM users WHERE steamid64=?", (A,)).fetchone()
    print("voice settings row:", dict(row))
    assert dict(row) == {"mic_mode": "push", "ptt_key": "Mouse5", "mic_device": "mic-abc", "audio_output": "headset-xyz"}
    pu = app.user_public(conn, A, private=True)
    assert pu["audioOutput"] == "headset-xyz"
    assert "audio_output" not in pu
    assert "audioOutput" not in app.user_public(conn, A)

    captured.clear()
    h.save_voice_settings(conn, A, {"micMode": "open", "audioOutput": "bad device!"})
    print("bad output status:", captured.get("status"))
    assert captured.get("status") == 400
    assert conn.execute("SELECT audio_output FROM users WHERE steamid64=?", (A,)).fetchone()[0] == "headset-xyz"

    # Lobby friend only while queued / waiting to accept a match invite.
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,guest,state,created_at,updated_at) "
        "VALUES ('L1','C1','NA','duo',?,?,'finding',?,?)",
        (A, D, now, now),
    )
    conn.commit()
    print("lobby voice peers A:", app.voice_peers(conn, A))
    assert app.voice_peers(conn, A) == {D}
    assert app.voice_peers(conn, D) == {A}

    # Match in accepting state: still only the lobby friend, not assigned teammates.
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES ('M1','NA','solo','','','accepting',?)",
        (now,),
    )
    for sid, team in ((A, "T1"), (B, "T1"), (C, "T2"), (D, "T2")):
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) VALUES ('M1',?,?,'',1000,1000,0)",
            (sid, team),
        )
    conn.commit()
    print("accepting peers A:", app.voice_peers(conn, A))
    assert app.voice_peers(conn, A) == {D}

    # Once accepted (veto/knife/active) only same-team teammates; enemy and lobby friend excluded.
    for state in ("veto", "knife", "active"):
        conn.execute("UPDATE matches SET state=? WHERE id='M1'", (state,))
        conn.commit()
        peers_a = app.voice_peers(conn, A)
        print(state, "peers A:", peers_a)
        assert peers_a == {B}
        assert app.voice_peers(conn, B) == {A}
        assert app.voice_peers(conn, C) == {D}
        assert app.voice_peers(conn, D) == {C}

    # Signal endpoint allows teammate, rejects enemy and lobby friend during a match.
    captured.clear()
    h.voice_signal(conn, A, {"to": B, "kind": "offer", "payload": {"sdp": "x"}})
    assert captured.get("status") == 200
    captured.clear()
    h.voice_signal(conn, A, {"to": C, "kind": "offer", "payload": {"sdp": "x"}})
    print("enemy signal status:", captured.get("status"))
    assert captured.get("status") == 403
    captured.clear()
    h.voice_signal(conn, A, {"to": D, "kind": "offer", "payload": {"sdp": "x"}})
    print("lobby friend signal status during match:", captured.get("status"))
    assert captured.get("status") == 403

    # Finished match releases match peers; only lobby friend can be used again.
    conn.execute("UPDATE matches SET state='finished' WHERE id='M1'")
    conn.commit()
    assert app.voice_peers(conn, A) == {D}
    conn.execute("UPDATE lobbies SET state='cancelled' WHERE id='L1'")
    conn.commit()
    assert app.voice_peers(conn, A) == set()

# Frontend hooks: output selection everywhere, setSinkId routing, multi-peer voice.
voice_js = (ROOT / "static/js/voice.js").read_text(encoding="utf-8")
for needle in ("setSinkId", "q-audio-output", "audioOutput", "data-output-select", "Q.startVoice", "Q.applyAudioOutput"):
    assert needle in voice_js, "voice.js missing " + needle
for rel in ("static/client.html", "static/lobby.html", "static/js/client.js", "static/js/profile.js", "static/js/match.js"):
    body = (ROOT / rel).read_text(encoding="utf-8")
    assert "audio-output" in body or "output-select" in body or "match-output" in body or "lobby-output" in body, rel + " missing output choice"
assert "/js/voice.js" in (ROOT / "static/match.html").read_text(encoding="utf-8")
match_js = (ROOT / "static/js/match.js").read_text(encoding="utf-8")
assert "team-voice-btn" in match_js and "Join team voice" in match_js
print("VOICE TEST: ALL PASS")
