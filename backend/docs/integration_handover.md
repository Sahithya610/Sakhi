# Phase 7B · Person B and frontend integration handover

All HTTP paths use /api/v1. Examples are independent, with illustrative UUIDs. Use decimal strings and timezone-aware ISO timestamps. Equivalent offsets and decimal padding can vary. GET requests have no body. Protected mutations require the verified session cookie, trusted Origin and X-CSRF-Token. Send cookies with credentials set to include. See [authentication](authentication.md).

## Phase 7F integration audit

**Person B.** Use Python 3.13 and the backend virtual environment from backend/. Install requirements.txt as described in the README. The project root also has an app package. Running from the root, inserting it ahead of backend on PYTHONPATH or importing both trees as app can resolve the wrong module or duplicate model registrations. Keep backend imports under app.* and give the future Gemini adapter a distinct package name. Keep keys and verified context outside model input.

**Person C.** Use the [two-terminal private demo](authentication.md) and the same host spelling for both origins. Fetch with credentials included. Restore GET /auth/me and store csrf_token in memory. Pass the current CSRF header on every mutation including STT/TTS. Never use user_id as authority. See [speech contracts and FormData](speech_integration.md). The transcript is editable evidence. Only submit reviewed text for persistence after a separate founder action.

1. POST /speech/stt accepts a short multipart file and optional language hint. POST /speech/tts accepts text and te-IN or en-IN. Neither creates business rows.
2. POST /utterances persists original_text (1–4000 characters) and optional language. It returns 201 with draft_ids empty. Call [POST /utterances/{id}/understand](conversation.md) for reviews. A real provider is still required for new extractions.
3. Capture the trusted utterance ID, verified owner, intake instant and IANA zone before extraction. Validate ExtractionResult and submit it as shown below using a fresh owner-scoped service. Matching retries of an existing batch reuse the drafts. Changed batches conflict. An empty batch creates no draft rows.
4. Resolve GET /products entries by active status and matched name or explicit founder choice. Use the UUID. No public single-active-product lookup exists. Ledger sales require total amount. DraftFields has no unit price. Phase 9C can call the [internal Phase 9B sale calculator](financial_calculations.md) before building a pending draft. Only a ready_for_review result provides a proposed amount. OrderCheck separately accepts unit_selling_price for a projection, which never posts sales.
5. GET and PATCH /drafts/{id} review and correct. POST /drafts/{id}/cancel rejects. POST /drafts/{id}/confirm requires the complete reviewed fields and idempotency_key. No transcript or extraction auto-confirms. Keep keys stable across retries of the same action. POST /utterances itself has no idempotency key.
6. Use POST /reconciliations for an exact observation, PUT /reconciliations/{id}/explanations for proposals and POST /reconciliations/{id}/confirm for the complete batch. Cancel via POST /reconciliations/{id}/cancel. GET /orders/{id}/decision reassesses without acceptance or additional reservation. Acceptance and advances remain separate mutations.
7. GET /records provides paged confirmed activity and separate current balances. DELETE /users/me requires a session younger than five minutes and explicit confirmation. See [privacy and examples](business_records_and_privacy.md).
8. Use decimal strings, two money places and up to three quantity places. Preserve unknowns. Send X-Timezone or accept Asia/Kolkata. Preserve YYYY-MM-DD where supported and offsets for exact instants. Require exact observed_at for counts. Never invent an hour for a historical day. See [time and decimals](time_and_decimals.md).

Example reviewed input and HTTP 201 output for POST /utterances

```json
{"original_text":"నేను 12 jars అమ్మాను.","language":"te-IN"}
```

```json
{"id":"22222222-2222-4222-8222-222222222222","business_id":"11111111-1111-4111-8111-111111111111","created_at":"2026-12-23T10:00:00Z","original_text":"నేను 12 jars అమ్మాను.","language":"te-IN","draft_ids":[]}
```

## Phase 7B.1 integration changes

Persons B and C should follow [time and decimals](time_and_decimals.md) for timezone capture, delayed submission, date precision and canonical response formatting. Earlier examples show Phase 7B payloads. Allow the additional time context fields and compare decimal values numerically.

## 1. Founder identity

GET /auth/me supplies user_id and onboarding_required for display and navigation. The backend derives ownership through trusted_owner and authorized(service). A browser, model or job payload cannot choose the owner. Requests with missing credentials return 401, invalid CSRF or origins 403, absent or foreign resources 404, state conflicts 409 and invalid inputs 422. Existing OTP simulation restrictions remain in force.

## 2. Internal extraction submission

