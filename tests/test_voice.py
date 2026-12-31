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
    assert {"audio_output", "mic_volume", "output_volume"}.issubset(cols)
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='voice_mutes'").fetchone()[0] == 1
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

    defaults = app.user_public(conn, B, private=True)
    assert defaults["micVolume"] == 100 and defaults["outputVolume"] == 100 and defaults["voiceMutes"] == []

    # Persist a headset/output device alongside the mic device and both volumes.
    captured.clear()
    h.save_voice_settings(conn, A, {
        "micMode": "push", "pttKey": "Mouse5", "micDevice": "mic-abc", "audioOutput": "headset-xyz",
        "micVolume": 140, "outputVolume": 70,
    })
    assert captured.get("status") == 200
    row = conn.execute(
        "SELECT mic_mode,ptt_key,mic_device,audio_output,mic_volume,output_volume FROM users WHERE steamid64=?", (A,)
    ).fetchone()
    print("voice settings row:", dict(row))
    assert dict(row) == {
        "mic_mode": "push", "ptt_key": "Mouse5", "mic_device": "mic-abc", "audio_output": "headset-xyz",
        "mic_volume": 140, "output_volume": 70,
    }
    pu = app.user_public(conn, A, private=True)
    assert pu["audioOutput"] == "headset-xyz"
    assert pu["micVolume"] == 140 and pu["outputVolume"] == 70 and pu["voiceMutes"] == []
    for hidden in ("audio_output", "mic_volume", "output_volume"):
        assert hidden not in pu
    pub_a = app.user_public(conn, A)
    for hidden in ("audioOutput", "micVolume", "outputVolume", "voiceMutes", "audio_output", "mic_volume", "output_volume"):
        assert hidden not in pub_a

    captured.clear()
    h.save_voice_settings(conn, A, {"micMode": "open", "audioOutput": "bad device!"})
    print("bad output status:", captured.get("status"))
    assert captured.get("status") == 400
    assert conn.execute("SELECT audio_output FROM users WHERE steamid64=?", (A,)).fetchone()[0] == "headset-xyz"

    for bad in ({"micVolume": 250, "outputVolume": 100}, {"micVolume": -1}, {"micVolume": "loud"}, {"outputVolume": True}):
        captured.clear()
        h.save_voice_settings(conn, A, {"micMode": "open", **bad})
        print("bad volume status:", bad, captured.get("status"))
        assert captured.get("status") == 400
        row2 = conn.execute("SELECT mic_volume,output_volume FROM users WHERE steamid64=?", (A,)).fetchone()
        assert (row2["mic_volume"], row2["output_volume"]) == (140, 70)

    # Omitting volumes keeps the saved values (older clients / partial settings calls).
    captured.clear()
    h.save_voice_settings(conn, A, {
        "micMode": "push", "pttKey": "Mouse5", "micDevice": "mic-abc", "audioOutput": "headset-xyz",
    })
    assert captured.get("status") == 200
    row3 = conn.execute("SELECT mic_volume,output_volume FROM users WHERE steamid64=?", (A,)).fetchone()
    assert (row3["mic_volume"], row3["output_volume"]) == (140, 70)
    print("voice volume settings persisted + validated: ok")

    # Persisted player mutes: save, read back privately, remove.
    captured.clear()
    h.save_voice_mute(conn, A, {"steamid64": D, "muted": True})
    print("mute save:", captured.get("status"), captured.get("obj"))
    assert captured.get("status") == 200 and captured["obj"]["muted"] is True
    assert captured["obj"]["voiceMutes"] == [D]
    assert conn.execute("SELECT COUNT(*) FROM voice_mutes WHERE muter=? AND muted=?", (A, D)).fetchone()[0] == 1
    assert app.user_public(conn, A, private=True)["voiceMutes"] == [D]
    assert "voiceMutes" not in app.user_public(conn, A)
    assert app.user_public(conn, D, private=True)["voiceMutes"] == []

    captured.clear()
    h.save_voice_mute(conn, A, {"steamid64": A, "muted": True})
    assert captured.get("status") == 400
    captured.clear()
    h.save_voice_mute(conn, A, {"steamid64": "76561198000009999", "muted": True})
    assert captured.get("status") == 404
    captured.clear()
    h.save_voice_mute(conn, A, {"steamid64": D, "muted": False})
    print("mute remove:", captured.get("status"), captured.get("obj"))
    assert captured.get("status") == 200 and captured["obj"]["voiceMutes"] == []
    assert conn.execute("SELECT COUNT(*) FROM voice_mutes WHERE muter=?", (A,)).fetchone()[0] == 0
    print("voice mutes persisted + validated: ok")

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

    # Match in accepting state: pre-game lobby, so all ten match players can talk.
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
    assert app.voice_peers(conn, A) == {B, C, D}
    assert app.voice_peers(conn, C) == {A, B, D}

    # Veto is still the pre-game lobby: all match players can talk together.
    conn.execute("UPDATE matches SET state='veto' WHERE id='M1'")
    conn.commit()
    print("veto peers A:", app.voice_peers(conn, A))
    assert app.voice_peers(conn, A) == {B, C, D}
    assert app.voice_peers(conn, D) == {A, B, C}
    for target in (B, C, D):
        captured.clear()
        h.voice_signal(conn, A, {"to": target, "kind": "offer", "payload": {"sdp": "x"}})
        assert captured.get("status") == 200, (target, captured)

    # Once active (game server created/in game), only same-team teammates remain.
    conn.execute("UPDATE matches SET state='active' WHERE id='M1'")
    conn.commit()
    print("active peers A:", app.voice_peers(conn, A))
    assert app.voice_peers(conn, A) == {B}
    assert app.voice_peers(conn, B) == {A}
    assert app.voice_peers(conn, C) == {D}
    assert app.voice_peers(conn, D) == {C}
    # Signal endpoint allows teammate, rejects both enemies during the game.
    captured.clear()
    h.voice_signal(conn, A, {"to": B, "kind": "offer", "payload": {"sdp": "x"}})
    assert captured.get("status") == 200
    for enemy in (C, D):
        captured.clear()
        h.voice_signal(conn, A, {"to": enemy, "kind": "offer", "payload": {"sdp": "x"}})
        print("enemy signal status:", enemy, captured.get("status"))
        assert captured.get("status") == 403

    # Finished match releases match peers; only lobby friend can be used again.
    conn.execute("UPDATE matches SET state='finished' WHERE id='M1'")
    conn.commit()
    assert app.voice_peers(conn, A) == {D}
    conn.execute("UPDATE lobbies SET state='cancelled' WHERE id='L1'")
    conn.commit()
    assert app.voice_peers(conn, A) == set()

