"""Signed Stripe webhook handling for Queued memberships and cosmetics.

Only signed events received from Stripe change membership/cosmetic state.
No card data, no bank data, no manual 'mark paid' endpoint.
Subscriptions are keyed by Stripe subscription ID so a second subscription
never overwrites another; membership is derived from active subscription rows.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request

from config import CFG, cosmetic_prices
from db import connect, now


def plus_price_cents() -> int:
    """Expected recurring Plus amount in cents for Payment Link validation."""
    raw = str(CFG.get("PLUS_PRICE_CENTS", "") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    m = re.search(r"\$\s*(\d+(?:\.\d{1,2})?)", str(CFG.get("PLUS_PRICE_LABEL", "") or ""))
    return int(round(float(m.group(1)) * 100)) if m else 399


def parse_client_reference(raw: str) -> tuple[str, str]:
    """Parse our Payment Link client_reference_id: cosmetic_<id>_<steamid> or plus_<steamid>."""
    text = str(raw or "").strip()
    m = re.fullmatch(r"cosmetic_([a-z0-9-]{1,40})_(\d{17})", text)
    if m:
        return "cosmetic:" + m.group(1), m.group(2)
    m = re.fullmatch(r"plus_(\d{17})", text)
    if m:
        return "duo", m.group(1)
    return "", ""


def object_id(value) -> str:
    """Return a Stripe ID from either an expanded object or an ID string."""
    if isinstance(value, dict):
        return str(value.get("id") or "").strip()
    return str(value or "").strip()


def invoice_subscription_id(data: dict, sub_details: dict, parent_sub: dict) -> str:
    """Subscription ID on an Invoice across Stripe API versions.

    Before 2025-03-31.basil it was invoice.subscription; from basil onward it is
    invoice.parent.subscription_details.subscription. Older webhook versions can
    also place it under subscription_details.
    """
    for value in (
        data.get("subscription"),
        sub_details.get("subscription") if isinstance(sub_details, dict) else "",
        parent_sub.get("subscription") if isinstance(parent_sub, dict) else "",
    ):
        found = object_id(value)
        if found:
            return found
    return ""


def secrets_list() -> list[str]:
    raw = CFG.get("STRIPE_WEBHOOK_SECRET", "")
    return [s.strip() for s in raw.split(",") if s.strip().startswith("whsec_")]


def verify_signature(payload: bytes, sig_header: str) -> bool:
    keys = secrets_list()
    if not keys or not sig_header:
        return False
    parts: dict[str, list[str]] = {}
    for item in sig_header.split(","):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            parts.setdefault(k, []).append(v)
    timestamp = parts.get("t", [""])[0]
    signatures = parts.get("v1", [])
    if not timestamp.isdigit() or not signatures:
        return False
    # 5-minute tolerance against replay
    if abs(time.time() - int(timestamp)) > 300:
        return False
    signed = f"{timestamp}.".encode("utf-8") + payload
    for key in keys:
        expected = hmac.new(key.encode("utf-8"), signed, hashlib.sha256).hexdigest()
        if any(hmac.compare_digest(expected, s) for s in signatures):
            return True
    return False


def accrue_tenure(conn, steamid: str, becoming_active: bool, sub_id: str = "") -> None:
    """Track cumulative paid seconds per Stripe subscription from signed transitions.

    Elapsed time while `status='active'` is added before any status change, so
    a member who cancels and resubscribes keeps their lifetime month count.
    """
    if not steamid:
        return
    key = sub_id or ("legacy:" + steamid)
    row = conn.execute(
        "SELECT status, paid_seconds, last_active_at, first_paid_at FROM subscriptions "
        "WHERE stripe_subscription_id=?",
        (key,),
    ).fetchone()
    st = now()
    seconds = int(row["paid_seconds"] or 0) if row else 0
    last = int(row["last_active_at"] or 0) if row else 0
    first = int(row["first_paid_at"] or 0) if row else 0
    if row and row["status"] == "active" and last > 0:
        seconds += max(0, st - last)
    if becoming_active:
        last = st
        if not first:
            first = st
    else:
        last = 0
    conn.execute(
        """INSERT INTO subscriptions
           (stripe_subscription_id, steamid64, status, paid_seconds, last_active_at, first_paid_at, updated_at)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(stripe_subscription_id) DO UPDATE SET
             steamid64=excluded.steamid64,
             status=excluded.status,
             paid_seconds=excluded.paid_seconds,
             last_active_at=excluded.last_active_at,
             first_paid_at=excluded.first_paid_at,
             updated_at=excluded.updated_at""",
        (key, steamid, "active" if becoming_active else "inactive", seconds, last, first, st),
    )


def record_subscription(conn, sub_id: str, steamid: str, status: str, period_end: int) -> None:
    """Keep every Stripe subscription, so a second one never erases the first."""
    if not sub_id or not steamid:
        return
    conn.execute(
        """INSERT INTO subscription_history
           (stripe_subscription_id, steamid64, status, current_period_end, updated_at)
           VALUES (?,?,?,?,?)
           ON CONFLICT(stripe_subscription_id) DO UPDATE SET
             steamid64=excluded.steamid64,
             status=excluded.status,
             current_period_end=excluded.current_period_end,
             updated_at=excluded.updated_at""",
        (sub_id, steamid, status, period_end, now()),
    )


def expected_price_id(product: str) -> str:
    """Configured Stripe price ID required to grant a paid product."""
    if product == "duo":
        return CFG.get("STRIPE_PRICE_PLUS", "").strip()
    if product.startswith("cosmetic:"):
        return cosmetic_prices().get(product.split(":", 1)[1], "")
    return ""


def fetch_session_price(session_id: str) -> str:
    """Read the first line item price of a Checkout Session from Stripe.

    Stripe does not include line_items in webhook payloads unless expanded.
    """
    key = CFG.get("STRIPE_SECRET_KEY", "").strip()
    if not key or not session_id:
        return ""
    url = (
        "https://api.stripe.com/v1/checkout/sessions/"
        + urllib.parse.quote(session_id, safe="") + "/line_items?limit=1"
    )
    req = urllib.request.Request(
        url,
        headers={"Authorization": "Bearer " + key, "User-Agent": "Queued/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read(65536).decode("utf-8"))
    except Exception:
        return ""
    items = data.get("data") or []
    if not items or not isinstance(items[0], dict):
        return ""
    return str((items[0].get("price") or {}).get("id", ""))


def subscription_period_end(data: dict) -> int:
    """Read the paid period end from a Subscription object.

    Newer Stripe API versions move current_period_end to each subscription item.
    """
    try:
        pe = int(data.get("current_period_end", 0) or 0)
    except (TypeError, ValueError):
        pe = 0
    if pe > 0:
        return pe
    items = data.get("items")
    if isinstance(items, dict):
        for it in items.get("data") or []:
            if not isinstance(it, dict):
                continue
            try:
                pe = int(it.get("current_period_end", 0) or 0)
            except (TypeError, ValueError):
                pe = 0
            if pe > 0:
                return pe
    return 0


def sync_membership(conn, steamid: str) -> None:
    """Derive users.membership from active subscription rows only."""
    if not steamid:
        return
    st = now()
    row = conn.execute(
        """SELECT MAX(current_period_end) AS pe FROM subscriptions
           WHERE steamid64=? AND status='active' AND (current_period_end=0 OR current_period_end>=?)""",
        (steamid, st),
    ).fetchone()
    active = row["pe"] is not None
    conn.execute(
        "UPDATE users SET membership=?, membership_expires_at=? WHERE steamid64=?",
        ("duo" if active else "free", int(row["pe"] or 0) if active else 0, steamid),
    )


GUARDED_SUB_STATUSES = ("canceled", "incomplete_expired", "inactive")
HOLD_MATCH_WINDOW = 30 * 86400


def audit(conn, action: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
        ("stripe", action, detail, now()),
    )


def record_ref(conn, ref_key: str, steamid: str, subscription_id: str, product: str, amount: int) -> None:
    """Persist a durable link from a Stripe object ID to the payer/subscription."""
    if not ref_key or not steamid:
        return
    conn.execute(
        """INSERT INTO stripe_payment_refs
           (ref_key, steamid64, subscription_id, product, amount_cents, created_at)
           VALUES (?,?,?,?,?,?)
           ON CONFLICT(ref_key) DO UPDATE SET
             steamid64=excluded.steamid64,
             subscription_id=CASE WHEN excluded.subscription_id<>'' THEN excluded.subscription_id
                                  ELSE stripe_payment_refs.subscription_id END,
             product=CASE WHEN excluded.product<>'' THEN excluded.product
                          ELSE stripe_payment_refs.product END,
             amount_cents=excluded.amount_cents,
             created_at=excluded.created_at""",
        (ref_key, steamid, subscription_id or "", product or "", int(amount or 0), now()),
    )


def record_fulfillment_refs(conn, etype: str, data: dict, steamid: str, product: str, amount: int, sub_key: str) -> None:
    """Record payment-object links only after a grant has been validated."""
    if not steamid:
        return
    checkout_id = object_id(data.get("checkout_session")) or (
        str(data.get("id") or "")
        if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded") else ""
    )
    invoice_id = object_id(data.get("invoice")) or (
        str(data.get("id") or "") if etype == "invoice.paid" else ""
    )
    pi_id = object_id(data.get("payment_intent")) or (
        str(data.get("id") or "") if etype == "payment_intent.succeeded" else ""
    )
    charge_id = object_id(data.get("latest_charge")) or object_id(data.get("charge"))
    stored_sub = sub_key if sub_key and not sub_key.startswith(("cus:", "checkout:")) else ""
    for prefix, value in (
        ("checkout:", checkout_id),
        ("invoice:", invoice_id),
        ("pi:", pi_id),
        ("charge:", charge_id),
        ("sub:", stored_sub),
    ):
        if value:
            record_ref(conn, prefix + value, steamid, sub_key, product, amount)


def save_hold(conn, *, hold_key: str, hold_type: str, charge_id: str = "", payment_intent: str = "",
              invoice_id: str = "", subscription_id: str = "", checkout_id: str = "", steamid: str = "",
              customer_id: str = "", product: str = "", amount_cents: int = 0,
              full_refund: bool = False, status: str = "open", applied_to: str = "",
              event_id: str = "") -> None:
    """Insert/merge a refund or dispute hold without ever weakening an active block."""
    st = now()
    existing = conn.execute(
        "SELECT * FROM stripe_payment_holds WHERE hold_key=?", (hold_key,)
    ).fetchone()
    if existing:
        new_status = status
        prev_status = str(existing["status"] or "open")
        if status == "open" and prev_status in ("applied", "blocked", "closed"):
            new_status = prev_status
        elif status == "applied" and prev_status == "blocked":
            new_status = "blocked"
        conn.execute(
            """UPDATE stripe_payment_holds SET
                 hold_type=?, charge_id=?, payment_intent=?, invoice_id=?, subscription_id=?,
                 checkout_id=?, steamid64=?, customer_id=?, product=?, amount_cents=?,
                 full_refund=?, status=?, applied_to=?, event_id=?, updated_at=?
               WHERE hold_key=?""",
            (
                hold_type or existing["hold_type"],
                charge_id or existing["charge_id"],
                payment_intent or existing["payment_intent"],
                invoice_id or existing["invoice_id"],
                subscription_id or existing["subscription_id"],
                checkout_id or existing["checkout_id"],
                steamid or existing["steamid64"],
                customer_id or existing["customer_id"],
                product or existing["product"],
                int(amount_cents or existing["amount_cents"] or 0),
                1 if (full_refund or existing["full_refund"]) else 0,
                new_status,
                applied_to or existing["applied_to"] or "",
                event_id or existing["event_id"] or "",
                st,
                hold_key,
            ),
        )
    else:
        conn.execute(
            """INSERT INTO stripe_payment_holds
               (hold_key, hold_type, charge_id, payment_intent, invoice_id, subscription_id, checkout_id,
                steamid64, customer_id, product, amount_cents, full_refund, status, applied_to, event_id,
                created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                hold_key, hold_type, charge_id, payment_intent, invoice_id, subscription_id, checkout_id,
                steamid, customer_id, product, int(amount_cents or 0), 1 if full_refund else 0,
                status, applied_to, event_id, st, st,
            ),
        )


