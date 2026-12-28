"""Signed Stripe webhook handling for Queued memberships and cosmetics.

Only signed events received from Stripe change membership/cosmetic state.
No card data, no bank data, no manual 'mark paid' endpoint.
"""
from __future__ import annotations

import hashlib
import hmac
import sqlite3
import time

from config import CFG
from db import connect, now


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


def accrue_tenure(conn, steamid: str, becoming_active: bool) -> None:
    """Track cumulative paid seconds from signed billing transitions only.

    Elapsed time while `status='active'` is added before any status change, so
    a member who cancels and resubscribes keeps their lifetime month count.
    """
    if not steamid:
        return
    row = conn.execute(
        "SELECT status, paid_seconds, last_active_at, first_paid_at FROM subscriptions WHERE steamid64=?",
        (steamid,),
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
           (steamid64, status, paid_seconds, last_active_at, first_paid_at, updated_at)
           VALUES (?,?,?,?,?,?)
           ON CONFLICT(steamid64) DO UPDATE SET
             paid_seconds=excluded.paid_seconds,
             last_active_at=excluded.last_active_at,
             first_paid_at=excluded.first_paid_at,
             updated_at=excluded.updated_at""",
        (steamid, "active" if becoming_active else "inactive", seconds, last, first, st),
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


def handle_event(event: dict) -> tuple[str, int]:
    event_id = str(event.get("id", ""))
    etype = str(event.get("type", ""))
    data = event.get("data", {}).get("object", {}) or {}
    if not event_id or not etype:
        return "bad event", 400

    # Deduplicate by event id and by stable payment key.
    payment_key = None
    if etype == "checkout.session.completed":
        payment_key = "checkout:" + str(data.get("id", ""))
    elif etype == "invoice.paid":
        payment_key = "invoice:" + str(data.get("id", ""))
    elif etype == "charge.refunded":
        payment_key = "refund:" + str(data.get("id", ""))
    elif etype == "payment_intent.succeeded":
        payment_key = "pi:" + str(data.get("id", ""))

    amount = 0
    for field in ("amount_total", "amount_paid", "amount_received", "amount"):
        if isinstance(data.get(field), int):
            amount = data[field]
            break

    lines_data = (data.get("lines") or {}).get("data") or []
    sub_details = data.get("subscription_details") or {}
    metadata = {}
    if lines_data and isinstance(lines_data[0].get("metadata"), dict):
        metadata.update(lines_data[0]["metadata"])
    if isinstance(sub_details.get("metadata"), dict):
        metadata.update(sub_details["metadata"])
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

        if not custom and subscription_id:
            row = conn.execute(
                "SELECT steamid64 FROM subscription_history WHERE stripe_subscription_id=?",
                (subscription_id,),
            ).fetchone()
            if row:
                custom = row["steamid64"]
        if custom:
            exists = conn.execute(
                "SELECT 1 FROM users WHERE steamid64=?", (custom,)
            ).fetchone()
            if not exists:
                # Invite-only: payments never create accounts. Record and ignore.
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                    ("stripe", "unknown-steamid", custom + " " + etype, now()),
                )
                custom = ""

        if etype in ("checkout.session.completed", "invoice.paid", "payment_intent.succeeded"):
            product = str(metadata.get("product", ""))
            currency = str(data.get("currency", "")).lower()
            if product and currency and currency != "usd":
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                    ("stripe", "currency-ignored", currency + " " + event_id, now()),
                )
                conn.commit()
                return "currency ignored", 200
            steamid = custom
            if not steamid and customer_id:
                row = conn.execute(
                    "SELECT steamid64 FROM subscriptions WHERE stripe_customer_id=?",
                    (customer_id,),
                ).fetchone()
                steamid = row["steamid64"] if row else ""
            if steamid:
                period_end = 0
                price_id = ""
                if isinstance(data.get("lines"), dict):
                    lines = data["lines"].get("data") or []
                    if lines:
                        period_end = int(lines[0].get("period", {}).get("end", 0) or 0)
                        price_id = str((lines[0].get("price") or {}).get("id", ""))
                if not price_id and isinstance(data.get("line_items"), dict):
                    li = (data["line_items"].get("data") or [])
                    if li:
                        price_id = str((li[0].get("price") or {}).get("id", ""))
                configured_price = CFG.get("STRIPE_PRICE_PLUS", "")
                if product == "duo" and configured_price and price_id and price_id != configured_price:
                    conn.execute(
                        "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                        ("stripe", "price-mismatch", steamid + " " + price_id, now()),
                    )
                    conn.commit()
                    return "price mismatch", 200
                if product and amount <= 0:
                    conn.execute(
                        "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                        ("stripe", "zero-amount", steamid + " " + product, now()),
                    )
                    conn.commit()
                    return "zero amount ignored", 200
                # 0 means "no period supplied by Stripe". Never invent an expiry date.
                if product == "duo":
                    accrue_tenure(conn, steamid, True)
                    conn.execute(
                        """INSERT INTO subscriptions
                           (steamid64, stripe_customer_id, stripe_subscription_id, status, current_period_end, updated_at)
                           VALUES (?,?,?,'active',?,?)
                           ON CONFLICT(steamid64) DO UPDATE SET
                             stripe_customer_id=excluded.stripe_customer_id,
                             stripe_subscription_id=excluded.stripe_subscription_id,
                             status='active',
                             current_period_end=excluded.current_period_end,
                             updated_at=excluded.updated_at""",
                        (steamid, customer_id, subscription_id, period_end, now()),
                    )
                    conn.execute(
                        "UPDATE users SET membership='duo', membership_expires_at=? WHERE steamid64=?",
                        (period_end, steamid),
                    )
                    record_subscription(conn, subscription_id, steamid, "active", period_end)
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
            customer_id = str(data.get("customer", ""))
            target = ""
            if customer_id:
                row = conn.execute(
                    "SELECT steamid64 FROM subscriptions WHERE stripe_customer_id=?",
                    (customer_id,),
                ).fetchone()
                target = row["steamid64"] if row else ""
            if not target and sub_id:
                row = conn.execute(
                    "SELECT steamid64 FROM subscriptions WHERE stripe_subscription_id=?",
                    (sub_id,),
                ).fetchone()
                target = row["steamid64"] if row else ""
            if target:
                accrue_tenure(conn, target, status == "active")
                record_subscription(conn, sub_id, target, status, int(data.get("current_period_end", 0) or 0))
            period_end = int(data.get("current_period_end", 0) or 0)
            if sub_id:
                conn.execute(
                    "UPDATE subscriptions SET status=?, current_period_end=?, updated_at=? WHERE stripe_subscription_id=?",
                    (status, period_end, now(), sub_id),
                )
            if target:
                member = "duo" if status == "active" else "free"
                conn.execute(
                    "UPDATE users SET membership=?, membership_expires_at=? WHERE steamid64=?",
                    (member, period_end if status == "active" else 0, target),
                )
        elif etype == "charge.refunded":
            if customer_id:
                row = conn.execute(
                    "SELECT steamid64 FROM subscriptions WHERE stripe_customer_id=?",
                    (customer_id,),
                ).fetchone()
                if row:
                    amt, refunded = data.get("amount"), data.get("amount_refunded")
                    full = bool(data.get("refunded")) or (
                        isinstance(amt, int) and isinstance(refunded, int) and refunded >= amt
                    )
                    if full:
                        accrue_tenure(conn, row["steamid64"], False)
                        conn.execute(
                            "UPDATE users SET membership='free', membership_expires_at=0 WHERE steamid64=?",
                            (row["steamid64"],),
                        )
                        # Policy: a full refund ends membership; purchased cosmetics stay
                        # and are logged for the owner to review manually.
                        conn.execute(
                            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                            ("stripe", "refund-kept-cosmetics", row["steamid64"], now()),
                        )
                    else:
                        conn.execute(
                            "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?,?,?,?)",
                            ("stripe", "partial-refund", row["steamid64"], now()),
                        )
        conn.commit()
    return "ok", 200