# Frontend hooks: output selection everywhere, setSinkId routing, multi-peer voice,
# speaking badges, saved volume sliders, and per-player mutes.
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


voice_js = text("static/js/voice.js")
for needle in (
    "setSinkId", "q-audio-output", "audioOutput", "data-output-select", "Q.startVoice", "Q.applyAudioOutput",
    "Q.micVolume", "Q.outputVolume", "Q.setMicVolume", "Q.setOutputVolume", "Q.syncVolumeControls",
    "Q.applyOutputVolumes", "data-voice-sid", "Q.applyVoiceSpeaking", "speaking",
    "Q.togglePeerMute", "Q.isPeerMuted", "createMediaStreamDestination", "createAnalyser",
    "outGain", "remoteNodes", "/api/voice/mute", "data-mic-volume", "data-output-volume", "hello", "fromSession", "pendingOffer", "resetPeer", "sendOffer",
):
    assert needle in voice_js, "voice.js missing " + needle
for rel in ("static/lobby.html", "static/js/profile.js", "static/js/match.js"):
    body = text(rel)
    assert any(k in body for k in ("audio-output", "output-select", "match-output", "lobby-output", "data-output-select")), rel + " missing output choice"
    assert "data-mic-volume" in body and "data-output-volume" in body, rel + " missing volume sliders"

