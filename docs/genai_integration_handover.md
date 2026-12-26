# Sakhi GenAI Integration Handover ? Phase 12B / Phase 12C.1

**Purpose:** verified handover for the agreed architecture `Frontend -> FastAPI -> GenAI -> Backend draft service -> Founder confirmation -> PostgreSQL`. This is documentation and package migration only. No backend or frontend integration is implemented here.

Terminology: **Implemented** means verified in this checkout. **Proposed** means an interface/contract for the backend teammate to review; it is not a deployed API.

## 1. Repository state and package boundary

The current branch is `genai`, and the inspected `HEAD` before Phase 12C.1 implementation was `9c69671a9a931c20c27b1417bb3bed44e7aa9f73`. The user-provided context named `6f480f5` as Phase 12B's commit, but this checkout's actual `HEAD` is the longer hash above. Phase 12C.1 files are working-tree changes after that `HEAD`; no Git write operation was performed. The checkout contains root `sakhi_genai/`, `evaluation/`, `tests/`, `scripts/`, and `frontend/`. It has no `backend/` directory in this working tree, so backend teammate changes, endpoint schemas, and the reported 289 backend tests cannot be independently verified here. The frontend tree was not changed.

**Implemented migration:** the former root `app` package was renamed to `sakhi_genai`. GenAI imports now use `sakhi_genai.genai.*`; voice imports use `sakhi_genai.voice.*`. This removes the collision with a backend's `backend/app` package imported as top-level `app`. Keep the backend source root and this package as separately named packages in one interpreter; do not add a compatibility `app` alias that can shadow backend `app`.

The repository has no `pyproject.toml`/`setup.py` package metadata. Imports work from the repository root, but an installable package is not yet configured. **Proposed packaging decision:** add a minimal `pyproject.toml` in a later reviewed packaging change with package discovery restricted to `sakhi_genai*`; install it into the backend environment as an editable/local package or wheel. The backend should keep its own `app` namespace. Do not package `frontend`, evaluation fixtures, or backend code into the GenAI wheel.

## 2. Implemented entry points and initialization

There is no GenAI FastAPI endpoint in this checkout. The existing application-facing service is:

```python
SakhiOrchestrator(
    extractor: EntityExtractor,
    conversations: ConversationManager,
    confirmation: ConfirmationService,
    tools: ToolRegistry,
    response_generator: ResponseGenerator | None = None,
)

SakhiOrchestrator.process_message(
    founder: AuthenticatedFounder,
    text: str,
    *,
    preferred_language: str | None = None,
) -> OrchestrationResult
```

`process_message` takes a trusted-context-shaped object, but `AuthenticatedFounder` is only a Pydantic value object; it does not authenticate its caller. It rejects empty/oversized text, extracts and validates, then may clarify, read, ask for confirmation, or invoke an allowlisted tool. The backend auth dependency must establish identity before constructing any trusted context. Current orchestration directly owns transaction tool routing, which must be replaced/bypassed for the agreed backend-draft-service flow (see section 12).

```python
EntityExtractor(llm_client: LLMClient)
EntityExtractor.extract(message: str, *, preferred_language: str | None = None) -> ExtractionResult

IntentClassifier(extractor: EntityExtractor)
IntentClassifier.classify(message: str) -> Intent

Settings.from_env(*, require_api_key: bool = True) -> Settings
LLMClient(settings: Settings, client: Any | None = None)
```

Intent detection and entity extraction are combined in one `EntityExtractor.extract()` structured request. `IntentClassifier.classify()` wraps that extraction and should not be called separately if fields are also needed. `LLMClient` and HTTP clients initialize in constructors, not on module import. Construct one reusable LLM client/application-scoped extractor; keep founder/session state request scoped or in the selected conversation store.

**Declared requirements** (`requirements.txt`, unpinned): `google-genai`, `python-dotenv`, `pydantic`, `pytest`, `httpx`. **Installed in the inspected `.venv` at handover:** google-genai 3.12.0; python-dotenv 1.2.4; pydantic 2.14.4; httpx 0.29.0; pytest 9.2.0. FastAPI was not installed in this environment and is not declared in this repository. Installed versions may differ from backend deployment.

## 3. Phase 12C.1 internal extraction service (implemented GenAI boundary)

Import path: `sakhi_genai.genai.extraction_service`.

```python
def extract_utterance(
    text: str,
    context: ExtractionContext,
    *,
    extractor: ExtractionProvider,
) -> ExtractionResponseV1: ...
```

This is deliberately synchronous. The existing `LLMClient.generate_structured_response()` calls the synchronous Google GenAI SDK and already performs timeout/retry behavior. Do not call it directly inside an async FastAPI event loop. Backend may expose a normal `def` route, or explicitly dispatch this synchronous call to its thread pool. Do not add an async wrapper that blocks.

Dependency injection is through `extractor`, which implements `extract(message, *, preferred_language=None) -> ExtractionResult`; production can pass the existing `EntityExtractor` constructed around the app-scoped `LLMClient`. The service has no constructor/global client and no backend-client, tool, conversation-store, database, STT or TTS parameter. It returns one event using today's single-event `EntityExtractor`. Its v1 response structure supports multiple independent events; multi-event model extraction is deferred to Phase 12C.2.

### Implemented `ExtractionContext`

Pydantic, frozen, `extra="forbid"`:

| Field | Type | Required/default | Use in Phase 12C.1 |
|---|---|---|---|
| `founder_id` | `str` | required, 1-128 chars | Authenticated backend identity; not sent to Gemini |
| `business_id` | `str | None` | `None` | Trusted business scope; not sent to Gemini |
| `session_id` | `str` | required, 1-128 chars | Backend session scope; not sent to Gemini |
| `source_utterance_id` | `str | None` | `None` | Copied by service into response from context, not model-generated |
| `reference_timestamp` | timezone-aware `datetime | None` | `None` | Trusted reference time; not sent to Gemini yet |
| `timezone` | `str` | `UTC` | Backend-provided timezone label; backend should validate IANA membership |
| `preferred_language` | `str | None` | `None` | Validated against registry; forwarded to existing extractor prompt |
| `available_products` | `tuple[ProductReference, ...]` | empty | Trusted catalogue references; retained in context, not sent to Gemini in this phase |
| `pending_draft` | `PendingDraftContext | None` | `None` | Typed draft id/state/events; retained in context, not sent to Gemini in this phase |