Understanding uses [Phase 9C submit_activities](extraction_adapter.md) after POST /utterances has committed. Keep source UUID, captured timezone and verified founder context independent of model output. Do not hold a database transaction during external extraction. No public draft-import route exists.

The following lower-level ExtractionResult example is for already trusted, normalized inputs. Never use it to bypass the adapter's sale checks or product resolution.

```python
from app.schemas.events import ExtractionResult

# ledger is the request's authorized LedgerService, or a service constructed
# from a verified server-side job context and a fresh session.
validated = ExtractionResult.model_validate(raw_adapter_result)
reviews = ledger.submit_extraction(source_utterance_id, validated, timezone_name=captured_zone)
draft_ids = [review.id for review in reviews]
```

Example adapter output

```json
{
  "utterance_id": "00000000-0000-4000-8000-000000000004",
  "drafts": [
    {
      "product_name": "Pickle",
      "fields": {
        "event_type": "gift",
        "occurred_at": "2026-12-23T05:00:00Z",
        "product_id": "00000000-0000-4000-8000-000000000001",
        "quantity": "2"
      },
      "provenance": {
        "event_type": {
          "state": "estimated",
          "evidence": null,
          "confidence": null
        },
        "occurred_at": {
          "state": "estimated",
          "evidence": null,
          "confidence": null
        },
        "product_id": {
          "state": "estimated",
          "evidence": null,
          "confidence": null
        },
        "quantity": {
          "state": "estimated",
          "evidence": null,
          "confidence": null
        }
      },
      "missing_fields": [],
      "ambiguities": [],
      "contradictions": [],
      "potential_duplicates": []
    }
  ]
}
```

Return type is list[DraftResponse] in extraction order. The example produces one item, shown below. Callers should pass the resulting IDs to the review UI. Only validated mock data is integrated in this phase. No external AI invocation or background job is installed.

- Supply zero to 50 drafts. Every non-null field needs estimated provenance with optional evidence and confidence. Omit or use null for unknown information. Unknown provenance is allowed. Confirmed model states are rejected. Confidence never authorizes posting.
- The original utterance and language remain unchanged. Each draft stores its original extraction independently of later corrections. The review includes required missing fields plus model-reported missing fields, ambiguities, contradictions and potential duplicates.
- One nonempty extraction batch per utterance. Resubmit the same validated content in the same order to get the current reviews and original IDs even after editing, rejection or confirmation. Any changed batch or older batch without reliable positions returns 409 extraction_conflict. Empty results create no rows and do not seal the utterance. A later nonempty result is allowed. Repeated identical items within one batch are distinct.
- The service locks the business and utterance, scopes every reference and commits all rows together. Mismatched source IDs return 422. Foreign references fail the whole batch. Existing save_drafts remains a compatibility entry point. The adapter must call submit_extraction with its independently held source ID.

## 3. Explicit draft review and confirmation

GET /drafts/00000000-0000-4000-8000-000000000003 returns 200. This is also the single item returned by the internal example.

```json
{
  "id": "00000000-0000-4000-8000-000000000003",
  "created_at": "2026-12-23T05:00:00Z",
  "business_id": "00000000-0000-4000-8000-000000000002",
  "utterance_id": "00000000-0000-4000-8000-000000000004",
  "extracted_product_name": "Pickle",
  "status": "pending",
  "fields": {
    "event_type": "gift",
    "occurred_at": "2026-12-23T05:00:00Z",
    "product_id": "00000000-0000-4000-8000-000000000001",
    "quantity": "2",
    "amount": null,
    "order_id": null,
    "related_event_id": null,
    "reverses_id": null
  },
  "provenance": {
    "event_type": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "occurred_at": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "product_id": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "quantity": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    }
  },
  "corrections": [],
  "missing_fields": [],
  "ambiguities": [],
  "contradictions": [],
  "potential_duplicates": []
}
```

POST /drafts/00000000-0000-4000-8000-000000000003/confirm after explicit review

```json
{
  "idempotency_key": "gift-review-1",
  "fields": {
    "event_type": "gift",
    "occurred_at": "2026-12-23T05:00:00Z",
    "product_id": "00000000-0000-4000-8000-000000000001",
    "quantity": "2",
    "amount": null,
    "order_id": null,
    "related_event_id": null,
    "reverses_id": null
  }
}
```

201 EventResponse

```json
{
  "event_type": "gift",
  "occurred_at": "2026-12-23T05:00:00Z",
  "product_id": "00000000-0000-4000-8000-000000000001",
  "quantity": "2",
  "amount": null,
  "order_id": null,
  "related_event_id": null,
  "reverses_id": null,
  "id": "00000000-0000-4000-8000-000000000007",
  "created_at": "2026-12-23T05:00:00Z",
  "business_id": "00000000-0000-4000-8000-000000000002",
  "draft_id": "00000000-0000-4000-8000-000000000003",
  "reconciliation_id": null
}
```

