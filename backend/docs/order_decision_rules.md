# Sakhi order decisions · Phase 6

The owner asks “Can I say yes to this order?” A check saves a pending order and an explanation. It does not reserve inventory, transfer money or issue a sales invoice. Only an explicitly accepted order commits resources. The calculator uses Decimal and receives a clock from the calling service.

## Opening cash

Use PUT /businesses/me/opening-cash once with the owner's explicit confirmation. Its effective point is ledger inception, immediately before the earliest recorded movement, including later backdated entries. The confirmation timestamp records when the owner supplied that baseline. Do not enter today's wallet balance if historical movements are already recorded. Reconstruct the opening amount first or leave it unknown.

- No baseline means available_cash is unknown. Confirmed zero is a valid baseline.
- Net cash movement sums confirmed ledger effects and inverse reversals. Available cash equals opening cash plus net cash movement. An expense may make it negative. Receivables are never included.
- The business lock prevents concurrent initialization. A second submission returns 409. Corrections to a confirmed baseline require a future audited workflow.

## Inputs and confidence

PUT /cost-profile versions a product's batch quantity, batch material cost and optional units per day. Repeated identical input reuses the latest row. A changed profile creates a new row. Its created_at is the version timestamp. Latest timestamp then UUID selects the current profile. A missing profile means unknown material cost. A profile requires a measured or estimated batch cost, including zero if genuinely free. Capacity alone cannot currently be stored without batch data. Null daily_capacity means unknown regardless of its estimate flag.

Set cost_estimated and capacity_estimated explicitly for uncertain inputs. New API values default to owner-reported known figures. Legacy profiles default to estimated because no confidence history exists. The calculated cost remains a projection even with known inputs. Estimates, pending stock discrepancies and incomplete scheduling prevent an unconditional yes when relevant.

Every check stores the original terms, profile version and values, recorded balances, outstanding commitments, relevant uncertainty flags, prior advances, calculation time, decision and alternatives in orders.feasibility_snapshot. The snapshot remains historical after subsequent profile edits or payments. Internal reassessment excludes the same order from existing commitments and counts its unreversed advances.

## Quantity, funding and timing

All quantities use the active product's unit. All currency examples use INR. A paisa is 0.01 INR.

1. Outstanding demand is the full quantity of each accepted order. Pending, cancelled and fulfilled orders reserve nothing. Reserve stock against accepted demand first. Uncommitted stock equals max(0, recorded inventory − accepted demand).
2. Additional production equals max(0, requested quantity − uncommitted stock). Existing production backlog equals max(0, accepted demand − recorded inventory).
3. For each of these quantities multiply by batch material cost, divide by batch quantity, then round upwards to the next paisa. Zero production costs zero even without a profile. This assumes proportionally divisible batches. No labour, transport, overhead, waste, fixed setup cost or whole-batch minimum is included.
4. Reserve the estimated material funding for existing backlog before quoting the new order. Shortfall equals max(0, new material estimate + backlog reserve − available cash). The reserve is a planning figure, not a posted expense. If funding inputs are missing, show unknown. No material requirement needs no new funding when opening cash is unknown.
5. Projected revenue equals quantity × unit selling price rounded half up to paisa. This sets the receipt ceiling. It is neither an immediate cash inflow nor a profit calculation.
6. Subtract today's date from the delivery date in the order's saved timezone, floored at zero. Legacy orders use Asia/Kolkata. Exclude today and include delivery day, including weekends. Same-day orders require stock on hand. Expired deadlines are infeasible and new checks reject them with 422. Date-only deadlines run through the last local microsecond. Exact deadlines retain their instant. See [time and decimals](time_and_decimals.md).
7. Reserve stock for accepted demand and check cumulative production against each deadline in earliest-deadline order. A new order must fit by its own deadline and leave enough capacity to meet later commitments. Overdue and unrelated product commitments require review. The single-product MVP cannot guarantee shared resources across products.

## How to read decisions

| API status | Interpretation | Acceptance |
| --- | --- | --- |
| feasible | Recorded inputs support the request | Explicit acceptance |
| conditional | Funding gap, capacity uncertainty, estimates or another condition remains | Requires acknowledge_conditions=true |
| infeasible | Expired deadline or insufficient recorded capacity | Blocked |
| unknown | Insufficient information such as no production cost or capacity data together, or other-product commitments | Blocked |