`ProductReference` is frozen/strict with `reference_id: str`, `display_name: str`, `aliases: tuple[str, ...]`, and optional `unit_name`. IDs are opaque trusted context, not product UUIDs guessed by GenAI. `PendingDraftContext` has `draft_id: str`, `state` (`draft`, `awaiting_clarification`, `awaiting_confirmation`), and `events: tuple[ExtractionResult, ...]`. The backend must construct this context after authentication; Pydantic validation does not itself authenticate a caller. This phase intentionally avoids forwarding founder/business/product identifiers, pending financial details, or unnecessary personal information to Gemini.

### Implemented `ExtractionResponseV1`

Version string is `"1.0"`; Pydantic is frozen and forbids extra fields. Fields:

- `schema_version: Literal["1.0"]`
- `source_utterance_id: str | None` (copied from trusted context)
- `original_utterance: str` (exact caller input)
- `detected_language: Language`
- `routing_category: Literal["business_event", "read_query", "correction", "cancellation", "unsupported", "ambiguous", "multiple_events"]`
- `events: tuple[ExtractedEventV1, ...]`
- aggregate `missing_fields`, `ambiguities`, `contradictions`, `clarification_questions` as tuples of strings

Each `ExtractedEventV1` contains `position: int`, `extraction: ExtractionResult`, `financial_facts: FinancialFactsV1`, `validation: ValidationResult`, per-event missing fields/ambiguities/contradictions, an optional clarification question, correction target/value, relative date wording, and `unsupported_operation: bool`.

`FinancialFactsV1` contains `Decimal | None` fields: `quantity`, `unit_price`, `total_amount`, `stated_price`, `amount`, `paid_amount`, `remaining_amount`, `target_quantity`, `available_quantity`. The service maps stated values using `Decimal(str(value))` and calculates nothing. In JSON mode Pydantic serializes these Decimal wire facts as decimal strings. The nested legacy `ExtractionResult` remains float-valued; exact backend financial authority is therefore not this GenAI model. Backend must validate inputs and calculate with Decimal from accepted source facts under its own currency precision/rounding contract. Unknown stays `None` in both representations.

Multiple events have independent `position`, extraction/provenance, validation, missing fields and contradictions. `ExtractionResponseV1` rejects more than one event unless the routing category is `multiple_events`. The response model/test supports this shape; actual LLM extraction still returns one event until Phase 12C.2.

### Implemented example invocation

```python
from sakhi_genai.genai.entity_extractor import EntityExtractor
from sakhi_genai.genai.extraction_service import ExtractionContext, extract_utterance

context = ExtractionContext(
    founder_id="verified-founder-id",
    business_id="verified-business-id",
    session_id="server-session-id",
    source_utterance_id="utterance-123",
    timezone="Asia/Kolkata",
    preferred_language="en",
)
result = extract_utterance(
    "I spent 300 rupees on mangoes.", context, extractor=entity_extractor
)
```

Example JSON response (full `ExtractionResult` and validation details shown in abbreviated form):

```json
{
  "schema_version": "1.0",
  "source_utterance_id": "utterance-123",
  "original_utterance": "I spent 300 rupees on mangoes.",
  "detected_language": "en",
  "routing_category": "business_event",
  "events": [{
    "position": 0,
    "extraction": {
      "intent": "expense", "language": "en",
      "original_utterance": "I spent 300 rupees on mangoes.",
      "field_provenance": {"item": "mangoes", "amount": "300 rupees"},
      "item": "mangoes", "amount": 300,
      "missing_information": [], "ambiguities": []
    },
    "financial_facts": {
      "quantity": null, "unit_price": null, "total_amount": null,
      "stated_price": null, "amount": "300.0", "paid_amount": null,
      "remaining_amount": null, "target_quantity": null, "available_quantity": null
    },
    "validation": {"status": "ready", "missing_fields": [], "ambiguities": [],
                    "contradictions": [], "invalid_values": [], "clarification_key": null},
    "missing_fields": [], "ambiguities": [], "contradictions": [],
    "clarification_question": null, "correction_target": null,
    "correction_value": null, "relative_date_wording": null,
    "unsupported_operation": false
  }],
  "missing_fields": [], "ambiguities": [], "contradictions": [],
  "clarification_questions": []
}
```

### Implemented error behavior and safety boundary

Empty/non-string/over-10,000-character utterance raises `ValueError`. `LLMClientError` is wrapped as `ExtractionServiceError` with sanitized category and status code; provider `TimeoutError` becomes category `timeout`. A non-`ExtractionResult` provider value becomes `invalid_model_output`. The service does not include utterance text in those error messages. Existing SDK retries, transient failure categories and strict local Pydantic model validation remain owned by `LLMClient`.

This interface has no way to execute ledger writes, confirm/cancel backend drafts, call the provisional HTTP adapter, access a database, calculate totals, generate product IDs, or invoke STT/TTS. `source_utterance_id` is copied from context, and `original_utterance` is reasserted from exact input. `ExtractionResult.extra="forbid"` rejects unrecognized model fields such as `founder_id`.

**Backend contract status:** this response is a GenAI-owned, versioned extraction DTO. No backend `ExtractionResult` schema was available in this checkout; compatibility with backend draft persistence is unverified and must not be assumed. Backend must map/validate it explicitly, resolve product references using trusted catalogue data, calculate money with Decimal, and own draft persistence/confirmation.

## 4. Complete implemented extraction output schema

` sakhi_genai.genai.output_schemas.ExtractionResult` (without the leading space in the import) is the sole extraction model; intent-specific aliases are Python aliases of the same model, not separate constrained classes. It uses Pydantic `ConfigDict(extra="forbid")`. `intent` is required; remaining fields are optional/defaulted as listed. All float fields have `ge=0`; intent validators require positive sale/production/return quantities and relevant transaction amounts when present. `None` means unknown/not stated; explicit zero is not absence, though event semantics may reject it. The schema is not a backend persistence schema.

