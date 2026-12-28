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
        "id": "cs_1", "amount_total": 500, "customer": "cus_1", "subscription": "sub_1",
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
print("retry:", msg, status, "membership", m, "history", hist)
assert m == "duo" and hist == 1

msg, status = stripe_gate.handle_event(event)
print("duplicate:", msg, status)
assert msg == "duplicate"

with db.connect() as conn:
    conn.execute("UPDATE users SET membership='free' WHERE steamid64=?", (SID,))
    conn.commit()
test_event = {"id": "evt_2", "type": "checkout.session.completed", "livemode": False,
              "data": {"object": {"id": "cs_2", "amount_total": 500, "customer": "cus_2",
                                  "metadata": {"steamid64": SID, "product": "duo"}}}}
msg, status = stripe_gate.handle_event(test_event)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
print("test mode:", msg, "membership", m)
assert m == "free" and msg == "test mode ignored"

zero = {"id": "evt_3", "type": "checkout.session.completed", "livemode": True,
        "data": {"object": {"id": "cs_3", "amount_total": 0, "customer": "cus_3",
                            "metadata": {"steamid64": SID, "product": "duo"}}}}
msg, status = stripe_gate.handle_event(zero)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
print("zero amount:", msg, "membership", m)
assert m == "free"

with db.connect() as conn:
    conn.execute("INSERT OR REPLACE INTO subscription_history (stripe_subscription_id, steamid64, status, current_period_end, updated_at) VALUES ('sub_9', ?, 'active', 0, ?)", (SID, now))
    conn.commit()

renewal = {"id": "evt_4", "type": "invoice.paid", "livemode": True,
           "data": {"object": {"id": "in_4", "amount_paid": 500, "customer": "cus_4",
                               "subscription_details": {"subscription": "sub_9", "metadata": {"product": "duo"}},
                               "lines": {"data": [{"period": {"end": now + 2592000}}]}}}}
msg, status = stripe_gate.handle_event(renewal)
with db.connect() as conn:
    m = conn.execute("SELECT membership FROM users WHERE steamid64=?", (SID,)).fetchone()["membership"]
    pe = conn.execute("SELECT current_period_end FROM subscriptions WHERE steamid64=?", (SID,)).fetchone()["current_period_end"]
print("renewal metadata fallback:", msg, m, pe)
assert m == "duo" and pe > 0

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
print("after full refund:", m)
assert m == "free"

with db.connect() as conn:
    conn.execute("INSERT INTO cosmetics (id,name,kind,tier,active,sort_order) VALUES ('frame-test','Test Frame','frame','paid',1,1)")
    conn.commit()

cos_event = {"id": "evt_7", "type": "checkout.session.completed", "livemode": True,
             "data": {"object": {"id": "cs_7", "amount_total": 99, "customer": "cus_7",
                                 "metadata": {"steamid64": SID, "product": "cosmetic:frame-test"}}}}
stripe_gate.handle_event(cos_event)
with db.connect() as conn:
    ev = conn.execute("SELECT product, steamid64 FROM stripe_events WHERE event_id='evt_7'").fetchone()
    uc = conn.execute("SELECT source_ref FROM user_cosmetics WHERE cosmetic_id='frame-test'").fetchone()
print("purchase trail:", tuple(ev), tuple(uc))
assert ev["product"] == "cosmetic:frame-test" and ev["steamid64"] == SID
assert uc["source_ref"] == "evt_7"

print("STRIPE TEST: ALL PASS")
