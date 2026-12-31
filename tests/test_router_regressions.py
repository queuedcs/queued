"""Regression tests for the full audit fixes: HTTP router bodies, stats privacy,
Stripe subscription/refund lifecycle, voice hello sessions, free cosmetics, and friend mutual adds."""
import io
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402

TMP = Path("/tmp/qrouterregress")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

import app  # noqa: E402
import config  # noqa: E402
import stripe_gate  # noqa: E402
from db import connect  # noqa: E402

now = db.now()
config.CFG["PRIVATE_ACCESS_KEY"] = ""
config.CFG["CREATOR_STEAMID64"] = ""
config.CFG["STAFF_STEAMID64"] = ""
config.CFG["STRIPE_SECRET_KEY"] = ""
config.CFG["STRIPE_WEBHOOK_SECRET"] = "whsec_router_test"
config.CFG["STRIPE_PRICE_PLUS"] = "price_plus"

db.init_db()


def add_user(conn, sid, qid, name, invited_by="creator", readied_at=0, show_stats=1):
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,invited_by,display_name,created_at,last_seen_at,region,elo,peak_elo,show_stats) "
        "VALUES (?,?,?,?,?,?,?,'NA',1000,1000,?)",
        (sid, qid, f"RR{qid:04d}", invited_by, name, now - 1000, now, show_stats),
    )


def post(path, body=b"{}", sid=None):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    h = object.__new__(app.Handler)
    h.path = path
    h.headers = {
        "Host": "127.0.0.1:8798", "Origin": "http://127.0.0.1:8798",
        "Content-Type": "application/json", "Content-Length": str(len(raw)),
    }
    h.client_address = ("127.0.0.1", 12345)
    h.rfile = io.BytesIO(raw)
    h.current_user = lambda conn: (sid, "tok") if sid else (None, None)
    cap = {}
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
    h.do_POST()
    return cap


def get_api(path, sid=None):
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    h.current_user = lambda conn: (sid, "tok") if sid else (None, None)
    cap = {}
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
    h.api_get(path, {})
    return cap


def call(method, *args):
    h = object.__new__(app.Handler)
    h.headers = {}
    h.client_address = ("127.0.0.1", 12345)
    cap = {}
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
    getattr(h, method)(*args)
    return cap


def stripe_event(eid, etype, obj):
    return {"id": eid, "type": etype, "livemode": True, "data": {"object": obj}}


with connect() as conn:
    # Shared fixtures.
    U1 = "76561198000900001"
    U2 = "76561198000900002"
    HIDDEN = "76561198000900003"
    VIEWER = "76561198000900004"
    FREEUSER = "76561198000900005"
    STRIPE_USER = "76561198000900006"
    REFUND_USER = "76561198000900007"
    F1 = "76561198000900008"
    F2 = "76561198000900009"
    for i, (sid, name, extra) in enumerate((
        (U1, "Router One", {}), (U2, "Voice Two", {}), (HIDDEN, "Hidden Stats", {"show_stats": 0}),
        (VIEWER, "Viewer", {}), (FREEUSER, "Free User", {}), (STRIPE_USER, "Stripe User", {}),
        (REFUND_USER, "Refund User", {}), (F1, "Friend One", {}), (F2, "Friend Two", {}),
    ), 1):
        add_user(conn, sid, i, name, show_stats=extra.get("show_stats", 1))
    # Matches for accept/decline router tests.
    for mid in ("m_accept", "m_decline"):
        conn.execute(
            "INSERT INTO matches (id,region,mode,map,state,accept_deadline,created_at) "
            "VALUES (?, 'NA','solo','','accepting',?,?)", (mid, now + 300, now),
        )
        conn.execute(
            "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,confirmed) "
            "VALUES (?,?,'T1','',1000,1000,0)", (mid, U1),
        )
    # Voice lobby pair (allows hello signaling).
    conn.execute(
        "INSERT INTO lobbies (id,code,region,mode,host,guest,state,created_at,updated_at) "
        "VALUES ('v-lobby','VOICE1','NA','duo',?,?,'waiting',?,?)", (U1, U2, now, now),
    )
    # Finished match with a hidden-stats player.
    conn.execute(
        "INSERT INTO matches (id,region,mode,map,state,created_at,ended_at) "
        "VALUES ('m_priv','NA','solo','Mirage','finished',?,?)", (now, now),
    )
    conn.execute(
        "INSERT INTO match_players (match_id,steamid64,team,result,elo_before,elo_after,kills,deaths,assists,adr,hs_pct,kast,rating,confirmed) "
        "VALUES ('m_priv',?,'T1','W',1000,1018,30,10,5,123.4,60.0,77.0,1.5,1)", (HIDDEN,),
    )
    conn.commit()