| Field | Exact type | Default | Meaning |
|---|---|---|---|
| `intent` | `Intent` | required | One of the intent enum values below |
| `language` | `Language` | `unknown` | Detected utterance language |
| `original_utterance` | `str \| None` | `None` | Exact utterance set by extractor after model output |
| `field_provenance` | `dict[str, str]` | empty dict | Evidence wording for extracted fields |
| `date_reference` | `str \| None` | `None` | Preserved founder date reference |
| `item` | `str \| None` | `None` | Product/name wording, never UUID |
| `quantity` | `float \| None` | `None` | Stated event quantity |
| `unit` | `str \| None` | `None` | Stated unit |
| `unit_price` | `float \| None` | `None` | Price explicitly stated per unit |
| `total_amount` | `float \| None` | `None` | Explicitly stated total value |
| `stated_price` | `float \| None` | `None` | Price whose unit/total basis is unresolved |
| `price_basis` | `PriceBasis` enum | `unknown` | `unit`, `total`, or `unknown` |
| `amount` | `float \| None` | `None` | General/legacy transaction amount; intent semantics apply |
| `paid_amount` | `float \| None` | `None` | Amount explicitly paid |
| `remaining_amount` | `float \| None` | `None` | Outstanding amount only if explicitly stated; never GenAI-calculated |
| `counterparty` | `str \| None` | `None` | Customer/supplier wording |
| `order_reference` | `str \| None` | `None` | Explicit order reference |
| `target_quantity` | `float \| None` | `None` | Requested order quantity |
| `available_quantity` | `float \| None` | `None` | Backend-authoritative inventory value when supplied |
| `correction_target` | `str \| None` | `None` | Field to correct |
| `correction_value` | `str \| None` | `None` | Correction in founder wording |
| `missing_information` | `list[str]` | empty list | Model-reported gaps; deterministic validation also checks |
| `ambiguities` | `list[str]` | empty list | Unresolved interpretations |

`Language` enum: `te`, `en`, `hi`, `ta`, `kn`, `ml`, `mr`, `bn`, `gu`, `or`, `pa`, `code_mixed`, `unknown`. `Intent` enum: `sale`, `expense`, `production`, `stock`, `udhaar`, `partial_payment`, `customer_advance`, `supplier_credit`, `return`, `order_feasibility`, `cash_query`, `inventory_query`, `business_progress_record`, `correction`, `cancellation`, `unsupported`, `ambiguous`.

Example JSON (nullable fields omitted here for readability; full model defaults absent optional fields to null):

```json
{
  "intent": "sale",
  "language": "en",
  "original_utterance": "Sold 10 jars for 150 rupees each.",
  "field_provenance": {"quantity": "10 jars", "unit_price": "150 rupees each"},
  "item": "jars",
  "quantity": 10,
  "unit": "jars",
  "unit_price": 150,
  "total_amount": null,
  "stated_price": 150,
  "price_basis": "unit",
  "amount": null,
  "paid_amount": null,
  "remaining_amount": null,
  "missing_information": ["total_amount"],
  "ambiguities": []
}
```

This is incomplete for current sale validation because no explicit total is stated. GenAI does not turn quantity 10 and unit price 150 into total 1500.

## 5. Intent/operation map

Operation names below are **implemented GenAI registry identifiers**, not finalized backend endpoints. No production URL/method is supplied.

| Intent | Current tool identifier / status |
|---|---|
| `sale` | `record_sale` (write; registry currently requires explicit total/amount) |
| `expense` | `record_expense` (write) |
| `production` | `record_production` (write) |
| `stock` | `record_stock_event` (write); `reconcile_stock` exists in registry but is not routed by orchestrator |
| `udhaar` | `record_udhaar` (write) |
| `partial_payment` | `record_partial_payment` (write); `record_udhaar` also accepts this intent in registry |
| `customer_advance` | `record_customer_advance` (write) |
| `supplier_credit` | `record_supplier_credit` (write) |
| `return` | `record_return` (write) |
| `cash_query` | `get_cash_position` (read) |
| `inventory_query` | `get_inventory` (read) |
| `business_progress_record` | `get_business_progress_record` (read); `generate_business_progress_record` is registry-only, not orchestrated |
| `order_feasibility` | `check_order_feasibility` is mutating-read and disabled because provisional behavior creates a pending order; orchestration currently attempts it and returns a safe failure |
| `correction` | Pending-draft correction exists in `ConversationManager`; fresh correction intent in orchestrator is returned unsupported. Recorded-event reversal unsupported pending backend contract. |
| `cancellation` | Pending-draft cancel is local and writes nothing. Recorded-event cancellation/reversal unsupported. |
| `unsupported`, `ambiguous` | Clarify/refuse; no write operation |

`recalculate_order_feasibility` and `generate_business_progress_record` are registry-only today. Do not claim they are integrated.

## 6. Conversation, clarification and confirmation behavior

**Implemented in memory:** `ConversationManager(store: ConversationStore | None = None)`; default `InMemoryConversationStore`, keyed by `(founder_id, session_id)`. Store protocol methods are `get(founder_id: str, session_id: str) -> Conversation` and `save(conversation: Conversation) -> None`. States are `IDLE`, `EXTRACTING`, `VALIDATING`, `AWAITING_CLARIFICATION`, `AWAITING_CONFIRMATION`, `EXECUTING`, `COMPLETED`, `CANCELLED`, `FAILED`.

Typical transition: `IDLE -> EXTRACTING -> VALIDATING -> AWAITING_CLARIFICATION -> VALIDATING` as needed, then `AWAITING_CONFIRMATION -> EXECUTING -> COMPLETED`. Correction of a pending draft changes the fingerprint and clears prior confirmation and spoken-read-back fingerprints before revalidation. Cancellation clears pending event locally. Failure retains recoverable draft but clears confirmation. Recorded-event reversal is not implemented.

`validate_extraction(extraction: ExtractionResult) -> ValidationResult` and `clarify(extraction, preferred_language=None, validation=None) -> ClarificationResult` are deterministic interfaces. Current requirements include sale item/quantity/total; expense item/amount; production item/quantity; partial-payment paid amount plus principal (`amount` or `total_amount`); order item/target quantity. Missing and ambiguous values are clarified; backend persistence requirements may differ.

