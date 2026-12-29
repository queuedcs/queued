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

# subscription.updated: newer Stripe puts current_period_end on the item, not the top level.
new_end = now + 5184000
updated = {"id": "evt_4c", "type": "customer.subscription.updated", "livemode": True,
           "data": {"object": {"id": "sub_9", "object": "subscription", "status": "active",
                               "customer": "cus_4", "metadata": {"steamid64": SID, "product": "duo"},
                               "items": {"data": [{"current_period_end": new_end}]}}}}
msg, status = stripe_gate.handle_event(updated)
with db.connect() as conn:
    pe = conn.execute("SELECT current_period_end FROM subscriptions WHERE stripe_subscription_id='sub_9'").fetchone()["current_period_end"]
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
print("subscription updated item period end:", msg, pe, m)
assert pe == new_end and m == "duo"

# An update with no period end must not erase the known paid end.
updated2 = {"id": "evt_4d", "type": "customer.subscription.updated", "livemode": True,
            "data": {"object": {"id": "sub_9", "status": "active", "customer": "cus_4",
                                "metadata": {"steamid64": SID, "product": "duo"}}}}
msg, status = stripe_gate.handle_event(updated2)
with db.connect() as conn:
    pe = conn.execute("SELECT current_period_end FROM subscriptions WHERE stripe_subscription_id='sub_9'").fetchone()["current_period_end"]
print("subscription updated without period:", msg, pe)
assert pe == new_end

partial = {"id": "evt_5", "type": "charge.refunded", "livemode": True,
           "data": {"object": {"id": "ch_5", "customer": "cus_4", "amount": 500, "amount_refunded": 100, "refunded": False}}}
stripe_gate.handle_event(partial)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    a = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='partial-refund'").fetchone()[0]
print("after partial refund:", m, "audit", a)
assert m == "duo" and a == 1

# A refund linked to invoice in_4 ends only sub_9; other active subscriptions keep Plus.
full = {"id": "evt_6", "type": "charge.refunded", "livemode": True,
        "data": {"object": {"id": "ch_6", "customer": "cus_4", "invoice": "in_4",
                            "amount": 500, "amount_refunded": 500, "refunded": True}}}
stripe_gate.handle_event(full)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    sub9 = conn.execute("SELECT status FROM subscriptions WHERE stripe_subscription_id='sub_9'").fetchone()["status"]
    active_other = conn.execute(
        "SELECT COUNT(*) FROM subscriptions WHERE steamid64=? AND status='active' AND stripe_subscription_id<>'sub_9'", (SID,)
    ).fetchone()[0]
    aud = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='subscription-refund'").fetchone()[0]
print("after invoice-linked refund:", m, "sub_9", sub9, "other active", active_other, "audit", aud)
assert sub9 == "inactive" and active_other >= 2 and m == "duo" and aud == 1

# An unlinked refund must never blanket-revoke active subscriptions; log for review.
unlinked = {"id": "evt_6b", "type": "charge.refunded", "livemode": True,
            "data": {"object": {"id": "ch_6b", "customer": "cus_4", "amount": 500,
                                "amount_refunded": 500, "refunded": True}}}
stripe_gate.handle_event(unlinked)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    active = conn.execute("SELECT COUNT(*) FROM subscriptions WHERE steamid64=? AND status='active'", (SID,)).fetchone()[0]
    review = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='refund-review'").fetchone()[0]
print("after unlinked refund:", m, "active", active, "review", review)
assert m == "duo" and active >= 2 and review >= 1

# Cancel the remaining subscriptions normally -> membership becomes free.
for i, (sub_id_, cust) in enumerate((("sub_1", "cus_1"), ("sub_10", "cus_4b"), ("sub_9", "cus_4"))):
    ev = {"id": f"evt_cancel_{i}", "type": "customer.subscription.deleted", "livemode": True,
          "data": {"object": {"id": sub_id_, "object": "subscription", "status": "canceled",
                              "customer": cust, "metadata": {"steamid64": SID, "product": "duo"}}}}
    stripe_gate.handle_event(ev)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    active = conn.execute("SELECT COUNT(*) FROM subscriptions WHERE steamid64=? AND status='active'", (SID,)).fetchone()[0]
print("after cancellations:", m, "active", active)
assert m == "free" and active == 0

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

# Stripe omits line_items from webhook bodies. Price is read from checkout metadata,
# or fetched from Stripe for the Checkout Session.
with db.connect() as conn:
    for cid in ("frame-meta", "frame-fetched", "frame-pi", "frame-order"):
        conn.execute("INSERT INTO cosmetics (id,name,kind,tier,active,sort_order) VALUES (?,?,'frame','paid',1,2)", (cid, cid))
    conn.commit()
stripe_gate.cosmetic_prices = lambda: {
    "frame-test": "price_frame_test", "frame-other": "price_other",
    "frame-meta": "price_meta", "frame-fetched": "price_fetched", "frame-pi": "price_pi",
    "frame-order": "price_order",
}

meta_event = {"id": "evt_11", "type": "checkout.session.completed", "livemode": True,
              "data": {"object": {"id": "cs_11", "amount_total": 99, "currency": "usd",
                                  "metadata": {"steamid64": SID, "product": "cosmetic:frame-meta", "price_id": "price_meta"}}}}
msg, _ = stripe_gate.handle_event(meta_event)
with db.connect() as conn:
    got_meta = conn.execute("SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-meta'", (SID,)).fetchone()
print("metadata price fallback:", msg, bool(got_meta))
assert msg == "ok" and got_meta

pi_event = {"id": "evt_12", "type": "payment_intent.succeeded", "livemode": True,
            "data": {"object": {"id": "pi_12", "amount_received": 99, "currency": "usd",
                                "metadata": {"steamid64": SID, "product": "cosmetic:frame-pi", "price_id": "price_pi"}}}}