# 1. Valid empty JSON object reaches no-payload endpoints; malformed JSON still rejected.
cap = post("/api/matches/m_accept/accept", b"{}", U1)
print("accept via router:", cap)
assert cap["status"] == 200 and cap["obj"].get("result") == "accepted", cap
with connect() as conn:
    assert conn.execute("SELECT accepted FROM match_players WHERE match_id='m_accept' AND steamid64=?", (U1,)).fetchone()[0] == 1
    # The fixture has one player, so accepting moved it to veto; cancel it so it
    # does not affect the lobby voice-peers check below.
    conn.execute("UPDATE matches SET state='cancelled' WHERE id='m_accept'")
    conn.commit()
cap = post("/api/matches/m_decline/decline", b"{}", U1)
print("decline via router:", cap)
assert cap["status"] == 200 and cap["obj"].get("result") == "declined", cap
with connect() as conn:
    assert conn.execute("SELECT state FROM matches WHERE id='m_decline'").fetchone()[0] == "cancelled"
cap = post("/api/voice/session", b"{}", U1)
print("voice session via router:", cap["status"])
assert cap["status"] == 200 and cap["obj"].get("session")
with connect() as conn:
    assert conn.execute("SELECT 1 FROM voice_sessions WHERE steamid64=?", (U1,)).fetchone()
cap = post("/api/checkout/plus", b"{}", U1)
print("plus checkout via router:", cap["status"], cap["obj"].get("error"))
assert cap["status"] == 503 and "invalid or oversized" not in cap["obj"].get("error", ""), cap
cap = post("/api/matches/m_accept/accept", b"{bad", U1)
print("malformed JSON via router:", cap["status"])
assert cap["status"] == 400 and "invalid or oversized" in cap["obj"].get("error", ""), cap
print("router {} bodies + real JSON validation: ok")

# 2. Voice hello signals are allowed and carry session identity for renegotiation.
with connect() as conn:
    s1 = app.new_voice_session(conn, U1)
    s2 = app.new_voice_session(conn, U2)
    cap = call("voice_signal", conn, U1, {"to": U2, "kind": "hello", "payload": {"at": 1}})
    assert cap["status"] == 200, cap
    got = app.voice_signals_for(conn, U2, 0)
    hellos = [x for x in got["signals"] if x["kind"] == "hello" and x["from"] == U1]
    print("voice hello signal:", hellos)
    assert hellos and hellos[-1]["fromSession"] == s1, hellos
    cap = call("voice_signal", conn, U1, {"to": U2, "kind": "bogus", "payload": {}})
    assert cap["status"] == 400, cap
print("voice hello + fromSession: ok")

# 3. Free catalog cosmetics are owned/equippable by regular users.
with connect() as conn:
    u = app.user_public(conn, FREEUSER)
    print("free user owned sample:", [x for x in u["ownedCosmetics"] if x.startswith("frame-") or x.startswith("bg-")][:6])
    assert "bg-grid" in u["ownedCosmetics"] and "frame-ice" in u["ownedCosmetics"]
    assert app.owns_cosmetic(conn, FREEUSER, "frame-ice")
    assert not app.owns_cosmetic(conn, FREEUSER, "frame-creator-smoke")
cap = post("/api/cosmetics/equip", json.dumps({"id": "frame-ice"}).encode(), FREEUSER)
print("equip free frame via router:", cap)
assert cap["status"] == 200 and cap["obj"].get("equipped") == "frame-ice", cap
with connect() as conn:
    assert conn.execute("SELECT frame FROM users WHERE steamid64=?", (FREEUSER,)).fetchone()["frame"] == "frame-ice"