app_js = text("static/js/app.js")
for needle in ("Q.voiceAvatar", "Q.voiceMicIcon", "voice-mic", "data-voice-sid"):
    assert needle in app_js, "app.js missing " + needle
lobby_html = text("static/lobby.html")
for needle in ("lobby-mute-btn", "lobby-mic-volume", "lobby-output-volume", "data-mic-volume", "data-output-volume"):
    assert needle in lobby_html, "lobby.html missing " + needle
lobby_js = text("static/js/lobby.js")
for needle in ("Q.voiceAvatar", "lobby-mute-btn", "Q.togglePeerMute"):
    assert needle in lobby_js, "lobby.js missing " + needle
profile_js = text("static/js/profile.js")
for needle in ("voice-mic-vol", "voice-output-vol", "data-mic-volume", "data-output-volume", "Q.syncVolumeControls"):
    assert needle in profile_js, "profile.js missing " + needle
match_js = text("static/js/match.js")
for needle in ("team-voice-btn", "Join team voice", "Q.voiceAvatar", "voiceMuteRow", "data-voice-mute",
               "match-mic-vol", "match-output-vol", "data-mic-volume", "data-output-volume", "Q.syncVolumeControls"):
    assert needle in match_js, "match.js missing " + needle
css = text("static/css/app.css")
for needle in (".voice-avatar", ".voice-mic", ".voice-avatar.speaking", ".voice-mute-row", ".voice-vol"):
    assert needle in css, "app.css missing " + needle
assert "/js/voice.js" in text("static/match.html")
assert "/js/voice.js" in text("static/profile.html")
# Play voice setup gate: microphone + headset + connection popup before Play.
setup_js = text("static/js/voice-setup.js")
for needle in (
    "Q.openVoiceSetup", "vs-connect", "vs-mic", "vs-output", "vs-mode", "vs-ptt",
    "vs-test-output", "vs-continue", "vs-meter", "Q.ensureMic", "Q.playTestTone",
    "Q.saveVoiceSettings", "Q.setMicMode", "Q.setAudioOutput", "Q.setPttKey",
    "play-shell", "voice-setup", "Could not save voice settings",
):
    assert needle in setup_js, "voice-setup.js missing " + needle
assert "/js/voice-setup.js" in lobby_html and 'id="voice-setup"' in lobby_html
assert 'id="play-shell" hidden' in lobby_html
for needle in ("vs-connect", "vs-mic", "vs-output", "vs-mode", "vs-ptt", "vs-test-output", "vs-continue"):
    assert 'id="' + needle + '"' in lobby_html, "lobby.html missing " + needle
assert "Q.openVoiceSetup" in lobby_js and "play-shell" in lobby_js
assert "function lobbyVoicePeer(l)" in lobby_js and "Q.syncVoicePeers([target.steamid64])" in lobby_js
assert "Q.playTestTone" in voice_js
for needle in (".voice-setup", ".voice-meter", ".voice-setup-panel", ".voice-setup[hidden]"):
    assert needle in css, "app.css missing " + needle