`ConfirmationService(manager, totals=None, idempotency=None)` exposes `read_back(founder_id, session_id, preferred_language=None)`, `respond(founder_id, session_id, message)`, and `claim_execution_once(founder_id, session_id)`. `respond` requires explicit affirmative/negative tokens; ambiguous responses require clarification. Confirmation binds to the current event fingerprint. A local process set prevents duplicate handoff; optional `DurableIdempotency.claim(...)` is only a protocol and is not a backend guarantee. Voice adapter marks a read-back only after successful TTS. Under the agreed architecture, backend should authoritatively own confirmation of a durable draft and idempotent execution; GenAI confirmation can remain only as UX/event-state support if explicitly mapped.

## 7. Financial extraction contract and examples

GenAI extracts these as distinct facts: `quantity`, `unit_price`, explicit `total_amount`/intent-specific `amount`, `paid_amount`, and explicitly stated `remaining_amount`. It retains wording in `field_provenance`. It does not derive a total, balance, cash position, inventory, profit, or product UUID.

Backend must use `Decimal` to calculate `quantity * unit_price` under an agreed currency precision/rounding rule and compare with any explicit total. A mismatch is a backend validation/contradiction response, not a reason for GenAI to overwrite the founder's total. Backend is also authoritative for remaining balance and persistence.

**Cash sale:**

```json
{"intent":"sale","language":"en","original_utterance":"Sold 5 jars for a total of 750 rupees.","field_provenance":{"quantity":"5 jars","total_amount":"total of 750 rupees"},"item":"jars","quantity":5,"unit":"jars","total_amount":750,"price_basis":"total","missing_information":[],"ambiguities":[]}
```

**Credit sale:**

```json
{"intent":"sale","language":"en","original_utterance":"Sold 5 jars for 750 rupees; the customer will pay later.","field_provenance":{"quantity":"5 jars","total_amount":"750 rupees","payment_status":"will pay later"},"item":"jars","quantity":5,"total_amount":750,"price_basis":"total","paid_amount":null,"remaining_amount":null,"missing_information":[],"ambiguities":[]}
```

No numeric outstanding value is inferred from the phrase ?pay later?. The backend maps credit/payment state according to its own contract.

**Expense:**

```json
{"intent":"expense","language":"en","original_utterance":"I spent 300 rupees on mangoes.","field_provenance":{"item":"mangoes","amount":"300 rupees"},"item":"mangoes","amount":300,"missing_information":[],"ambiguities":[]}
```

**Production:**

```json
{"intent":"production","language":"te","original_utterance":"[exact Telugu utterance retained]","field_provenance":{"date_reference":"[source date wording]","quantity":"20 [source unit wording]"},"date_reference":"[source date wording]","item":"[source product wording]","quantity":20,"unit":"[source unit wording]","missing_information":[],"ambiguities":[]}
```

**Repayment:**

```json
{"intent":"partial_payment","language":"en","original_utterance":"The customer paid 500 toward the 1200 sale.","field_provenance":{"paid_amount":"paid 500","total_amount":"1200 sale"},"counterparty":"customer","total_amount":1200,"paid_amount":500,"remaining_amount":null,"missing_information":[],"ambiguities":[]}
```

No `700` outstanding balance is calculated by GenAI.

**Missing sale information:**

```json
{"intent":"sale","language":"en","original_utterance":"I sold 10 pickle jars.","field_provenance":{"item":"pickle jars","quantity":"10"},"item":"pickle jars","quantity":10,"unit":"jars","total_amount":null,"missing_information":["total_amount"],"ambiguities":[]}
```

**Contradictory principal/payment example (source facts retained):**

```json
{"intent":"partial_payment","language":"en","original_utterance":"The sale total was 1000; the customer paid 1200.","field_provenance":{"total_amount":"sale total was 1000","paid_amount":"paid 1200"},"total_amount":1000,"paid_amount":1200,"missing_information":[],"ambiguities":[]}
```

The existing deterministic validator checks `paid_amount > amount` when `amount` is populated, but not all comparisons against `total_amount`. The backend must detect and return this contradiction. Endpoint response remains **proposed/unsettled**.

**Unit-price/explicit-total conflict:**

```json
{"intent":"sale","language":"en","original_utterance":"Sold 10 jars at 150 each; total was 1400.","field_provenance":{"quantity":"10 jars","unit_price":"150 each","total_amount":"total was 1400"},"item":"jars","quantity":10,"unit":"jars","unit_price":150,"total_amount":1400,"price_basis":"unit","missing_information":[],"ambiguities":[]}
```

GenAI preserves all three numbers. Backend computes `Decimal("10") * Decimal("150") == Decimal("1500")` and detects the explicitly stated total conflict. No schema or endpoint change is implied by this example.

**Order feasibility:**

```json
{"intent":"order_feasibility","language":"en","original_utterance":"Can I accept an order for 30 jars?","field_provenance":{"item":"jars","target_quantity":"30 jars"},"item":"jars","unit":"jars","target_quantity":30,"available_quantity":null,"missing_information":[],"ambiguities":[]}
```

Availability remains unknown until backend responds. Current check may create a pending order and is disabled pending authorization design.

## 8. Backend adapter / raw HTTP clients

**Implemented signatures:**

```python
EndpointContract(method: str, path: str, idempotent_writes: bool = False)

HttpxBackendClient(
    base_url: str,
    contracts: Mapping[str, EndpointContract],
    client: httpx.Client | None = None,
    timeout_seconds: float = 10,
)

HttpxBackendClient.call(
    operation: str,
    access: AuthenticatedFounder,
    arguments: pydantic.BaseModel,
    idempotency_key: str | None = None,
) -> Any
```

It validates HTTPS base URL and safe relative paths, sends `Authorization: Bearer <access_token>`, optional `Idempotency-Key`, serializes Pydantic args, and returns untyped JSON. No endpoint mappings are bundled. It does not authenticate, establish ownership, or validate response schemas. `ToolRegistry.invoke(operation, arguments, founder, *, confirmed=False)` dispatches typed allowlisted operation IDs and checks confirmation for writes. This direct transaction execution path is not the desired final architecture and should be bypassed/replaced by the backend draft service integration.