cap = get_api("/api/cosmetics", FREEUSER)
assert cap["status"] == 200 and "frame-ice" in cap["obj"]["owned"] and "bg-grid" in cap["obj"]["owned"], cap
cap = post("/api/cosmetics/equip", json.dumps({"id": "frame-creator-smoke"}).encode(), FREEUSER)
assert cap["status"] == 403, cap
print("free cosmetics owned + equippable: ok")

# 4. Hidden stats are not leaked through match detail to other viewers or signed-out visitors.
cap = get_api("/api/matches/m_priv", VIEWER)
print("viewer sees hidden player:", cap["obj"]["players"][0])
p = cap["obj"]["players"][0]
assert p["statsHidden"] is True and p["result"] == "" and p["kills"] == 0 and p["adr"] == 0 and p["hs_pct"] == 0
cap = get_api("/api/matches/m_priv", None)
assert cap["status"] == 200 and cap["obj"]["players"][0]["statsHidden"] is True, cap
cap = get_api("/api/matches/m_priv", HIDDEN)
p = cap["obj"]["players"][0]
print("self sees own stats:", p["kills"], p["adr"], p["result"])
assert p["statsHidden"] is False and p["kills"] == 30 and p["adr"] == 123.4 and p["result"] == "W"
print("hidden stats enforced in match detail: ok")

# 5. Stripe: parent-style invoice renewals, canceled-subscription guard, and cosmetic refund isolation.
with connect() as conn:
    conn.commit()
checkout = stripe_event("evt_rr_parent_checkout", "checkout.session.completed", {
    "id": "cs_rr_parent", "amount_total": 399, "currency": "usd", "mode": "subscription",
    "payment_status": "paid", "customer": "cus_rr_parent", "subscription": "sub_rr_parent",
    "client_reference_id": "plus_" + STRIPE_USER,
})
msg, st = stripe_gate.handle_event(checkout)
print("parent checkout:", msg, st)
assert msg == "ok" and st == 200
period_end = now + 45 * 86400
with connect() as conn:
    conn.execute(
        "UPDATE subscriptions SET last_active_at=?, current_period_end=0 WHERE stripe_subscription_id='sub_rr_parent'",
        (now - 40 * 86400,),
    )
    conn.commit()
invoice = stripe_event("evt_rr_parent_invoice", "invoice.paid", {
    "id": "in_rr_parent", "amount_paid": 399, "currency": "usd", "customer": "cus_rr_parent",
    "parent": {"type": "subscription_details",
               "subscription_details": {"subscription": "sub_rr_parent", "metadata": {}}},
    "lines": {"data": [{"period": {"end": period_end}, "price": {"id": "price_plus"}}]},
})
msg, st = stripe_gate.handle_event(invoice)
print("parent invoice renewal:", msg, st)
assert msg == "ok" and st == 200
with connect() as conn:
    sub = conn.execute(
        "SELECT status, current_period_end, paid_seconds FROM subscriptions WHERE stripe_subscription_id='sub_rr_parent'"
    ).fetchone()
    inv = conn.execute(
        "SELECT subscription_id, steamid64 FROM subscription_invoices WHERE invoice_id='in_rr_parent'"
    ).fetchone()
    member = conn.execute("SELECT membership FROM users WHERE steamid64=?", (STRIPE_USER,)).fetchone()[0]
print("renewal state:", dict(sub), dict(inv) if inv else None, member)
assert sub["status"] == "active" and sub["current_period_end"] == period_end and sub["paid_seconds"] >= 30 * 86400
assert inv and inv["subscription_id"] == "sub_rr_parent" and inv["steamid64"] == STRIPE_USER
assert member == "duo"