Send the complete reviewed fields snapshot and reuse the same key on retry. Identical retries return the existing event. Changed keys or stale fields require review. Never confirm automatically, including when confidence is high. Only a confirmed event affects balances.

## 4. Product UUID lookup

GET /products returns 200 with all owned products, active first, or [] before product registration. A missing business returns 404. The single-active-product restriction is unchanged.

```json
[
  {
    "id": "00000000-0000-4000-8000-000000000001",
    "created_at": "2026-12-23T05:00:00Z",
    "business_id": "00000000-0000-4000-8000-000000000002",
    "name": "Pickle",
    "unit": "jar",
    "is_active": true
  }
]
```

product_name is optional extraction evidence. If supplied alongside product_id it must match the owned product name after trimming and case folding. Never map an unknown name to the active product. Leave product_id unknown, include the mention and ambiguity, and request an explicit founder choice. The review exposes extracted_product_name. Archived products are not eligible for new stock movements.

## 5. Event mapping

| Intent | Event | Required details or action |
| --- | --- | --- |
| Initial count, new production | opening_stock, production | Product UUID, positive quantity |
| Paid sale, udhaar sale | cash_sale, credit_sale | Product UUID, quantity and total amount |
| Gift, spoilage or loss | gift, damage | Product UUID and quantity |
| Expense, collection of earlier credit | expense, credit_repayment | Total amount |
| Order commitment, advance received | order_acceptance, advance | Use the dedicated order actions only |
| Undo mistaken entry | reversal | Explicit POST /events/{id}/reverse |

Every confirmed event requires occurred_at. Customer returns have no dedicated event. Never translate a customer return to damage, gift or production. Keep it unresolved for human review, with no inferred ledger effect. Reversal is reserved for correcting an actual mistaken event.

## 6. Existing order reassessment

GET /orders/00000000-0000-4000-8000-000000000008/decision returns 200 for a pending or accepted order. Example before an advance with 15 days remaining

```json
{
  "order_id": "00000000-0000-4000-8000-000000000008",
  "requested_quantity": "40.000",
  "available_stock": {
    "state": "confirmed",
    "value": "12.000"
  },
  "additional_production_required": {
    "state": "confirmed",
    "value": "28.000"
  },
  "estimated_material_cost": {
    "state": "estimated",
    "value": "1689.34"
  },
  "available_cash": {
    "state": "confirmed",
    "value": "1490.00"
  },
  "cash_shortfall": {
    "state": "estimated",
    "value": "199.34"
  },
  "projected_revenue": "5200.00",
  "outstanding_receivables": "300.00",
  "production_days": 15,
  "suggested_advance": "199.34",
  "maximum_affordable_quantity": "12.000",
  "minimum_production_days": null,
  "committed_quantity": "0",
  "reserved_material_funding": "0.00",
  "reason_codes": [
    "unknown_capacity",
    "funding_gap"
  ],
  "inputs": {
    "terms": {
      "product_id": "00000000-0000-4000-8000-000000000001",
      "quantity": "40.000",
      "unit_selling_price": "130.00",
      "deadline": "2027-01-07T05:00:00Z"
    },
    "inventory": "12.000",
    "cash": "1490.00",
    "receivables": "300.00",
    "profile": {
      "product_id": "00000000-0000-4000-8000-000000000001",
      "batch_quantity": "30.000",
      "batch_material_cost": "1810.00",
      "daily_capacity": null,
      "cost_estimated": false,
      "capacity_estimated": false,
      "id": "00000000-0000-4000-8000-000000000009",
      "created_at": "2026-12-23T05:00:00Z",
      "business_id": "00000000-0000-4000-8000-000000000002"
    },
    "commitments": [],
    "unresolved_stock": false,
    "other_product_commitments": false,
    "advances_received": "0"
  },
  "checked_at": "2026-12-23T05:00:00Z",
  "capacity_assessment": "unknown",
  "feasibility_status": "conditional",
  "conditions": [
    "Confirm daily production capacity and the delivery schedule.",
    "Additional material funding required: 199.34."
  ],
  "alternatives": [
    "Secure at least 199.34 in additional funds.",
    "Consider asking for an advance of 199.34.",
    "Collection of outstanding credit might help. Receipt is uncertain.",
    "Consider reducing the order to 12.000 units under these assumptions."
  ]
}
```

