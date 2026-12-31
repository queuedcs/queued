"""Signed Stripe webhook purchase flow: success adds inventory/equips; declined/cancelled/unpaid do not."""
import hashlib
import hmac
import io
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402

TMP = Path("/tmp/qpurchaseflow")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"

import app  # noqa: E402
import config  # noqa: E402
import stripe_gate  # noqa: E402

SID = "76561198000000001"
now = db.now()
SECRET = "whsec_purchase_flow_test"


def signed(payload: bytes, secret: str = SECRET, ts: int | None = None) -> str:
    ts = int(time.time()) if ts is None else ts
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


def post_webhook(event: dict, signature: str | None = None):
    payload = json.dumps(event).encode("utf-8")
    sig = signed(payload) if signature is None else signature
    h = object.__new__(app.Handler)
    h.path = "/webhook/stripe"
    h.headers = {"Content-Length": str(len(payload)), "Stripe-Signature": sig}
    h.rfile = io.BytesIO(payload)
    cap = {}
    h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
    h.do_POST()
    return cap


def event(eid: str, etype: str, obj: dict, livemode: bool = True) -> dict:
    return {"id": eid, "type": etype, "livemode": livemode, "data": {"object": obj}}


def link_buy(eid: str, cid: str, amount: int, livemode: bool = True, **over) -> dict:
    obj = {
        "id": "cs_" + eid,
        "amount_total": amount,
        "currency": "usd",
        "mode": "payment",
        "payment_status": "paid",
        "client_reference_id": f"cosmetic_{cid}_{SID}",
    }
    obj.update(over)
    return event(eid, "checkout.session.completed", obj, livemode=livemode)


def owned(conn, cid: str) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id=?", (SID, cid)
    ).fetchone())


config.CFG["STRIPE_WEBHOOK_SECRET"] = SECRET
config.CFG["STRIPE_PAYMENT_LINK_PLUS"] = "https://buy.stripe.com/test_plus"

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) "
        "VALUES (?,?,?,?,?,?, 'NA')",
        (SID, 1, "BUYTEST1", "Buyer", now, now),
    )
    conn.commit()
    # Seed catalog is present (app import runs db.init_db -> DEFAULT_COSMETICS).
    paid = {r["id"]: (r["kind"], r["price_cents"]) for r in conn.execute(
        "SELECT id,kind,price_cents FROM cosmetics WHERE tier='paid' AND active=1"
    )}
print("paid catalog:", paid)
assert paid["bg-nebula"] == ("background", 99)
assert "bg-pulse" not in paid and "bg-gold-pulse" not in paid, "only Nebula Drift may be a paid background"
assert paid["frame-lumen-blue"] == ("frame", 199)
assert paid["badge-elo-eater"] == ("badge", 199)
assert "badge-founder" not in paid, "Founder badge must be free now"
with db.connect() as conn:
    free_bg = {r["id"] for r in conn.execute(
        "SELECT id FROM cosmetics WHERE kind='background' AND tier='free' AND active=1 AND price_cents=0"
    )}
    all_bg = {r["id"] for r in conn.execute("SELECT id FROM cosmetics WHERE kind='background' AND active=1")}
    free_badges = {r["id"]: r["name"] for r in conn.execute(
        "SELECT id,name FROM cosmetics WHERE kind='badge' AND tier='free' AND active=1"
    )}
    all_badges = {r["id"] for r in conn.execute("SELECT id FROM cosmetics WHERE kind='badge'")}
    u0 = app.user_public(conn, SID)
print("free backgrounds:", sorted(free_bg))
assert free_bg == {"bg-grid", "bg-vector", "bg-deep", "bg-gilded", "bg-amber", "bg-pulse", "bg-gold-pulse"}, free_bg
assert all_bg - free_bg == {"bg-nebula"}, all_bg - free_bg
print("free badges:", free_badges)
assert free_badges.get("badge-founder") == "Founder"
assert free_badges.get("badge-veteran") == "Lone Wolf"
assert "badge-first" in free_badges
assert "badge-none" not in all_badges and "badge-solo" not in all_badges, "retired badges must be removed"
assert {"badge-first", "badge-founder"}.issubset(set(u0["ownedCosmetics"]))
assert free_bg.issubset(set(u0["ownedCosmetics"])), "regular players own every free background at account creation"
assert "bg-nebula" not in u0["ownedCosmetics"], "Nebula Drift must stay locked until purchased"
assert "badge-elo-eater" not in u0["ownedCosmetics"], "paid Elo Eater badge must not be owned for free"

# 1. Invalid signature is rejected before any DB write.
bad = post_webhook(link_buy("evt_bad_sig", "bg-nebula", 99), signature="t=1,v1=" + "0" * 64)
with db.connect() as conn:
    assert bad["status"] == 400 and bad["obj"].get("error") == "invalid signature"
    assert conn.execute("SELECT COUNT(*) FROM stripe_events").fetchone()[0] == 0
    assert not owned(conn, "bg-nebula")
