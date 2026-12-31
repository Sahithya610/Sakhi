# Sakhi Phase 7B · integration guide

For Persons B, C and D. All examples use illustrative identifiers and values. The ledger is implemented behind a trusted server identity boundary. Local OTP authentication is implemented. Live messaging remains disabled. See [ledger rules](ledger_rules.md).

## Phase 7B integration

See [the Phase 7B handover](integration_handover.md) for complete wire examples, Person B's internal extraction interface, cancellation rules and read-only order reassessment. These routes use the same verified session, trusted Origin and CSRF requirements as Phase 7A.

Send one optional `X-Timezone` IANA name. See [time and decimals](time_and_decimals.md) for accepted date fields, response metadata and canonical decimal strings. Earlier examples with padded quantities illustrate equivalent input values.

## Speech transcription

POST /api/v1/speech/stt requires the session cookie, allowed Origin and CSRF header. Use multipart/form-data with one file and optional language_code (unknown by default, te-IN or en-IN). No extra fields. Maximum 5 MiB and 30 seconds. Use a short mono 16 kHz recording where possible. HTTP 200 application/json with Cache-Control no-store, for example

```json
{"transcript":"నేను 12 jars అమ్మాను.","language_code":"te-IN","language_probability":0.93}
```

Probability concerns language detection only and may be null. Unsupported or undetected languages return 422. The response does not create an utterance or draft. See [multipart examples, format checks and errors](speech_integration.md).

## Speech synthesis

Approved REST streaming defaults are bulbul:v4-flash, aarti_hi_customer, pace 1.05, loudness 1.0, pitch 0.0, 24000 Hz and MP3.

POST /api/v1/speech/tts accepts exactly `{"text":"మీ దగ్గర 12 jars ఉన్నాయి.","language_code":"te-IN"}` or another short utterance with te-IN or en-IN. Include credentials, trusted Origin and the session CSRF header. The default text limit is 1,000 characters. HTTP 200 carries a binary audio/mpeg stream with Cache-Control no-store. Structured failures before playback use 401, 403, 422, 429, 502, 503 or 504. See [speech integration](speech_integration.md) for Retry-After, privacy and fallback.

## HTTP surface

Use the configured prefix (default `/api/v1`) for every row. Root `GET /` returns name and version. Both `GET /health` and the prefixed health route return 200 with `{"status":"ok"}`. See `/docs` and `/openapi.json` for schema details. IDs are UUIDs.

Without a verified session, valid business requests return 401. Success responses for deferred routes remain provisional. Invalid request models and path IDs return 422 first.

