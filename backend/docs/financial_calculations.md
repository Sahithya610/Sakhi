# Phase 9B · Internal sale calculation

Use `app.services.financial.calculate_sale(payload) -> SaleCalculation` for one proposed sale in a single product unit. The function accepts a mapping or a validated SaleInput. Pass a mapping at an untrusted boundary to receive structured invalid_values results. Direct construction of SaleInput uses normal Pydantic validation and can raise ValidationError. There is no HTTP route, session, provider or database dependency in the calculation.

## Example

```python
from app.services.financial import calculate_sale

result = calculate_sale({"quantity": "12", "unit_price": "130", "payment": "cash"})
review = result.model_dump(mode="json")
```

```json
{
  "status": "ready_for_review",
  "supplied": {
    "quantity": "12", "unit_price": "130.00", "stated_total": null,
    "payment": "cash", "paid": null, "outstanding": null
  },
  "supplied_fields": ["quantity", "unit_price", "payment"],
  "exact_product": "1560",
  "derived_total": "1560.00",
  "rounded": false,
  "proposed_total": "1560.00",
  "total_source": "quantity_times_unit_price",
  "missing_fields": [],
  "contradictions": [],
  "invalid_fields": [],
  "unsupported_partial": false
}
```

A credit sale can instead supply `{"quantity":2,"stated_total":"300.00","payment":"credit","paid":0,"outstanding":300}`. The proposed total is "300.00", total_source is stated and derived_total is null.

## Values and rounding

- Supply Decimal, integer or decimal string values. Floats, booleans, non-finite numbers, excess fractional places and extra fields are invalid. Quantity uses the ledger's positive NUMERIC(18,3) range. Unit price, stated total, paid and outstanding use nonnegative NUMERIC(18,2). Zero money is allowed. Quantities cannot be zero.
- supplied holds validated facts. supplied_fields distinguishes omitted keys from explicit nulls. payment may be cash, credit, partial, unknown or unset. No payment classification is inferred from the numbers. Missing paid and outstanding amounts are never filled in.
- A stated_total suffices without a price. If both operands exist, the shared order calculation multiplies at precision 64 and rounds once to ₹0.01 using ROUND_HALF_UP. For 0.5 × ₹2.01 the exact_product is 1.005, derived_total is "1.01" and rounded is true. Display the exact product and paise proposal for review. An exact product below half a paisa may round to zero. Never round invalid input into range.
- Compare an explicit total to the paise result. Matching totals retain stated provenance. For 22 × ₹130 and stated_total ₹2,800 the supplied total remains ₹2,800, the derived total is ₹2,860 and proposed_total is null. A disagreement may reflect a discount or an error. Ask the founder. No discount policy is assumed.
- Cash requires any explicit paid amount to equal the total and outstanding to be zero. Full credit reverses these conditions. Neither component can exceed the total. When both are supplied they must sum to the total. Paid and outstanding alone never establish a sale price.

## Phase 9C decision table

The [internal extraction adapter](extraction_adapter.md) now applies this policy at intake and rechecks edited sales at posting. A blocked sale can have an incomplete pending review without an executable amount.

Use status in the following priority order. Only ready_for_review includes a proposed_total. Test presence with `is not None` so a valid zero survives.

| Status | Action |
| --- | --- |
| invalid_values | Inspect invalid_fields. Independently valid inputs are retained where possible. Ask for corrected data. An overflowing derived total also blocks review. |
| contradictory_information | Show the conflicting facts and contradictions. Resolve before drafting. A conflicting payment claim can also set unsupported_partial. |
| unsupported_payment | Partial payment was stated or indicated by the amounts. Keep it unresolved. Never split into two sales, book a repayment or create an advance. |
| missing_information | Ask for missing_fields. A missing unit_price can also be resolved by providing a stated_total. Quantity and explicit payment classification remain necessary. |
| ready_for_review | Show the facts, source and rounding to the founder. The amount is a proposal awaiting confirmation. |

Phase 9C should pass only the six sale facts from extraction. Keep original evidence and the calculation result in the review context. Resolve trusted ownership, product UUID, unit, occurrence date and timezone separately. For a ready cash or credit result, map payment to cash_sale or credit_sale and proposed_total to DraftFields.amount. Include quantity and the other validated event fields. Use estimated provenance for extracted and calculated values, recording the operands and rounding in evidence. Do not add calculator-only keys to DraftFields or submit partially settled sales as standard events.

Use the existing [ExtractionResult workflow](integration_handover.md) for pending drafts. Recalculate after corrections to the inputs. Require explicit founder confirmation through the existing owner-scoped, idempotent confirmation path. A review-ready result does not establish inventory availability or authorize posting. Linked order settlements, multiple products, discounts, taxes and currency conversions are outside this service.