GET is read-only. No order, event or snapshot is created or changed. It refreshes stock, cash, receivables, material estimates, capacity and other accepted commitments. Pending orders reserve nothing. Accepted orders exclude their own commitment and are assessed once. Other commitments reserve stock, capacity and backlog funding. The calculator uses ledger cash including unreversed advances exactly once. Receivables and projected revenue never fund a decision.

After an actual INR 200 advance on this accepted order, cash becomes INR 1690 and the shortfall becomes zero. Capacity is still unknown and the decision conditional. Possible statuses are feasible, conditional, infeasible and unknown. A changed pending snapshot still requires a fresh check before acceptance. Conditional orders require acknowledgement. Do not create a second order to refresh an accepted one. See [decision rules](order_decision_rules.md).

## 7. Corrections, cancellation and physical stock

PATCH /drafts/00000000-0000-4000-8000-000000000003 with only the changed fields. This is an alternative to the confirmation example above.

```json
{
  "quantity": "3"
}
```

200 DraftResponse. Unset correction fields serialize as null in the response model. Only supplied PATCH keys change stored values. Use explicit null in the request to clear a field.

```json
{
  "id": "00000000-0000-4000-8000-000000000003",
  "created_at": "2026-12-23T05:00:00Z",
  "business_id": "00000000-0000-4000-8000-000000000002",
  "utterance_id": "00000000-0000-4000-8000-000000000004",
  "extracted_product_name": "Pickle",
  "status": "pending",
  "fields": {
    "event_type": "gift",
    "occurred_at": "2026-12-23T05:00:00Z",
    "product_id": "00000000-0000-4000-8000-000000000001",
    "quantity": "3",
    "amount": null,
    "order_id": null,
    "related_event_id": null,
    "reverses_id": null
  },
  "provenance": {
    "event_type": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "occurred_at": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "product_id": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "quantity": {
      "state": "confirmed",
      "evidence": null,
      "confidence": null
    }
  },
  "corrections": [
    {
      "event_type": null,
      "occurred_at": null,
      "product_id": null,
      "quantity": "3",
      "amount": null,
      "order_id": null,
      "related_event_id": null,
      "reverses_id": null
    }
  ],
  "missing_fields": [],
  "ambiguities": [],
  "contradictions": [],
  "potential_duplicates": []
}
```

POST /drafts/00000000-0000-4000-8000-000000000003/cancel with no body, illustrated using the original pending draft

```json
{
  "id": "00000000-0000-4000-8000-000000000003",
  "created_at": "2026-12-23T05:00:00Z",
  "business_id": "00000000-0000-4000-8000-000000000002",
  "utterance_id": "00000000-0000-4000-8000-000000000004",
  "extracted_product_name": "Pickle",
  "status": "rejected",
  "fields": {
    "event_type": "gift",
    "occurred_at": "2026-12-23T05:00:00Z",
    "product_id": "00000000-0000-4000-8000-000000000001",
    "quantity": "2",
    "amount": null,
    "order_id": null,
    "related_event_id": null,
    "reverses_id": null
  },
  "provenance": {
    "event_type": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "occurred_at": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "product_id": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    },
    "quantity": {
      "state": "estimated",
      "evidence": null,
      "confidence": null
    }
  },
  "corrections": [],
  "missing_fields": [],
  "ambiguities": [],
  "contradictions": [],
  "potential_duplicates": []
}
```

Cancellation returns 200 and uses the existing rejected status. Retries are safe. Confirmed or reconciliation-reserved drafts return 409. Release the reservation using the review first. Corrections never erase the original extraction.

### Count and retrieve

POST /reconciliations with an optional creation key distinct from the confirmation key

```json
{
  "observation": {
    "product_id": "00000000-0000-4000-8000-000000000001",
    "quantity": "12.000",
    "observed_at": "2026-12-23T05:00:00Z"
  },
  "idempotency_key": "count-1"
}
```

201 response, also returned by GET /reconciliations/00000000-0000-4000-8000-000000000005 before edits

```json
{
  "id": "00000000-0000-4000-8000-000000000005",
  "created_at": "2026-12-23T05:00:00Z",
  "observation": {
    "product_id": "00000000-0000-4000-8000-000000000001",
    "quantity": "12.000",
    "observed_at": "2026-12-23T05:00:00Z",
    "id": "00000000-0000-4000-8000-000000000006",
    "created_at": "2026-12-23T05:00:00Z",
    "business_id": "00000000-0000-4000-8000-000000000002"
  },
  "expected_stock": {
    "state": "confirmed",
    "value": "18.000"
  },
  "discrepancy": {
    "state": "confirmed",
    "value": "-6.000"
  },
  "proposed_explanations": [],
  "unresolved_discrepancy": {
    "state": "confirmed",
    "value": "-6.000"
  },
  "explained_discrepancy": {
    "state": "confirmed",
    "value": "0"
  },
  "draft_ids": [],
  "confirmation_status": "pending",
  "confirmed_at": null,
  "event_ids": []
}
```