| Method and path | JSON request | Success |
| --- | --- | --- |
| GET /health | none | 200 Health |
| POST /auth/register | PasswordRegister · username, password (opt-in local demo) | 201 AuthIdentity and HttpOnly cookie, phone fields null |
| POST /auth/login | PasswordLogin · username, password (opt-in local demo) | 200 AuthIdentity and HttpOnly cookie, phone fields null |
| POST /auth/request-otp | OtpRequest · phone_number | 200 ChallengeResponse |
| POST /auth/verify-otp | OtpVerify · challenge_id, otp | 200 AuthIdentity and HttpOnly cookie |
| GET /auth/me | Session cookie | 200 AuthIdentity |
| POST /auth/logout | Session cookie, CSRF header | 204 empty |
| POST /businesses | BusinessCreate · name | 201 BusinessResponse |
| GET /businesses/me | none | 200 BusinessResponse |
| PUT /businesses/me/opening-cash | OpeningCashConfirm · opening_cash | 200 BusinessResponse |
| POST /products | ProductCreate · name, unit | 201 ProductResponse |
| GET /products | none | 200 array of ProductResponse, possibly empty |
| POST /utterances | UtteranceCreate · original_text, optional language | 201 UtteranceResponse including draft_ids |
| POST /utterances/{id}/understand | {} or pending_draft_id | 200 [Understanding](conversation.md) with reviews and action proposals |
| GET /drafts/{id} | none | 200 DraftResponse |
| PATCH /drafts/{id} | DraftUpdate · changed fields only | 200 DraftResponse |
| POST /drafts/{id}/confirm | DraftConfirm · idempotency_key, fields | 201 EventResponse |
| POST /drafts/{id}/cancel | none | 200 DraftResponse, status rejected |
| GET /events | none | 200 array of EventResponse |
| POST /events/{id}/reverse | ReversalCreate · idempotency_key, optional occurred_at | 201 EventResponse |
| GET /summary | none | 200 BusinessSummary |
| POST /reconciliations | ReconciliationCreate · observation, optional explanation, draft_ids and idempotency_key | 201 ReconciliationResponse |
| GET /reconciliations/{id} | none | 200 ReconciliationResponse |
| PUT /reconciliations/{id}/explanations | ReconciliationExplanations · draft_ids | 200 ReconciliationResponse |
| POST /reconciliations/{id}/cancel | none | 200 ReconciliationResponse, status cancelled |
| POST /reconciliations/{id}/confirm | ReconciliationConfirm · idempotency_key, draft_ids, optional explanation | 200 ReconciliationResponse |
| PUT /cost-profile | CostProfilePut · product_id, batch_quantity, batch_material_cost, optional daily_capacity | 200 CostProfileResponse |
| POST /orders/check | OrderCheck · product_id, quantity, unit_selling_price, deadline | 200 OrderFeasibility |
| GET /orders/{id}/decision | none | 200 OrderFeasibility for the same order |
| POST /orders/{id}/accept | OrderAccept · idempotency_key, optional occurred_at, optional acknowledge_conditions | 200 OrderResponse |
| POST /orders/{id}/advance | AdvanceCreate · idempotency_key, optional occurred_at, amount | 201 EventResponse |
| GET /records | optional start_date, end_date, offset (0), limit (50, max 100) | 200 BusinessRecords with confirmed activity, current balances and paginated events |
| DELETE /users/me | required JSON {"confirmation":"DELETE MY ACCOUNT"} and session younger than five minutes | 204 empty, session cookie cleared |

## Phase 7A authentication

[Authentication guide and manual PowerShell demonstration](authentication.md). Registration and login share one flow. Local SMS and WhatsApp delivery is simulated. Actual verification, session creation, revocation and authorization use the database. Only the private local launcher activates the simulator. No real messages are sent.

POST /auth/request-otp from an allowed origin

```json
{"phone_number":"+919876543210"}
```

Example response

```json
{"challenge_id":"00000000-0000-4000-8000-000000000031","expires_at":"2026-12-23T10:05:00Z","resend_at":"2026-12-23T10:01:00Z","delivery":"simulated","sms_sent":true,"whatsapp_sent":true}
```

POST /auth/verify-otp from the same trusted frontend. Replace the placeholder with the six-digit string from the private simulator.

```json
{"challenge_id":"00000000-0000-4000-8000-000000000031","otp":"<six digits>"}
```

Example verification and GET /auth/me response

```json
{"user_id":"00000000-0000-4000-8000-000000000032","display_name":"Sakhi user","phone_number":"+919876543210","phone_verified_at":"2026-12-23T10:01:00Z","onboarding_required":true,"csrf_token":"<session-bound value>","expires_at":"2027-01-22T10:01:00Z"}
```

Use credentials: "include" on fetch calls. Keep the CSRF token in memory. Restore it through GET /auth/me. Include X-CSRF-Token and the configured Origin on protected writes, including POST /auth/logout. The browser sets Origin. Never send the session token in JSON or store it in localStorage. Logout returns 204 and expires the cookie. New users create a business, product and optional opening baseline. Returning users access /businesses/me.

A malformed request or channel selector returns 422. Invalid, expired or replayed codes return 400 invalid_otp. Missing or inactive sessions return 401. CSRF and origin failures return 403. Throttling returns 429. Disabled auth or failed delivery returns 503. The normal response never includes a code. Responses use Cache-Control: no-store.

## Phase 4 route availability

With a verified server identity, these operations use the database-backed ledger services.

