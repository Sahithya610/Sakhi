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

For context about a specific pending draft, send `{"pending_draft_id":"00000000-0000-4000-8000-000000000003"}`. The body is required and limited to 1024 bytes. The backend rejects extra fields. See Phase 14 below for query follow-ups.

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
- For an incorrect immutable unit price or unresolved extraction evidence, get explicit rejection, POST /drafts/{id}/cancel, then save a corrected utterance covering only the rejected activity and understand that new ID. Never retry the old ID to replace evidence. Review partial settlements with the amount received and balance due.
- closed means no pending reviews or actions remain. operations_proposed may include read-only answers. Check proposals even alongside drafts. For actions the UI must obtain trusted IDs separately and require the existing workflow's input and approval.

| Proposal intent | Existing workflow under /api/v1 |
| --- | --- |
| Business queries | Understand answers from confirmed records |
| stock_observation | POST /reconciliations then review and confirm separately |
| order_check | POST /orders/check |
| order_reassessment | GET /orders/{id}/decision |
| order_acceptance | POST /orders/{id}/accept |
| advance | POST /orders/{id}/advance for money actually received |
| correction, draft_cancellation | PATCH /drafts/{id} or POST /drafts/{id}/cancel |
| reversal | POST /events/{id}/reverse |

## Phase 14 business questions

Use the authenticated browser flow above. For example, send `{"original_text":"How much did I sell today?","language":"en-IN"}` to POST /api/v1/utterances, then `{}` to POST /api/v1/utterances/{id}/understand. Example response excerpt for a single ₹650 sale with ₹400 received, on a local date of 2026-12-24

```json
{
  "status":"operations_proposed",
  "language":"en-IN",
  "drafts":[],
  "proposals":[{"intent":"sales_query","date_reference":"today","evidence":"How much did I sell today?"}],
  "answers":[{"metric":"sales_query","period":"range","timezone":"Asia/Kolkata",
    "start_date":"2026-12-24","end_date":"2026-12-24","product_name":null,
    "unit":"INR","state":"confirmed","value":"650.00"}],
  "query_context":[{"intent":"sales_query","product_name":null,"unit":null}]
}
```

Save “What about yesterday?” as a new utterance. Its Understand request can carry `{"previous_queries":[{"intent":"sales_query"}]}`. Only a sole time follow-up proposal (`period_query`) consults this hint. The server resolves the period from the new utterance and reloads the authenticated business. No prior amounts, IDs or events enter the model prompt. The browser retains the preceding query context in memory only. It omits oversized hints (12 metrics maximum and the existing 1024-byte body limit). Repeat the metric after a reload, draft turn or missing context. Never attach hints to pending draft answers.

| Intent | Answer |
| --- | --- |
| cash_query, receivables_query, balance_query | Current available cash, outstanding Udhaar, or both |
| inventory_query, production_query | Current recorded stock or period production, one row per product and registered unit |
| orders_query | Current pending checks and accepted, fulfilled and cancelled counts. With dates, net orders accepted during that period |
| sales_query, cash_sales_query | Total revenue or fully paid sales |
| credit_sales_query, partial_sales_query | Credit revenue including partial sales, or just the partial subset at sale time |
| received_at_sale_query, partial_receipts_query | Fully paid sales plus immediate partial receipts, or only immediate partial receipts |
| expenses_query, advances_query, repayments_query | Actual recorded expenses, customer advances, or subsequent Udhaar collections |
| collections_query, net_cash_query | Receipts at sale plus later collections, or net ledger cash movement including advances and expenses |
| records | Overview of revenue, expenses and net cash movement. Defaults to today |

The backend uses the same confirmed movements as My Business. Reversals subtract on their own dates. The ₹650 example adds ₹650 once to revenue, ₹400 to receipts at sale and cash movement, ₹0 to later collections, and ₹250 to receivables. Advances, repayments and projected costs never increase revenue. Without confirmed opening cash the current cash answer has state `unknown` and null value. A confirmed zero is explicit. Physical counts alone do not change recorded stock.

`GET /records` retains ledger rows and the gross ledger category `confirmed_activity.repayments`, which includes immediate partial receipts. Use `sale_receipts` for the founder-facing period breakdown. With `view=diary`, offsets, limits and `total_events` count activities. The sale represents the linked pair and `immediate_receipts` contains the child events for sales on that page. Current balances always span the entire business history.

