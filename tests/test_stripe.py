import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import stripe_gate  # noqa: E402

TMP = Path("/tmp/qstripetest")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
SID = "76561198000000001"
now = db.now()

stripe_gate.CFG["STRIPE_PRICE_PLUS"] = "price_plus"
stripe_gate.cosmetic_prices = lambda: {"frame-test": "price_frame_test", "frame-other": "price_other"}

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    conn.execute(
        "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at) VALUES (?,?,?,?,?,?)",
        (SID, 1, "CODE0001", "Payer", now, now),
    )
    conn.commit()

event = {
    "id": "evt_1", "type": "checkout.session.completed", "livemode": True,
    "data": {"object": {
        "id": "cs_1", "amount_total": 500, "currency": "usd", "customer": "cus_1", "subscription": "sub_1",
        "line_items": {"data": [{"price": {"id": "price_plus"}}]},
        "metadata": {"steamid64": SID, "product": "duo"},
    }},
}

orig = stripe_gate.accrue_tenure
stripe_gate.accrue_tenure = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    stripe_gate.handle_event(event)
except RuntimeError:
    pass
stripe_gate.accrue_tenure = orig
with db.connect() as conn:
    n = conn.execute("SELECT COUNT(*) FROM stripe_events").fetchone()[0]
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
print("after failed grant: events", n, "membership", m)
assert n == 0 and m == "free"

msg, status = stripe_gate.handle_event(event)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    hist = conn.execute("SELECT COUNT(*) FROM subscription_history").fetchone()[0]
    subs = conn.execute("SELECT stripe_subscription_id, status FROM subscriptions").fetchall()
print("retry:", msg, status, "membership", m, "history", hist, "subs", [tuple(r) for r in subs])
assert m == "duo" and hist == 1
assert len(subs) == 1 and subs[0]["stripe_subscription_id"] == "sub_1" and subs[0]["status"] == "active"

msg, status = stripe_gate.handle_event(event)
print("duplicate:", msg, status)
assert msg == "duplicate"

with db.connect() as conn:
    conn.execute("UPDATE users SET membership='free' WHERE steamid64=?", (SID,))
    conn.commit()
test_event = {"id": "evt_2", "type": "checkout.session.completed", "livemode": False,
              "data": {"object": {"id": "cs_2", "amount_total": 500, "currency": "usd", "customer": "cus_2",
                                  "line_items": {"data": [{"price": {"id": "price_plus"}}]},
                                  "metadata": {"steamid64": SID, "product": "duo"}}}}
msg, status = stripe_gate.handle_event(test_event)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
print("test mode:", msg, "membership", m)
assert m == "free" and msg == "test mode ignored"

zero = {"id": "evt_3", "type": "checkout.session.completed", "livemode": True,
        "data": {"object": {"id": "cs_3", "amount_total": 0, "currency": "usd", "customer": "cus_3",
                            "line_items": {"data": [{"price": {"id": "price_plus"}}]},
                            "metadata": {"steamid64": SID, "product": "duo"}}}}
msg, status = stripe_gate.handle_event(zero)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
print("zero amount:", msg, "membership", m)
assert m == "free" and msg == "zero amount ignored"

with db.connect() as conn:
    conn.execute("INSERT OR REPLACE INTO subscription_history (stripe_subscription_id, steamid64, status, current_period_end, updated_at) VALUES ('sub_9', ?, 'active', 0, ?)", (SID, now))
    conn.commit()

renewal = {"id": "evt_4", "type": "invoice.paid", "livemode": True,
           "data": {"object": {"id": "in_4", "amount_paid": 500, "currency": "usd", "customer": "cus_4",
                               "subscription_details": {"subscription": "sub_9", "metadata": {"product": "duo"}},
                               "lines": {"data": [{"period": {"end": now + 2592000},
                                                   "price": {"id": "price_plus"}}]}}}}
msg, status = stripe_gate.handle_event(renewal)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    pe = conn.execute("SELECT current_period_end FROM subscriptions WHERE stripe_subscription_id='sub_9'").fetchone()["current_period_end"]
print("renewal metadata fallback:", msg, m, pe)
assert m == "duo" and pe > 0

