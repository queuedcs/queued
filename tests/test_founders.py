import base64
import contextlib
import io
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import app  # noqa: E402

TMP = Path("/tmp/qfoundertest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
app.BG_DIR = TMP / "backgrounds"
app.BG_DIR.mkdir(parents=True, exist_ok=True)

CREATOR = "76561199879732403"
app.CFG["CREATOR_STEAMID64"] = CREATOR
STAFF = "76561198811753514"
app.CFG["STAFF_STEAMID64"] = STAFF
app.CFG["STAFF_TITLE"] = "Director of Operations"
NEW = "76561198000000090"
now = db.now()

captured = {}
h = object.__new__(app.Handler)
h.send_redirect = lambda loc, headers=None: captured.update(loc=loc, headers=headers)
h.send_json = lambda obj, status=200, headers=None: captured.update(obj=obj, status=status)
h.send_bytes = lambda body, status, ctype, extra=None: captured.update(obj=body, status=status)

app.verify_openid = lambda q, base: NEW
app.fetch_steam_profile = lambda sid: {"display_name": "Newbie", "avatar": "", "country": "", "steam_profile_url": ""}

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at) VALUES (?,?,?,?,?,?)",
                 (CREATOR, 1, "OWNER123", "Owner", now, now))
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at) VALUES (?,?,?,?,?,?)",
                 (STAFF, 2, "STAFF001", "Staff", now, now))
    for i, cid in enumerate(("bg-grid", "frame-lumen-red", "badge-founder")):
        conn.execute("INSERT INTO cosmetics (id,name,kind,tier,active,sort_order) VALUES (?,?,?,?,1,?)",
                     (cid, cid, cid.split("-")[0], "paid", i))
    conn.commit()

    captured.clear()
    h.steam_callback({"next": ["/lobby"], "openid.response_nonce": ["nonce-1"]})
    print("sign in without code:", captured.get("loc"))
    assert captured.get("loc") == "/lobby"
    row = conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (NEW,)).fetchone()
    print("invited_by before referral:", row["invited_by"])
    assert row["invited_by"] is None
    print("can matchmake before:", app.user_public(conn, NEW)["canMatchmake"])
    assert app.user_public(conn, NEW)["canMatchmake"] is False

    captured.clear()
    h.redeem_referral(conn, NEW, {"code": "OWNER123"})
    print("redeem:", captured.get("status"), captured.get("obj", {}).get("ok"))
    assert captured.get("status") == 200
    row = conn.execute("SELECT invited_by FROM users WHERE steamid64=?", (NEW,)).fetchone()
    print("after referral:", row["invited_by"])
    assert row["invited_by"] == CREATOR
    assert app.user_public(conn, NEW)["canMatchmake"] is True

    captured.clear()
    h.steam_callback({"next": ["/lobby"], "openid.response_nonce": ["nonce-1"]})
    print("replayed nonce:", captured.get("loc"))
    assert "error=steam" in (captured.get("loc") or "")

    captured.clear()
    h.steam_callback({"next": ["/lobby"], "openid.response_nonce": ["nonce-2"]})
    print("existing user no code:", captured.get("loc"))
    assert captured.get("loc") == "/lobby"

    N3 = "76561198000000092"
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at) VALUES (?,?,?,?,?,?)",
                 (N3, 7, "N3CODE01", "NoRef", now, now))
    conn.commit()
    captured.clear()
    h.lobby_create(conn, N3, {"region": "NA", "mode": "solo"})
    print("queue without referral:", captured.get("status"), captured.get("obj"))
    assert captured.get("status") == 403 and captured["obj"].get("accessRequired") is True
    h.redeem_referral(conn, N3, {"code": "OWNER123"})
    captured.clear()
    h.lobby_create(conn, N3, {"region": "NA", "mode": "solo"})
    print("queue after referral:", captured.get("status"), captured.get("obj"))
    assert captured.get("status") == 200

    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 48).decode()
    captured.clear()
    h.upload_background(conn, NEW, {"mime": "image/png", "data": png})
    print("regular upload:", captured.get("status"), captured.get("obj"))
    assert captured.get("status") == 200, "all signed-in players can upload a profile background"
    row = conn.execute("SELECT steamid64 FROM profile_backgrounds WHERE id=?", (captured["obj"]["id"],)).fetchone()
    assert row and row["steamid64"] == NEW

    captured.clear()
    h.upload_background(conn, STAFF, {"mime": "image/png", "data": png})
    print("staff upload:", captured.get("status"))
    assert captured.get("status") == 200

    cu = app.user_public(conn, STAFF)
    print("staff:", {k: cu[k] for k in ("isStaff", "staffTitle", "hasPlus")}, "owned:", len(cu["ownedCosmetics"]))
    assert cu["isStaff"] is True and cu["hasPlus"] is True
    assert cu["staffTitle"] == "Director of Operations"
    assert "isCofounder" not in cu
    assert len(cu["ownedCosmetics"]) == len(app.all_cosmetic_ids(conn))
    owner = app.user_public(conn, CREATOR)
    assert owner["isCreator"] is True and owner["isStaff"] is False and owner["staffTitle"] == ""
    assert app.agent_of(conn, STAFF)["isStaff"] is True
    assert "isCofounder" not in app.agent_of(conn, STAFF)

    nu = app.user_public(conn, NEW)
    print("new user referredBy:", nu["referredBy"])
    assert nu["referredBy"] and nu["referredBy"]["steamid64"] == CREATOR

    # Friend-of-founder perk is live and revocable.
    FRIEND = "76561198000000091"
    conn.execute("INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at) VALUES (?,?,?,?,?,?)",
                 (FRIEND, 5, "FRIEND01", "Friend", now, now))
    fa, fb = sorted([CREATOR, FRIEND])
    conn.execute("INSERT INTO friends (a,b,status,requested_by,created_at,updated_at) VALUES (?,?,'accepted',?,?,?)",
                 (fa, fb, CREATOR, now, now))
    conn.commit()
    fu = app.user_public(conn, FRIEND)
    print("friend of founder:", {"badge": fu["isFounderFriend"], "plus": fu["hasPlus"], "canMatchmake": fu["canMatchmake"]})
    assert fu["isFounderFriend"] is True and fu["hasPlus"] is True
    # Friendship gives Plus, but queue access now always goes through an access code.
    assert fu["canMatchmake"] is False and fu["canVouch"] is False
    conn.execute("UPDATE friends SET status='removed' WHERE a=? AND b=?", (fa, fb))
    conn.commit()
    fu2 = app.user_public(conn, FRIEND)
    print("after unfriend:", {"badge": fu2["isFounderFriend"], "plus": fu2["hasPlus"]})
    assert fu2["isFounderFriend"] is False and fu2["hasPlus"] is False

    logbuf = io.StringIO()
    hh = object.__new__(app.Handler)
    with contextlib.redirect_stderr(logbuf):
        hh.log_message('"%s" %s %s', "GET /enter?key=SUPERSECRET HTTP/1.1", 200, 10)
    print("redacted log:", logbuf.getvalue().strip())
    assert "SUPERSECRET" not in logbuf.getvalue()

    assert app.has_shared_match(conn, NEW, STAFF) is False
    conn.execute("INSERT INTO matches (id,region,mode,map,state,created_at) VALUES ('SH1','NA','solo','Mirage','finished',?)", (now,))
    for s in (NEW, STAFF):
        conn.execute("""INSERT INTO match_players
          (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed)
          VALUES ('SH1',?,'A','W',1000,1000,0,0,0,0,0,0,0,1)""", (s,))
    conn.commit()
    print("shared match after:", app.has_shared_match(conn, NEW, STAFF))
    assert app.has_shared_match(conn, NEW, STAFF) is True

    captured.clear()
    h.save_voice_settings(conn, NEW, {"micMode": "push", "pttKey": "Mouse5", "micDevice": "abc123"})
    print("voice settings:", captured.get("status"), captured.get("obj"))
    assert captured.get("status") == 200
    vs = conn.execute("SELECT mic_mode,ptt_key,mic_device FROM users WHERE steamid64=?", (NEW,)).fetchone()
    print("voice row:", dict(vs))
    assert dict(vs) == {"mic_mode": "push", "ptt_key": "Mouse5", "mic_device": "abc123"}
    pu = app.user_public(conn, NEW, private=True)
    assert pu["micMode"] == "push" and pu["pttKey"] == "Mouse5" and pu["micDevice"] == "abc123"
    captured.clear()
    h.save_voice_settings(conn, NEW, {"micMode": "nope"})
    print("bad voice mode:", captured.get("status"))
    assert captured.get("status") == 400

    orig_mail = app.support_ticket_mail
    app.support_ticket_mail = lambda *a: False
    app.send_ticket_mail("Subject", "Body", NEW, "tidFAIL")
    app.support_ticket_mail = orig_mail
    failed = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='ticket-email-failed' AND detail='tidFAIL'").fetchone()[0]
    print("ticket email failure audit:", failed)
    assert failed == 1

    # Checkout endpoint: 503 without config, and correct Stripe form with config.
    with db.connect() as conn:
        saved = (app.CFG.get("STRIPE_SECRET_KEY"), app.CFG.get("STRIPE_PRICE_PLUS"), app.CFG.get("STRIPE_WEBHOOK_SECRET"))
        app.CFG["STRIPE_SECRET_KEY"] = ""
        app.CFG["STRIPE_PRICE_PLUS"] = ""
        app.CFG["STRIPE_WEBHOOK_SECRET"] = ""
        captured.clear()
        h.create_plus_checkout(STAFF)
        print("checkout unconfigured:", captured.get("status"), captured.get("obj"))
        assert captured.get("status") == 503
        app.CFG["STRIPE_SECRET_KEY"] = "sk_test_dummy"
        app.CFG["STRIPE_PRICE_PLUS"] = "price_test"
        app.CFG["STRIPE_WEBHOOK_SECRET"] = "whsec_test"

        class FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n=-1): return b'{"url":"https://checkout.stripe.com/c/pay/test"}'

        def fake(req, timeout=0):
            assert b"price_test" in req.data and STAFF.encode() in req.data
            assert b"metadata%5Bproduct%5D=duo" in req.data
            return FakeResp()

        orig_open = app.urllib.request.urlopen
        app.urllib.request.urlopen = fake
        try:
            captured.clear()
            h.create_plus_checkout(STAFF)
            print("checkout configured:", captured.get("status"), captured.get("obj"))
            assert captured["obj"]["url"].startswith("https://checkout.stripe.com/")
        finally:
            app.urllib.request.urlopen = orig_open
            app.CFG["STRIPE_SECRET_KEY"], app.CFG["STRIPE_PRICE_PLUS"], app.CFG["STRIPE_WEBHOOK_SECRET"] = saved

print("FOUNDER TEST: ALL PASS")