# Gate popup is 15% larger than the 638px version (~734px wide), with every
# content size/padding/font scaled up too; still fits a 1366x768 browser window without scrolling.
for needle in (
    ".voice-setup-panel {\n  width: min(734px, 100%);",
    "border-radius: 16.1px; padding: 23px 23px 20.7px; box-shadow: 0 0 42.55px",
    ".voice-setup-panel > .eyebrow { font-size: 12.08px;",
    ".voice-setup-panel h2 { margin: 2.3px 0 5.75px; font-size: clamp(25.3px, 3.1625vw, 33.35px);",
    ".voice-setup-panel > p.tiny { font-size: 13.23px;",
    "gap: 9.2px; margin: 13.8px 0; }",
    ".voice-setup-status > div {\n  display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; gap: 3.45px;",
    "padding: 9.2px 11.5px; border: 1px solid var(--line); border-radius: 10.35px;",
    ".voice-setup-panel select { padding: 8.05px 10.35px; font-size: 14.95px; border-radius: 6.9px; }",
    ".voice-setup-panel .btn { padding: 9.2px 14.95px; min-height: 43.7px; font-size: 14.95px;",
    ".voice-setup-panel .btn-sm { padding: 6.9px 11.5px; min-height: 37.95px; font-size: 13.8px; }",
    ".voice-setup-panel .btn-lg { padding: 10.35px 19.55px; min-height: 46px; font-size: 16.1px; }",
    ".voice-setup .form-row { gap: 10.35px; grid-template-columns: repeat(auto-fit, minmax(177.1px, 1fr)); }",
    ".voice-setup .form-row.voice-setup-headset-row { grid-template-columns: minmax(0, 1.55fr) minmax(0, 0.95fr) minmax(0, 0.8fr) auto;",
    ".voice-setup .form-row.voice-setup-mic-row { grid-template-columns: minmax(0, 1.5fr) auto auto;",
    ".voice-meter { height: 12.65px;",
    ".voice-setup-actions { display: flex; align-items: center; justify-content: center; gap: 11.5px;",
    ".voice-setup-panel { padding: 14.95px 13.8px; }",
):
    assert needle in css, "app.css missing enlarged voice-setup size/layout " + needle
for gone in ("min(638px", "min(702px", "clamp(22px, 2.75vw, 29px)", "clamp(24.2px, 3.025vw, 31.9px)"):
    assert gone not in css, "old voice-setup size still present: " + gone
# Popup copy finalization: shorter intro, bracketed meter hint, no initial mic-note line,
# and a bigger bold bottom save-status line.
assert "Signed-in players keep these voice settings on their account." not in lobby_html, "removed intro sentence still present"
assert "Choose your microphone and headset, run the voice check, then continue to the Play tab.</p>" in lobby_html
mic_hint = "Connect your microphone [allow browser access] to test"
assert mic_hint in lobby_html, "meter state should use bracketed allow-access hint"
assert mic_hint in setup_js, "stopMeter should reset to bracketed allow-access hint"
assert "Connect your microphone to test" not in setup_js and "Connect your microphone to test" not in lobby_html
old_mic_note = "Click Connect microphone and allow browser microphone access."
assert old_mic_note not in lobby_html and old_mic_note not in setup_js, "initial mic-note sentence should be removed"
assert 'id="vs-mic-note"></span>' in lobby_html, "initial mic note should be empty (dynamic status only)"
assert "Voice settings will be saved to your account." in setup_js and "Sign in to save these voice settings to your account." in setup_js
assert ".voice-setup-actions #vs-save-status { font-size: 15.5px; font-weight: 700; line-height: 1.3; }" in css, "bottom save-status line should be bigger and bold"
# Headset/speakers + volumes come first; Microphone section moves underneath, with
# Connect microphone and Continue to Play next to each other in the microphone row.
headset_pos = lobby_html.index('class="voice-setup-section voice-setup-headset-section"')
output_pos = lobby_html.index('id="vs-output"')
volumes_pos = lobby_html.index('class="form-row voice-setup-volumes"')
mic_section_pos = lobby_html.index('class="voice-setup-section voice-setup-mic-section"')
mic_pos = lobby_html.index('id="vs-mic"')
connect_pos = lobby_html.index('id="vs-connect"')
continue_pos = lobby_html.index('id="vs-continue"')
assert headset_pos < output_pos < volumes_pos < mic_section_pos < mic_pos < connect_pos < continue_pos, "voice setup order should be headset/volumes then microphone/connect/continue"
assert 'class="form-row voice-setup-mic-row"' in lobby_html
assert lobby_html.index('class="form-row voice-setup-mic-row"') < connect_pos < continue_pos
print("Play voice setup gate (15% larger, headset first, mic section below, connect + continue together): ok")