The last two values preserve the Phase 3 names for not_feasible and insufficient_information. A known capacity conflict takes priority over uncertainty. Confirmation of conditions cannot override an infeasible decision. When capacity is unknown, accepting a conditional order records a commitment without certifying a schedule.

## Alternatives

- Show additional funding required and cap the suggested advance at projected revenue less unreversed advances. Only an actual confirmed receipt increases cash.
- When credit is outstanding, collection is a possibility, never an assumed receipt.
- maximum_affordable_quantity is the largest supported part of this request, bounded by requested quantity, available stock, free production capacity and budget. Round down to 0.001 product units. When cash or capacity for additional units is unknown, use only supported stock. Suppress the quantity for unreliable inventory or blocked existing schedules.
- minimum_production_days is the ceiling of combined backlog and additional production divided by daily capacity. A longer deadline does not cure an already missed commitment. Recheck before offering any alternative.

## Phase 7B read-only reassessment

GET /api/v1/orders/{id}/decision uses the same live inputs as acceptance. It does not create a candidate or replace the saved snapshot. For pending orders it excludes all pending demand. For accepted orders it excludes this order from existing demand and assesses its quantity exactly once. Other accepted orders still consume resources. Unreversed advances already contribute to ledger cash. The advance total limits the unpaid value and never adds cash again. A changed pending decision still requires a new reviewed check before acceptance. Closed orders return 409. See the [handover](integration_handover.md).

## Transactions and limits

All changes use the trusted owner and business lock shared with ledger and reconciliation writers. Acceptance locks the pending order, checks retries and recalculates the snapshot. A material difference, including a new accepted commitment, changed cash or profile revision, returns 409 stale_order. Run a fresh check and review the new ID. The comparison excludes the calculation timestamp but includes available production days. Pending records remain uncommitted proposals until a later cleanup policy is agreed.

Acceptance posts a system draft and order_acceptance through the normal ledger path. It has zero stock, cash and receivable effects. Order status and event commit together. No availability field is incremented or decremented. Accepted orders remain fully outstanding until a future fulfillment workflow exists.

Advance receipt requires an accepted order, positive amount, actual receipt timestamp and stable key. The business and order locks serialize receipts. Net receipts exclude reversed advances. Reject a receipt above unpaid value or an order with existing linked sales. An identical retry returns the original event even if later reversed. A new receipt after reversal requires a new key. Use the normal authorized event reversal action for a mistaken advance.

Generic drafts cannot confirm advances, acceptance, order-linked sales or other order-linked settlements. Direct reversal of acceptance is disabled. Cancellation, partial fulfillment, final payment allocation, refunds and recognition of order sales are deferred. Never record an order settlement as an unrelated cash sale. The application cannot detect a transaction deliberately entered without its true order reference.

## Golden scenario

At 12 reconciled jars, 40 requested at INR 130 each, 15 days, 30 jars per INR 1810 batch, INR 1490 cash, INR 300 outstanding credit and unknown capacity:

| Output | Expected |
| --- | --- |
| Additional production | 28 jars |
| Material estimate | INR 1689.34 |
| Funding shortfall | INR 199.34 |
| Projected revenue | INR 5200.00 |
| Decision | conditional, funding and capacity unresolved |

After acknowledging conditions and accepting, an actual INR 200 advance raises cash to INR 1690. Reassessment of that same order leaves zero funding shortfall, unchanged receivables and unknown capacity. The original decision remains unchanged. Confirming 3 jars per day would cover 28 jars in 15 days if all other assumptions hold.

## Migration and Person D review

Revision c83f62ab10d4 follows b714d9e36c52. It adds nullable businesses.opening_cash NUMERIC(18,2), opening_cash_confirmed_at and opening_cash_confirmed_by with a user foreign key, a nonnegative check and an all-or-none confirmation check. Existing businesses retain nulls. Two boolean cost_profiles flags preserve estimated inputs. Existing orders, JSONB snapshots and business event references already support pending decisions, acceptance and receipts. No order table change is needed. Downgrade removes the new baseline and confidence data. Back up first.

Person D should verify INR rounding, fractional product units, calendar-day capacity, outstanding order priority, zero-price orders, display of uncertainty, funding reservations, negative cash policy and the conditional acceptance prompt. Agree on whole batches, working days, settlement allocation and closure of commitments before expanding the workflow. See [HTTP examples](api_contract.md#phase-6-order-decisions).
