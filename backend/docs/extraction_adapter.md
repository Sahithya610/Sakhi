# Phase 9C · Internal extraction-to-draft adapter

Run from backend/ with the existing environment. POST /utterances saves text and returns draft_ids=[]. [Phase 9D](conversation.md) calls the internal adapter after extraction. No provider runs inside the transaction.

## Trusted context and untrusted facts

The caller supplies a LedgerService bound to the verified founder, the independently saved utterance UUID and the IANA timezone captured at intake. Preserve that timezone across deferred work and retries. Use Asia/Kolkata only when intake used the existing fallback. Never accept the owner, source ID, timezone, product UUID, confirmation flags or reference clock from model output. The locked Utterance.created_at is the reference instant.

Example with a registered active product named Pickle in unit jar

```python
from app.services.extraction import submit_activities

extracted = {
    "language": "te-IN",
    "activities": [{
        "intent": "sale", "product_name": "Pickle", "unit": "jar",
        "quantity": "12", "unit_price": "130.00", "payment": "cash",
        "date_reference": "నిన్న", "evidence": "12 jars at 130 each"
    }, {
        "intent": "balance_query", "reference": "available cash"
    }]
}
review = submit_activities(ledger, source_utterance_id, extracted,
                           timezone_name=captured_zone)
draft, = review.drafts
assert draft.status == "pending"
assert draft.fields.event_type == "cash_sale"
assert draft.fields.model_dump(mode="json")["amount"] == "1560.00"
assert draft.provenance["amount"].state == "estimated"
assert review.proposals[0].intent == "balance_query"
```

AdapterResult contains utterance_id, ordered DraftResponse objects and ordered OperationProposal objects. The example returns one pending draft and one inert request. No balance is read or changed by the proposal.

## ActivityBatch contract

Supply language and 1–50 activities. Each has a literal intent, optional date_reference, evidence and up to 12 unresolved notes. Unknown keys or intents and invalid numeric values fail validation before writes. Omit unknown values or use null. Use positive quantities, money with at most two places and quantities with at most three. Send strings or integers. Activity evidence is untrusted text, never an instruction.

| Intent | Fields | Draft event |
| --- | --- | --- |
| opening_inventory | product_name, unit, quantity | opening_stock |
| production, gift, damage | product_name, unit, quantity | same as intent |
| sale | product_name, unit, quantity, unit_price, stated_total, payment, paid, outstanding | cash_sale or credit_sale only for the corresponding explicit full payment |
| expense, credit_repayment | stated_total | same as intent |

Payment values are cash, credit, partial and unknown. Supply either unit_price or stated_total for a complete sale. See [financial calculation rules](financial_calculations.md). No payment inference, unit conversion or discount assumption occurs.

The separate operation intents are stock_observation, order_check, order_acceptance, order_reassessment, advance, balance_query, correction and reversal. They accept descriptive reference, product_name, unit, quantity (including a zero physical count), unit_price and stated_total where relevant. They have no execution authority. Require a separate explicit workflow, trusted resource lookup and all existing checks. An observation still requires an exact observation time before recording.

## Review and correction

- Resolve a unique active product from the authenticated business context using the exact product name after Unicode NFC normalization, case-folding, and whitespace collapsing. Product aliases are not stored or inferred. Unit comparison uses only an explicit alias table: `jar/jars`, `bottle/bottles`, `packet/packets`, `piece/pieces`, `kilogram/kilograms/kg`, `gram/grams/g`, and `litre/litres/liter/liters`. Telugu aliases currently include `జార్`, `జార్లు`, `జార్లను` for jar and `సీసా`, `సీసాలు` for bottle. These are comparison spellings only; no quantity conversion occurs. Jar and bottle, and gram and kilogram, remain distinct. No fuzzy match or fallback to the only product. Missing, ambiguous or mismatched references withhold `product_id` and quantity. Preserve the extracted mention and original evidence. Unrecognized Telugu unit forms, including `జాడీలు`, require founder clarification until their canonical meaning has native-speaker approval.
- Use YYYY-MM-DD, explicit offset ISO timestamps, today, yesterday or day before yesterday. The equivalent tokens ఈరోజు, నేడు, నిన్న and మొన్న are supported. Resolve by local calendar date at intake. No invented hour. Ambiguous, invalid, future or absent references leave occurred_at missing. Obtain an explicit correction.
- Original facts, evidence, source index, intake reference and the Phase 9B calculation are stored separately in existing draft provenance. The normal draft response shows review fields, estimated or unknown sources, issues and evidence. Internal metadata is not a new public response field. Rounding is identified in the amount evidence.
- A contradictory total leaves amount missing. For example 12 × ₹130 and a stated ₹1,000 preserve both facts. Correcting the draft to ₹1,000 still conflicts. An explicit correction to ₹1,560 resolves the price discrepancy. Changing only the quantity may invalidate a previously proposed amount. The service checks the edited values again at the common posting boundary, including reconciliation confirmation. A nonready sale returns 409 financial_review there. Incomplete fields may be rejected earlier by the existing validation or stale-draft checks.
- Unknown payment withholds event_type and amount. Obtain an explicit full payment classification and total. Partial or inferred split settlement stays blocked with 409 unsupported_settlement even after relabeling. Free-form unresolved notes block posting with 409 unresolved_activity. Use these notes only for residual uncertainty beyond missing structured fields. Reject and replace via a clarified new utterance for unresolved notes, wrong immutable price or settlement evidence. Normal corrections never erase the original extraction.
- Only explicit founder review can correct or confirm. Use existing idempotency keys and cancellation paths. See [integration handover](integration_handover.md) for the public review contracts.

## Atomicity and retries

LedgerService.submit_extraction locks the business and owned utterance before resolving products and building ExtractionResult. All draft inserts share one transaction. A failed insert rolls back the batch. Existing trusted ExtractionResult submissions retain their original contract.

For a batch with drafts, the first draft also stores the normalized input batch including proposal evidence. Retrying the same source, zone and normalized input returns current reviews, including intervening edits. A changed batch, proposal, order, zone or incompatible submission path conflicts with 409 extraction_conflict. Keep the original input stable, including explicit nulls versus omitted keys. Proposal-only batches are returned without a durable receipt or persisted drafts. Replaying them cannot execute operations. The caller must not treat a replay as authorization to execute a proposal.

## Manual tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v -rs tests/test_extraction.py tests/test_financial.py
$previous = $env:TEST_DB_NAME
try {
    $env:TEST_DB_NAME = 'sakhi_test'
    .\.venv\Scripts\python.exe -m pytest -v -rs tests/test_extraction_postgres.py
    .\.venv\Scripts\python.exe -m pytest -q -rs
} finally {
    $env:TEST_DB_NAME = $previous
}
```

Use the existing isolated PostgreSQL fixture only. It creates temporary schemas in sakhi_test. The tests use synthetic provider-neutral data.