# Expired timestamp fails verification too.
raw_payload = json.dumps(link_buy("evt_old_sig", "bg-nebula", 99)).encode()
old_sig = signed(raw_payload, ts=int(time.time()) - 600)
old = post_webhook(json.loads(raw_payload), signature=old_sig)
assert old["status"] == 400 and old["obj"].get("error") == "invalid signature"
print("invalid/expired Stripe signatures rejected: ok")

# 2. Successful Payment Link purchases add the exact item to inventory.
for eid, cid, amount in (
    ("evt_buy_nebula", "bg-nebula", 99),
    ("evt_buy_frame", "frame-lumen-blue", 199),
    ("evt_buy_badge", "badge-elo-eater", 199),
):
    cap = post_webhook(link_buy(eid, cid, amount))
    print("purchase", cid, cap)
    assert cap["status"] == 200 and cap["obj"].get("result") == "ok", cap
    with db.connect() as conn:
        assert owned(conn, cid), cid
        row = conn.execute(
            "SELECT source, source_ref FROM user_cosmetics WHERE steamid64=? AND cosmetic_id=?", (SID, cid)
        ).fetchone()
        assert row["source"] == "stripe" and row["source_ref"] == eid
with db.connect() as conn:
    u = app.user_public(conn, SID, private=True)
    print("inventory after purchases:", sorted(u["ownedCosmetics"]))
    assert {"bg-nebula", "frame-lumen-blue", "badge-elo-eater", "badge-founder"}.issubset(set(u["ownedCosmetics"]))
    assert not conn.execute(
        "SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id IN ('bg-pulse','bg-gold-pulse')", (SID,)
    ).fetchone()

# Duplicate webhook delivery is idempotent (no second inventory row / event).
dup = post_webhook(link_buy("evt_buy_nebula", "bg-nebula", 99))
assert dup["status"] == 200 and dup["obj"].get("result") == "duplicate", dup
# A second distinct paid event for an already-owned item is ignored by INSERT OR IGNORE.
again = post_webhook(link_buy("evt_buy_nebula_2", "bg-nebula", 99))
assert again["status"] == 200 and again["obj"].get("result") == "ok"
with db.connect() as conn:
    assert conn.execute(
        "SELECT COUNT(*) FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='bg-nebula'", (SID,)
    ).fetchone()[0] == 1
print("successful purchases + idempotent delivery: ok")

# 3. Equipping purchased items puts them on the user's profile (background, frame, badge).
orig_cu = app.Handler.current_user
try:
    app.Handler.current_user = lambda self, c: (SID, "tok")
    for cid in ("bg-pulse", "bg-gold-pulse", "bg-nebula", "frame-lumen-blue", "badge-elo-eater"):
        body = json.dumps({"id": cid}).encode()
        h = object.__new__(app.Handler)
        h.path = "/api/cosmetics/equip"
        h.headers = {
            "Host": "127.0.0.1:8798", "Origin": "http://127.0.0.1:8798",
            "Content-Type": "application/json", "Content-Length": str(len(body)),
        }
        h.client_address = ("127.0.0.1", 12345)
        h.rfile = io.BytesIO(body)
        cap = {}
        h.send_json = lambda obj, status=200, headers=None: cap.update(obj=obj, status=status)
        h.do_POST()
        assert cap["status"] == 200 and cap["obj"].get("equipped") == cid, (cid, cap)
    with db.connect() as conn:
        row = conn.execute("SELECT background, frame, badge FROM users WHERE steamid64=?", (SID,)).fetchone()
        assert row["background"] == "bg-nebula" and row["frame"] == "frame-lumen-blue" and row["badge"] == "badge-elo-eater"
        u = app.user_public(conn, SID, private=True)
        assert u["background"] == "bg-nebula" and u["frame"] == "frame-lumen-blue" and u["badge"] == "badge-elo-eater" and u["badgeName"] == "Elo Eater"
        # /api/cosmetics reports the purchased items as owned.
        h2 = object.__new__(app.Handler)
        h2.client_address = ("127.0.0.1", 12345)
        h2.headers = {}
        cap2 = {}
        h2.send_json = lambda obj, status=200, headers=None: cap2.update(obj=obj, status=status)
        h2.api_get("/api/cosmetics", {})
        assert cap2["status"] == 200 and {"bg-pulse", "bg-gold-pulse", "bg-nebula", "frame-lumen-blue", "badge-elo-eater", "badge-founder"}.issubset(
            set(cap2["obj"]["owned"])
        ), cap2
        # Once webhook secret is configured the shop links are exposed and carry our link URLs.
        assert cap2["obj"]["links"].get("bg-nebula", "").startswith("https://")
        assert "bg-pulse" not in cap2["obj"]["links"] and "bg-gold-pulse" not in cap2["obj"]["links"]
