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


def resolve_steamid(conn, data: dict, custom: str, subscription_id: str, customer_id: str) -> str:
    """Resolve a real SteamID64 via metadata, subscription history/rows, or linked events."""
    if custom and conn.execute("SELECT 1 FROM users WHERE steamid64=?", (custom,)).fetchone():
        return custom
    if subscription_id:
        row = conn.execute(
            "SELECT steamid64 FROM subscription_history WHERE stripe_subscription_id=?", (subscription_id,)
        ).fetchone()
        if row:
            return row["steamid64"]
        row = conn.execute(
            "SELECT steamid64 FROM subscriptions WHERE stripe_subscription_id=?", (subscription_id,)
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
    for prefix, field in (("checkout:", "checkout_session"), ("invoice:", "invoice"), ("pi:", "payment_intent")):
        linked = str(data.get(field, ""))
        if linked:
            row = conn.execute(
                "SELECT steamid64 FROM stripe_events WHERE payment_key=? AND steamid64!=''",
                (prefix + linked,),
            ).fetchone()
            if row:
                return row["steamid64"]
    return ""


def handle_event(event: dict) -> tuple[str, int]:
    event_id = str(event.get("id", ""))
    etype = str(event.get("type", ""))
    data = event.get("data", {}).get("object", {}) or {}
    if not event_id or not etype:
        return "bad event", 400

    # Deduplicate by event id and by stable payment key.
    payment_key = None
    if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        payment_key = "checkout:" + str(data.get("id", ""))
    elif etype == "invoice.paid":
        payment_key = "invoice:" + str(data.get("id", ""))
    elif etype == "charge.refunded":
        payment_key = "refund:" + str(data.get("id", ""))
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
    customer_id = str(data.get("customer", ""))
    subscription_id = str(data.get("subscription") or sub_details.get("subscription") or "")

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
        if not steamid:
            conn.execute(
                "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                ("stripe", "unknown-steamid", etype + " " + event_id, now()),
            )
            conn.commit()
            return "unknown steamid", 200
        conn.execute("UPDATE stripe_events SET steamid64=? WHERE event_id=?", (steamid, event_id))

        if etype in ("checkout.session.completed", "checkout.session.async_payment_succeeded", "invoice.paid", "payment_intent.succeeded"):
            product = str(metadata.get("product", "")).strip()
            known_sub = False
            if not product and etype == "invoice.paid" and subscription_id:
                # Renewal invoice for a subscription already created by our checkout/checkout link.
                if conn.execute(
                    "SELECT 1 FROM subscriptions WHERE stripe_subscription_id=?", (subscription_id,)
                ).fetchone():
                    product = "duo"
                    known_sub = True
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
            # 0 means "no period supplied by Stripe". Never invent an expiry date.
            if product == "duo":
                sub_key = subscription_id or (("cus:" + customer_id) if customer_id else ("checkout:" + str(data.get("id", ""))))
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
        elif etype in ("customer.subscription.deleted", "customer.subscription.updated"):
            status = str(data.get("status", ""))
            sub_id = str(data.get("id", ""))
            period_end = subscription_period_end(data)
            existing = conn.execute(
                "SELECT current_period_end FROM subscriptions WHERE stripe_subscription_id=?", (sub_id,)
            ).fetchone() if sub_id else None
            # Never replace a known paid period with 0 when an event omits it.
            if period_end <= 0 and existing and existing["current_period_end"]:
                period_end = int(existing["current_period_end"] or 0)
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
        elif etype == "charge.refunded":
            amt, refunded = data.get("amount"), data.get("amount_refunded")
            full = bool(data.get("refunded")) or (
                isinstance(amt, int) and isinstance(refunded, int) and refunded >= amt
            )
            if full:
                active = conn.execute(
                    "SELECT stripe_subscription_id, steamid64 FROM subscriptions WHERE status='active' "
                    "AND (steamid64=? OR (? != '' AND stripe_customer_id=?))",
                    (steamid, customer_id, customer_id),
                ).fetchall()
                for r in active:
                    accrue_tenure(conn, r["steamid64"], False, r["stripe_subscription_id"])
                    sync_membership(conn, r["steamid64"])
                conn.execute(
                    "UPDATE users SET membership='free', membership_expires_at=0 WHERE steamid64=?",
                    (steamid,),
                )
                # Policy: a full refund ends membership; purchased cosmetics stay
                # and are logged for the owner to review manually.
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                    ("stripe", "refund-kept-cosmetics", steamid, now()),
                )
            else:
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                    ("stripe", "partial-refund", steamid, now()),
                )
        conn.commit()
    return "ok", 200