msg, _ = stripe_gate.handle_event(pi_event)
with db.connect() as conn:
    got_pi = conn.execute("SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-pi'", (SID,)).fetchone()
print("payment intent metadata fallback:", msg, bool(got_pi))
assert msg == "ok" and got_pi

orig_fetch = stripe_gate.fetch_session_price
stripe_gate.fetch_session_price = lambda sid: "price_fetched" if sid == "cs_13" else ""
fetched_event = {"id": "evt_13", "type": "checkout.session.completed", "livemode": True,
                 "data": {"object": {"id": "cs_13", "amount_total": 99, "currency": "usd",
                                     "metadata": {"steamid64": SID, "product": "cosmetic:frame-fetched"}}}}
msg, _ = stripe_gate.handle_event(fetched_event)
stripe_gate.fetch_session_price = orig_fetch
with db.connect() as conn:
    got_fetched = conn.execute("SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-fetched'", (SID,)).fetchone()
print("fetched line item price:", msg, bool(got_fetched))
assert msg == "ok" and got_fetched

# The fetched Stripe line item is authoritative over metadata price_id.
stripe_gate.fetch_session_price = lambda sid: "price_other" if sid == "cs_14" else ""
order_event = {"id": "evt_14", "type": "checkout.session.completed", "livemode": True,
               "data": {"object": {"id": "cs_14", "amount_total": 99, "currency": "usd",
                                   "metadata": {"steamid64": SID, "product": "cosmetic:frame-order", "price_id": "price_order"}}}}
msg, _ = stripe_gate.handle_event(order_event)
stripe_gate.fetch_session_price = orig_fetch
with db.connect() as conn:
    got_order = conn.execute("SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-order'", (SID,)).fetchone()
print("fetched price beats metadata:", msg, bool(got_order))
assert msg == "price mismatch" and not got_order

# Payment Link checkout: client_reference_id selects product + SteamID; amount must match catalog.
with db.connect() as conn:
    conn.execute("INSERT INTO cosmetics (id,name,kind,tier,price_cents,active,sort_order) VALUES ('frame-link','Link Frame','frame','paid',99,1,3)")
    conn.execute("INSERT INTO cosmetics (id,name,kind,tier,price_cents,active,sort_order) VALUES ('frame-link-bad','Link Frame Bad','frame','paid',199,1,4)")
    conn.commit()
link_event = {
    "id": "evt_15", "type": "checkout.session.completed", "livemode": True,
    "data": {"object": {
        "id": "cs_15", "amount_total": 99, "currency": "usd", "mode": "payment",
        "client_reference_id": "cosmetic_frame-link_" + SID,
    }},
}
msg, _ = stripe_gate.handle_event(link_event)
with db.connect() as conn:
    got_link = conn.execute("SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-link'", (SID,)).fetchone()
    lev = conn.execute("SELECT product, steamid64 FROM stripe_events WHERE event_id='evt_15'").fetchone()
print("payment link cosmetic fulfilment:", msg, bool(got_link), tuple(lev))
assert msg == "ok" and got_link and lev["product"] == "cosmetic:frame-link" and lev["steamid64"] == SID
bad_link = {
    "id": "evt_16", "type": "checkout.session.completed", "livemode": True,
    "data": {"object": {
        "id": "cs_16", "amount_total": 99, "currency": "usd", "mode": "payment",
        "client_reference_id": "cosmetic_frame-link-bad_" + SID,
    }},
}
msg, _ = stripe_gate.handle_event(bad_link)
with db.connect() as conn:
    got_bad_link = conn.execute("SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-link-bad'", (SID,)).fetchone()
print("payment link wrong amount blocked:", msg, bool(got_bad_link))
assert msg == "price mismatch" and not got_bad_link
plus_link = {
    "id": "evt_17", "type": "checkout.session.completed", "livemode": True,
    "data": {"object": {
        "id": "cs_17", "amount_total": 399, "currency": "usd", "mode": "subscription",
        "customer": "cus_link", "subscription": "sub_link", "client_reference_id": "plus_" + SID,
    }},
}
msg, _ = stripe_gate.handle_event(plus_link)
with db.connect() as conn:
    mrow = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()
    subrow = conn.execute("SELECT status FROM subscriptions WHERE stripe_subscription_id='sub_link'").fetchone()
print("payment link plus fulfilment:", msg, dict(mrow), dict(subrow) if subrow else None)
assert msg == "ok" and mrow["membership"] == "duo" and subrow and subrow["status"] == "active"
renewal = {
    "id": "evt_18", "type": "invoice.paid", "livemode": True,
    "data": {"object": {
        "id": "in_18", "amount_paid": 399, "currency": "usd", "customer": "cus_link", "subscription": "sub_link",
        "lines": {"data": [{"period": {"end": now + 30 * 86400}, "price": {"id": "price_plus"}}]},
    }},
}
msg, _ = stripe_gate.handle_event(renewal)
with db.connect() as conn:
    subrow = conn.execute("SELECT status, current_period_end, steamid64 FROM subscriptions WHERE stripe_subscription_id='sub_link'").fetchone()
print("payment link subscription renewal:", msg, dict(subrow))
assert msg == "ok" and subrow["status"] == "active" and subrow["steamid64"] == SID and subrow["current_period_end"] > now
# Reset Plus so the later guards start from free.
with db.connect() as conn:
    conn.execute("UPDATE subscriptions SET status='inactive' WHERE stripe_subscription_id='sub_link'")
    conn.execute("UPDATE users SET membership='free', membership_expires_at=0 WHERE steamid64=?", (SID,))
    stripe_gate.sync_membership(conn, SID)
    conn.commit()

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
