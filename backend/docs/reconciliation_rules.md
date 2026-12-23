# Phase 5 · Inventory reconciliation

A physical count records what the owner saw. Only confirmed business events move stock. All quantities use the product's existing unit and Decimal precision of up to three places. Sales use a total with at most two decimal places.

## Lifecycle

1. Record a nonnegative physical count with the owned active product and a timezone-aware timestamp no later than now. The service reads the product's confirmed movements through the observation instant, including reversals. An observation and pending review are saved together. No movement is created.
2. Review a list of existing event drafts. Optional free text is a note only. The service can save incomplete proposals, retrieve a review, replace its proposal list or cancel it. Cancellation releases draft reservations. Confirmed and cancelled reviews are closed.
3. Explicitly confirm the entire set of reviewed drafts. An exact physical match uses an empty list and creates no event. Other counts must be fully explained. A pending review cannot be partly posted.

## Signed quantities

- Discrepancy = observed quantity − recorded quantity at observation.
- Explained discrepancy = sum of signed proposed inventory movements.
- Unresolved discrepancy = discrepancy − explained discrepancy.

Shortages accept cash sales, credit sales, gifts and damage. Surpluses accept production. Opening stock, expenses, repayments, advances, order actions, reversals and linked order or event references require separate workflows. All complete explanations require the counted product, positive quantity and an occurrence time at or before the count. Both sales require a supplied amount. Gifts, damage and production reject amounts. Production costs are independent expenses.

A missing kind or quantity contributes nothing to the preview. Known quantities can preview the inventory impact of an incomplete sale. Proposed totals are estimated until confirmed. Even a zero remainder cannot confirm an incomplete sale. Reject duplicate draft IDs, opposite directions, overshoots and cross-business references. No prices are inferred.

## Consistency and recovery

All writers use the Phase 4 business lock. Confirmation locks the reconciliation and pending drafts in stable UUID order. It rechecks product ownership, eligibility, quantities, amounts and current inventory. The saved version counts nonzero movements for this product through the count time. A different count of movements invalidates a review even when net stock has returned to the original quantity. A later cash-only expense does not invalidate stock. This assumes append-only events and corrections by reversal. Historical counts with subsequent stock activity require a fresh review.

The existing ledger transaction posts each explanation with the reconciliation foreign key, normal draft uniqueness and its own deterministic internal key. All drafts move stock in the same direction. Exact resolution plus the per-post balance checks protect the batch. Review status, provenance, timestamp, request and events share one commit. Any failure rolls everything back. Nothing overwrites recorded inventory.

Confirmation keys are unique per business within the reconciliation operation. An identical retry uses the same review, key, explanation note and set of IDs. Order is ignored. The original response is reconstructed from saved snapshots and linked event IDs. Conflicting keys and repeated confirmations with a changed request return 409. Do not retry a changed request as though it were the original.

A saved proposal reserves its drafts against ordinary confirmation. PATCH can correct a pending draft. A changed snapshot requires an explicit proposal refresh before confirmation. If no proposals were previously saved, the confirmation list selects the current drafts directly. Draft selection by ID assumes the owner reviewed the latest fields. Revision tokens would strengthen protection against simultaneous client edits.

## Golden example

| Step | Recorded jars | Observed jars | Receivables change | Cash movement change |
| --- | ---: | ---: | ---: | ---: |
| Opening 10, production 30, cash sale 22 | 18 | — | — | — |
| Count 12 | 18 | 12 | 0 | 0 |
| Propose gift 3, credit sale 2 for INR 300, damage 1 | 18 | 12 | 0 | 0 |
| Confirm all three | 12 | 12 | +300 | 0 |
| Retry the same confirmation | 12 | 12 | 0 | 0 |

The original discrepancy stays −6. The explained amount is −6 and the unresolved amount is 0. The original cash sale remains intact. Available cash remains unknown without an opening balance.

## Persistence and migration

Revision `b714d9e36c52` follows `a25c3b718fd0`. Only reconciliations changes.

| Addition | Reason |
| --- | --- |
| status, default pending | Distinguish open, cancelled and confirmed reviews including zero-event matches |
| confirmed_at, timezone-aware | Durable time of explicit confirmation |
| confirmation_key | Business-scoped idempotency for the whole batch |
| review_context JSONB | Movement count, proposed field snapshots keyed by draft UUID, normalized confirmation request and confirming owner |
| Two check constraints | Limit lifecycle states and require timestamp and key exactly when confirmed |
| Unique business_id and confirmation_key pair | Prevent key reuse across reviews in a business |

The original observation provides business, product, count and timestamp. Expected stock is recovered exactly as count minus saved discrepancy. Remaining quantity is derived from immutable proposal snapshots. The existing business_events.reconciliation_id identifies posted events. Legacy records retain their data and default to pending with no review context. The service refuses to infer their historical confirmation state and requires a new count. Downgrading removes the new columns and constraints, losing review metadata. Existing observations, discrepancies, draft and event rows remain. Back up before any downgrade.

## Integration limits

See [API examples](api_contract.md#phase-5-reconciliation). Only the two agreed POST routes are wired. Production authentication is still absent. ReconciliationService.get_review, propose and cancel are internal operations pending HTTP contract approval. No extraction, automatic adjustments or order decisions are included. Creation is not idempotent. Save the returned review ID. Existing per-column quantity limits also apply to the snapshot and signed gap.