- POST /businesses, GET /businesses/me and POST /products enforce owner scope and the active-product rule.
- POST /utterances stores original text and returns an empty draft_ids list. Request understanding separately. Only the backend supplies extraction facts.
- GET and PATCH /drafts/{id} load and correct stored drafts. POST /drafts/{id}/confirm requires a complete matching snapshot. A changed field needs PATCH first.
- GET /events lists confirmed entries ordered by occurrence time then UUID. POST /events/{id}/reverse creates an authorized system draft and compensating entry. Submit reversals only through this endpoint.
- GET /summary requires an active product. net_cash_movement is a confirmed signed decimal reading. available_cash stays unknown until the owner confirms the opening balance.

See [Phase 8 examples and privacy boundaries](business_records_and_privacy.md). Records use inclusive local calendar dates. Deletion requires a trusted Origin and CSRF. On 403 reauthentication_required, verify the same phone again and ask for a new confirmation.

A missing or foreign resource returns 404. Closed or stale drafts, key conflicts, insufficient_stock, excess_repayment and already_reversed return 409. Invalid input and direct draft reversal attempts return 422. Domain errors include a specific code in the body and X-Error-Code. The generic unknown-route 404 retains the legacy body.

## Person C · client integration

Use JSON and the configured allowed origin (development default http://localhost:5173). Never send user, owner or business identity to select an account. The server scopes queries to a trusted owner and checks referenced objects. Keep forms pending on 501. Only show success after the planned 2xx response. Never automatically confirm a draft.

- Send decimal strings or JSON integers. JSON floats, boolean amounts, excess precision, NaN and infinities are rejected. Money responses have two decimal places. Quantities omit trailing fractional zeros and have at most three places.
- Amounts are non-negative totals, except that order prices are per unit. Maximum 16 whole digits and two fractional digits. Quantities use up to 15 whole digits and three fractional digits. Transactions, batches, daily capacity and orders require positive quantities. Physical counts may be zero.
- Use ISO timestamps with T and an explicit offset or Z. Order checks and historical activity also accept YYYY-MM-DD. New deadlines must be in the future.
- Names, units and language labels allow 1–120 characters. Notes allow 1–1000 and original text 1–4000. Blank text is invalid. Telugu, English and mixed text are preserved. Extra JSON fields are rejected.
- PATCH omits unchanged fields and uses null to clear a field to unknown. Zero is a known number. An empty patch is invalid. Use a stable, whitespace-free idempotency key of 1–128 characters for each distinct action and reuse it for retries.
- Never supply lifecycle status, confidence, computed balances, discrepancies, feasibility or ownership in public write requests.

Example utterance request

```json
{"original_text":"నేడు 5 boxes అమ్మాను","language":"mixed"}
```

Example draft correction

```json
{"amount":"250.00","quantity":"5"}
```

Example confirmation request after explicit review

```json
{
  "idempotency_key":"sale-review-001",
  "fields":{
    "event_type":"cash_sale",
    "occurred_at":"2026-12-23T10:00:00+05:30",
    "product_id":"237de6cb-a4ba-4eb1-91fe-16d65cf3cc01",
    "quantity":"5",
    "amount":"250.00"
  }
}
```

## Person B · internal extraction boundary

Validate model output against `ExtractionResult` in app/schemas/events.py before use. This internal contract has no public write endpoint. Verify the utterance reference against the original request. One utterance can yield zero to 50 independent drafts. Split multiple events into separate drafts. Preserve the original text on the utterance.

```json
{
  "utterance_id":"5c6efbda-5caf-4458-a790-893e29ad02e2",
  "drafts":[{
    "fields":{"quantity":"5","amount":null},
    "missing_fields":["event_type","product_id","occurred_at","amount"],
    "ambiguities":["Cash or credit?"],
    "contradictions":[],
    "potential_duplicates":[],
    "provenance":{
      "quantity":{"state":"estimated","evidence":"5 boxes","confidence":0.94},
      "amount":{"state":"unknown"}
    }
  }]
}
```

Each extracted non-null field requires estimated provenance. Confidence is optional and ranges from 0 to 1. An unknown field has no value. Only a reviewed server response may label a field confirmed. A field confirmation differs from the draft status (pending, confirmed or rejected). DraftResponse includes corrections as a list of user patches. Store extraction content and review history in the existing payload and provenance JSONB fields, subject to team approval.

Treat all references, duplicate hints and missing-field claims as untrusted. Revalidate completeness independently. Confirmation checks ownership, the exact reviewed snapshot and idempotency, then writes at most one event per draft. Extraction alone must never change the ledger or balances.

Every confirmation requires event_type and occurred_at. Additional minimum fields mirror the database checks.

| Event | Required fields |
| --- | --- |
| production, opening_stock, gift, damage | product_id, quantity |
| cash_sale, credit_sale | product_id, quantity, amount |
| expense, credit_repayment, advance | amount |
| order_acceptance | order_id |
| reversal | reverses_id, exclusive to reversal |

related_event_id can identify a credit sale for repayment. Order-specific actions and direct reversal take their target from the URL. Services must validate linked event types and prevent duplicate reversals.

## Person D · proposed response semantics

Example authenticated ledger summary

```json
{
  "product_id":"237de6cb-a4ba-4eb1-91fe-16d65cf3cc01",
  "recorded_inventory":{"state":"confirmed","value":"5"},
  "available_cash":{"state":"unknown","value":null},
  "net_cash_movement":{"state":"confirmed","value":"0.00"},
  "outstanding_receivables":{"state":"confirmed","value":"0.00"}
}
```

A reading has state confirmed, estimated or unknown. Only unknown carries null. Show estimates explicitly. Recorded inventory represents ledger stock in product units. Available cash excludes unpaid receivables. Outstanding receivables represent unpaid credit sales. Never substitute zero for missing data.

Example physical count request

```json
{"observation":{"product_id":"237de6cb-a4ba-4eb1-91fe-16d65cf3cc01","quantity":"0","observed_at":"2026-12-23T11:00:00+05:30"}}
```

Reconciliation returns observed stock in observation.quantity, expected_stock at observation time, signed discrepancy (observed minus expected), proposed_explanations, signed unresolved_discrepancy, confirmation_status and resulting event_ids. Physical counts alone never move stock.

Example feasibility request

```json
{"product_id":"237de6cb-a4ba-4eb1-91fe-16d65cf3cc01","quantity":"12","unit_selling_price":"50.00","deadline":"2099-01-01T10:00:00+05:30"}
```

The decision includes order_id, requested_quantity, available_stock usable for this order, additional_production_required in product units, estimated_material_cost for that production, available_cash and cash_shortfall. The last five use readings. capacity_assessment is sufficient, insufficient or unknown. feasibility_status is feasible, conditional, infeasible or unknown. conditions and alternatives are lists of explanations. The Decimal calculator owns all arithmetic. GenAI must never decide balances or feasibility.

## Errors

Read error.status, error.message and error.code. The X-Error-Code response header carries the same code. For Phase 1 compatibility a 404 carries its code only in the header. Validation details identify the invalid location without returning submitted values.

```json
{"error":{"status":422,"code":"validation_error","message":"Invalid request","details":[{"location":["body","name"],"code":"missing","message":"Required field"}]}}
```

| HTTP | Code | Client behavior |
| --- | --- | --- |
| 400 | bad_request | Correct invalid request semantics |
| 401 | unauthorized | Authenticate when supported |
| 403 | forbidden | Stop unauthorized action |
| 404 | not_found | Check resource or route |
| 405 | method_not_allowed | Check Allow header |
| 409 | conflict | Refresh state and resolve duplicate or stale action |
| 422 | validation_error | Show details against form fields |
| 500 | internal_error | Report a service problem without sensitive input |
| 501 | not_implemented | Keep business action unavailable |

## Decisions still open

- Service policy allows one business per owner. Multiple existing businesses return 409 until the records are resolved.
- Review the Phase 7B reconciliation routes and optional count creation key with the frontend team.
- Every event requires a unique draft. Reversal, order acceptance, advances and reconciliation must use reviewed drafts or an agreed equivalent workflow. Reconciliation uses one confirmation key and derived per-event keys.
- A check creates a pending order. The most recent cost profile version supplies assumptions. Records paginate events by offset and limit.
- Confirm units, currency, zero-value transactions, repayment links, advance allocation, duplicate resolution, deletion policy and the extraction limits.

## Phase 5 reconciliation

Both routes require the existing trusted owner dependency. A missing session returns 401. The following illustrative requests and responses assume a verified owner and the Phase 5 migration. The existing fields are preserved. Creation accepts optional draft_ids. Responses add explained_discrepancy, draft_ids and confirmed_at. The confirmation_status enum now includes cancelled.

### Record a count

POST /api/v1/reconciliations returns 201. Omit draft_ids to count first. Supplying a list saves a proposed set of existing reviewed drafts. The optional explanation is a note with no ledger effect.

```json
{
  "observation": {
    "product_id":"00000000-0000-4000-8000-000000000001",
    "quantity":"12",
    "observed_at":"2026-12-23T11:00:00+05:30"
  }
}
```

Example pending response

```json
{
  "id":"00000000-0000-4000-8000-000000000002",
  "created_at":"2026-12-23T05:31:00Z",
  "observation":{
    "id":"00000000-0000-4000-8000-000000000003",
    "business_id":"00000000-0000-4000-8000-000000000004",
    "product_id":"00000000-0000-4000-8000-000000000001",
    "quantity":"12",
    "observed_at":"2026-12-23T05:30:00Z",
    "created_at":"2026-12-23T05:31:00Z"
  },
  "expected_stock":{"state":"confirmed","value":"18"},
  "discrepancy":{"state":"confirmed","value":"-6"},
  "explained_discrepancy":{"state":"confirmed","value":"0"},
  "unresolved_discrepancy":{"state":"confirmed","value":"-6"},
  "proposed_explanations":[],
  "draft_ids":[],
  "confirmation_status":"pending",
  "confirmed_at":null,
  "event_ids":[]
}
```

### Confirm after review

POST /api/v1/reconciliations/00000000-0000-4000-8000-000000000002/confirm returns 200. Review the full draft fields via GET /drafts/{id} before sending. The three example IDs identify a gift of 3, a credit sale of 2 for INR 300 and damage of 1. Use an empty array for an exact count match.

```json
{
  "idempotency_key":"count-002-review-1",
  "draft_ids":[
    "00000000-0000-4000-8000-000000000005",
    "00000000-0000-4000-8000-000000000006",
    "00000000-0000-4000-8000-000000000007"
  ]
}
```

Example changed response fields (the original observation, expected stock and discrepancy remain in the full response)

```json
{
  "confirmation_status":"confirmed",
  "confirmed_at":"2026-12-23T05:35:00Z",
  "proposed_explanations":["gift","credit_sale","damage"],
  "explained_discrepancy":{"state":"confirmed","value":"-6"},
  "unresolved_discrepancy":{"state":"confirmed","value":"0"},
  "event_ids":[
    "00000000-0000-4000-8000-000000000008",
    "00000000-0000-4000-8000-000000000009",
    "00000000-0000-4000-8000-000000000010"
  ]
}
```

Refresh /summary after success. A retry with the same key, draft set and note returns the original event references. Foreign resources return 404. Invalid amounts, incomplete explanations, wrong direction and excess quantities return 422. Unresolved, stale, closed or conflicting reviews return 409. For stale_reconciliation, request a new count. Do not automatically resubmit the old explanation against changed inventory.

**Phase 7B** exposes GET /reconciliations/{id} for refresh, PUT /reconciliations/{id}/explanations with draft_ids to replace or refresh proposals, and POST /reconciliations/{id}/cancel to release drafts. Use a stable creation idempotency_key for each physical count. See [reconciliation rules](reconciliation_rules.md).

## Phase 6 order decisions

All paths below use /api/v1. The trusted owner dependency is unchanged. Valid business requests require a verified session. These examples illustrate the authenticated workflow. No client identity header is accepted.

### Initialize the business and cost assumptions

PUT /businesses/me/opening-cash (200) confirms the cash held before all recorded movements, once. The [canonical golden scenario](business_records_and_privacy.md#canonical-sakhi-golden-scenario) starts at ₹0. Cash sales of ₹2,860 less expenses of ₹1,370 bring available cash to ₹1,490 before the advance.

```json
{"opening_cash":"0.00"}
```

The business response adds opening_cash and opening_cash_confirmed_at. Null means uninitialized. Zero is a known balance. Another confirmation returns 409 cash_initialized.

PUT /cost-profile (200) accepts the existing fields and two optional estimate flags. Use null for unknown capacity. The latest profile version has a new created_at on change. Old snapshots retain their original profile and confidence.

```json
{
  "product_id":"00000000-0000-4000-8000-000000000001",
  "batch_quantity":"30",
  "batch_material_cost":"1810.00",
  "daily_capacity":null,
  "cost_estimated":false,
  "capacity_estimated":false
}
```

### Ask whether to accept

POST /orders/check (200) creates a pending order. Use a future timestamp. The illustration assumes the check occurs on 23 December 2026 in India.

```json
{
  "product_id":"00000000-0000-4000-8000-000000000001",
  "quantity":"40",
  "unit_selling_price":"130.00",
  "deadline":"2027-01-07T17:00:00+05:30"
}
```

Selected response fields with 12 jars on hand and no prior commitments

```json
{
  "order_id":"00000000-0000-4000-8000-000000000021",
  "requested_quantity":"40",
  "available_stock":{"state":"confirmed","value":"12.000"},
  "additional_production_required":{"state":"confirmed","value":"28.000"},
  "estimated_material_cost":{"state":"estimated","value":"1689.34"},
  "available_cash":{"state":"confirmed","value":"1490.00"},
  "cash_shortfall":{"state":"estimated","value":"199.34"},
  "projected_revenue":"5200.00",
  "outstanding_receivables":"300.00",
  "production_days":15,
  "capacity_assessment":"unknown",
  "feasibility_status":"conditional",
  "reason_codes":["unknown_capacity","funding_gap"],
  "suggested_advance":"199.34",
  "maximum_affordable_quantity":"12.000"
}
```

The full response includes checked_at, inputs, committed_quantity, reserved_material_funding, minimum_production_days, conditions and alternatives. Keep the order ID and display all outstanding conditions. Monetary strings can have different zero padding. Projected revenue is not cash or profit. See [decision rules](order_decision_rules.md) for state meanings and alternative limits.

### Accept and record money received

POST /orders/{id}/accept (200) is the owner's explicit acceptance. The optional strict boolean defaults to false. Require a separate acknowledgement in the UI for a conditional order. Never preselect it.

```json
{"occurred_at":"2026-12-23T12:00:00+05:30","idempotency_key":"accept-21","acknowledge_conditions":true}
```

OrderResponse returns status accepted with the reviewed feasibility_snapshot. This reserves commitments without moving stock or crediting revenue. A stale_order response requires a new check and approval of the new order ID. Unknown or infeasible decisions remain blocked. An expired new request returns 422.

POST /orders/{id}/advance (201) explicitly confirms actual receipt. Never call it when merely suggesting an advance.

```json
{"occurred_at":"2026-12-23T12:10:00+05:30","idempotency_key":"receipt-21-1","amount":"200.00"}
```

The response is an EventResponse with event_type advance, order_id, amount and the linked system draft ID. Refresh GET /summary for cash. A confirmed receipt increases cash once. Reusing a key for a different action, exceeding unpaid value or paying a pending order returns 409. Future receipts and nonpositive amounts return 422. Generic draft confirmation cannot post advances, acceptance or linked settlement. Use POST /events/{id}/reverse for mistaken advances.

**Phase 7B** exposes GET /orders/{id}/decision. It excludes the order's own commitment and never changes the saved snapshot. A second POST /orders/check creates another candidate and must not be used to refresh an accepted order. The current profile is available internally through get_profile and in the decision inputs.