# Automatic lobby voice, pre-game all-talk -> active teammates-only, and black speaking mic icon.
for needle in ("Q.syncVoicePeers", "Q.leaveVoice", "readyForAuto", "q-voice-ready", "Q.voice.disabled", "Q.voice.syncing"):
    assert needle in voice_js, "voice.js missing auto voice " + needle
for needle in ("lobbyVoicePeer", "updateLobbyVoiceButton", "Q.syncVoicePeers([target.steamid64])", "Connecting voice..."):
    assert needle in lobby_js, "lobby.js missing auto lobby voice " + needle
for needle in ("voiceContext", "Match lobby voice", "pre-game lobby", "All players", "Team voice", "teammates only",
               "Q.syncVoicePeers(peerIds)", "Q.leaveVoice", "Join lobby voice", "Leave lobby voice"):
    assert needle in match_js, "match.js missing lobby/team voice " + needle
assert "delay = 2000" in match_js and "visibilitychange" not in match_js
assert "document.visibilityState === 'hidden'" not in voice_js
for needle in ("left: 50%; bottom: -10px; transform: translateX(-50%); width: 28px; height: 28px;", ".voice-mic svg { width: 26px; height: 26px; display: block; }",
               ".voice-avatar.sm .voice-mic { width: 21px; height: 21px; bottom: -7px; }", "color: #000", "display: none",
               "voice-avatar.speaking .voice-mic { display: grid; }", "fill=\"currentColor\""):
    assert needle in css + app_js, "speaking mic icon missing " + needle
print("auto lobby voice + active team-only switch + black speaking mic icon: ok")

# Remote audio playout: a muted media element must consume the raw remote track
# (Chromium 159 does not start WebRTC receive playout for a WebAudio-only consumer).
for needle in ("dataset.voiceRaw = peerSid", "keep.srcObject = stream", "keep.muted = true",
               "keep: keep", "if (node.keep)", "node.keep.parentNode.removeChild(node.keep)"):
    assert needle in voice_js, "voice.js missing raw remote audio keepalive " + needle
print("remote audio keepalive for Chromium playout: ok")

# Own speaking icon while queued solo: an always-on local mic monitor (own analyser,
# separate from the outbound call graph) drives the local marker with or without peers.
for needle in ("ensureLocalAnalyser", "closeLocalAnalyser", "Q.startLocalMonitor", "Q.stopLocalMonitor",
               "Q.voice.monitor", "getFloatTimeDomainData", "LOCAL_SPEAK_RMS", "REMOTE_SPEAK_RMS",
               "SPEAK_HOLD_MS", "Q.voice.localFloat", "micPending"):
    assert needle in voice_js, "voice.js missing local mic monitor " + needle
assert "Q.startLocalMonitor()" in lobby_js, "lobby.js must start the local mic monitor in Play"
assert "Q.startLocalMonitor()" in match_js, "match.js must start the local mic monitor in match rooms"
assert "Q.voice.monitor" in voice_js and "if (!Q.voiceActive() && !Q.voice.monitor) return;" in voice_js
print("solo Play lobby own speaking mic icon monitor: ok")

# Connect-microphone screen: live decibel readout + "we hear you" confirmation.
for needle in ('id="vs-meter-db"', 'id="vs-meter-state"', 'class="voice-meter-scale', "Live microphone test"):
    assert needle in lobby_html, "lobby.html missing mic decibel test " + needle
for needle in ("getFloatTimeDomainData", "20 * Math.log10", "We hear you", "vs-meter-db", "vs-meter-state",
               "Hold ' + Q.keyLabel(Q.pttKey()) + ' and speak to test"):
    assert needle in setup_js, "voice-setup.js missing mic decibel test " + needle
for needle in (".voice-meter-head", ".voice-meter-db", ".voice-meter-state", ".voice-meter-state.ok", ".voice-meter-scale"):
    assert needle in css, "app.css missing mic decibel test styles " + needle
print("connect-microphone live decibel meter: ok")

print("VOICE TEST: ALL PASS")