The `ResponseGenerator` has provisional mapping logic for backend dictionaries: `feasibility_status` values `feasible|conditional|infeasible|unknown`, and `Reading`-like fields `recorded_inventory`, `available_cash`, `outstanding_receivables`, `net_cash_movement` as `{state, value}` with `unknown|estimated|confirmed`. Unknown/null is not coerced to zero. This is formatting logic, not a typed/versioned schema adapter. Exact envelopes, Decimal serialization, error bodies, nested shapes and final field names require backend-owned models.

## 9. Language and response behavior

The central `LANGUAGES` registry keys are Telugu `te`, English `en`, Hindi `hi`, Tamil `ta`, Kannada `kn`, Malayalam `ml`, Marathi `mr`, Bengali `bn`, Gujarati `gu`, Odia `or`, Punjabi `pa`. It stores locale/provider codes and affirmative, negative, cancellation and correction token sets. `canonical_language()` accepts registry keys and configured provider locales. A code-mixed label is used for materially mixed language content; transliteration alone should not imply code-mixing. Extraction prompt asks the model not to translate source utterances and keeps exact `original_utterance`/field evidence.

`preferred_language` flows through `process_message` and extraction prompt; response/clarification chooses preferred language when available, otherwise extracted language, otherwise English. The registry lists provider locale codes; runtime availability should still be verified at deployment. Some clarification strings in the current source are question-mark substituted/synthetic and require repair/native-speaker review before broad user release. Language token coverage is not a claim of native-speaker validation.

## 10. Gemini configuration and errors

Exact environment names/defaults from `.env.example` and `Settings`:

| Variable | Default / requirement |
|---|---|
| `GEMINI_API_KEY` | required by `Settings.from_env()` unless `require_api_key=False` |
| `GEMINI_MODEL` | `gemini-2.5-flash` |
| `LLM_TEMPERATURE` | `0.1` |
| `LLM_MAX_OUTPUT_TOKENS` | `2048` |
| `LLM_TIMEOUT_SECONDS` | `30` |
| `LLM_MAX_RETRIES` | `3` |
| `SARVAM_API_KEY` | required only when direct Sarvam STT/TTS adapter is called |

`Settings.from_env()` calls `load_dotenv()`; timeout is passed to SDK `HttpOptions` as milliseconds. `LLMClient` sets SDK retries to one attempt and performs bounded application retries (configured retry count means additional attempts). Transient 408/429/500/502/503/504 responses are retried, bounded exponential backoff with jitter and bounded `Retry-After`; permanent authentication/configuration/schema failures are not retried. Safe `LLMClientError` contains status/category. No provider error body or user transcript should be exposed in logs.

Structured generation uses Gemini Developer API `response_mime_type="application/json"` and adapted `response_json_schema`. The wire adapter recursively removes unsupported `additionalProperties` and schema defaults for Developer API compatibility; original strict Pydantic validation remains local. Empty output, malformed JSON/schema validation failures become safe LLM errors. No paid requests were used during this migration.

## 11. Sarvam STT handover

**Implemented classes/interfaces:**

```python
@dataclass(frozen=True)
class Transcription:
    text: str
    language_code: str | None
    transcription_confidence: float | None
    language_confidence: float | None
    uncertain: bool
    provider: str

class SpeechToTextProvider(Protocol):
    def transcribe(
        self, audio: bytes, *, content_type: str, filename: str,
        mode: str = "codemix", language_code: str | None = None,
    ) -> Transcription: ...

class SarvamSpeechToText:
    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None,
                 *, max_bytes: int = 15_000_000): ...
    def transcribe(self, audio: bytes, *, content_type: str,
                   filename: str = "audio.wav", mode: str = "codemix",
                   language_code: str | None = None) -> Transcription: ...
```

Configured model is `saaras:v4`, endpoint is `https://api.sarvam.ai/speech-to-text`, with header `api-subscription-key`. Multipart request fields: `model`, `mode`, `language_code`, and `file`. Default mode is `codemix`; accepted modes are `transcribe`, `codemix`, `verbatim`, `translit`; absent language uses `unknown` for provider detection. Configured language codes: `te-IN`, `en-IN`, `hi-IN`, `ta-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `bn-IN`, `gu-IN`, `od-IN`, `pa-IN`. Code-mixed is a mode/label, not a locale. Explicit provider support should be reconfirmed against Sarvam docs when deploying.

Accepted MIME types in code: `audio/wav`, `audio/x-wav`, `audio/mpeg`, `audio/mp3`, `audio/aac`, `audio/flac`, `audio/ogg`, `audio/mp4`, `audio/m4a`, `audio/webm`, `audio/amr`, `audio/aiff`, `audio/x-ms-wma`. Upload must be non-empty bytes and at most 15,000,000 bytes. The adapter strips MIME parameters and uses an HTTPX client with 30 second timeout by default. There is no documented duration/sample-rate check in this adapter. Empty transcript is returned with `uncertain=True`. HTTP/network/provider status/malformed response errors raise `SpeechServiceError`; bad audio/mode/code raises `ValueError`.

Sarvam response `language_probability` is language-detection confidence and maps to `language_confidence`; it is **not** transcript accuracy. `transcription_confidence` remains `None` because this provider response path does not supply ASR confidence. A non-empty transcript is not automatically considered accurate; the extraction/read-back/correction flow remains necessary.

`VoiceTurnService` integrates STT with the existing orchestrator and a `TextToSpeechProvider` protocol. TTS failure returns dashboard text fallback and does not mark spoken read-back. Existing tests are `tests/test_voice.py`, using mocked HTTPX/provider calls; no paid speech API call is made by tests. Limitations: raw audio ownership/upload validation/retention authorization should sit at authenticated backend endpoint; this provider class itself has no auth, quota/rate limiter, consent or deletion policy. It accepts bytes and does not persist them.

The backend can reuse this one `SarvamSpeechToText` implementation behind its authenticated speech endpoint by injecting its managed HTTPX client and credentials, subject to dependency/package installation and endpoint policy. Do not create a second Sarvam STT implementation. Backend must own authentication, upload validation, rate limiting, consent/privacy and deletion behavior.

**TTS authority:** backend teammate's verified configuration is authoritative: `bulbul:v4-flash`, speaker `aarti_hi_customer`, pace `1.05`. The existing `sakhi_genai.voice.text_to_speech.SarvamTextToSpeech` uses a different GenAI-side Bulbul v3 configuration and must be bypassed/retired for integrated runtime. Do not replace backend TTS with it or send duplicate TTS requests. Keep only a provider-neutral interface if useful and adapt to the backend service contract after it is specified.

## 12. Existing bearer clients/direct tools to replace or bypass

1. `HttpxBackendClient` is a direct bearer-token client configured with arbitrary caller-provided operation mappings. Under the agreed architecture it must be replaced by an in-process backend draft-service interface or disabled. Never let a client-supplied founder UUID authenticate ownership; backend verifies credential and derives identity.
2. `ToolRegistry` and `SakhiOrchestrator._execute_pending()` currently dispatch `record_*` operations directly. This is legacy direct transaction execution and must be replaced/bypassed; backend draft service must own durable draft, founder confirmation, business validation, idempotency and PostgreSQL writes.
3. GenAI `ConfirmationService` and `ConversationManager` have local confirmation fingerprints and in-memory state. They may assist UX/clarification only if backend's durable draft/confirmation contract is authoritative. Do not have two independent persistence or authorization authorities.
4. Direct `SarvamTextToSpeech` must not be used beside backend TTS. Reuse backend's verified TTS service. STT can reuse the single provider implementation above behind backend auth.
5. `check_order_feasibility` is disabled in `ToolRegistry` because provisional behavior creates a pending order. Backend teammate must define draft creation and confirmation semantics before exposing it.

## 13. Verification and unresolved dependencies

The GenAI test suite is offline/mocked; complete command from repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
```

