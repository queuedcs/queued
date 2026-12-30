# Queued payment, refund and dispute policy

All membership and cosmetic state changes come only from signature-verified,
livemode Stripe webhooks. No manual "mark paid" path exists. This document
records the intentionally kept refund/dispute rules (audit finding #8) and the
chargeback / out-of-order safety rules (findings #12 and #13).

## Refunds (#8, #12)

- **Full cosmetic refund keeps the delivered item.** A refunded cosmetic stays
  owned and equipped; subscriptions are never touched. Logged as
  `refund-kept-cosmetics` for owner review. This is deliberate policy: delivered
  digital goods are not clawed back automatically.
- **Partial refunds never revoke Plus.** A partial `charge.refunded` is logged as
  `partial-refund` and the membership stays active. If the refund is linked to an
  existing subscription, the hold is recorded as already reviewed and never blocks
  later renewals.
- **Full Plus refund linked to a subscription revokes only that subscription**
  (`subscription-refund`) and recomputes membership from remaining active
  subscriptions. Other active subscriptions are left untouched.
- **Unlinked or ambiguous full refunds never blanket-revoke.** They are logged as
  `refund-review` and create an open payment hold keyed by the charge / payment
  intent / invoice and payer metadata.
- **Refund-before-checkout is blocked.** If a refund (full or partial, or a
  dispute) arrives before the matching checkout / invoice / payment-intent
  fulfillment, the persisted hold matches the later event (shared Stripe object ID,
  or same verified payer + product inside a 30-day window), blocks the grant,
  records `refund-review`, and keeps the hold active. No membership or cosmetic is
  granted until the owner reviews it.

## Chargebacks / disputes (#13)

Handled events: `charge.dispute.created`, `charge.dispute.funds_withdrawn`,
`charge.dispute.updated`, `charge.dispute.closed`, `charge.dispute.funds_reinstated`.

- **On opened / funds-withdrawn disputes**, the linked active subscription is
  revoked (`inactive`), membership is recomputed immediately, and an owner review
  alert is logged as `stripe-dispute-review` (shows in the Owner Console review
  queue and as money activity).
- If the payment cannot yet be tied to an active subscription, the dispute still
  creates an owner alert and an open hold so a later fulfillment for the same
  payment is blocked instead of granted.
- A dispute on a cosmetic purchase keeps the delivered item per the refund policy
  and raises a review alert. Payment refs recorded at fulfillment recover the product
  when Stripe's dispute lacks metadata, so a cosmetic dispute also leaves any active
  Plus untouched; unknown-payment disputes alert and hold without guessing a
  subscription to revoke.
- **Revoked subscriptions cannot be revived by stale events.** Late
  `invoice.paid`, `checkout.session.completed`, and `customer.subscription.updated`
  active events for an `inactive`/`canceled` subscription are ignored
  (`inactive-subscription-ignored`).
- **Merchant-favorable resolutions** (`charge.dispute.closed` with `won`, warning
  closed, or `charge.dispute.funds_reinstated`) close the hold, log
  `stripe-dispute-review`, and never auto-restore Plus. The owner restores service
  after review if appropriate.

## Stripe endpoint requirements

The webhook endpoint must be subscribed to the events listed in `DEPLOY.md`,
including the five `charge.dispute.*` events above. Holds and refs live in the
additive `stripe_payment_holds` and `stripe_payment_refs` tables created by
`db.SCHEMA` on startup; existing databases are migrated additively.