# Two active subscriptions for the same user coexist; cancelling one keeps Plus.
second = {"id": "evt_4b", "type": "checkout.session.completed", "livemode": True,
          "data": {"object": {"id": "cs_4b", "amount_total": 500, "currency": "usd", "customer": "cus_4b",
                              "subscription": "sub_10",
                              "line_items": {"data": [{"price": {"id": "price_plus"}}]},
                              "metadata": {"steamid64": SID, "product": "duo"}}}}
msg, status = stripe_gate.handle_event(second)
with db.connect() as conn:
    ids = {r["stripe_subscription_id"] for r in conn.execute("SELECT stripe_subscription_id FROM subscriptions WHERE steamid64=?", (SID,))}
print("multiple subscriptions:", msg, sorted(ids))
assert {"sub_1", "sub_9", "sub_10"}.issubset(ids)

partial = {"id": "evt_5", "type": "charge.refunded", "livemode": True,
           "data": {"object": {"id": "ch_5", "customer": "cus_4", "amount": 500, "amount_refunded": 100, "refunded": False}}}
stripe_gate.handle_event(partial)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    a = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='partial-refund'").fetchone()[0]
print("after partial refund:", m, "audit", a)
assert m == "duo" and a == 1

full = {"id": "evt_6", "type": "charge.refunded", "livemode": True,
        "data": {"object": {"id": "ch_6", "customer": "cus_4", "amount": 500, "amount_refunded": 500, "refunded": True}}}
stripe_gate.handle_event(full)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    pe = conn.execute("SELECT MAX(current_period_end) FROM subscriptions WHERE steamid64=? AND status='active'", (SID,)).fetchone()[0]
print("after full refund:", m, "active period end", pe)
assert m == "free" and pe is None

with db.connect() as conn:
    conn.execute("INSERT INTO cosmetics (id,name,kind,tier,active,sort_order) VALUES ('frame-test','Test Frame','frame','paid',1,1)")
    conn.commit()

cos_event = {"id": "evt_7", "type": "checkout.session.completed", "livemode": True,
             "data": {"object": {"id": "cs_7", "amount_total": 99, "currency": "usd", "customer": "cus_7",
                                 "line_items": {"data": [{"price": {"id": "price_frame_test"}}]},
                                 "metadata": {"steamid64": SID, "product": "cosmetic:frame-test"}}}}
stripe_gate.handle_event(cos_event)
with db.connect() as conn:
    ev = conn.execute("SELECT product, steamid64 FROM stripe_events WHERE event_id='evt_7'").fetchone()
    uc = conn.execute("SELECT source_ref FROM user_cosmetics WHERE cosmetic_id='frame-test'").fetchone()
print("purchase trail:", tuple(ev), tuple(uc))
assert ev["product"] == "cosmetic:frame-test" and ev["steamid64"] == SID
assert uc["source_ref"] == "evt_7"

# Edge cases: missing/non-USD currency and mismatched/unconfigured price must not grant.
bad_currency = {"id": "evt_8", "type": "checkout.session.completed", "livemode": True,
                "data": {"object": {"id": "cs_8", "amount_total": 500, "currency": "eur", "customer": "cus_8",
                                    "subscription": "sub_8",
                                    "line_items": {"data": [{"price": {"id": "price_plus"}}]},
                                    "metadata": {"steamid64": SID, "product": "duo"}}}}
msg, _ = stripe_gate.handle_event(bad_currency)
no_currency = dict(bad_currency, id="evt_9")
no_currency["data"] = {"object": dict(bad_currency["data"]["object"], id="cs_9")}
del no_currency["data"]["object"]["currency"]
msg2, _ = stripe_gate.handle_event(no_currency)
bad_price = {"id": "evt_10", "type": "checkout.session.completed", "livemode": True,
             "data": {"object": {"id": "cs_10", "amount_total": 500, "currency": "usd", "customer": "cus_10",
                                 "subscription": "sub_11",
                                 "line_items": {"data": [{"price": {"id": "price_wrong"}}]},
                                 "metadata": {"steamid64": SID, "product": "duo"}}}}
msg3, _ = stripe_gate.handle_event(bad_price)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    subs = conn.execute("SELECT COUNT(*) FROM subscriptions WHERE stripe_subscription_id IN ('sub_8','sub_11')").fetchone()[0]
print("guards:", msg, msg2, msg3, "membership", m, "new subs", subs)
assert msg == "currency ignored" and msg2 == "currency ignored" and msg3 == "price mismatch"
assert m == "free" and subs == 0

print("STRIPE TEST: ALL PASS")
