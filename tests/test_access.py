"""Access-code queue authentication: who can vouch, gating, profiles, and ready activation."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import app  # noqa: E402

TMP = Path("/tmp/qaccesstest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
app.BG_DIR = TMP / "backgrounds"
app.BG_DIR.mkdir(parents=True, exist_ok=True)

CREATOR = "76561199879732403"
STAFF = "76561198811753514"
GATED = "76561198000002001"
VOUCHED_NOT_READY = "76561198000002002"
READY_VOUCHER = "76561198000002003"
FRIEND = "76561198000002004"
NEW_CHAIN = "76561198000002005"
CALLBACK_OK = "76561198000002006"
CALLBACK_BAD = "76561198000002007"

CREATOR_CODE = "OWNER001"
STAFF_CODE = "STAFF001"
GATED_CODE = "GATED001"
VOUCHED_CODE = "VOUCH001"
READY_CODE = "READY001"
FRIEND_CODE = "FRIEND01"

app.CFG["CREATOR_STEAMID64"] = CREATOR
app.CFG["STAFF_STEAMID64"] = STAFF
app.CFG["STAFF_TITLE"] = "Director of Operations"
now = db.now()
real_season = app.season_info
app.season_info = lambda: {"state": "active", "name": "Access Test Season"}

captured = {}


def add_user(conn, sid, qid, code, name, invited_by=None, readied_at=0):
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,invited_by,readied_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (sid, qid, code, name, now, now, invited_by, readied_at),
    )


def api_get(path):
    captured.clear()
    h = object.__new__(app.Handler)
    h.headers = {"Cookie": ""}
    h.client_address = ("127.0.0.1", 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    h.api_get(path, {})
    return captured.get("status"), captured.get("obj")


def call(method, *args):
    captured.clear()
    h = object.__new__(app.Handler)
    h.headers = {"Cookie": ""}
    h.client_address = ("127.0.0.1", 12345)
    h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
    h.send_redirect = lambda loc, headers=None: captured.update(loc=loc, headers=headers, status=302)
    getattr(h, method)(*args)
    body = captured.get("obj") if "obj" in captured else captured
    return captured.get("status"), body, captured


with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    add_user(conn, CREATOR, 1, CREATOR_CODE, "Owner")
    add_user(conn, STAFF, 2, STAFF_CODE, "Milky")
    add_user(conn, GATED, 3, GATED_CODE, "New Player")
    add_user(conn, VOUCHED_NOT_READY, 4, VOUCHED_CODE, "Vouched Not Ready", CREATOR)
    add_user(conn, READY_VOUCHER, 5, READY_CODE, "Ready Player", CREATOR, now - 300)
    add_user(conn, FRIEND, 6, FRIEND_CODE, "Founder Friend")
    fa, fb = sorted([CREATOR, FRIEND])
    conn.execute(
        "INSERT INTO friends (a,b,status,requested_by,created_at,updated_at) VALUES (?,?,'accepted',?,?,?)",
        (fa, fb, CREATOR, now, now),
    )
    conn.commit()

    # --- eligibility rules: creator/staff always; players after invited + readied ---
    assert app.can_vouch(conn, CREATOR) and app.can_vouch(conn, STAFF)
    assert app.can_vouch(conn, READY_VOUCHER)
    assert not app.can_vouch(conn, GATED)
    assert not app.can_vouch(conn, VOUCHED_NOT_READY)
    assert not app.can_vouch(conn, FRIEND)

    owner_priv = app.user_public(conn, CREATOR, private=True)
    assert owner_priv["canMatchmake"] and owner_priv["canVouch"]
    assert owner_priv["accessCode"] == CREATOR_CODE
    ready_priv = app.user_public(conn, READY_VOUCHER, private=True)
    assert ready_priv["canMatchmake"] and ready_priv["canVouch"] and ready_priv["accessCode"] == READY_CODE
    not_ready_priv = app.user_public(conn, VOUCHED_NOT_READY, private=True)
    assert not_ready_priv["canMatchmake"] and not not_ready_priv["canVouch"]
    assert not_ready_priv["accessCode"] == ""
    gated_pub = app.user_public(conn, GATED)
    assert "readied_at" not in gated_pub and "invite_code" not in gated_pub
    assert not gated_pub["canMatchmake"] and not gated_pub["canVouch"]
    friend_pub = app.user_public(conn, FRIEND)
    assert friend_pub["isFounderFriend"] and friend_pub["hasPlus"]
    assert not friend_pub["canMatchmake"] and not friend_pub["canVouch"]
    print("vouch eligibility + no friend bypass: ok")

    # --- public profile exposes vouch code only on eligible profiles ---
    st, data = api_get("/api/profile/" + CREATOR)
    assert st == 200 and data["profile"]["canVouch"] is True and data["profile"]["vouchCode"] == CREATOR_CODE
    st, data = api_get("/api/profile/" + STAFF)
    assert st == 200 and data["profile"]["vouchCode"] == STAFF_CODE
    st, data = api_get("/api/profile/" + READY_VOUCHER)
    assert st == 200 and data["profile"]["vouchCode"] == READY_CODE
    for ineligible in (GATED, VOUCHED_NOT_READY, FRIEND):
        st, data = api_get("/api/profile/" + ineligible)
        assert st == 200 and data["profile"]["canVouch"] is False and data["profile"]["vouchCode"] == ""
        assert "invite_code" not in data["profile"] and "inviteCode" not in data["profile"]
    print("profile vouch codes only for eligible players: ok")

    # --- public voucher directory is gone: Play never exposes a list of who can vouch ---
    st, data = api_get("/api/access/vouchers")
    assert st == 404, (st, data)
    print("public voucher list removed: ok")

    # --- a locked player cannot queue, ready up, or start searching ---
    st, cap, _ = call("lobby_create", conn, GATED, {"region": "NA", "mode": "solo"})
    assert st == 403 and cap.get("accessRequired") is True
    assert conn.execute("SELECT COUNT(*) FROM lobbies").fetchone()[0] == 0
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,state,created_at,updated_at) "
        "VALUES ('LKLOCK','LK1','NA','solo',?,'waiting',?,?)",
        (GATED, now, now),
    )
    conn.commit()
    st, cap, _ = call("lobby_action", conn, GATED, "LKLOCK", {"action": "ready", "ready": True})
    assert st == 403 and cap.get("accessRequired") is True
    st, cap, _ = call("lobby_action", conn, GATED, "LKLOCK", {"action": "start"})
    assert st == 403 and cap.get("accessRequired") is True
    row = conn.execute("SELECT host_ready FROM lobbies WHERE id='LKLOCK'").fetchone()
    assert row["host_ready"] == 0
    conn.execute("DELETE FROM lobbies WHERE id='LKLOCK'")
    conn.commit()
    print("locked player cannot queue/ready/start: ok")

    # --- code redemption: only eligible vouchers work; already-vouched/full-access blocked ---
    st, cap, _ = call("redeem_referral", conn, GATED, {"code": FRIEND_CODE})
    assert st == 400
    st, cap, _ = call("redeem_referral", conn, GATED, {"code": "NOPE0000"})
    assert st == 400
    st, cap, _ = call("redeem_referral", conn, GATED, {"code": READY_CODE.lower()})
    assert st == 200 and cap["ok"] is True
    assert cap["user"]["canMatchmake"] is True and cap["user"]["canVouch"] is False
    assert cap["user"]["accessCode"] == ""
    assert conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (GATED,)).fetchone()["invited_by"] == READY_VOUCHER
    st, cap, _ = call("redeem_referral", conn, GATED, {"code": CREATOR_CODE})
    assert st == 409
    st, cap, _ = call("redeem_referral", conn, CREATOR, {"code": STAFF_CODE})
    assert st == 409
    print("access code redemption rules: ok")

    # --- accepted player can queue once the owner trigger + live server are on; first queue-up activates their own code ---
    conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('matchmaking_open','1'), ('server_addr','1.2.3.4:27015')")
    conn.execute(
        "INSERT INTO servers (id,label,region,provider,provider_ref,addr,rcon_addr,connect_url,status,max_matches,last_seen_at,created_at) "
        "VALUES ('srv-access','Access NA','NA','manual','','1.2.3.4:27015','','steam://connect/1.2.3.4:27015','online',1,?,?)",
        (now, now),
    )
    conn.commit()
    st, cap, _ = call("lobby_create", conn, GATED, {"region": "NA", "mode": "solo"})
    assert st == 200 and cap.get("ok") is True
    lid = cap["id"]
    assert conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (GATED,)).fetchone()["readied_at"] == 0
    st, cap, _ = call("lobby_action", conn, GATED, lid, {"action": "ready", "ready": True})
    assert st == 200 and cap["lobby"]["host_ready"] == 1
    first_ready = conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (GATED,)).fetchone()["readied_at"]
    assert first_ready > 0
    gated_priv = app.user_public(conn, GATED, private=True)
    assert gated_priv["canVouch"] is True and gated_priv["accessCode"] == GATED_CODE
    st, data = api_get("/api/profile/" + GATED)
    assert st == 200 and data["profile"]["canVouch"] is True and data["profile"]["vouchCode"] == GATED_CODE
    assert conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (GATED,)).fetchone()["readied_at"] == first_ready
    assert app.can_vouch(conn, GATED) is True
    print("queue-up activates own code: ok")

    # --- chain: their code now unlocks another new player ---
    add_user(conn, NEW_CHAIN, 7, "NEWCH001", "Chained New Player")
    conn.commit()
    st, cap, _ = call("redeem_referral", conn, NEW_CHAIN, {"code": GATED_CODE})
    assert st == 200
    assert conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (NEW_CHAIN,)).fetchone()["invited_by"] == GATED
    # Creating a lobby never queues by itself (even if a client sends ready=true);
    # only the gated ready action starts the search and activates vouch credit.
    st, cap, _ = call("lobby_create", conn, VOUCHED_NOT_READY, {"region": "NA", "mode": "solo", "ready": True})
    assert st == 200
    v_lid = cap["id"]
    lrow = conn.execute("SELECT state, host_ready FROM lobbies WHERE id=?", (v_lid,)).fetchone()
    assert lrow["state"] == "waiting" and lrow["host_ready"] == 0, dict(lrow)
    assert conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (VOUCHED_NOT_READY,)).fetchone()["readied_at"] == 0
    st, cap, _ = call("lobby_action", conn, VOUCHED_NOT_READY, v_lid, {"action": "ready", "ready": True})
    assert st == 200 and cap["lobby"]["host_ready"] == 1 and cap["lobby"]["state"] == "finding"
    v_readied = conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (VOUCHED_NOT_READY,)).fetchone()["readied_at"]
    assert v_readied > 0 and app.can_vouch(conn, VOUCHED_NOT_READY) is True
    st, cap, _ = call("lobby_action", conn, VOUCHED_NOT_READY, v_lid, {"action": "leave"})
    assert st == 200 and cap["lobby"]["state"] == "cancelled"
    assert conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (VOUCHED_NOT_READY,)).fetchone()["readied_at"] == v_readied
    assert app.can_vouch(conn, VOUCHED_NOT_READY) is True
    print("vouch chain + gated ready action + leave credit: ok")

    # --- accepting a friend lobby invite is gated too ---
    st, cap, _ = call("lobby_create", conn, CREATOR, {"region": "NA", "mode": "solo"})
    assert st == 200
    host_lid = cap["id"]
    conn.execute(
        "INSERT INTO lobby_invites (id,lobby_id,from_sid,to_sid,status,created_at) VALUES ('INV1',?,?,?,'pending',?)",
        (host_lid, CREATOR, FRIEND, now),
    )
    conn.commit()
    st, cap, _ = call("lobby_action", conn, FRIEND, host_lid, {"action": "accept-invite", "inviteId": "INV1"})
    assert st == 403 and cap.get("accessRequired") is True
    row = conn.execute("SELECT guest FROM lobbies WHERE id=?", (host_lid,)).fetchone()
    assert row["guest"] is None
    print("friend lobby accept gated: ok")

    # --- sign-in with an eligible access code links invited_by; ineligible code is ignored ---
    saved_verify, saved_fetch = app.verify_openid, app.fetch_steam_profile
    try:
        app.verify_openid = lambda q, base: q.get("test_steamid", "")
        app.fetch_steam_profile = lambda sid: {
            "display_name": "Steam " + sid[-4:], "avatar": "", "country": "", "steam_profile_url": "",
        }
        st, cap, raw = call(
            "steam_callback",
            {"next": ["/lobby?inv=" + GATED_CODE], "openid.response_nonce": ["acc-nonce-1"],
             "test_steamid": [CALLBACK_OK]},
        )
        assert st == 302 and cap["loc"].startswith("/lobby?inv=")
        row = conn.execute("SELECT invited_by, elo, peak_elo FROM users WHERE steamid64=?", (CALLBACK_OK,)).fetchone()
        assert row and row["invited_by"] == GATED
        assert row["elo"] == 3500 and row["peak_elo"] == 3500, "new accounts must start at 3,500 ELO (Level 3)"
        assert app.rank_index(row["elo"]) == 3 and app.rank_for(row["elo"])[0] == "Level 3"
        st, cap, raw = call(
            "steam_callback",
            {"next": ["/lobby?inv=" + FRIEND_CODE], "openid.response_nonce": ["acc-nonce-2"],
             "test_steamid": [CALLBACK_BAD]},
        )
        assert st == 302
        row = conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (CALLBACK_BAD,)).fetchone()
        assert row and row["invited_by"] is None
    finally:
        app.verify_openid, app.fetch_steam_profile = saved_verify, saved_fetch
    print("sign-in access code path: ok")

    # --- migration backfill from historical ready lobbies and finished matches ---
    conn.execute("UPDATE users SET readied_at=0 WHERE steamid64=?", (FRIEND,))
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,state,host_ready,created_at,updated_at) "
        "VALUES ('LOLD','LOLD1','NA','solo',?,'cancelled',1,?,?)",
        (FRIEND, now, now),
    )
    conn.execute("UPDATE users SET readied_at=0 WHERE steamid64=?", (VOUCHED_NOT_READY,))
    conn.execute("DELETE FROM lobbies WHERE host=?", (VOUCHED_NOT_READY,))
    conn.execute(
        "INSERT INTO matches (id,region,mode,map,state,created_at,ended_at) VALUES ('MOLD','NA','solo','Mirage','finished',?,?)",
        (now, now),
    )
    conn.execute(
        "INSERT INTO match_players "
        "(match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed) "
        "VALUES ('MOLD',?,'A','W',1000,1000,0,0,0,0,0,0,0,1)",
        (VOUCHED_NOT_READY,),
    )
    conn.commit()
    db.migrate(conn)
    conn.commit()
    assert conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (FRIEND,)).fetchone()["readied_at"] > 0
    assert conn.execute("SELECT readied_at FROM users WHERE steamid64=?", (VOUCHED_NOT_READY,)).fetchone()["readied_at"] > 0
    print("migration backfill: ok")

# --- static frontend audit ---
def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


app_js = text("static/js/app.js")
for needle in ("Q.accessBox", "Q.secretCode", "Q.copyCodeButton", "data-copy-code-id", "data-toggle-secret",
               "data-secret-masked", "YOUR ACCESS CODE", "ACCESS CODE LOCKED", "QUEUE ACCESS LOCKED",
               "home-access-notice", "home-access-kicker", "home-access-title", "home-access-copy",
               "home-access-head", "home-lock-badge"):
    assert needle in app_js, needle
assert "secretCodes" in app_js and "Access code hidden" in app_js and "Show access code" in app_js
for needle in ("Share with players you trust. They enter it to unlock matchmaking.",
               "Only share your access code with trusted players.",
               "You are recorded as their voucher.", "access-voucher-note", "Q.accessPreview",
               "access-box-label", "home-access-box", "home-access-note", "home-access-wrap"):
    assert needle in app_js, needle
home_js = text("static/js/home.js")
assert "Q.accessBox(s.user, { home: true })" in home_js
assert "Q.accessPreview()" in home_js
lobby_html = text("static/lobby.html")
for needle in ("Queue access locked", "access-gate", "Unlock queueing", "Enter your access code"):
    assert needle in lobby_html, needle
for gone in ("voucher-list", "Verified players who can vouch", "Open an eligible profile"):
    assert gone not in lobby_html, "Play should not show a voucher directory: " + gone
gate_copy = "Steam sign in creates your account. Queueing unlocks after you enter an access code from a verified player who has already queued a match."
assert gate_copy in lobby_html, "Play access gate copy mismatch"
assert "-" not in gate_copy and "—" not in gate_copy, "Play access gate copy must not use hyphens or dashes"
assert ">Access gate<" not in lobby_html
assert "Access code needed" not in lobby_html
assert "access-gate-label" not in lobby_html
assert "access-gate-pill" not in lobby_html
lobby_js = text("static/js/lobby.js")
for needle in ("accessRequired", "showAccessBoxIfNeeded", "activate your own access code", "submitReferral", "queue-avatar-empty", "Unlock queueing with an access code first"):
    assert needle in lobby_js, needle
for gone in ("/api/access/vouchers", "loadVouchers", "voucher-list", "Verified players who can vouch"):
    assert gone not in lobby_js, "Play script still references voucher directory: " + gone
guest_fn = lobby_js[lobby_js.index("function renderGuestEmpty"):lobby_js.index("function renderPlayFriends")]
assert "queue-avatar-empty" in guest_fn and "agentSvg" not in guest_fn, "empty queue slot should use the shared circle placeholder"
lobby_css = text("static/css/app.css")
for needle in (".access-gate { position: relative; overflow: hidden; margin-bottom: 20px; padding: 16px 28px 12px;",
               ".access-gate-copy { margin: 0 auto; max-width: none;",
               ".access-code-field input {", ".queue-avatar-empty {",
               ".access-gate-row { display: flex; align-items: stretch; justify-content: center; gap: 10px; flex-wrap: wrap; }",
               ".access-gate-submit {"):
    assert needle in lobby_css, "app.css missing Play access gate style " + needle
assert "access-gate-pill" not in lobby_css
assert "access-gate-label" not in lobby_css
profile_js = text("static/js/profile.js")
for needle in ("vouchPanel", "vouchCode", "Q.secretCode(p.vouchCode)", "Q.copyCodeButton(sc.id)", "Vouch for a player", "Vouch status", "Vouched by"):
    assert needle in profile_js, needle
for rel in ("static/js/home.js", "static/js/account.js", "static/js/friends.js"):
    assert "Q.accessBox" in text(rel), rel
assert "friends-access" in text("static/friends.html")
for rel in ("static/index.html", "static/signin.html"):
    assert "access code" in text(rel), rel
assert "VOUCH CHAIN" in text("static/index.html")
assert "access-code queue gate" in text("static/js/upgrade.js")
for rel in ("app.py", "static/js/home.js", "static/js/account.js", "static/js/friends.js", "static/js/lobby.js"):
    assert "inviteCode" not in text(rel), rel + " still uses old inviteCode field"
assert "vouchers" not in text("static/js/lobby.js") and "accessCode" in app_js

app.season_info = real_season
print("ACCESS TEST: ALL PASS")