def event_object_ids(data: dict, etype: str) -> dict:
    """Collect the Stripe object IDs carried by a fulfillment event."""
    return {
        "checkout_id": object_id(data.get("checkout_session")) or (
            str(data.get("id") or "")
            if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded") else ""
        ),
        "invoice_id": object_id(data.get("invoice")) or (
            str(data.get("id") or "") if etype == "invoice.paid" else ""
        ),
        "payment_intent": object_id(data.get("payment_intent")) or (
            str(data.get("id") or "") if etype == "payment_intent.succeeded" else ""
        ),
        "charge_id": object_id(data.get("latest_charge")) or object_id(data.get("charge")),
        "subscription_id": "",
    }


def find_matching_hold(conn, *, steamid: str, product: str, customer_id: str, ids: dict):
    """Return an open/blocked refund or dispute hold that covers this payment."""
    cols = ("charge_id", "payment_intent", "invoice_id", "subscription_id", "checkout_id")
    clauses, params = [], []
    for col in cols:
        val = ids.get(col) or ""
        if val:
            clauses.append(col + "=?")
            params.append(val)
    if clauses:
        row = conn.execute(
            "SELECT * FROM stripe_payment_holds WHERE status IN ('open','blocked') AND ("
            + " OR ".join(clauses) + ") ORDER BY updated_at DESC LIMIT 1",
            tuple(params),
        ).fetchone()
        if row:
            return row
    # Out-of-order refunds/disputes can arrive before the checkout that would
    # create the subscription, leaving no shared Stripe object ID yet. Match on
    # payer + known product inside a bounded window. Holds with no product never
    # fall back, so an unlinked refund cannot block unrelated purchases.
    if not steamid or not product:
        return None
    rows = conn.execute(
        "SELECT * FROM stripe_payment_holds WHERE status IN ('open','blocked') "
        "AND steamid64=? AND updated_at>=? ORDER BY updated_at DESC LIMIT 25",
        (steamid, now() - HOLD_MATCH_WINDOW),
    ).fetchall()
    for r in rows:
        if not r["product"] or r["product"] != product:
            continue
        if r["customer_id"] and customer_id and r["customer_id"] != customer_id:
            continue
        return r
    return None


