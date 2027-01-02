# Phase 9D · Authenticated understanding

## Browser flow

Send cookies with credentials included, a trusted Origin, the session's X-CSRF-Token and one X-Timezone IANA name on both POSTs. Use application/json. Review the transcript first. Save the ID returned by the existing endpoint.

```http
POST /api/v1/utterances
Origin: https://127.0.0.1:5173
Cookie: __Host-sakhi=<session>
X-CSRF-Token: <token>
X-Timezone: Asia/Kolkata
Content-Type: application/json

{"original_text":"Spent 50 on packing","language":"en-IN"}
```

Example 201

```json
{"id":"00000000-0000-4000-8000-000000000001","created_at":"2026-12-24T10:00:00Z","business_id":"00000000-0000-4000-8000-000000000002","original_text":"Spent 50 on packing","language":"en-IN","draft_ids":[]}
```

```http
POST /api/v1/utterances/00000000-0000-4000-8000-000000000001/understand
Origin: https://127.0.0.1:5173
Cookie: __Host-sakhi=<session>
X-CSRF-Token: <token>
X-Timezone: Asia/Kolkata
Content-Type: application/json

{}
```

For a follow-up utterance about a specific pending draft, the only optional JSON field is `{"pending_draft_id":"00000000-0000-4000-8000-000000000003"}`. This requests context only. The body is required and limited to 1024 bytes. The backend rejects extra fields.

Example 200 with a **mock** expense extraction marked apparently current and no date reference

```json
{
  "utterance_id":"00000000-0000-4000-8000-000000000001",
  "status":"clarification_required",
  "language":"en-IN",
  "drafts":[{
    "id":"00000000-0000-4000-8000-000000000003",
    "business_id":"00000000-0000-4000-8000-000000000002",
    "utterance_id":"00000000-0000-4000-8000-000000000001",
    "created_at":"2026-12-24T10:00:02Z",
    "status":"pending","activity_context":null,"extracted_product_name":null,
    "fields":{"event_type":"expense","occurred_at":null,"amount":"50.00","quantity":null,"product_id":null,"related_event_id":null,"order_id":null,"reverses_id":null},
    "provenance":{
      "event_type":{"state":"estimated","evidence":null,"confidence":null},
      "amount":{"state":"estimated","evidence":null,"confidence":null},
      "occurred_at":{"state":"unknown","evidence":null,"confidence":null},
      "product_id":{"state":"unknown","evidence":null,"confidence":null},
      "quantity":{"state":"unknown","evidence":null,"confidence":null}
    },
    "missing_fields":["occurred_at"],"corrections":[],
    "ambiguities":["Clarify the activity date or supply an exact time with offset"],
    "contradictions":[],"potential_duplicates":[]
  }],
  "original_sales":{},
  "clarifications":[{
    "draft_id":"00000000-0000-4000-8000-000000000003",
    "suggested_product_id":null,"suggested_product_name":null,"suggested_unit":null,
    "suggested_date":"2026-12-24","questions":[],"action":"edit"
  }],
  "proposals":[]
}
```

Until a provider is configured, a valid new request returns 503

```json
{"error":{"status":503,"code":"extraction_unavailable","message":"Understanding is unavailable"}}
```

## Review and actions

Use drafts[].id for each review. Show “Draft for review” for pending records. Only an explicit successful confirmation records a transaction. Localize UI labels using language. Render model text as untrusted plain text. Use current missing_fields, contradictions and clarification actions alongside the original ambiguities and original_sales keyed by draft ID. Keep Decimal strings intact. The original calculation remains evidence after edits.

- clarification_required means unresolved questions, missing fields or conflicts. Offer the suggested local date or single active product explicitly. Ask for the quantity in the registered unit. Never silently fill fields. Unknown names, explicit null dates and ambiguous dates require clarification.
- review_required means inspect each pending draft. GET and PATCH /drafts/{id} using founder choices, for example `{"occurred_at":"2026-12-24"}`. Discard the old review after edits. Submit current complete fields and a stable idempotency_key to POST /drafts/{id}/confirm only after explicit approval.
- For an incorrect immutable unit price or unresolved extraction evidence, get explicit rejection, POST /drafts/{id}/cancel, then save a corrected utterance covering only the rejected activity and understand that new ID. Never retry the old ID to replace evidence. Partial settlements remain unsupported. Never relabel a real partial sale as cash or credit.
- closed means no pending reviews or actions remain. operations_proposed means only actions remain. Check proposals even alongside drafts. Ask about proposals[].unresolved. The UI must obtain trusted IDs separately and require the existing workflow's input and approval.

| Proposal intent | Existing workflow under /api/v1 |
| --- | --- |
| cash_query, inventory_query, balance_query | GET /summary |
| stock_observation | POST /reconciliations then review and confirm separately |
| order_check | POST /orders/check |
| order_reassessment | GET /orders/{id}/decision |
| order_acceptance | POST /orders/{id}/accept |
| advance | POST /orders/{id}/advance for money actually received |
| records | GET /records |
| correction, draft_cancellation | PATCH /drafts/{id} or POST /drafts/{id}/cancel |
| reversal | POST /events/{id}/reverse |

## Provider and lifecycle

The dependency `app.api.conversation.extraction_provider` returns the initialized app-scoped flat provider, or `None` when GenAI is disabled/unavailable. Tests may still override this dependency. The provider implements async `ExtractionProvider.extract(context)` and returns the validated backend `ActivityBatch` with language and 1–50 activities. Use `unresolved` for founder-facing questions. Set `apparently_current=true` only when supported by the utterance and omit `date_reference` to allow a suggestion. Never include credentials, prompts, raw errors or internal IDs. Enforce transport limits before parsing and honor cancellation. The service sets a cooperative 15-second timeout and checks the serialized batch against 64 KiB. Raise `ProviderRateLimited` for upstream throttling.

Authentication, origin and CSRF checks precede ownership resolution. A short transaction captures the stored text, language (fallback en-IN), creation instant, request zone (fallback Asia/Kolkata), active product names and units, and only explicitly requested pending fields. No database session stays open during extraction. A fresh transaction locks the session and verified owner and rechecks business, source, products and pending revision before [adapter submission](extraction_adapter.md). No model can confirm data.

Retry the same understanding URL. A stored batch returns current reviews and original proposals without calling the provider. A supplied pending reference must still be owned and pending. Changing context cannot replace an existing batch. Concurrent first requests can both call the provider. Matching submissions converge under ledger locks and conflicting results return 409. Proposal-only responses leave no receipt and can change on retry. Repeating POST /utterances creates distinct IDs and can duplicate drafts. There is no conversation database or separate idempotency key for initial intake.

Failures use the existing error envelope and X-Error-Code. Handle 401 by signing in again, 403 by checking Origin and CSRF, 404 for unavailable owned resources, 409 by refreshing the review, 422 for invalid input or the safe `unsupported_utterance` code, 429 by backing off, 502 for malformed extraction, 503 for unavailable extraction and 504 for timeout. The extraction service maps `ProviderUnsupportedTurn` to HTTP 422 with a fixed clarification/rephrase message and creates no draft. Keep the source ID. These tests exercise mocks and PostgreSQL isolation only. They do not verify Gemini, translation quality or upstream quotas.