Scripts remain file-entry points: `.\.venv\Scripts\python.exe scripts\test_llm_connection.py` is an explicit paid Gemini smoke test; `scripts\voice_smoke.py` is an explicit paid Sarvam TTS smoke test and is not part of offline verification. Do not run either automatically.

Still requiring backend teammate decisions/source verification:

- Trusted auth dependency and exact `TrustedBusinessContext` construction/session lifecycle.
- Durable conversation/draft ownership and idempotency protocol.
- Active product query/resolution and UUID validation.
- Final backend draft/confirm/execute endpoint or internal service signatures and response types.
- Decimal currency scale/rounding, unit-price multiplication, explicit-total contradiction policy, and balance ownership.
- Order feasibility's pending-order creation, authorization, expiry and rejection behavior.
- Typed/versioned cash, inventory, receivable, progress and error response models.
- Which process owns confirmation UX and state.
- Backend speech endpoint policies and TTS interface; verified TTS configuration above remains authoritative.
- Package installation/version pinning and safe coexistence in the backend runtime.
- Native-speaker review and repair of clarification translations.

No backend endpoint, response contract, product UUID mapping or operation lifecycle is finalized by this document.

## Phase 12C.2 — multi-event ledger extraction (implemented extraction-only)

The actual `EntityExtractor` now makes one Gemini structured-output request for an utterance using `LedgerExtractionEnvelope`. This request can return an ordered tuple of up to 20 `LedgerEventExtraction` objects. A response with more than 20 events fails schema validation; the service does not truncate. Split a larger utterance or handle it through a future explicit continuation flow.

The supported event labels are `opening_stock`, `production`, `cash_sale`, `credit_sale`, `expense`, `credit_repayment`, `gift`, `damage`, and `physical_stock_observation`. Non-ledger routes remain represented as `cash_query`, `inventory_query`, `business_progress_record`, `order_feasibility`, `correction`, `cancellation`, `unsupported`, and `ambiguous`. Customer returns and supplier credit are returned as `unsupported` with an operation label, never remapped to a ledger movement.

### Exact extraction envelope

The Pydantic model is `sakhi_genai.genai.ledger_extraction.LedgerExtractionEnvelope`. It has `language: Language` and `events: tuple[LedgerEventExtraction, ...]` (1–20). Each event contains:

| Field | Type | Meaning |
|---|---|---|
| `event_type` | `LedgerEventType` | Event label above |
| `product_mention` | `str | None` | Original product wording; never a UUID |
| `quantity` | `str | None` | Plain base-10 exact representation |
| `unit` | `str | None` | Explicit unit wording |
| `unit_price`, `unit_selling_price`, `total_amount`, `stated_price`, `amount`, `paid_amount`, `remaining_amount`, `suggested_advance_amount` | `str | None` | Separate, explicit numeric facts |
| `price_basis` | `PriceBasis` | `unit`, `total`, or `unknown` |
| `payment_status` | `PaymentStatus` | `cash`, `credit`, `partial`, or `unknown` |
| `date_wording` | `str | None` | Original relative or absolute date phrase; not resolved |
| `source_evidence` | `str` | Required exact contiguous source quote |
| `field_evidence` | `dict[str, str]` | Per-field source quotes; locally checked against original text |
| `ambiguities` | `tuple[str, ...]` | Model-reported ambiguity; cannot authorize writes |
| `unsupported_operation` | `str | None` | Required only for unsupported event type |
| `correction_target`, `correction_value` | `str | None` | Correction description only |

Numeric values are required to be JSON strings matching non-negative plain base-10 syntax, such as `"20"`, `"150.00"`, or `"0"`. JSON numbers, exponent notation, commas, NaN, Infinity, negative values and malformed decimals fail Pydantic validation. Zero is distinct from `null`. There is no float conversion on the new path. Output `financial_facts` uses Python `Decimal` and serializes as strings. Every non-null fact requires matching `field_evidence`, and evidence strings must occur exactly in the source utterance; unverifiable evidence blocks ready status. The old `ExtractionResult` still uses floats and remains only as a compatibility fallback for injected Phase 12C.1 providers; production `EntityExtractor.extract_events()` does not use that fallback.

Example response for “I started with 50 bottles, made 20 more, and gave 3 as gifts.” (evidence shortened only for layout):