def mark_hold_blocked(conn, hold, ids: dict, applied_to: str) -> None:
    """Keep a hold active after blocking a late fulfillment, learning its IDs."""
    sets = ["status='blocked'", "applied_to=?", "updated_at=?"]
    params: list = [applied_to, now()]
    for col in ("charge_id", "payment_intent", "invoice_id", "subscription_id", "checkout_id"):
        val = ids.get(col) or ""
        if val and not (hold[col] or ""):
            sets.append(col + "=?")
            params.append(val)
    params.append(hold["hold_key"])
    conn.execute(
        "UPDATE stripe_payment_holds SET " + ", ".join(sets) + " WHERE hold_key=?",
        tuple(params),
    )


def payment_product(conn, *, charge_id: str = "", payment_intent: str = "", invoice_id: str = "") -> str:
    """Recover the product recorded at fulfillment for a payment object (when metadata is absent)."""
    for prefix, value in (("charge:", charge_id), ("pi:", payment_intent), ("invoice:", invoice_id)):
        if not value:
            continue
        row = conn.execute(
            "SELECT product FROM stripe_payment_refs WHERE ref_key=? AND product<>'' "
            "ORDER BY created_at DESC LIMIT 1",
            (prefix + value,),
        ).fetchone()
        if row:
            return str(row["product"])
        row = conn.execute(
            "SELECT product FROM stripe_events WHERE payment_key=? AND product<>'' "
            "ORDER BY created_at DESC LIMIT 1",
            (prefix + value,),
        ).fetchone()
        if row:
            return str(row["product"])
    return ""


def has_payment_ref(conn, charge_id: str = "", payment_intent: str = "", invoice_id: str = "",
                    checkout_id: str = "", subscription_id: str = "") -> bool:
    keys = []
    if charge_id:
        keys.append("charge:" + charge_id)
    if payment_intent:
        keys.append("pi:" + payment_intent)
    if invoice_id:
        keys.append("invoice:" + invoice_id)
    if checkout_id:
        keys.append("checkout:" + checkout_id)
    if subscription_id:
        keys.append("sub:" + subscription_id)
    for key in keys:
        if conn.execute("SELECT 1 FROM stripe_payment_refs WHERE ref_key=?", (key,)).fetchone():
            return True
    return False


