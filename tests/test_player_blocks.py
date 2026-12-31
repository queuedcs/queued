"""Per-profile block + voice mute persistence, right-click player popup wiring and matchmaker separation."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402
import db  # noqa: E402
import matchmaker  # noqa: E402

TMP = Path("/tmp/qblockstest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()

A = "76561198000070001"
B = "76561198000070002"
C = "76561198000070003"
D = "76561198000070004"

captured = {}


def add_user(conn, sid, qid, name, region="NA", vanity="", elo=1000):
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,vanity,created_at,last_seen_at,region,elo,peak_elo,avatar) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (sid, qid, "BLK" + str(qid).zfill(5), name, vanity or None, now, now, region, elo, elo, "/assets/steam.svg"),
    )


def new_handler(uid=None):
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    if uid is not None:
        h.current_user = lambda conn: (uid, "tok")
    return h


def api_get(uid, path, q=None):
    captured.clear()
    h = new_handler(uid)
    h.api_get(path, q or {})
    return captured.get("status"), captured.get("obj")


def get_player(uid, ident):
    st, data = api_get(uid, "/api/player/" + ident)
    assert st == 200, (st, data)
    return data


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='player_blocks'").fetchone()[0] == 1
    add_user(conn, A, 1, "Blocker", vanity="blocker")
    add_user(conn, B, 2, "Blocked", vanity="blocked")
    add_user(conn, C, 3, "Rater", vanity="rater")
    add_user(conn, D, 4, "Bystander", vanity="bystander")
    # Private list exists; public list never leaks.
    priv = app.user_public(conn, A, private=True)
    assert priv["blockedPlayers"] == [] and priv["voiceMutes"] == []
    assert "blockedPlayers" not in app.user_public(conn, A)
    # A-B accepted friendship; C -> A pending friend request; B -> A unread message;
    # B hosts a waiting lobby with a pending invite to A; A-B share a Play lobby (duo) too.
    a, b = sorted((A, B))
    conn.execute(
        "INSERT INTO friends (a,b,status,requested_by,created_at,updated_at) VALUES (?,?,'accepted',?,?,?)",
        (a, b, A, now, now),
    )
    a2, c2 = sorted((A, C))
    conn.execute(
        "INSERT INTO friends (a,b,status,requested_by,created_at,updated_at) VALUES (?,?,'pending',?,?,?)",
        (a2, c2, C, now, now),
    )
    conn.execute(
        "INSERT INTO messages (id,from_sid,to_sid,body,read_at,created_at) VALUES ('msg1',?,?,'hi',0,?)",
        (B, A, now),
    )
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,guest,state,host_ready,guest_ready,created_at,updated_at) "
        "VALUES ('Lpair','PAIR1','NA','duo',?,?,'ready',0,0,?,?)",
        (A, B, now, now),
    )
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at) "
        "VALUES ('LhostB','HOSTB1','NA','solo',?,'waiting',?,?)",
        (B, now, now),
    )
    conn.execute(
        "INSERT INTO lobby_invites (id,lobby_id,from_sid,to_sid,status,created_at) VALUES ('invB','LhostB',?,?,'pending',?)",
        (B, A, now),
    )
    # A-B-C-D pre-game match (all players can talk together), and A+C finished match for rating.
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at) VALUES ('Mvoice','NA','solo','','','accepting',?)",
        (now,),
    )
    for sid, team in ((A, "T1"), (B, "T1"), (C, "T2"), (D, "T2")):
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) "
            "VALUES ('Mvoice',?,?,'',1000,1000,0)",
            (sid, team),
        )
    conn.execute(
        "INSERT INTO matches (id,region,mode,pair_key,map,state,created_at,ended_at) VALUES ('Mrate','NA','solo','','Mirage','finished',?,?)",
        (now, now),
    )
    conn.execute(
        "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) "
        "VALUES ('Mrate',?,'T1','W',1000,1018,1), ('Mrate',?,'T2','L',1000,982,1)",
        (A, C),
    )
    conn.commit()

    # ---------- Lookup + saved mute (per profile) ----------
    assert api_get(None, "/api/player/" + B)[0] == 401
    data = get_player(A, "blocked")
    assert data["player"]["steamid64"] == B and data["player"]["display_name"] == "Blocked"
    assert data["player"]["vanity"] == "blocked"
    assert data["isSelf"] is False and data["blocked"] is False and data["muted"] is False
    assert data["canRate"] is False
    # Friend state is exposed for profile/menu buttons, including request direction.
    assert data["friendStatus"] == "accepted" and data["friendRequestedByMe"] is False
    pending_sent = get_player(C, A)
    assert pending_sent["friendStatus"] == "pending" and pending_sent["friendRequestedByMe"] is True
    pending_received = get_player(A, C)
    assert pending_received["friendStatus"] == "pending" and pending_received["friendRequestedByMe"] is False
    st, prof_c = api_get(A, "/api/profile/" + C)
    assert st == 200 and prof_c["profile"]["friendStatus"] == "pending"
    assert prof_c["profile"]["friendRequestedByMe"] is False
    st, prof_a_from_c = api_get(C, "/api/profile/" + A)
    assert st == 200 and prof_a_from_c["profile"]["friendStatus"] == "pending"
    assert prof_a_from_c["profile"]["friendRequestedByMe"] is True
    self_data = get_player(A, A)
    assert self_data["isSelf"] is True
    assert self_data["friendStatus"] == "" and self_data["friendRequestedByMe"] is False
    st, _ = api_get(A, "/api/player/76561198000079999")
    assert st == 404
    print("player lookup + relationship flags: ok")

    # Mute via saved voice_mutes table, by steamid64 and by vanity; reflected in profile + /api/me.
    captured.clear()
    h = new_handler()
    h.save_voice_mute(conn, A, {"steamid64": B, "muted": True})
    assert captured["status"] == 200 and captured["obj"]["muted"] is True
    assert captured["obj"]["voiceMutes"] == [B]
    assert app.user_public(conn, A, private=True)["voiceMutes"] == [B]
    assert get_player(A, B)["muted"] is True
    st, prof = api_get(A, "/api/profile/" + B)
    assert st == 200 and prof["profile"]["muted"] is True
    # Persists for a fresh session/handler without repeating.
    assert get_player(A, B)["muted"] is True
    assert get_player(B, A)["muted"] is False
    captured.clear()
    h.save_voice_mute(conn, A, {"ident": "blocked", "muted": False})
    assert captured["status"] == 200 and captured["obj"]["voiceMutes"] == []
    assert get_player(A, B)["muted"] is False
    st, prof = api_get(A, "/api/profile/" + B)
    assert st == 200 and prof["profile"]["muted"] is False
    print("profile voice mute persisted + toggled by ident: ok")

    # ---------- Per-profile block: persists + cuts interactions ----------
    st, prof = api_get(A, "/api/profile/" + C)
    assert st == 200 and prof["profile"]["canRate"] is True
    assert get_player(A, C)["canRate"] is True
    assert app.voice_peers(conn, A) == {B, C, D}
    assert app.pending_counts(conn, A)["unreadMessages"] == 1
    assert app.pending_counts(conn, A)["friendRequests"] == 1
    assert app.pending_counts(conn, A)["lobbyInvites"] == 1

    captured.clear()
    h = new_handler()
    h.player_block(conn, A, {"steamid64": B, "blocked": True})
    print("block response:", captured.get("status"), captured.get("obj"))
    assert captured["status"] == 200 and captured["obj"]["blocked"] is True
    assert captured["obj"]["blockedPlayers"] == [B]
    assert captured["obj"]["pending"]["unreadMessages"] == 0
    assert captured["obj"]["pending"]["lobbyInvites"] == 0
    assert captured["obj"]["pending"]["friendRequests"] == 1  # C's request is unrelated
    assert conn.execute("SELECT COUNT(*) FROM player_blocks WHERE blocker=? AND blocked=?", (A, B)).fetchone()[0] == 1
    # Friendship row removed; B's unread message + invite no longer count or appear.
    assert conn.execute("SELECT COUNT(*) FROM friends WHERE a=? AND b=?", (a, b)).fetchone()[0] == 0
    assert conn.execute("SELECT status FROM lobby_invites WHERE id='invB'").fetchone()["status"] == "declined"
    assert app.pending_counts(conn, A)["unreadMessages"] == 0
    assert app.pending_counts(conn, A)["lobbyInvites"] == 0
    # Shared duo lobby unseated the guest.
    lob = conn.execute("SELECT guest, state, mode FROM lobbies WHERE id='Lpair'").fetchone()
    assert lob["guest"] is None and lob["state"] == "waiting" and lob["mode"] == "solo"
    # Persisted across sessions/interactions.
    assert app.user_public(conn, A, private=True)["blockedPlayers"] == [B]
    blocked_lookup = get_player(A, B)
    assert blocked_lookup["blocked"] is True and blocked_lookup["friendStatus"] == ""
    assert blocked_lookup["friendRequestedByMe"] is False
    st, prof = api_get(A, "/api/profile/" + B)
    assert st == 200 and prof["profile"]["blocked"] is True and prof["profile"]["friendStatus"] == ""
    assert prof["profile"]["friendRequestedByMe"] is False
    # Friends lists hide blocked pairs on both sides.
    for uid in (A, B):
        st, fr = api_get(uid, "/api/friends")
        assert st == 200
        all_ids = [x["steamid64"] for x in (fr.get("accepted") or []) + (fr.get("incoming") or []) + (fr.get("outgoing") or [])]
        assert B not in all_ids and A not in all_ids, (uid, fr)
        assert fr["pending"]["lobbyInvites"] == 0 and fr["pending"]["unreadMessages"] == 0
    # Pending lobby invites hidden too.
    st, lobs = api_get(A, "/api/lobby")
    assert st == 200 and lobs["invites"] == []
    # Friend requests are rejected both ways while blocked.
    captured.clear()
    h = new_handler()
    h.friend_action(conn, B, {"action": "add", "ident": A})
    assert captured["status"] == 403 and captured["obj"].get("error") == "this player is blocked"
    captured.clear()
    h.friend_action(conn, A, {"action": "add", "ident": B})
    assert captured["status"] == 403
    # Messages are rejected both ways.
    captured.clear()
    h.send_message(conn, B, {"to": A, "body": "hello"})
    assert captured["status"] == 403 and captured["obj"].get("error") == "this player is blocked"
    st, msgs = api_get(B, "/api/messages", {"with": [A]})
    assert st == 403
    # Voice peers exclude the blocked player in pre-game and active matches.
    assert app.voice_peers(conn, A) == {C, D}
    assert app.voice_peers(conn, B) == {C, D}
    conn.execute("UPDATE matches SET state='active' WHERE id='Mvoice'")
    conn.commit()
    assert app.voice_peers(conn, A) == set()  # teammate B is blocked
    conn.execute("UPDATE matches SET state='accepting' WHERE id='Mvoice'")
    conn.commit()
    # Rating is blocked + canRate false; block C also cuts the shared-match rating path.
    captured.clear()
    h.rate_player(conn, A, {"to": B, "stars": 5, "tags": []})
    assert captured["status"] == 403 and "Unblock" in captured["obj"].get("error", "")
    captured.clear()
    h.player_block(conn, A, {"steamid64": C, "blocked": True})
    assert captured["status"] == 200 and set(captured["obj"]["blockedPlayers"]) == {B, C}
    st, prof = api_get(A, "/api/profile/" + C)
    assert st == 200 and prof["profile"]["blocked"] is True and prof["profile"]["canRate"] is False
    assert get_player(A, C)["canRate"] is False
    assert app.pending_counts(conn, A)["friendRequests"] == 0
    captured.clear()
    h = new_handler()
    h.rate_player(conn, A, {"to": C, "stars": 5, "tags": []})
    assert captured["status"] == 403 and "Unblock" in captured["obj"].get("error", "")
    print("per-profile block persistence + interaction cut-offs: ok")

    # ---------- Unblock restores interactions (friendship must be re-added) ----------
    captured.clear()
    h = new_handler()
    h.player_block(conn, A, {"steamid64": B, "blocked": False})
    assert captured["status"] == 200 and captured["obj"]["blocked"] is False
    assert captured["obj"]["blockedPlayers"] == [C]
    assert get_player(A, B)["blocked"] is False
    captured.clear()
    h.friend_action(conn, A, {"action": "add", "ident": B})
    assert captured["status"] == 200 and captured["obj"]["status"] == "pending"
    captured.clear()
    h.friend_action(conn, B, {"action": "add", "ident": A})
    assert captured["status"] == 200 and captured["obj"]["status"] == "accepted"
    captured.clear()
    h.send_message(conn, B, {"to": A, "body": "hello again"})
    assert captured["status"] == 200
    assert app.voice_peers(conn, A) == {B, D}  # C is still blocked
    # Legacy friend_action block also uses the persistent block list.
    captured.clear()
    h.friend_action(conn, B, {"action": "block", "steamid64": D})
    assert captured["status"] == 200 and captured["obj"]["status"] == "blocked"
    assert conn.execute("SELECT 1 FROM player_blocks WHERE blocker=? AND blocked=?", (B, D)).fetchone()
    print("unblock + re-friend + message + legacy block: ok")

    # ---------- Matchmaker never groups blocked players ----------
    P = [f"765611980000710{i:02d}" for i in range(1, 12)]
    for i, sid in enumerate(P, 1):
        add_user(conn, sid, 200 + i, "Queue " + str(i), region="ASIA")
    conn.execute(
        "INSERT OR IGNORE INTO settings (key,value) VALUES ('matchmaking_open','1')"
    )
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv-blk-asia','Blocks Asia','ASIA','manual','','203.0.113.77:27015','','steam://connect/203.0.113.77:27015','online',5,?,?)",
        (now, now),
    )
    for i, sid in enumerate(P):
        conn.execute(
            "INSERT INTO lobbies (id,code,region,mode,host,state,map_prefs,host_ready,guest_ready,search_started_at,created_at,updated_at) "
            "VALUES (?,?, 'ASIA','solo',?,'finding','[]',1,0,?,?,?)",
            ("Lblk" + str(i), "BLKQ" + str(i), sid, now + i, now + i, now + i),
        )
    # P1 blocked P2..P10 so P1 cannot form a match; the next 10 (P2..P11) are compatible.
    for i in range(1, 10):
        conn.execute(
            "INSERT OR IGNORE INTO player_blocks (blocker,blocked,created_at) VALUES (?,?,?)",
            (P[0], P[i], now),
        )
    conn.commit()
    made = matchmaker.form_matches(conn)
    print("blocked matchmaking made:", made)
    assert len(made) == 1
    mids = [r["steamid64"] for r in conn.execute(
        "SELECT steamid64 FROM match_players WHERE match_id=?", (made[0],)
    )]
    print("blocked matchmaking players:", len(mids), "P1 in match:", P[0] in mids, "P2 in match:", P[1] in mids)
    assert len(mids) == 10 and P[0] not in mids and set(mids) == set(P[1:])
    assert conn.execute("SELECT state FROM lobbies WHERE id='Lblk0'").fetchone()["state"] == "finding"
    print("matchmaker avoids blocked pairs: ok")

# ---------- Static frontend + route wiring ----------
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_py = text("app.py")
for needle in ("player_blocks", "blocked_between", "block_player", "blocked_with", "blockedPlayers",
               'path == "/api/player/block"', 'path.startswith("/api/player/")', "def player_block",
               "def save_voice_mute", "blocked = blocked_with(conn, steamid64)"):
    assert needle in app_py, "app.py missing " + needle
db_py = text("db.py")
for needle in ("CREATE TABLE IF NOT EXISTS player_blocks", "idx_player_blocks_blocked", "blocker TEXT NOT NULL"):
    assert needle in db_py, "db.py missing " + needle
mm_py = text("matchmaker.py")
for needle in ("def blocked_pairs", "def pick_compatible", "blocked_pairs(conn)", "pick_compatible(candidates"):
    assert needle in mm_py, "matchmaker.py missing " + needle

app_js = text("static/js/app.js")
for needle in ("q-player-menu", "initPlayerContextMenu", "contextmenu", "playerTargetFromEvent",
               "skipPlayerMenuTarget", "openPlayerMenu", "data-player-id", "data-profile-sid",
               "data-profile-ident", "data-pmenu=\"profile\"", "data-pmenu=\"rate\"", "data-pmenu=\"friend\"",
               "data-pmenu=\"mute\"", "data-pmenu=\"block\"", "Rate player", "Add friend", "Friends",
               "Request sent", "Accept request", "friendStatus", "friendRequestedByMe",
               "Q.addFriend", "Q.removeFriend", "Mute voice",
               "Unmute voice", "Block player", "Unblock player", "/api/player/", "/api/friends", "#rate-player",
               "Q.setPlayerMuted", "Q.setPlayerBlocked", "Q.isPlayerBlocked", "q-relationship-change",
               "blockedPlayers", "voiceMutes", "'/api/voice/mute'", "'/api/player/block'"):
    assert needle in app_js, "app.js missing " + needle
assert app_js.index('data-pmenu="rate"') < app_js.index('data-pmenu="friend"') < app_js.index('data-pmenu="mute"')
assert app_js.count("data-player-id") >= 2
# Player menu opens on left click as well as right click, without hijacking buttons,
# non-profile links or forum post bodies.
for needle in (
    "left- or right-click any profile representation",
    "function playerTargetFromEvent(e, leftClick)",
    "playerTargetFromEvent(e, true)",
    "if (e.button !== 0 || !e.detail || e.defaultPrevented) return;",
    "if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;",
    'a.btn, label, summary, [role="button"], .post-body',
    "if (anyLink && (anyLink.getAttribute('href') || '').indexOf('/u/') !== 0) return null;",
):
    assert needle in app_js, "app.js missing left-click player menu wiring " + needle
lobby_js = text("static/js/lobby.js")
assert "if ($('slot-guest').hasAttribute('data-player-id')) return;" in lobby_js, "Play guest slot must not open friend picker for an occupied player slot"
assert "if (await ensureLobby()) openFriendPicker();" in lobby_js, "Play empty guest slot must keep opening the friend picker"
voice_js = text("static/js/voice.js")
for needle in ("Q.isPeerBlocked", "Q.blockedPlayers", "Q.isPeerMuted(peer) || Q.isPeerBlocked(peer)",
               "!Q.isPeerBlocked(x)", "if (Q.isPeerBlocked(from)) return;"):
    assert needle in voice_js, "voice.js missing " + needle
profile_js = text("static/js/profile.js")
for needle in ("profile-actions", "profile-friend-wrap", "profile-friend-btn", "profile-friend-menu",
               "profile-friend-remove", "profileFriendHtml", "Add friend", "Friends", "Remove friend",
               "Q.addFriend", "Q.removeFriend", "profile-mute-btn", "profile-block-btn", "profile-blocked-note",
               "Mute voice", "Unmute voice", "Block player", "Unblock player", "focusRateHash",
               "rate-player", "rate-flash", "data-profile-sid", "data-profile-ident",
               "Q.setPlayerMuted", "Q.setPlayerBlocked", "duo-card", "friend-mini"):
    assert needle in profile_js, "profile.js missing " + needle
assert profile_js.index("profileFriendHtml(p, name)") < profile_js.index("profile-mute-btn")
for rel, needles in (
    ("static/js/leaderboard.js", ("data-player-id", "lb-agent")),
    ("static/js/home.js", ("data-player-id", "topName.setAttribute")),
    ("static/js/compare.js", ("data-player-id",)),
    ("static/js/friends.js", ("data-player-id", "q-relationship-change")),
    ("static/js/lobby.js", ("data-player-id", "q-relationship-change", "data-player-name")),
    ("static/js/match.js", ("data-player-id", "Q.isPeerBlocked")),
    ("static/js/forum.js", ("data-player-id", "author.steamid64")),
):
    body = text(rel)
    for needle in needles:
        assert needle in body, rel + " missing " + needle
css = text("static/css/app.css")
for needle in (".q-player-menu {", ".q-player-menu-head", ".q-player-menu-item", ".q-player-menu-item.danger",
               ".q-player-menu-item:disabled", ".q-player-menu-item.on:disabled", '[data-theme="light"] .q-player-menu',
               ".profile-actions", ".profile-friend-wrap", ".profile-friend-btn", ".profile-friend-menu",
               ".profile-friend-ask", ".profile-friend-remove", ".btn.btn-block-player",
               ".rate-card.rate-flash", "@keyframes playerMenuIn", "@keyframes rateFlash"):
    assert needle in css, "app.css missing " + needle
print("player block/mute persistence + left/right-click menu static wiring: ok")
print("PLAYER BLOCKS TEST: ALL PASS")
