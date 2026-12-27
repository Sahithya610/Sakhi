# Sakhi ledger rules · Phase 4

## Scope and trust

LedgerService takes a fresh synchronous SQLAlchemy session and a trusted, persisted owner UUID. Each public operation owns its transaction. Never construct the owner from a request body, path or identity header. The default trusted_owner dependency supplies no identity. Public business operations remain unavailable until verified authentication exists. Tests override the dependency and isolate sessions in sakhi_test.

Creating a business locks its user row and rejects any existing business. Other operations look up the owner's business and reject zero or multiple matches. Product registration locks that business and respects the existing unique active-product index. The ledger reports stock for the active product and business-wide financial totals. A summary requires an active product.

## Event effects

Use exact Decimal quantities in the product unit and total amounts in the business currency. Direction comes from the event type. Unknown required amounts never default to zero.

| Type | Inventory | Net cash | Receivables |
| --- | --- | --- | --- |
| opening_stock | +quantity | 0 | 0 |
| production | +quantity | 0 | 0 |
| cash_sale | −quantity | +amount | 0 |
| credit_sale | −quantity | 0 | +amount |
| gift | −quantity | 0 | 0 |
| damage | −quantity | 0 | 0 |
| expense | 0 | −amount | 0 |
| credit_repayment | 0 | +amount | −amount |
| advance | 0 | +amount | 0 |
| order_acceptance | 0 | 0 | 0 |
| reversal | invert original | invert original | invert original |

Production materials require separate expense events. Advance cash is not completed sale revenue. Repayment settles receivables without another sale. Phase 6 caps actual advances at unpaid order value and blocks order-linked settlement pending an allocation workflow. There is no revenue calculation here.

## Activity precision

Keep unknown historical times unset until review. A confirmed calendar day retains its date and captured zone in draft provenance. The indexed event instant for that date is an upper bound only. Read the [time contract](time_and_decimals.md) before using it for ordering. Immediate acceptance, advance and reversal requests may omit occurred_at to record server time.

## From input to confirmation

1. Store an utterance. No extraction runs and the initial draft list is empty.
2. The internal save_drafts service accepts a validated ExtractionResult. It checks the utterance and references against the owner's business. Multiple independent pending drafts may share one utterance. Original extraction, evidence and confidence remain in provenance.
3. Missing fields are recomputed from the event type. PATCH changes only supplied fields. Explicit null clears a value. Corrections are retained and user-supplied values receive confirmed field state. Original ambiguity, contradiction and duplicate hints remain visible for review. The draft itself stays pending.
4. A pending draft can be rejected internally. Explicit confirmation supplies the full reviewed event and a stable key. The snapshot must match the stored fields after validation. Resolve mismatches by reviewing and patching. Confirmation acknowledges outstanding advisory hints. No automatic confirmation occurs.
5. The service locks the business row before checking the key and locking the pending draft. It verifies business-scoped references, active product and projected balances. It inserts one event, records the confirming identity and closes the draft in the same transaction. Any exception rolls back the transaction, including system drafts and event inserts.

## Retry and concurrency policy

All service writers use the same business row lock under PostgreSQL READ COMMITTED. A waiting writer reads the latest committed events after acquiring that lock. A matching key, operation, target and normalized event snapshot return the existing event. Reuse with a different request returns 409. Different keys cannot confirm the same draft or reverse the same original twice. Database uniqueness backs these checks. All external writers must use this lock protocol. The ledger recomputes totals from business_events on demand with no cached balance table.

The public reversal action requires original event ID, occurrence time and idempotency key. It persists a separate system draft with owner authorization and a linked inverse event. The original remains unchanged. Duplicate reversals, reversals of reversals and inverses that violate stock or credit constraints are rejected. A corrected transaction needs a separate reviewed replacement draft. No ordinary edit or delete operation mutates a confirmed event.

## Balances and assumptions to agree

- Inventory and receivables start at zero recorded units. They represent recorded movements, not independently verified physical counts or customer balances. Pending or rejected drafts and stock observations contribute nothing.
- Opening 10 plus production 30 minus 22 sold leaves 18. Observing 12 leaves the recorded 18 unchanged. Confirming gift 3, credit sale 2 and damage 1 then leaves 12.
- Reject a negative resulting stock quantity for the affected product or negative total receivables. Repayment limits are business-wide. Customer-level and invoice-level allocation are deferred. Backdated entries are checked against current totals, without replaying historical minimums.
- Available cash remains unknown until the owner confirms the balance at ledger inception. Then add all confirmed net cash movement, including backdated entries, to that baseline. Negative balances remain visible. Receivables stay separate.
- Opening cash is a one-time business setting with confirmation timestamp and owner provenance. It is never a sale. Acceptance posts zero movement. Only actual advances on accepted orders increase cash. Their reversals undo the receipt and restore the unpaid amount. Acceptance reversal, generic advance drafts and linked settlement are blocked.
- A unique businesses.owner_id constraint could harden the one-business policy after existing duplicates are resolved. Current enforcement is in the service. No migration is required for Phase 4.
- Agree on historical backdating, confirmation of unresolved warnings, duplicate detection beyond request keys, zero-value events, repeated opening entries and allocation rules before production use. Phase 5 adds [atomic reconciliation](reconciliation_rules.md). Phase 6 adds [order decisions](order_decision_rules.md). GenAI extraction, record views and authentication are deferred.

## Test isolation

The standard PostgreSQL fixture uses a random uncommitted schema and savepoints. Concurrency tests need independent committed transactions. They create a separate random ledger_test_ schema only after checking the configured and connected database is sakhi_test. They migrate that schema, run competing writers with scoped search paths, then remove only that generated schema. An interrupted run may leave the temporary schema behind. No database is dropped or truncated.