def resolve_sub_ref(conn, *, charge_id: str = "", payment_intent: str = "", invoice_id: str = "",
                    subscription_id: str = "") -> str:
    """Best-effort subscription ID linked to a payment object."""
    if subscription_id:
        return subscription_id
    if invoice_id:
        row = conn.execute(
            "SELECT subscription_id FROM subscription_invoices WHERE invoice_id=?", (invoice_id,)
        ).fetchone()
        if row and row["subscription_id"]:
            return row["subscription_id"]
    for prefix, value in (("invoice:", invoice_id), ("charge:", charge_id), ("pi:", payment_intent)):
        if not value:
            continue
        row = conn.execute(
            "SELECT subscription_id FROM stripe_payment_refs WHERE ref_key=? AND subscription_id<>''",
            (prefix + value,),
        ).fetchone()
        if row:
            return row["subscription_id"]
    for col, value in (("charge_id", charge_id), ("payment_intent", payment_intent), ("invoice_id", invoice_id)):
        if not value:
            continue
        row = conn.execute(
            "SELECT subscription_id FROM stripe_payment_holds WHERE " + col
            + "=? AND subscription_id<>'' ORDER BY updated_at DESC LIMIT 1",
            (value,),
        ).fetchone()
        if row and row["subscription_id"]:
            return row["subscription_id"]
    return ""


def single_active_sub(conn, steamid: str, customer_id: str) -> str:
    if not steamid and not customer_id:
        return ""
    rows = conn.execute(
        "SELECT stripe_subscription_id FROM subscriptions WHERE status='active' "
        "AND (steamid64=? OR (?<>'' AND stripe_customer_id=?))",
        (steamid, customer_id, customer_id),
    ).fetchall()
    return rows[0]["stripe_subscription_id"] if len(rows) == 1 else ""


def resolve_steamid(conn, data: dict, custom: str, subscription_id: str, customer_id: str) -> str:
    """Resolve a real SteamID64 via metadata, subscriptions, refs, holds, or linked events."""
    if custom and conn.execute("SELECT 1 FROM users WHERE steamid64=?", (custom,)).fetchone():
        return custom
    if subscription_id:
        for table in ("subscription_history", "subscriptions"):
            row = conn.execute(
                "SELECT steamid64 FROM " + table + " WHERE stripe_subscription_id=?", (subscription_id,)
            ).fetchone()
            if row:
                return row["steamid64"]
        row = conn.execute(
            "SELECT steamid64 FROM stripe_payment_refs WHERE ref_key=? AND steamid64<>''",
            ("sub:" + subscription_id,),
        ).fetchone()
        if row:
            return row["steamid64"]
        row = conn.execute(
            "SELECT steamid64 FROM stripe_payment_holds WHERE subscription_id=? AND steamid64<>'' "
            "ORDER BY updated_at DESC LIMIT 1",
            (subscription_id,),
        ).fetchone()
        if row:
            return row["steamid64"]
    if customer_id:
        row = conn.execute(
            "SELECT steamid64 FROM subscriptions WHERE stripe_customer_id=? ORDER BY updated_at DESC LIMIT 1",
            (customer_id,),
        ).fetchone()
        if row:
            return row["steamid64"]
    candidates = (
        ("checkout:", "checkout_id", "checkout_session"),
        ("invoice:", "invoice_id", "invoice"),
        ("pi:", "payment_intent", "payment_intent"),
        ("charge:", "charge_id", "charge"),
        ("charge:", "charge_id", "latest_charge"),
    )
    for prefix, hold_col, field in candidates:
        linked = object_id(data.get(field))
        if not linked:
            continue
        row = conn.execute(
            "SELECT steamid64 FROM stripe_events WHERE payment_key=? AND steamid64!=''",
            (prefix + linked,),
        ).fetchone()
        if row:
            return row["steamid64"]
        row = conn.execute(
            "SELECT steamid64 FROM stripe_payment_refs WHERE ref_key=? AND steamid64<>''",
            (prefix + linked,),
        ).fetchone()
        if row:
            return row["steamid64"]
        row = conn.execute(
            "SELECT steamid64 FROM stripe_payment_holds WHERE " + hold_col
            + "=? AND steamid64<>'' ORDER BY updated_at DESC LIMIT 1",
            (linked,),
        ).fetchone()
        if row:
            return row["steamid64"]
    return ""