finally:
    app.Handler.current_user = orig_cu
print("equip purchased background/frame/badge on profile + shop ownership: ok")

# 4. Declined / cancelled / expired / unpaid / test-mode / wrong-amount / unknown-user events grant nothing.
with db.connect() as conn:
    assert not owned(conn, "frame-mono") and not owned(conn, "frame-aurora")
failure_events = [
    post_webhook(event("evt_cancel", "checkout.session.expired", {
        "id": "cs_cancel", "amount_total": 299, "currency": "usd", "mode": "payment",
        "payment_status": "unpaid", "client_reference_id": f"cosmetic_frame-mono_{SID}",
    })),
    post_webhook(event("evt_fail_pi", "payment_intent.payment_failed", {
        "id": "pi_fail", "amount": 299, "currency": "usd",
        "metadata": {"steamid64": SID, "product": "cosmetic:frame-mono"},
        "last_payment_error": {"code": "card_declined"},
    })),
    post_webhook(link_buy("evt_unpaid", "frame-mono", 299, payment_status="unpaid")),
    post_webhook(link_buy("evt_wrong_amount", "frame-mono", 99)),
    post_webhook(link_buy("evt_test_mode", "frame-mono", 299, livemode=False)),
    post_webhook(event("evt_unknown", "checkout.session.completed", {
        "id": "cs_unknown", "amount_total": 299, "currency": "usd", "mode": "payment",
        "payment_status": "paid", "client_reference_id": "cosmetic_frame-mono_76561198000999999",
    })),
]
with db.connect() as conn:
    for eid in ("evt_cancel", "evt_fail_pi", "evt_unpaid", "evt_wrong_amount", "evt_test_mode", "evt_unknown"):
        assert not conn.execute(
            "SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-mono' AND source_ref=?", (SID, eid)
        ).fetchone(), eid
    assert not owned(conn, "frame-mono"), "failed/cancelled purchase must never add inventory"
    results = [(c.get("status"), c.get("obj", {}).get("result")) for c in failure_events]
    print("failure event results:", results)
    assert results[0][1] == "ok"  # expired event recorded but never fulfilled
    assert results[1][1] == "ok"  # failed PI recorded but never fulfilled
    assert results[2][1] == "payment not paid"
    assert results[3][1] == "price mismatch"
    assert results[4][1] == "test mode ignored"
    assert results[5][1] == "unknown steamid"
print("declined/cancelled/expired/unpaid/wrong-amount/test/unknown do not grant: ok")

# 5. Delayed payment method succeeds only on the paid async event (not on the initial unpaid completed event).
unpaid_async = post_webhook(event("evt_async_first", "checkout.session.completed", {
    "id": "cs_async", "amount_total": 299, "currency": "usd", "mode": "payment",
    "payment_status": "unpaid", "client_reference_id": f"cosmetic_frame-aurora_{SID}",
}))
assert unpaid_async["obj"].get("result") == "payment not paid"
with db.connect() as conn:
    assert not owned(conn, "frame-aurora")
async_ok = post_webhook(event("evt_async_paid", "checkout.session.async_payment_succeeded", {
    "id": "cs_async", "amount_total": 299, "currency": "usd", "mode": "payment",
    "payment_status": "paid", "client_reference_id": f"cosmetic_frame-aurora_{SID}",
}))
print("async payment:", unpaid_async["obj"], async_ok["obj"])
assert async_ok["status"] == 200 and async_ok["obj"].get("result") == "ok"
with db.connect() as conn:
    assert owned(conn, "frame-aurora")
print("async payment only fulfils after paid confirmation: ok")

# 6. Plus Payment Link purchase activates Plus; subscription cancellation removes it.
plus_buy = post_webhook(event("evt_plus_buy", "checkout.session.completed", {
    "id": "cs_plus_buy", "amount_total": 399, "currency": "usd", "mode": "subscription",
    "payment_status": "paid", "customer": "cus_buy", "subscription": "sub_buy",
    "client_reference_id": f"plus_{SID}",
}))
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
print("plus purchase:", plus_buy["obj"], "membership", m)
assert plus_buy["status"] == 200 and plus_buy["obj"].get("result") == "ok" and m == "duo"
cancel = post_webhook(event("evt_plus_cancel", "customer.subscription.deleted", {
    "id": "sub_buy", "object": "subscription", "status": "canceled", "customer": "cus_buy",
}, ))
with db.connect() as conn:
    m2 = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    still_owned = owned(conn, "bg-nebula")
print("plus cancel:", cancel["obj"], "membership", m2)
assert cancel["status"] == 200 and m2 == "free" and still_owned
# Cancelling Plus never touches purchased cosmetic inventory.
print("plus purchase/cancel boundary: ok")

print("PURCHASE FLOW TEST: ALL PASS")