deleted = stripe_event("evt_rr_delete", "customer.subscription.deleted", {
    "id": "sub_rr_parent", "object": "subscription", "status": "canceled",
    "customer": "cus_rr_parent", "metadata": {"steamid64": STRIPE_USER, "product": "duo"},
})
msg, st = stripe_gate.handle_event(deleted)
with connect() as conn:
    sub = conn.execute("SELECT status FROM subscriptions WHERE stripe_subscription_id='sub_rr_parent'").fetchone()
    member = conn.execute("SELECT membership FROM users WHERE steamid64=?", (STRIPE_USER,)).fetchone()[0]
print("after delete:", msg, sub["status"], member)
assert sub["status"] == "canceled" and member == "free"
late_invoice = stripe_event("evt_rr_late_invoice", "invoice.paid", {
    "id": "in_rr_late", "amount_paid": 399, "currency": "usd", "customer": "cus_rr_parent",
    "parent": {"type": "subscription_details",
               "subscription_details": {"subscription": "sub_rr_parent", "metadata": {}}},
    "lines": {"data": [{"period": {"end": period_end + 30 * 86400}, "price": {"id": "price_plus"}}]},
})
msg, st = stripe_gate.handle_event(late_invoice)
with connect() as conn:
    sub = conn.execute("SELECT status FROM subscriptions WHERE stripe_subscription_id='sub_rr_parent'").fetchone()
    member = conn.execute("SELECT membership FROM users WHERE steamid64=?", (STRIPE_USER,)).fetchone()[0]
print("late invoice after delete:", msg, st, sub["status"], member)
assert msg == "subscription inactive" and sub["status"] == "canceled" and member == "free"

# Full cosmetic refund must not touch the buyer's active Plus subscription.
refund_checkout = stripe_event("evt_rr_refund_checkout", "checkout.session.completed", {
    "id": "cs_rr_refund", "amount_total": 399, "currency": "usd", "mode": "subscription",
    "payment_status": "paid", "customer": "cus_rr_refund", "subscription": "sub_rr_refund",
    "client_reference_id": "plus_" + REFUND_USER,
})
assert stripe_gate.handle_event(refund_checkout)[0] == "ok"
cosmetic_refund = stripe_event("evt_rr_cosmetic_refund", "charge.refunded", {
    "id": "ch_rr_cosmetic", "customer": "cus_rr_refund", "amount": 99, "amount_refunded": 99,
    "refunded": True, "metadata": {"steamid64": REFUND_USER, "product": "cosmetic:bg-nebula"},
})
msg, st = stripe_gate.handle_event(cosmetic_refund)
with connect() as conn:
    member = conn.execute("SELECT membership FROM users WHERE steamid64=?", (REFUND_USER,)).fetchone()[0]
    sub = conn.execute("SELECT status FROM subscriptions WHERE stripe_subscription_id='sub_rr_refund'").fetchone()
    logged = conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='refund-kept-cosmetics' AND detail LIKE ?",
        ("%cosmetic:bg-nebula%",),
    ).fetchone()[0]
print("after cosmetic refund:", msg, member, sub["status"], "logged", logged)
assert msg == "ok" and member == "duo" and sub["status"] == "active" and logged >= 1
print("Stripe parent renewals + canceled guard + cosmetic refund isolation: ok")

# 6. Mutual friend request via add auto-accepts instead of returning 409.
with connect() as conn:
    cap = call("friend_action", conn, F1, {"action": "add", "ident": F2})
    assert cap["status"] == 200 and cap["obj"].get("status") == "pending", cap
    cap = call("friend_action", conn, F2, {"action": "add", "ident": F1})
    print("mutual add:", cap["obj"].get("status"))
    assert cap["status"] == 200 and cap["obj"].get("status") == "accepted", cap
    a, b = sorted((F1, F2))
    assert conn.execute("SELECT status FROM friends WHERE a=? AND b=?", (a, b)).fetchone()["status"] == "accepted"
print("friend mutual add: ok")

# 7. robots disallows API crawling.
cap = {}
h = object.__new__(app.Handler)
h.send_bytes = lambda body, status=200, ctype="text/plain", extra=None: cap.update(body=body.decode(), status=status)
h.robots_txt()
assert cap["status"] == 200 and "Disallow: /api/" in cap["body"]
print("robots api disallow: ok")

print("ROUTER REGRESSIONS TEST: ALL PASS")