def process_refund(conn, *, data: dict, event_id: str, steamid: str, product: str, customer_id: str,
                   amount: int, charge_id: str, payment_intent: str, invoice_id: str,
                   subscription_id: str, metadata: dict) -> str:
    """Apply refund policy (#8) and persist holds so late grants cannot slip through (#12)."""
    if not product:
        product = payment_product(
            conn, charge_id=charge_id, payment_intent=payment_intent, invoice_id=invoice_id,
        )
    amt, refunded = data.get("amount"), data.get("amount_refunded")
    full = bool(data.get("refunded")) or (
        isinstance(amt, int) and isinstance(refunded, int) and refunded >= amt
    )
    sd = data.get("subscription_details") if isinstance(data.get("subscription_details"), dict) else {}
    parent_sub = ((data.get("parent") or {}).get("subscription_details") or {}) if isinstance(data.get("parent"), dict) else {}
    explicit_sub = (
        subscription_id
        or object_id(data.get("subscription"))
        or object_id(sd.get("subscription"))
        or object_id(sd)
        or object_id(parent_sub.get("subscription"))
    )
    target_sub = resolve_sub_ref(
        conn, charge_id=charge_id, payment_intent=payment_intent, invoice_id=invoice_id,
        subscription_id=explicit_sub,
    )
    if not target_sub and (invoice_id or explicit_sub or product == "duo") and steamid:
        target_sub = single_active_sub(conn, steamid, customer_id)
    sub_row = conn.execute(
        "SELECT stripe_subscription_id, steamid64, status FROM subscriptions WHERE stripe_subscription_id=?",
        (target_sub,),
    ).fetchone() if target_sub else None
    hold_key = "refund:" + (charge_id or event_id)
    cosmetic_refund = product.startswith("cosmetic:") or bool(metadata.get("cosmetic_id"))
    sid = steamid or (sub_row["steamid64"] if sub_row else "") or "unknown"
    base_hold = dict(
        hold_key=hold_key, hold_type="refund", charge_id=charge_id, payment_intent=payment_intent,
        invoice_id=invoice_id, subscription_id=target_sub or "", steamid=steamid or (sub_row["steamid64"] if sub_row else ""),
        customer_id=customer_id, product=product, amount_cents=amount, event_id=event_id,
    )
    if not full:
        # Policy (#8): partial refunds never revoke Plus; record only.
        audit(conn, "partial-refund", sid + " " + charge_id)
        linked = bool(sub_row) or has_payment_ref(
            conn, charge_id=charge_id, payment_intent=payment_intent, invoice_id=invoice_id
        )
        save_hold(
            conn, **base_hold, full_refund=False,
            status="applied" if linked else "open",
            applied_to=(target_sub or "recorded") if linked else "",
        )
        return "ok"
    if cosmetic_refund:
        # Policy (#8): delivered cosmetics stay after a full refund; owner review only.
        audit(conn, "refund-kept-cosmetics", sid + " " + charge_id + " " + product)
        save_hold(conn, **base_hold, full_refund=True, status="applied", applied_to="cosmetic-kept")
        return "ok"
    if invoice_id or explicit_sub or product == "duo":
        if sub_row and sub_row["status"] == "active":
            accrue_tenure(conn, sub_row["steamid64"], False, target_sub)
            sync_membership(conn, sub_row["steamid64"])
            audit(conn, "subscription-refund", sub_row["steamid64"] + " " + target_sub + " " + charge_id)
            save_hold(conn, **base_hold, full_refund=True, status="applied", applied_to=target_sub)
        else:
            # Ambiguous or not yet fulfilled: never blanket-revoke other subscriptions.
            # Keep an open hold so a late fulfillment for this payment is blocked.
            audit(conn, "refund-review", sid + " " + charge_id + " sub=" + (target_sub or "?"))
            save_hold(
                conn, **base_hold, full_refund=True,
                status="applied" if sub_row else "open",
                applied_to=target_sub if sub_row else "",
            )
    else:
        audit(conn, "refund-review", sid + " " + charge_id + " unlinked")
        save_hold(conn, **base_hold, full_refund=True, status="open")
    return "ok"


def process_dispute(conn, *, data: dict, event_id: str, etype: str, steamid: str, product: str,
                    customer_id: str, amount: int, charge_id: str, payment_intent: str,
                    invoice_id: str, subscription_id: str) -> str:
    """Chargeback handling (#13): revoke linked Plus, alert owner, and hold late grants."""
    if not product:
        product = payment_product(
            conn, charge_id=charge_id, payment_intent=payment_intent, invoice_id=invoice_id,
        )
    dispute_id = str(data.get("id") or "") or event_id
    status = str(data.get("status") or "").strip().lower()
    reason = str(data.get("reason") or "").strip()
    currency = str(data.get("currency") or "").lower()
    cosmetic = product.startswith("cosmetic:")
    target_sub = resolve_sub_ref(
        conn, charge_id=charge_id, payment_intent=payment_intent, invoice_id=invoice_id,
        subscription_id=subscription_id,
    )
    if not target_sub and steamid and product == "duo":
        target_sub = single_active_sub(conn, steamid, customer_id)
    sub_row = conn.execute(
        "SELECT stripe_subscription_id, steamid64, status FROM subscriptions WHERE stripe_subscription_id=?",
        (target_sub,),
    ).fetchone() if target_sub else None
    owner_sid = steamid or (sub_row["steamid64"] if sub_row else "")
    hold_key = "dispute:" + dispute_id
    favorable = etype == "charge.dispute.funds_reinstated" or (
        etype == "charge.dispute.closed" and (status == "won" or status.startswith("warning"))
    )
    base_hold = dict(
        hold_key=hold_key, hold_type="dispute", charge_id=charge_id, payment_intent=payment_intent,
        invoice_id=invoice_id, subscription_id=target_sub or "", steamid=owner_sid,
        customer_id=customer_id, product=product, amount_cents=amount, full_refund=True,
        event_id=event_id,
    )
    detail = (
        f"{owner_sid or 'unknown'} {dispute_id} {charge_id or '?'} sub={target_sub or '?'} "
        f"status={status or etype} {reason} {amount}{currency} {etype}"
    )
    if favorable:
        # Merchants won / funds reinstated: never auto-restore; owner reviews.
        save_hold(conn, **base_hold, status="closed", applied_to="resolved " + etype + " " + event_id)
        audit(conn, "stripe-dispute-review", detail + " resolved=1 restored=0")
        return "dispute resolved"
    if cosmetic:
        # Policy (#8): keep delivered cosmetics; alert owner for review.
        save_hold(conn, **base_hold, status="applied", applied_to="cosmetic-kept-review")
        audit(conn, "stripe-dispute-review", detail + " revoked=0 cosmetic=1")
        return "dispute review"
    revoked = False
    if sub_row and sub_row["status"] == "active":
        accrue_tenure(conn, sub_row["steamid64"], False, target_sub)
        sync_membership(conn, sub_row["steamid64"])
        revoked = True
    linked = bool(sub_row) or has_payment_ref(
        conn, charge_id=charge_id, payment_intent=payment_intent, invoice_id=invoice_id,
        subscription_id=subscription_id,
    )
    save_hold(
        conn, **base_hold, status="applied" if linked else "open",
        applied_to=(target_sub or "reviewed") if linked else "",
    )
    audit(conn, "stripe-dispute-review", detail + " revoked=" + ("1" if revoked else "0"))
    return "ok"


