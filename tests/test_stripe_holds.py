"""Regression tests for Stripe disputes (#13), refund-before-checkout (#12), and refund policy (#8)."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import db  # noqa: E402
import stripe_gate  # noqa: E402

TMP = Path("/tmp/qstripeholds")
shutil.rmtree(TMP, ignore_errors=True)
TMP.mkdir(parents=True)
db.DB_FILE = TMP / "queued.db"
now = db.now()

stripe_gate.CFG["STRIPE_PRICE_PLUS"] = "price_plus"
stripe_gate.CFG["PLUS_PRICE_CENTS"] = "399"

U1 = "76561198000010001"
U2 = "76561198000010002"
U3 = "76561198000010003"
U4 = "76561198000010004"
U5 = "76561198000010005"
U6 = "76561198000010006"
U7 = "76561198000010007"
U8 = "76561198000010008"

with db.connect() as conn:
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    for i, sid in enumerate((U1, U2, U3, U4, U5, U6, U7, U8), 1):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) "
            "VALUES (?,?,?,?,?,?,'NA')",
            (sid, 9000 + i, f"HOLD{i:04d}", f"Hold {i}", now, now),
        )
    conn.execute(
        "INSERT INTO cosmetics (id,name,kind,tier,price_cents,description,css_value,sort_order,active) "
        "VALUES ('frame-holdtest','Hold Frame','frame','paid',299,'x','frame-holdtest',42,1)"
    )
    conn.commit()


def ev(eid: str, etype: str, obj: dict, livemode: bool = True) -> dict:
    return {"id": eid, "type": etype, "livemode": livemode, "data": {"object": obj}}


def plus_checkout(eid: str, sid: str, sub_id: str, customer: str, pi: str = "") -> dict:
    obj = {
        "id": "cs_" + eid, "amount_total": 399, "currency": "usd", "mode": "subscription",
        "payment_status": "paid", "customer": customer, "subscription": sub_id,
        "line_items": {"data": [{"price": {"id": "price_plus"}}]},
        "metadata": {"steamid64": sid, "product": "duo"},
    }
    if pi:
        obj["payment_intent"] = pi
    return ev(eid, "checkout.session.completed", obj)


def membership(sid: str) -> str:
    with db.connect() as conn:
        return conn.execute("SELECT membership FROM users WHERE steamid64=?", (sid,)).fetchone()["membership"]


def sub_status(sub_id: str):
    with db.connect() as conn:
        row = conn.execute(
            "SELECT status FROM subscriptions WHERE stripe_subscription_id=?", (sub_id,)
        ).fetchone()
        return row["status"] if row else None


def sub_count(sid: str) -> int:
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM subscriptions WHERE steamid64=?", (sid,)).fetchone()[0]


# --- #12: full refund arrives before the checkout that would grant Plus ---
refund_first = ev("evt_hold_refund1", "charge.refunded", {
    "id": "ch_hold1", "amount": 399, "amount_refunded": 399, "refunded": True,
    "currency": "usd", "customer": "cus_hold1", "invoice": None, "paid": True,
    "metadata": {"steamid64": U1, "product": "duo"},
})
assert stripe_gate.handle_event(refund_first) == ("ok", 200)
assert membership(U1) == "free" and sub_count(U1) == 0
with db.connect() as conn:
    h = conn.execute("SELECT * FROM stripe_payment_holds WHERE hold_key='refund:ch_hold1'").fetchone()
    assert h["status"] == "open" and h["full_refund"] == 1 and h["product"] == "duo"
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='refund-review' AND detail LIKE ?", (U1 + "%",)
    ).fetchone()[0] == 1

blocked = ev("evt_hold_checkout1", "checkout.session.completed", {
    "id": "cs_hold1", "amount_total": 399, "currency": "usd", "mode": "subscription",
    "payment_status": "paid", "customer": "cus_hold1", "subscription": "sub_hold1",
    "client_reference_id": "plus_" + U1,
})
assert stripe_gate.handle_event(blocked) == ("refund hold", 200)
assert membership(U1) == "free" and sub_count(U1) == 0
with db.connect() as conn:
    h = conn.execute("SELECT * FROM stripe_payment_holds WHERE hold_key='refund:ch_hold1'").fetchone()
    assert h["status"] == "blocked" and h["subscription_id"] == "sub_hold1" and h["checkout_id"] == "cs_hold1"
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='refund-review' AND detail LIKE ?",
        ("%blocked checkout.session.completed evt_hold_checkout1%",),
    ).fetchone()[0] == 1

# A later invoice for the blocked subscription is also refused while the hold is active.
late_invoice = ev("evt_hold_invoice1", "invoice.paid", {
    "id": "in_hold1", "amount_paid": 399, "currency": "usd", "customer": "cus_hold1",
    "parent": {"subscription_details": {"subscription": "sub_hold1"}},
    "lines": {"data": [{"period": {"end": now + 30 * 86400}, "price": {"id": "price_plus"}}]},
})
assert stripe_gate.handle_event(late_invoice) == ("refund hold", 200)
assert membership(U1) == "free" and sub_count(U1) == 0
print("refund-before-checkout full hold: ok")

# --- #12: partial refund arrives before checkout ---
partial_first = ev("evt_hold_partial2", "charge.refunded", {
    "id": "ch_hold2", "amount": 399, "amount_refunded": 100, "refunded": False,
    "currency": "usd", "customer": "cus_hold2",
    "metadata": {"steamid64": U2, "product": "duo"},
})
assert stripe_gate.handle_event(partial_first) == ("ok", 200)
assert membership(U2) == "free"
blocked2 = ev("evt_hold_checkout2", "checkout.session.completed", {
    "id": "cs_hold2", "amount_total": 399, "currency": "usd", "mode": "subscription",
    "payment_status": "paid", "customer": "cus_hold2", "subscription": "sub_hold2",
    "client_reference_id": "plus_" + U2,
})
assert stripe_gate.handle_event(blocked2) == ("refund hold", 200)
assert membership(U2) == "free" and sub_count(U2) == 0
with db.connect() as conn:
    h = conn.execute("SELECT * FROM stripe_payment_holds WHERE hold_key='refund:ch_hold2'").fetchone()
    assert h["full_refund"] == 0 and h["status"] == "blocked"
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='partial-refund'").fetchone()[0] >= 1
print("refund-before-checkout partial hold: ok")

# --- #12: refund with no metadata / unknown payer still blocks via shared payment_intent ---
refund3 = ev("evt_hold_refund3", "charge.refunded", {
    "id": "ch_hold3", "amount": 399, "amount_refunded": 399, "refunded": True,
    "currency": "usd", "customer": "cus_hold3", "payment_intent": "pi_hold3",
})
assert stripe_gate.handle_event(refund3) == ("ok", 200)
with db.connect() as conn:
    h = conn.execute("SELECT * FROM stripe_payment_holds WHERE hold_key='refund:ch_hold3'").fetchone()
    assert h["status"] == "open" and h["payment_intent"] == "pi_hold3" and h["steamid64"] == ""
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='refund-review' AND detail LIKE 'unknown ch_hold3%'"
    ).fetchone()[0] == 1
blocked3 = plus_checkout("evt_hold_checkout3", U3, "sub_hold3", "cus_hold3", pi="pi_hold3")
assert stripe_gate.handle_event(blocked3) == ("refund hold", 200)
assert membership(U3) == "free" and sub_count(U3) == 0
print("refund-before-checkout shared payment_intent hold: ok")

# --- #13: chargeback on an active Plus subscription revokes it and alerts owner ---
assert stripe_gate.handle_event(plus_checkout("evt_d4_buy", U4, "sub_d4", "cus_d4", pi="pi_d4"))[0] == "ok"
assert membership(U4) == "duo" and sub_status("sub_d4") == "active"
dispute4 = {
    "id": "dp_d4", "object": "dispute", "amount": 399, "currency": "usd",
    "charge": "ch_d4", "payment_intent": "pi_d4", "reason": "fraudulent",
    "status": "needs_response", "customer": "cus_d4",
    "metadata": {"steamid64": U4, "product": "duo"},
}
assert stripe_gate.handle_event(ev("evt_d4_created", "charge.dispute.created", dispute4)) == ("ok", 200)
assert membership(U4) == "free" and sub_status("sub_d4") == "inactive"
with db.connect() as conn:
    h = conn.execute("SELECT * FROM stripe_payment_holds WHERE hold_key='dispute:dp_d4'").fetchone()
    assert h["hold_type"] == "dispute" and h["status"] == "applied" and h["applied_to"] == "sub_d4"
    rev = conn.execute(
        "SELECT detail FROM audit_log WHERE action='stripe-dispute-review' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert rev and "dp_d4" in rev["detail"] and "sub=sub_d4" in rev["detail"] and "revoked=1" in rev["detail"]

assert stripe_gate.handle_event(ev(
    "evt_d4_funds", "charge.dispute.funds_withdrawn", dict(dispute4, status="under_review")
)) == ("ok", 200)
assert membership(U4) == "free" and sub_status("sub_d4") == "inactive"

# Stale events must not revive the revoked subscription.
assert stripe_gate.handle_event(ev("evt_d4_sub_update", "customer.subscription.updated", {
    "id": "sub_d4", "object": "subscription", "status": "active", "customer": "cus_d4",
    "metadata": {"steamid64": U4, "product": "duo"},
})) == ("subscription inactive", 200)
assert membership(U4) == "free" and sub_status("sub_d4") == "inactive"
assert stripe_gate.handle_event(ev("evt_d4_late_invoice", "invoice.paid", {
    "id": "in_d4", "amount_paid": 399, "currency": "usd", "customer": "cus_d4",
    "parent": {"subscription_details": {"subscription": "sub_d4"}},
    "lines": {"data": [{"period": {"end": now + 30 * 86400}, "price": {"id": "price_plus"}}]},
})) == ("subscription inactive", 200)
assert membership(U4) == "free" and sub_status("sub_d4") == "inactive"
assert stripe_gate.handle_event(ev("evt_d4_late_checkout", "checkout.session.completed", {
    "id": "cs_d4_late", "amount_total": 399, "currency": "usd", "mode": "subscription",
    "payment_status": "paid", "customer": "cus_d4", "subscription": "sub_d4",
    "line_items": {"data": [{"price": {"id": "price_plus"}}]},
    "metadata": {"steamid64": U4, "product": "duo"},
})) == ("subscription inactive", 200)
assert membership(U4) == "free" and sub_status("sub_d4") == "inactive"

# Lost dispute stays revoked; reinstated/won closes the hold but never auto-restores Plus.
assert stripe_gate.handle_event(ev(
    "evt_d4_lost", "charge.dispute.closed", dict(dispute4, status="lost")
)) == ("ok", 200)
assert membership(U4) == "free" and sub_status("sub_d4") == "inactive"
assert stripe_gate.handle_event(ev(
    "evt_d4_reinstated", "charge.dispute.funds_reinstated", dict(dispute4, status="won")
)) == ("dispute resolved", 200)
assert membership(U4) == "free" and sub_status("sub_d4") == "inactive"
with db.connect() as conn:
    h = conn.execute("SELECT status, applied_to FROM stripe_payment_holds WHERE hold_key='dispute:dp_d4'").fetchone()
    assert h["status"] == "closed" and "resolved" in h["applied_to"]
    n = conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='stripe-dispute-review' AND detail LIKE '%dp_d4%'"
    ).fetchone()[0]
    assert n >= 4
print("chargeback revokes Plus + audit alert + stale-event guards: ok")

# --- #13: dispute on one of two active subscriptions only revokes that subscription ---
assert stripe_gate.handle_event(plus_checkout("evt_d5_a", U5, "sub_d5a", "cus_d5", pi="pi_d5a"))[0] == "ok"
assert stripe_gate.handle_event(plus_checkout("evt_d5_b", U5, "sub_d5b", "cus_d5", pi="pi_d5b"))[0] == "ok"
assert membership(U5) == "duo"
dispute5 = {
    "id": "dp_d5", "object": "dispute", "amount": 399, "currency": "usd",
    "charge": "ch_d5a", "payment_intent": "pi_d5a", "reason": "fraudulent",
    "status": "needs_response", "customer": "cus_d5",
    "metadata": {"steamid64": U5, "product": "duo"},
}
assert stripe_gate.handle_event(ev("evt_d5_created", "charge.dispute.created", dispute5)) == ("ok", 200)
assert sub_status("sub_d5a") == "inactive" and sub_status("sub_d5b") == "active"
assert membership(U5) == "duo"
with db.connect() as conn:
    rev = conn.execute(
        "SELECT detail FROM audit_log WHERE action='stripe-dispute-review' AND detail LIKE '%dp_d5%'"
    ).fetchone()
    assert rev and "sub=sub_d5a" in rev["detail"] and "revoked=1" in rev["detail"]
print("chargeback revokes only the disputed subscription: ok")

# --- #8/#13: cosmetic dispute/refund keeps the delivered item, logs for review ---
buy6 = ev("evt_d6_buy", "checkout.session.completed", {
    "id": "cs_d6", "amount_total": 299, "currency": "usd", "mode": "payment",
    "payment_status": "paid", "customer": "cus_d6",
    "client_reference_id": "cosmetic_frame-holdtest_" + U6,
})
assert stripe_gate.handle_event(buy6) == ("ok", 200)
with db.connect() as conn:
    assert conn.execute(
        "SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-holdtest'", (U6,)
    ).fetchone()
# Give the buyer an active Plus subscription: a cosmetic dispute must not touch it.
assert stripe_gate.handle_event(plus_checkout("evt_d6_plus", U6, "sub_d6plus", "cus_d6", pi="pi_d6plus"))[0] == "ok"
assert membership(U6) == "duo" and sub_status("sub_d6plus") == "active"
dispute6 = {
    "id": "dp_d6", "object": "dispute", "amount": 299, "currency": "usd",
    "charge": "ch_d6", "payment_intent": "pi_d6", "reason": "fraudulent",
    "status": "needs_response", "customer": "cus_d6",
    "metadata": {"steamid64": U6, "product": "cosmetic:frame-holdtest"},
}
assert stripe_gate.handle_event(ev("evt_d6_dispute", "charge.dispute.created", dispute6)) == ("dispute review", 200)
with db.connect() as conn:
    assert conn.execute(
        "SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-holdtest'", (U6,)
    ).fetchone()
    h = conn.execute("SELECT * FROM stripe_payment_holds WHERE hold_key='dispute:dp_d6'").fetchone()
    assert h["status"] == "applied" and h["applied_to"] == "cosmetic-kept-review"
    a = conn.execute(
        "SELECT detail FROM audit_log WHERE action='stripe-dispute-review' AND detail LIKE '%dp_d6%'"
    ).fetchone()
    assert a and "cosmetic=1" in a["detail"]
assert membership(U6) == "duo" and sub_status("sub_d6plus") == "active"
refund6 = ev("evt_d6_refund", "charge.refunded", {
    "id": "ch_d6_refund", "amount": 299, "amount_refunded": 299, "refunded": True,
    "currency": "usd", "customer": "cus_d6",
    "metadata": {"steamid64": U6, "product": "cosmetic:frame-holdtest"},
})
assert stripe_gate.handle_event(refund6) == ("ok", 200)
with db.connect() as conn:
    assert conn.execute(
        "SELECT 1 FROM user_cosmetics WHERE steamid64=? AND cosmetic_id='frame-holdtest'", (U6,)
    ).fetchone()
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='refund-kept-cosmetics' AND detail LIKE ?",
        ("%" + U6 + "%",),
    ).fetchone()[0] == 1
assert membership(U6) == "duo" and sub_status("sub_d6plus") == "active"
print("cosmetic refund/dispute keeps item + Plus + review: ok")

# --- #13/#12: dispute arriving before fulfillment blocks the late grant ---
dispute7 = {
    "id": "dp_d7", "object": "dispute", "amount": 399, "currency": "usd",
    "charge": "ch_d7", "payment_intent": "pi_d7", "reason": "fraudulent",
    "status": "needs_response", "customer": "cus_d7",
    "metadata": {"steamid64": U7, "product": "duo"},
}
assert stripe_gate.handle_event(ev("evt_d7_created", "charge.dispute.created", dispute7)) == ("ok", 200)
assert membership(U7) == "free"
with db.connect() as conn:
    assert conn.execute("SELECT status FROM stripe_payment_holds WHERE hold_key='dispute:dp_d7'").fetchone()["status"] == "open"
assert stripe_gate.handle_event(plus_checkout("evt_d7_checkout", U7, "sub_d7", "cus_d7", pi="pi_d7")) == ("refund hold", 200)
assert membership(U7) == "free" and sub_count(U7) == 0
with db.connect() as conn:
    assert conn.execute("SELECT status FROM stripe_payment_holds WHERE hold_key='dispute:dp_d7'").fetchone()["status"] == "blocked"
print("dispute-before-fulfillment blocks late grant: ok")

# --- #8: partial refund on active subscription keeps Plus; cumulative full refund then revokes ---
assert stripe_gate.handle_event(plus_checkout("evt_d8_buy", U8, "sub_d8", "cus_d8", pi="pi_d8"))[0] == "ok"
assert membership(U8) == "duo"
partial8 = ev("evt_d8_partial", "charge.refunded", {
    "id": "ch_d8", "amount": 399, "amount_refunded": 100, "refunded": False,
    "currency": "usd", "customer": "cus_d8", "payment_intent": "pi_d8",
    "metadata": {"steamid64": U8, "product": "duo"},
})
assert stripe_gate.handle_event(partial8) == ("ok", 200)
assert membership(U8) == "duo" and sub_status("sub_d8") == "active"
renewal8 = ev("evt_d8_renew", "invoice.paid", {
    "id": "in_d8", "amount_paid": 399, "currency": "usd", "customer": "cus_d8", "subscription": "sub_d8",
    "lines": {"data": [{"period": {"end": now + 30 * 86400}, "price": {"id": "price_plus"}}]},
})
assert stripe_gate.handle_event(renewal8) == ("ok", 200)
assert membership(U8) == "duo" and sub_status("sub_d8") == "active"
with db.connect() as conn:
    h = conn.execute("SELECT status, full_refund FROM stripe_payment_holds WHERE hold_key='refund:ch_d8'").fetchone()
    assert h["status"] == "applied" and h["full_refund"] == 0
full8 = ev("evt_d8_full", "charge.refunded", {
    "id": "ch_d8", "amount": 399, "amount_refunded": 399, "refunded": True,
    "currency": "usd", "customer": "cus_d8", "payment_intent": "pi_d8",
    "metadata": {"steamid64": U8, "product": "duo"},
})
assert stripe_gate.handle_event(full8) == ("ok", 200)
assert membership(U8) == "free" and sub_status("sub_d8") == "inactive"
with db.connect() as conn:
    h = conn.execute("SELECT status, full_refund FROM stripe_payment_holds WHERE hold_key='refund:ch_d8'").fetchone()
    assert h["status"] == "applied" and h["full_refund"] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='subscription-refund' AND detail LIKE ?", ("%sub_d8%",)
    ).fetchone()[0] == 1
print("partial refund keeps Plus; cumulative full refund revokes: ok")

# --- #13/#8: cosmetic dispute with NO metadata must not revoke the buyer's Plus ---
U9 = "76561198000010009"
U10 = "76561198000010010"
with db.connect() as conn:
    for i, sid in ((9, U9), (10, U10)):
        conn.execute(
            "INSERT INTO users (steamid64,qid,invite_code,display_name,created_at,last_seen_at,region) "
            "VALUES (?,?,?,?,?,?,'NA')",
            (sid, 9000 + i + 100, f"HOLD{i:04d}Y", f"Hold {i}", now, now),
        )
    conn.commit()
assert stripe_gate.handle_event(plus_checkout("evt_u9_plus", U9, "sub_u9plus", "cus_u9", pi="pi_u9plus"))[0] == "ok"
assert stripe_gate.handle_event(ev("evt_u9_cos", "checkout.session.completed", {
    "id": "cs_u9cos", "amount_total": 299, "currency": "usd", "mode": "payment",
    "payment_status": "paid", "customer": "cus_u9", "payment_intent": "pi_u9cos",
    "client_reference_id": "cosmetic_frame-holdtest_" + U9,
}))[0] == "ok"
assert membership(U9) == "duo"
dispute9 = {
    "id": "dp_u9", "object": "dispute", "amount": 299, "currency": "usd",
    "charge": "ch_u9cos", "payment_intent": "pi_u9cos", "reason": "fraudulent",
    "status": "needs_response", "metadata": {},
}
assert stripe_gate.handle_event(ev("evt_u9_dispute", "charge.dispute.created", dispute9)) == ("dispute review", 200)
assert membership(U9) == "duo" and sub_status("sub_u9plus") == "active"
with db.connect() as conn:
    a = conn.execute(
        "SELECT action, detail FROM audit_log WHERE detail LIKE '%dp_u9%' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert a and a["action"] == "stripe-dispute-review" and "cosmetic=1" in a["detail"] and "revoked=0" in a["detail"], dict(a)
    h = conn.execute("SELECT status FROM stripe_payment_holds WHERE hold_key='dispute:dp_u9'").fetchone()
    assert h["status"] == "applied"
print("cosmetic dispute without metadata keeps Plus: ok")

# Unknown-product dispute without any direct subscription link alerts + holds but never guesses a sub to revoke.
assert stripe_gate.handle_event(plus_checkout("evt_u10_plus", U10, "sub_u10plus", "cus_u10", pi="pi_u10plus"))[0] == "ok"
assert membership(U10) == "duo"
assert stripe_gate.handle_event(ev("evt_u10_dispute", "charge.dispute.created", {
    "id": "dp_u10", "object": "dispute", "amount": 500, "currency": "usd",
    "charge": "ch_u10_unknown", "reason": "fraudulent", "status": "needs_response",
    "metadata": {"steamid64": U10},
})) == ("ok", 200)
assert membership(U10) == "duo" and sub_status("sub_u10plus") == "active"
with db.connect() as conn:
    a = conn.execute(
        "SELECT detail FROM audit_log WHERE action='stripe-dispute-review' AND detail LIKE '%dp_u10%'"
    ).fetchone()
    h = conn.execute("SELECT status FROM stripe_payment_holds WHERE hold_key='dispute:dp_u10'").fetchone()
    assert a and "revoked=0" in a["detail"], dict(a or {})
    assert h["status"] == "open", dict(h)
print("unknown-product dispute alerts without guessing: ok")

# --- #8: policy documentation wired into DEPLOY.md ---
policy = (ROOT / "docs" / "payment_policy.md").read_text(encoding="utf-8")
for needle in (
    "Full cosmetic refund keeps the delivered item",
    "Partial refunds never revoke Plus",
    "stripe-dispute-review",
    "Refund-before-checkout is blocked",
):
    assert needle in policy, needle
deploy = (ROOT / "DEPLOY.md").read_text(encoding="utf-8")
assert "charge.dispute.created" in deploy and "charge.dispute.funds_withdrawn" in deploy
print("payment policy documented: ok")

print("STRIPE HOLDS TEST: ALL PASS")