```json
{
  "language": "en",
  "events": [
    {"event_type":"opening_stock","product_mention":"bottles","quantity":"50","unit":"bottles","unit_price":null,"total_amount":null,"amount":null,"paid_amount":null,"remaining_amount":null,"payment_status":"unknown","date_wording":null,"source_evidence":"I started with 50 bottles","field_evidence":{"quantity":"50 bottles"},"ambiguities":[],"unsupported_operation":null,"correction_target":null,"correction_value":null},
    {"event_type":"production","product_mention":"bottles","quantity":"20","unit":"bottles","unit_price":null,"total_amount":null,"amount":null,"paid_amount":null,"remaining_amount":null,"payment_status":"unknown","date_wording":null,"source_evidence":"made 20 more bottles","field_evidence":{"quantity":"20 more bottles"},"ambiguities":[],"unsupported_operation":null,"correction_target":null,"correction_value":null},
    {"event_type":"gift","product_mention":"bottles","quantity":"3","unit":"bottles","unit_price":null,"total_amount":null,"amount":null,"paid_amount":null,"remaining_amount":null,"payment_status":"unknown","date_wording":null,"source_evidence":"gave 3 as gifts","field_evidence":{"quantity":"3"},"ambiguities":[],"unsupported_operation":null,"correction_target":null,"correction_value":null}
  ]
}
```

The outer `ExtractionResponseV1` keeps `original_utterance` exactly and emits each item as an `ExtractedEventV1` with stable `position`, `event_type`, `product_mention`, Decimal `quantity`, separate `financial_facts`, `source_evidence`, `field_evidence`, `unverifiable_evidence`, per-event validation status, missing fields, ambiguities, contradictions and a clarification question. Events are validated independently; aggregate fields are informational. If an evidence quote is not an exact substring of the original utterance, its field name is listed under `unverifiable_evidence` and that event is invalid rather than ready.

The complete response wrapper fields are: `schema_version: Literal["1.0"]`, `source_utterance_id: str | None`, `original_utterance: str`, `detected_language: Language`, `routing_category: Literal["business_event", "read_query", "correction", "cancellation", "unsupported", "ambiguous", "multiple_events"]`, `events: tuple[ExtractedEventV1, ...]`, plus aggregate `missing_fields`, `ambiguities`, `contradictions`, and `clarification_questions` tuples. Each output event contains `position: int`, compatibility-only `extraction: ExtractionResult | None`, `event_type: LedgerEventType | None`, `product_mention: str | None`, trusted-context-derived `resolved_product_reference_id: str | None`, `quantity: Decimal | None`, `unit: str | None`, `payment_status: PaymentStatus | None`, `order_operation: OrderOperation | None`, `order_reference_mention: str | None`, trusted-context-derived `resolved_order_reference_id: str | None`, `deadline_wording: str | None`, `backend_mapping_status`, `source_evidence: str | None`, `field_evidence: dict[str, str]`, `unverifiable_evidence: tuple[str, ...]`, `financial_facts: FinancialFactsV1`, `validation: ValidationResult`, `missing_fields`, `ambiguities`, `contradictions`, `clarification_question`, `correction_target`, `correction_value`, `relative_date_wording`, and `unsupported_operation`. `FinancialFactsV1` has nullable `Decimal` fields `quantity`, `unit_price`, `unit_selling_price`, `total_amount`, `stated_price`, `amount`, `paid_amount`, `remaining_amount`, `suggested_advance_amount`, `target_quantity`, and `available_quantity`. New Gemini results leave the legacy `extraction` field null so consumers do not accidentally rely on its float fields.

### Event and reconciliation behavior

Opening stock is not production. Cash and credit sales remain distinct, and an unstated payment mode must remain ambiguous. A stock count is `physical_stock_observation`, not a ledger movement. For “I counted 35 bottles today; two were gifted and three were damaged,” the output contains one observation, one gift and one damage event in that order. GenAI neither computes a discrepancy nor decides which explanations reconcile a count. The backend owns `ReconciliationCreate` and requires the active product UUID, a non-negative observation quantity and an instant; observation review and confirmation remain separate from ledger movements. Do not send a physical observation through `DraftFields.event_type`.

Clarification is calculated for each event. Examples of required extraction facts are product and quantity for opening/production/gift/damage/observation, a stated amount for an expense or credit repayment, and product/quantity plus at least one explicitly stated sale price fact for sales. One missing event does not erase another complete event. Questions identify the event type and first missing field. These are extraction requirements, not write authorization or final backend completeness rules.

### Backend mapping requirements and limits

The locally available backend source defines ledger event literals `opening_stock`, `production`, `cash_sale`, `credit_sale`, `gift`, `damage`, `expense`, `credit_repayment`, and `advance` in `backend/app/schemas/events.py`. Its `DraftFields` has `event_type`, `occurred_at`, `product_id`, `quantity`, and `amount`; it has no `unit_price`, `total_amount`, payment-status, or physical-observation draft fields. The backend's internal `DraftService.submit_extraction(...)` accepts its own `ExtractionResult(utterance_id, drafts)`, but the GenAI DTO is not that contract and must not be passed directly. A reviewed adapter is still required to select products, map Decimal input, represent date context, set estimated provenance, preserve issues and create one draft per event. For sale facts, the backend teammate must specify how unit price and/or explicit total map into backend `amount` and how contradictions are returned; GenAI does not calculate. `credit_repayment.amount` maps only after trusted event classification. Backend reconciliation, not a stock observation event, owns discrepancy calculation and review. No calls or writes are made by this extraction service.

The prompt includes English, Telugu-script, Romanized Telugu and code-mixed guidance. It preserves original source evidence and relative date wording. Synthetic mocked tests demonstrate schema and service behavior only; they do not establish live Gemini accuracy or native-speaker quality. A finite event cap, model event segmentation errors, ambiguous pronoun/product references, unsupported returns, product UUID resolution and backend mapping remain limitations. Multi-turn continuation and payment/order workflow redesign are outside this phase.

## Phase 12C.3 — payment semantics and order extraction (implemented, no execution)

### Payment facts and classification

The existing `PaymentStatus` enum is retained: `cash`, `credit`, `partial`, and `unknown`. Existing `cash_sale` and `credit_sale` event types remain and are validated against `cash` and `credit`. `partial_sale` represents a new sale explicitly partly paid. `sale` with `payment_status=unknown` represents a sale whose payment mode was not stated; the service requests clarification and never assumes cash. These combinations are validated so a cash event cannot carry credit status, etc. Credit repayment remains `credit_repayment`, distinct from a new sale. Actual order advance receipt uses `event_type=advance`; a suggestion/request is instead `order_feasibility` with `order_operation=advance_advisory` and may use `suggested_advance_amount`.