A keyed retry returns the same review ID and its current state. Reusing a key for changed inputs returns 409. Without a key, creation retains its previous behavior. The observed quantity never overwrites ledger inventory.

### Replace explanations

PUT /reconciliations/00000000-0000-4000-8000-000000000005/explanations replaces the full selection. Use [] to release everything. The gift draft in this example is still pending.

```json
{
  "draft_ids": [
    "00000000-0000-4000-8000-000000000003"
  ]
}
```

200 response, also returned on subsequent GET until another change

```json
{
  "id": "00000000-0000-4000-8000-000000000005",
  "created_at": "2026-12-23T05:00:00Z",
  "observation": {
    "product_id": "00000000-0000-4000-8000-000000000001",
    "quantity": "12.000",
    "observed_at": "2026-12-23T05:00:00Z",
    "id": "00000000-0000-4000-8000-000000000006",
    "created_at": "2026-12-23T05:00:00Z",
    "business_id": "00000000-0000-4000-8000-000000000002"
  },
  "expected_stock": {
    "state": "confirmed",
    "value": "18.000"
  },
  "discrepancy": {
    "state": "confirmed",
    "value": "-6.000"
  },
  "proposed_explanations": [
    "gift"
  ],
  "unresolved_discrepancy": {
    "state": "estimated",
    "value": "-4.000"
  },
  "explained_discrepancy": {
    "state": "estimated",
    "value": "-2"
  },
  "draft_ids": [
    "00000000-0000-4000-8000-000000000003"
  ],
  "confirmation_status": "pending",
  "confirmed_at": null,
  "event_ids": []
}
```

Incomplete explanations are allowed. After a correction, PUT the selection again to refresh its snapshot. The founder must explicitly confirm a fully explained gap with POST /reconciliations/{id}/confirm. Confirmation rechecks stock movements and rejects stale reviews. A preview never posts events.

### Cancel a review

POST /reconciliations/00000000-0000-4000-8000-000000000005/cancel with no body returns 200

```json
{
  "id": "00000000-0000-4000-8000-000000000005",
  "created_at": "2026-12-23T05:00:00Z",
  "observation": {
    "product_id": "00000000-0000-4000-8000-000000000001",
    "quantity": "12.000",
    "observed_at": "2026-12-23T05:00:00Z",
    "id": "00000000-0000-4000-8000-000000000006",
    "created_at": "2026-12-23T05:00:00Z",
    "business_id": "00000000-0000-4000-8000-000000000002"
  },
  "expected_stock": {
    "state": "confirmed",
    "value": "18.000"
  },
  "discrepancy": {
    "state": "confirmed",
    "value": "-6.000"
  },
  "proposed_explanations": [
    "gift"
  ],
  "unresolved_discrepancy": {
    "state": "estimated",
    "value": "-4.000"
  },
  "explained_discrepancy": {
    "state": "estimated",
    "value": "-2"
  },
  "draft_ids": [
    "00000000-0000-4000-8000-000000000003"
  ],
  "confirmation_status": "cancelled",
  "confirmed_at": null,
  "event_ids": []
}
```

Pending reservations are released. The historical explanation snapshot remains visible. Repeated cancellation returns the same cancelled state. Confirmed reviews return 409. See [reconciliation rules](reconciliation_rules.md).

## Person C · optional speech

The approved Aarti persona is aarti_hi_customer at pace 1.05. Keep the existing browser speech option. For deliberate playback send only short approved text and language_code. Use te-IN for Telugu with English words. Cancel superseded playback, avoid duplicate billable requests and never speak credentials or full records. The provider key and voice configuration stay on the server. See [playback, consent and error handling](speech_integration.md).

## 8. Person C · records and privacy

Follow [the Phase 8 examples](business_records_and_privacy.md). Print the self-reported designation, period and timezone. Separate current balances from period activity and paginate before printing transaction details. Never cache a private report on a shared device. Require a deliberate warning and confirmation before deletion. After reauthentication check that the user ID still matches and obtain new confirmation. Clear all local identity and business state after 204.

SHG endorsement is outside this MVP. Live SMS and WhatsApp delivery, production identity rollout and Person B's actual extraction adapter are separate work.