Periods are local calendar days based on the saved utterance timestamp and validated X-Timezone. Today and yesterday cover one date. This week starts Monday and this month starts on day one, both through today. Last week and last month cover the prior complete period. Use inclusive YYYY-MM-DD endpoints, for example “from 2026-12-01 to 2026-12-15”, or English month names with day and year. All-time activity requires explicit wording such as “all time”. Unspecified activity periods, ambiguous dates like “kal”, invalid ranges and future dates require clarification. Current balances have no historical snapshot. Order counts describe statuses across the business. Product filters apply only to stock and production.

Use answers even when the original proposals remain in the response. Period is current, range, all or unspecified. Render confirmed Decimal strings unchanged and use localized prompts for clarify_period, clarify_metric, clarify_product, current_only and no_products. Never render a missing result as zero. Pure questions require no confirmation. Mixed questions show confirmed figures excluding pending drafts. Confirm only through the existing reviewed draft workflow. Retry extraction with the saved utterance ID. A new read reflects the latest confirmed records.

Examples include “How much money and stock do I have?”, “Na daggara entha stock undi?”, “ఈరోజు ఎంత అమ్మాను?”, “कितना उधार बाकी है?” and “ಇವತ್ತು ಎಷ್ಟು ಮಾರಾಟ ಮಾಡಿದೆ?”. The selected interface language controls the localized text and voice playback. Existing Sarvam safety and length limits apply.

### Manual verification from the repository root

Use an already configured isolated sakhi_test database for PostgreSQL fixtures. Keep live provider tests disabled.

```powershell
.\backend\.venv\Scripts\python.exe -m pytest -q tests/test_activity_provider_flat.py tests/test_activity_provider.py
.\backend\.venv\Scripts\python.exe -m pytest -q tests
Push-Location backend
$previous = $env:TEST_DB_NAME
try {
    .\.venv\Scripts\python.exe -m pytest -q tests/test_business_queries.py tests/test_conversation.py tests/test_extraction.py
    $env:TEST_DB_NAME = 'sakhi_test'
    .\.venv\Scripts\python.exe -m pytest -q -rs tests/test_conversation_postgres.py tests/test_records_postgres.py
    .\.venv\Scripts\python.exe -m pytest -q -rs -k "not test_controlled_authenticated_live_smoke"
} finally {
    $env:TEST_DB_NAME = $previous
    Pop-Location
}
Push-Location frontend
try {
    node --test tests/connectedConversation.test.js tests/localization.test.js
    $files = Get-ChildItem .\tests -Filter '*.test.js' | Select-Object -ExpandProperty FullName
    node --test $files
    npm run lint
    npm run build
} finally {
    Pop-Location
}
```

## Provider and lifecycle

The dependency `app.api.conversation.extraction_provider` returns the initialized app-scoped flat provider, or `None` when GenAI is disabled/unavailable. Tests may still override this dependency. The provider implements async `ExtractionProvider.extract(context)` and returns the validated backend `ActivityBatch` with language and 1–50 activities. Use `unresolved` for founder-facing questions. Set `apparently_current=true` only when supported by the utterance and omit `date_reference` to allow a suggestion. Never include credentials, prompts, raw errors or internal IDs. Enforce transport limits before parsing and honor cancellation. The service sets a cooperative 15-second timeout and checks the serialized batch against 64 KiB. Raise `ProviderRateLimited` for upstream throttling.

Authentication, origin and CSRF checks precede ownership resolution. A short transaction captures the stored text, language (fallback en-IN), creation instant, request zone (fallback Asia/Kolkata), active product names and units, and only explicitly requested pending fields. No database session stays open during extraction. A fresh transaction locks the session and verified owner and rechecks business, source, products and pending revision before [adapter submission](extraction_adapter.md). No model can confirm data.

Retry the same understanding URL. A stored batch returns current reviews and original proposals without calling the provider. A supplied pending reference must still be owned and pending. Changing context cannot replace an existing batch. Concurrent first requests can both call the provider. Matching submissions converge under ledger locks and conflicting results return 409. Proposal-only responses leave no receipt and can change on retry. Repeating POST /utterances creates distinct IDs and can duplicate drafts. There is no conversation database or separate idempotency key for initial intake.

Failures use the existing error envelope and X-Error-Code. Handle 401 by signing in again, 403 by checking Origin and CSRF, 404 for unavailable owned resources, 409 by refreshing the review, 422 for invalid input or the safe `unsupported_utterance` code, 429 by backing off, 502 for malformed extraction, 503 for unavailable extraction and 504 for timeout. The extraction service maps `ProviderUnsupportedTurn` to HTTP 422 with a fixed clarification/rephrase message and creates no draft. Keep the source ID. These tests exercise mocks and PostgreSQL isolation only. They do not verify Gemini, translation quality or upstream quotas.