`quantity`, `unit_price`, `unit_selling_price`, explicit `total_amount`, transaction `amount`, actual `paid_amount`, explicit `remaining_amount`, and `suggested_advance_amount` are separate decimal-compatible values. All model values are plain decimal strings and are converted directly to `Decimal`. `null` means unknown/not stated; an explicitly stated `"0"` remains zero where that field permits it. A quantity and unit price without a stated total is extraction-complete; GenAI does not multiply or ask for a total. Backend owns multiplication, currency rounding, total validation, and contradiction responses. If unit price and explicit total disagree, all values and evidence remain unchanged.

Example cash sale with no explicit total:

```json
{"event_type":"cash_sale","product_mention":"bottles","quantity":"10","unit_price":"150","total_amount":null,"payment_status":"cash","source_evidence":"I sold 10 bottles at 150 rupees each in cash.","field_evidence":{"product_mention":"bottles","quantity":"10","unit_price":"150","payment_status":"cash"}}
```

Example partial sale:

```json
{"event_type":"partial_sale","product_mention":"bottles","quantity":"10","total_amount":"1500","paid_amount":"500","remaining_amount":null,"payment_status":"partial","source_evidence":"I sold 10 bottles for 1500; the customer paid 500.","field_evidence":{"product_mention":"bottles","quantity":"10","total_amount":"1500","paid_amount":"500","payment_status":"paid 500"}}
```

The remaining amount stays null. If payment mode is not stated, the question asks whether payment was cash, credit, or partial. A partial sale missing `paid_amount` asks what the customer actually paid. Repaid credit uses its transaction value in `amount`; no remaining balance is computed. The backend draft `EventFields` has only one `amount` per event and no partial-sale event or payment-split contract. Therefore `partial_sale`, generic `sale`, and any split-payment representation have `backend_mapping_status=adapter_required`; there is no automatic execution path. They must not be split into cash and credit events without a backend-approved atomic mapping.

### Order request schema and routing

Order extraction uses these internal fields on `LedgerEventExtraction`: `event_type`, optional `order_operation`, `product_mention`, `quantity` (order quantity), `unit_selling_price`, optional explicit `total_amount`, `deadline_wording`, `order_reference_mention`, and `amount` for an actual advance receipt. `suggested_advance_amount` is separate from actual transaction `amount`. There is no UUID field in the model schema.

| Extracted operation | Internal representation | Verified backend behavior |
|---|---|---|
| New feasibility check | `event_type=order_feasibility`, `order_operation=new_feasibility_check` | `POST /orders/check` accepts `OrderCheck(product_id, quantity, unit_selling_price, deadline)` and creates a pending order plus snapshot. It is mutating and must not be auto-called by extraction. |
| Existing order reassessment | `event_type=order_feasibility`, `order_operation=existing_order_reassessment` | `GET /orders/{id}/decision` reassesses pending or accepted orders without creating a new order or replacing the saved snapshot. |
| Acceptance request | `event_type=order_acceptance_request` | `POST /orders/{id}/accept` changes order status after backend checks; extraction only identifies the request. |
| Actual advance received | `event_type=advance`, `amount` contains the explicit received amount | `POST /orders/{id}/advance` requires an accepted order, a positive amount and an idempotency key. Backend enforces unpaid order limits and settlement conditions. |
| Advance recommendation/request | `event_type=order_feasibility`, `order_operation=advance_advisory`, optional `suggested_advance_amount` | No standalone advisory write. A recommendation from a backend decision must be kept separate from money received. |

For order feasibility, `order_operation` is `new_feasibility_check`, `existing_order_reassessment`, or `advance_advisory`. Acceptance and actual receipt are represented by their event types, avoiding a second redundant operation field. A deadline is retained verbatim; it is not resolved against the system clock. A unique trusted product match is performed only against backend-supplied `available_products` using exact normalized display-name/alias matching. The model receives no product IDs. Existing order references are resolved only against backend-supplied `available_orders`; the model receives no order IDs. A single eligible trusted order may resolve a deictic reference such as “that order.” Acceptance resolution requires pending status; advance receipt requires accepted status; reassessment permits pending or accepted. Ambiguous or absent matches produce a clarification requirement.

The backend must provide only owner-scoped active product references and relevant order references/statuses in `ExtractionContext`. `founder_id`, business/session IDs, product IDs and order IDs are never added to the Gemini prompt. `pending_draft` alone is not treated as an order record. If trusted catalogue/order context is missing, the service asks which active product or existing order is meant. No UUID is fabricated.

`backend_mapping_status` is an extraction warning: `ledger_event_type_known` means the event literal exists in the backend ledger schema; `adapter_required` means a reviewed mapping is needed; `reconciliation_required` is used for physical observations; `unsupported` is not mapped. It does not grant execution readiness. In particular, `POST /orders/check` is not a read-only check. There is no backend HTTP client/tool call in this internal extraction path.

### Response contract change and remaining integration work

The public `extract_utterance(...)` signature is unchanged. The `LedgerEventExtraction` schema adds `SALE`, `PARTIAL_SALE`, `ADVANCE`, `ORDER_ACCEPTANCE_REQUEST`, `OrderOperation`, explicit `unit_selling_price`, `deadline_wording`, `order_reference_mention`, and `suggested_advance_amount`. `ExtractionContext` adds `available_orders` containing trusted IDs, names, aliases and status. `ExtractedEventV1` adds resolved trusted product/order reference IDs, order operation/mention/deadline, and `backend_mapping_status`. Existing event `extraction` remains nullable for the exact-decimal multi-event path.

No GenAI-to-backend mapping for partial sales, payment splits, price-versus-total calculation input, or backend draft provenance is finalized. The backend must approve the adapter contract and exact behavior for contradictory amount facts, unit precision, order-check founder review, order acceptance confirmation and advance receipt confirmation. Until then, extraction completeness is not backend transaction readiness; this service makes no backend HTTP or speech calls and executes no operation.