def handle_event(event: dict) -> tuple[str, int]:
    event_id = str(event.get("id", ""))
    etype = str(event.get("type", ""))
    data = event.get("data", {}).get("object", {}) or {}
    if not event_id or not etype:
        return "bad event", 400
    charge_obj = data.get("charge") if isinstance(data.get("charge"), dict) else {}
    is_refund = etype == "charge.refunded"
    is_dispute = etype.startswith("charge.dispute.")

    # Deduplicate by event id and by stable payment key.
    payment_key = None
    if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        payment_key = "checkout:" + str(data.get("id", ""))
    elif etype == "invoice.paid":
        payment_key = "invoice:" + str(data.get("id", ""))
    elif is_refund:
        # A charge can be refunded in several steps; key by the cumulative
        # refunded amount so a later full refund is not dropped as a duplicate.
        refunded_amt = data.get("amount_refunded")
        suffix = str(refunded_amt) if isinstance(refunded_amt, int) else str(data.get("refunded", ""))
        payment_key = "refund:" + str(data.get("id", "")) + ":" + suffix
    elif etype == "payment_intent.succeeded":
        payment_key = "pi:" + str(data.get("id", ""))
    if etype == "checkout.session.completed" and "payment_status" in data:
        ps_early = str(data.get("payment_status") or "").strip().lower()
        if ps_early not in ("paid", "no_payment_required"):
            # Do not consume the unique payment_key for an unpaid session: Stripe sends
            # checkout.session.async_payment_succeeded later for delayed payment methods.
            payment_key = None

    amount = 0
    for field in ("amount_total", "amount_paid", "amount_received", "amount"):
        if isinstance(data.get(field), int):
            amount = data[field]
            break

    lines_data = (data.get("lines") or {}).get("data") or []
    sub_details = data.get("subscription_details") or {}
    parent_sub = ((data.get("parent") or {}).get("subscription_details") or {}) if isinstance(data.get("parent"), dict) else {}
    metadata = {}
    if lines_data and isinstance(lines_data[0].get("metadata"), dict):
        metadata.update(lines_data[0]["metadata"])
    if isinstance(sub_details.get("metadata"), dict):
        metadata.update(sub_details["metadata"])
    if isinstance(parent_sub.get("metadata"), dict):
        metadata.update(parent_sub["metadata"])
    if isinstance(charge_obj.get("metadata"), dict):
        metadata.update(charge_obj["metadata"])
    if isinstance(data.get("metadata"), dict):
        metadata.update(data["metadata"])
    custom = metadata.get("steamid64") or ""
    if not custom and isinstance(data.get("custom_fields"), list):
        # Payment Links can collect a SteamID64 custom field.
        for f in data["custom_fields"]:
            if str(f.get("key", "")).lower() in ("steamid64", "steamid", "steam_id"):
                val = str((f.get("text") or {}).get("value", "")).strip()
                if val.isdigit() and len(val) == 17:
                    custom = val
                break
    link_product, link_steamid = parse_client_reference(str(data.get("client_reference_id") or ""))
    if link_product and not metadata.get("product"):
        metadata["product"] = link_product
    if link_steamid and not custom:
        custom = link_steamid
    if not str(custom).isdigit() or len(str(custom)) != 17:
        custom = ""
    customer_id = object_id(data.get("customer")) or object_id(charge_obj.get("customer"))
    subscription_id = invoice_subscription_id(data, sub_details, parent_sub) if etype.startswith("invoice.") else (
        object_id(data.get("subscription"))
        or object_id(sub_details.get("subscription") if isinstance(sub_details, dict) else "")
        or object_id(data.get("subscription_details"))
        or object_id(charge_obj.get("subscription"))
    )
    charge_id = ""
    dispute_pi = ""
    dispute_invoice = ""
    if is_refund or is_dispute:
        charge_id = str(data.get("id") or "") if is_refund else object_id(data.get("charge"))
        dispute_pi = object_id(data.get("payment_intent")) or object_id(charge_obj.get("payment_intent"))
        dispute_invoice = object_id(data.get("invoice")) or object_id(charge_obj.get("invoice"))
        if is_dispute:
            customer_id = customer_id or object_id(charge_obj.get("customer"))

    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO stripe_events (event_id, event_type, payment_key, amount_cents, product, steamid64, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (event_id, etype, payment_key, amount, str(metadata.get("product", "")), custom, now()),
            )
        except sqlite3.IntegrityError:
            return "duplicate", 200

        if event.get("livemode") is not True:
            conn.execute(
                "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                ("stripe", "test-mode-ignored", etype + " " + event_id, now()),
            )
            conn.commit()
            return "test mode ignored", 200

        # checkout.session.completed can arrive with payment_status=unpaid for delayed
        # payment methods; never grant from an unpaid completed session. The signed
        # async_payment_succeeded event handles those once the money actually settles.
        if etype == "checkout.session.completed" and "payment_status" in data:
            ps = str(data.get("payment_status") or "").strip().lower()
            if ps not in ("paid", "no_payment_required"):
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                    ("stripe", "payment-not-paid", etype + " " + event_id + " " + (ps or "missing"), now()),
                )
                conn.commit()
                return "payment not paid", 200

        steamid = resolve_steamid(conn, data, custom, subscription_id, customer_id)
        if not steamid and not (is_refund or is_dispute):
            conn.execute(
                "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                ("stripe", "unknown-steamid", etype + " " + event_id, now()),
            )
            conn.commit()
            return "unknown steamid", 200
        if steamid:
            conn.execute("UPDATE stripe_events SET steamid64=? WHERE event_id=?", (steamid, event_id))

        if is_dispute:
            msg = process_dispute(
                conn, data=data, event_id=event_id, etype=etype, steamid=steamid,
                product=str(metadata.get("product", "")).strip(), customer_id=customer_id, amount=amount,
                charge_id=charge_id, payment_intent=dispute_pi, invoice_id=dispute_invoice,
                subscription_id=subscription_id,
            )
            conn.commit()
            return msg, 200
        if is_refund:
            msg = process_refund(
                conn, data=data, event_id=event_id, steamid=steamid,
                product=str(metadata.get("product", "")).strip(), customer_id=customer_id, amount=amount,
                charge_id=charge_id, payment_intent=dispute_pi, invoice_id=dispute_invoice,
                subscription_id=subscription_id, metadata=metadata,
            )
            conn.commit()
            return msg, 200

        if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded", "invoice.paid", "payment_intent.succeeded"):
            product = str(metadata.get("product", "")).strip()
            known_sub = False
            existing_sub = conn.execute(
                "SELECT status, current_period_end FROM subscriptions WHERE stripe_subscription_id=?",
                (subscription_id,),
            ).fetchone() if subscription_id else None
            if etype == "invoice.paid" and subscription_id:
                if existing_sub and str(existing_sub["status"] or "") in GUARDED_SUB_STATUSES:
                    # A late/out-of-order invoice event must never reactivate a canceled/inactive subscription.
                    conn.execute(
                        "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                        ("stripe", "inactive-subscription-ignored", subscription_id + " " + event_id, now()),
                    )
                    conn.commit()
                    return "subscription inactive", 200
                if not product and existing_sub:
                    # Renewal invoice for a subscription already created by our checkout/checkout link.
                    product = "duo"
                    known_sub = True
            if subscription_id and existing_sub and str(existing_sub["status"] or "") in GUARDED_SUB_STATUSES:
                # Refund/dispute-revoked or canceled subscriptions cannot be reactivated by a late checkout.
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                    ("stripe", "inactive-subscription-ignored", subscription_id + " " + event_id, now()),
                )
                conn.commit()
                return "subscription inactive", 200
            # A refund or dispute that arrived before fulfillment blocks the late grant
            # and raises an owner review alert instead of activating Plus/cosmetics.
            hold_ids = event_object_ids(data, etype)
            hold_ids["subscription_id"] = subscription_id or ""
            hold = find_matching_hold(
                conn, steamid=steamid, product=product, customer_id=customer_id, ids=hold_ids,
            )
            if hold:
                mark_hold_blocked(
                    conn, hold, hold_ids,
                    "blocked " + etype + " " + event_id,
                )
                action = "stripe-dispute-review" if hold["hold_type"] == "dispute" else "refund-review"
                audit(
                    conn, action,
                    f"{steamid} hold={hold['hold_key']} blocked {etype} {event_id} "
                    f"product={product or '?'} sub={subscription_id or '?'}",
                )
                conn.commit()
                return "refund hold", 200
            if product and str(metadata.get("product", "")) != product:
                conn.execute("UPDATE stripe_events SET product=? WHERE event_id=?", (product, event_id))
            currency = str(data.get("currency", "")).lower()
            if product and currency != "usd":
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                    ("stripe", "currency-ignored", (currency or "missing") + " " + event_id, now()),
                )
                conn.commit()
                return "currency ignored", 200
            period_end = 0
            price_id = ""
            if isinstance(data.get("lines"), dict):
                lines = data["lines"].get("data") or []
                if lines:
                    period_end = int(lines[0].get("period", {}).get("end", 0) or 0)
                    price_id = str((lines[0].get("price") or {}).get("id", ""))
            if not price_id and isinstance(data.get("line_items"), dict):
                li = data["line_items"].get("data") or []
                if li:
                    price_id = str((li[0].get("price") or {}).get("id", ""))
            # Stripe stores the real line item. Prefer that over metadata, which
            # is only our own fallback for checkout and payment-intent events.
            if product and not price_id and etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
                price_id = fetch_session_price(str(data.get("id", "")))
            if product and not price_id:
                price_id = str(metadata.get("price_id", "") or "")
            if product and not known_sub:
                expected = expected_price_id(product)
                price_ok = bool(expected) and bool(price_id) and price_id == expected
                if not price_ok and link_product == product:
                    # Payment Link checkout does not include our metadata/line items. The
                    # signed event + client_reference_id selects the item; validate the
                    # exact amount and currency against our own catalog before fulfilling.
                    if product == "duo":
                        if (data.get("mode") in (None, "", "subscription")
                                and (subscription_id or data.get("subscription"))
                                and amount == plus_price_cents()):
                            price_ok = True
                    elif product.startswith("cosmetic:"):
                        cid = product.split(":", 1)[1]
                        crow = conn.execute(
                            "SELECT price_cents FROM cosmetics WHERE id=? AND active=1 AND tier='paid'", (cid,)
                        ).fetchone()
                        if crow and int(crow["price_cents"] or 0) > 0 and amount == int(crow["price_cents"]):
                            price_ok = True
                if not price_ok:
                    conn.execute(
                        "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                        ("stripe", "price-mismatch", steamid + " " + product + " " + price_id + " " + str(amount), now()),
                    )
                    conn.commit()
                    return "price mismatch", 200
                if amount <= 0:
                    conn.execute(
                        "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                        ("stripe", "zero-amount", steamid + " " + product, now()),
                    )
                    conn.commit()
                    return "zero amount ignored", 200
            # 0 means "no period supplied by Stripe". Never invent an expiry date,
            # and never erase a known paid period with a later period-less event.
            duo_sub_key = ""
            if product == "duo":
                sub_key = subscription_id or (("cus:" + customer_id) if customer_id else ("checkout:" + str(data.get("id", ""))))
                duo_sub_key = sub_key
                prior_period = conn.execute(
                    "SELECT current_period_end FROM subscriptions WHERE stripe_subscription_id=?", (sub_key,)
                ).fetchone()
                if period_end <= 0 and prior_period and prior_period["current_period_end"]:
                    period_end = int(prior_period["current_period_end"] or 0)
                if subscription_id and etype == "invoice.paid":
                    invoice_id = str(data.get("id") or "")
                    if invoice_id:
                        conn.execute(
                            """INSERT INTO subscription_invoices (invoice_id, subscription_id, steamid64, created_at)
                               VALUES (?,?,?,?)
                               ON CONFLICT(invoice_id) DO UPDATE SET
                                 subscription_id=excluded.subscription_id,
                                 steamid64=excluded.steamid64,
                                 created_at=excluded.created_at""",
                            (invoice_id, subscription_id, steamid, now()),
                        )
                accrue_tenure(conn, steamid, True, sub_key)
                conn.execute(
                    """INSERT INTO subscriptions
                       (stripe_subscription_id, steamid64, stripe_customer_id, status, current_period_end, updated_at)
                       VALUES (?,?,?,'active',?,?)
                       ON CONFLICT(stripe_subscription_id) DO UPDATE SET
                         steamid64=excluded.steamid64,
                         stripe_customer_id=excluded.stripe_customer_id,
                         status='active',
                         current_period_end=excluded.current_period_end,
                         updated_at=excluded.updated_at""",
                    (sub_key, steamid, customer_id, period_end, now()),
                )
                if subscription_id:
                    record_subscription(conn, subscription_id, steamid, "active", period_end)
                sync_membership(conn, steamid)
            elif product.startswith("cosmetic:"):
                cosmetic_id = product.split(":", 1)[1]
                row = conn.execute(
                    "SELECT 1 FROM cosmetics WHERE id=? AND active=1", (cosmetic_id,)
                ).fetchone()
                if row:
                    conn.execute(
                        """INSERT OR IGNORE INTO user_cosmetics
                           (steamid64, cosmetic_id, acquired_at, source, source_ref)
                           VALUES (?,?,?,'stripe',?)""",
                        (steamid, cosmetic_id, now(), event_id),
                    )
            if product in ("duo",) or product.startswith("cosmetic:"):
                record_fulfillment_refs(
                    conn, etype, data, steamid, product, amount, duo_sub_key or subscription_id,
                )
        elif etype in ("customer.subscription.deleted", "customer.subscription.updated"):
            status = str(data.get("status", ""))
            sub_id = str(data.get("id", ""))
            period_end = subscription_period_end(data)
            existing = conn.execute(
                "SELECT status, current_period_end FROM subscriptions WHERE stripe_subscription_id=?", (sub_id,)
            ).fetchone() if sub_id else None
            # Never replace a known paid period with 0 when an event omits it.
            if period_end <= 0 and existing and existing["current_period_end"]:
                period_end = int(existing["current_period_end"] or 0)
            if existing and str(existing["status"] or "") == "inactive" and status == "active":
                # A refund/dispute-revoked subscription must not be revived by a stale update.
                audit(conn, "inactive-subscription-ignored", sub_id + " " + event_id)
                conn.commit()
                return "subscription inactive", 200
            target = resolve_steamid(conn, data, custom, sub_id, customer_id)
            if target:
                accrue_tenure(conn, target, status == "active", sub_id)
                record_subscription(conn, sub_id, target, status, period_end)
            if sub_id and (target or conn.execute(
                "SELECT 1 FROM subscriptions WHERE stripe_subscription_id=?", (sub_id,)
            ).fetchone()):
                conn.execute(
                    """INSERT INTO subscriptions
                       (stripe_subscription_id, steamid64, stripe_customer_id, status, current_period_end, updated_at)
                       VALUES (?,?,?,?,?,?)
                       ON CONFLICT(stripe_subscription_id) DO UPDATE SET
                         steamid64=excluded.steamid64,
                         stripe_customer_id=excluded.stripe_customer_id,
                         status=excluded.status,
                         current_period_end=excluded.current_period_end,
                         updated_at=excluded.updated_at""",
                    (sub_id, target, customer_id, status, period_end, now()),
                )
            if target:
                sync_membership(conn, target)
        conn.commit()
    return "ok", 200
