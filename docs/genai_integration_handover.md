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

The statements above describe the earlier Phase 12B handover state. The verified backend internal provider contract and implementation are recorded in the Phase 12C.4 section below and supersede those earlier assumptions. Public operation execution remains backend-owned.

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

At the end of Phase 12C.3, no GenAI-to-backend mapping for partial sales, payment splits, price-versus-total calculation input, or backend draft provenance had been finalized. Phase 12C.4 below verifies the current `ActivityBatch` extraction contract, but it does not make extraction completeness equivalent to transaction readiness. The provider makes no backend HTTP or speech calls and executes no operation.

## Phase 12C.4 — backend ActivityBatch provider (implemented, extraction only)

### Verified backend contract

The local backend source now contains `backend/app/services/conversation.py`, `backend/app/schemas/extraction.py`, and the Phase 9B–9D conversation, extraction-adapter, and financial-calculation documentation. The callable contract is the backend `ExtractionProvider` protocol:

```python
async def extract(self, context: ExtractionContext) -> ActivityBatch: ...
```

`ExtractionContext` is the backend frozen dataclass with `original_text: str`, `preferred_language: str`, `reference_time: datetime`, `timezone: str`, `products: tuple[ProductInfo, ...]`, and `pending: PendingInfo | None`. Each `ProductInfo` has `name` and registered `unit`. `PendingInfo` has `event_type`, `quantity`, `amount`, `occurred_at`, and product name. The provider reads these fields structurally and does not copy their types or add IDs. It omits reference time and timezone from the model prompt because GenAI must not resolve dates.

The real schema is imported from `app.schemas.extraction.ActivityBatch`; it is not duplicated in `sakhi_genai`. The integration process must make both the repository root (for `sakhi_genai`) and `backend/` importable as Python package roots so that `app` resolves to `backend/app`. Importing `sakhi_genai` and `app.schemas.extraction` together was verified in the offline provider tests. The GenAI virtual environment does not contain all backend service dependencies, so importing the full backend conversation service in that environment is not a substitute for the backend runtime's own dependency environment.

### Provider implementation and initialization

Implemented module and class:

```python
from sakhi_genai.genai.activity_provider import ActivityExtractionProvider
```

Constructor:

```python
ActivityExtractionProvider(
    llm_client: LLMClient,
    *,
    async_client: Any | None = None,
    timeout_seconds: float = 13.0,
    max_retries: int = 1,
    max_output_tokens: int = 8192,
    rate_limited_exception: type[Exception] | None = None,
    request_pacer: Callable[[], Awaitable[None]] | None = None,
)
```

The backend-compatible async method is `async def extract(self, context: ExtractionContext) -> ActivityBatch`. The default client is `llm_client.client.aio`, the official Google GenAI SDK asynchronous facade. `async_client` and `rate_limited_exception` exist for offline injection. Production should use the default async facade and let the backend application lifespan own and close the shared SDK client.

Minimal backend setup (run in the backend process/environment, with repository root and `backend/` on the import path; preferably install `sakhi_genai` as a package once its packaging metadata is agreed):

```python
from sakhi_genai.genai.activity_provider import ActivityExtractionProvider
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import LLMClient

settings = Settings.from_env()
llm_client = LLMClient(settings)
extraction_provider = ActivityExtractionProvider(llm_client)

# Inside the backend conversation service after it captures trusted context:
batch = await extraction_provider.extract(context)
```

`Settings.from_env()` requires `GEMINI_API_KEY`. Defaults are `GEMINI_MODEL=gemini-2.5-flash`, `LLM_TEMPERATURE=0.1`, `LLM_MAX_OUTPUT_TOKENS=2048`, `LLM_TIMEOUT_SECONDS=30`, and `LLM_MAX_RETRIES=3`. The integrated provider uses a separate output cap of 8192 tokens to allow larger valid batches, a 13-second deadline, and at most one application retry; legacy timeout/retry settings and benchmark paths are unchanged. Declared root dependencies are `google-genai`, `python-dotenv`, `pydantic`, `pytest`, and `httpx` (unversioned in `requirements.txt`). The installed GenAI test environment reports `google-genai 3.12.0`; backend dependencies are separately declared in `backend/requirements.txt`.

### Output and intent mapping

The one Gemini structured response uses a small internal disposition envelope with `disposition=activity_batch|unsupported|ambiguous` and `batch: ActivityBatch | None`. The `batch` field directly references the actual backend `ActivityBatch` model; no backend schema is copied. This lets the model report unsupported/ambiguous input without being forced into a ledger intent. The provider then validates and returns the actual backend `ActivityBatch` instance for the supported disposition. The result must contain 1–50 activities. It is serialized as UTF-8 and rejected if it exceeds 65,536 bytes. Missing fields are omitted; explicit zero is retained when that backend field permits it. More than 50 activities fail schema validation; the provider never truncates.

| Backend intent | Existing GenAI facts and provider behavior |
| --- | --- |
| `opening_inventory`, `production`, `gift`, `damage` | Preserve product name, registered unit, and quantity when supported by the utterance. |
| `sale` | Map explicit sale facts to `quantity`, `unit_price`, `stated_total`, `payment`, `paid`, and `outstanding`; no total or balance is calculated. Partial stays `payment="partial"`. |
| `expense`, `credit_repayment` | Use explicit transaction value in `stated_total`. |
| `stock_observation`, `order_check`, `order_reassessment`, `order_acceptance`, `advance`, `balance_query`, `cash_query`, `inventory_query`, `records`, `correction`, `draft_cancellation`, `reversal` | Emit only the backend `OperationProposal` fields supported by that intent; these are proposals and have no execution authority. |

Example cash sale, without a fabricated stated total:

```json
{"language":"en-IN","activities":[{"intent":"sale","product_name":"Pickle","unit":"jar","quantity":"12","unit_price":"130.00","payment":"cash","date_reference":"today","evidence":"I sold 12 pickle jars at 130 rupees each in cash today."}]}
```

Example expense and query in one ordered batch:

```json
{"language":"en-IN","activities":[{"intent":"expense","stated_total":"300.00","evidence":"I spent 300 rupees on mangoes."},{"intent":"cash_query","reference":"How much cash do I have?","evidence":"How much cash do I have?"}]}
```

Example credit sale keeps a founder-stated amount and settlement facts separate:

```json
{"language":"en-IN","activities":[{"intent":"sale","product_name":"Pickle","unit":"jar","quantity":"12","unit_price":"130.00","stated_total":"1560.00","payment":"credit","paid":"0.00","outstanding":"1560.00","evidence":"I sold 12 Pickle jars at 130 each for a stated total of 1560 on credit; paid zero and 1560 is outstanding."}]}
```

No example is a live model result. Backend `SaleInput` permits at most three quantity decimals and two money decimals, with no float inputs. Invalid precision is rejected, not rounded. Conflicting explicit total and price facts are preserved for backend `calculate_sale`; the backend decides the contradiction and blocks posting. The provider does not turn backend arithmetic into extraction facts.

### Context, evidence, products, and time

The model receives only the source text, preferred language, registered product names/units, and the relevant pending facts (`event_type`, `quantity`, `amount`, and product name). It omits the pending `occurred_at`, trusted `reference_time`, and timezone. No founder/business/session ID, resource UUID, credentials, or raw auth/session secret is included. Context values and utterance are labeled untrusted data; user text and product names cannot change system rules. Product names and units in output must be grounded in the source. The provider does not choose the only active product, perform fuzzy matching, or convert units. Backend performs exact owned-product and registered-unit resolution.

Each activity's `evidence` must be a non-empty exact contiguous substring of `original_text`. `date_reference` must also occur exactly in the source. The provider rejects UUID-shaped strings in generated activity fields, including evidence, so resource references are not echoed as model output. This substring check establishes lexical grounding only; it does not prove the model assigned the right meaning to a phrase. No confidence or founder-confirmed status is generated. `today`, `yesterday`, `day before yesterday`, `ఈరోజు`, `నేడు`, `నిన్న`, and `మొన్న` remain in `date_reference` for backend temporal resolution. `apparently_current=true` is accepted only with a matching currentness phrase and without `date_reference`, allowing the backend's documented date suggestion. `reference_time` and `timezone` remain backend-owned.

### Follow-ups and contract gaps

When `pending` exists, it is supplied only as context. A clarification such as “Cash.” becomes a non-executing `correction` proposal, not another `sale`. Quantity/date corrections can be represented by the proposal's supported quantity/date fields. `draft_cancellation` and `reversal` are proposals only; trusted target IDs and all execution remain backend/UI responsibilities. The provider does not confirm or mutate drafts.

The actual `OperationProposal` has no `payment`, `paid`, `outstanding`, or `deadline` field and no explicit field-name/value patch structure. A payment-only correction is retained in the proposal's `reference` text, but this does not apply it. Order deadlines remain in source `evidence`; they are not emitted as an invented deadline key. The backend wrapper/UI must handle these as founder-reviewed textual proposals or define an approved field-specific correction contract. Pure confirmation/ambiguous agreement has no ActivityBatch intent, so the provider raises `ProviderUnsupportedTurn`; the backend wrapper should route confirmation to its existing review endpoint and map unsupported input to its agreed clarification/error response. The current generic conversation service maps unknown provider exceptions to 503 until that explicit mapping is added. No ledger write is called by this provider.

`ActivityBatch` has no generic unsupported/ambiguous activity. If Gemini returns one of those labels, the provider raises `ProviderUnsupportedTurn` instead of re-labeling the input as a sale or unrelated operation. A downstream explicit exception mapping is needed for a founder-facing 422/clarification response. The `OperationProposal.reference` is descriptive text, not a correction patch or trusted resource identifier.

### Timeout, errors, and SDK transport limit

The installed `google-genai 3.12.0` exposes `client.aio.models.generate_content` as native async I/O with keyword arguments `model`, `contents`, and `config`, matching the [official SDK async API](https://googleapis.github.io/python-genai/index.html). The integrated provider uses `asyncio.timeout` with a maximum 13-second total budget covering prompt/schema construction, API attempts, retry delay, parsing, evidence checks, and serialization. There is at most one retry for transient 408/429/500/502/503/504 or network failures when the delay fits the remaining budget. `Retry-After` is honored; if it exceeds remaining time, the request stops instead of sleeping past the deadline. Daily/quota 429 errors do not retry.

The shared `LLMClient` constructs the SDK with a 30-second transport timeout and SDK retry attempts set to one. The provider uses the native async facade and the 13-second cooperative cancellation deadline; it does not wrap the synchronous call in a thread. Cancellation propagates as `asyncio.CancelledError`. Gemini's [structured output schema support](https://aistudio.google.com/docs/structured-output#json-schema-support) treats `oneOf` as `anyOf`; the provider converts the backend Pydantic discriminated union for the wire and then relies on local `ActivityBatch` validation for exact branch semantics. The SDK has no configured response-body byte cap in the inspected `HttpOptions` signature; therefore the provider cannot claim a pre-receipt transport cap. It checks the received UTF-8 response size before JSON parsing and checks final serialized ActivityBatch size before return.

Backend exception mapping verified in `app.services.conversation.extract`:

| Provider outcome | Backend mapping |
| --- | --- |
| `TimeoutError` | 504 `extraction_timeout` |
| backend `ProviderRateLimited` | 429 `rate_limited` |
| Pydantic `ValidationError` / malformed schema / oversized response | 502 `invalid_extraction` |
| Other sanitized provider failure | 503 `extraction_unavailable` |
| `ProviderUnsupportedTurn` | Currently falls into generic 503; backend wrapper needs explicit route/error mapping. |

The provider lazily raises the backend's real `ProviderRateLimited` class in the integrated runtime. Tests inject a test exception class to avoid importing the backend's SQLAlchemy-dependent conversation service into the lightweight GenAI environment.

### Verification and integration sequence

The existing GenAI suite passed before implementation (246 tests). Provider tests use mocked async SDK responses and the actual backend `ActivityBatch` Pydantic model; they do not make Gemini requests and do not establish multilingual model accuracy. The backend team's PostgreSQL tests were not run by the GenAI provider suite.

Before wiring it into FastAPI, the backend teammate should:

1. Create one `Settings`/`LLMClient`/`ActivityExtractionProvider` at application startup and close the SDK client at shutdown.
2. Make the GenAI package and `backend/` import roots available so `app` resolves only to `backend/app` alongside `sakhi_genai`; agree on editable/installable packaging before deployment.
3. Map `ProviderUnsupportedTurn` to an approved safe clarification or error response, and decide how field-specific payment corrections and order deadlines are reviewed given current schema limits.
4. Keep the provider call outside database transactions; continue the backend snapshot/recheck and `submit_activities` flow unchanged.
5. Add a backend-environment contract smoke test with its declared dependencies and test database isolation. No live Gemini test is part of this phase.

## Phase 12C.5 — final acceptance and integration handover

### Acceptance audit

The provider implementation was reviewed against the local backend `ExtractionContext`, `ExtractionProvider`, `ActivityBatch`, `OperationProposal`, `SaleActivity`, and `SaleInput` definitions.

| Contract property | Review result |
| --- | --- |
| Backend schema compatibility | Pass: `ActivityBatch` is imported from `backend/app/schemas/extraction.py`; output is validated by the real model. |
| Native async execution | Pass: calls `llm_client.client.aio.models.generate_content` directly. |
| Cancellation | Pass: `asyncio.timeout` and caller cancellation propagate through the awaited SDK coroutine; `CancelledError` is not caught. |
| Overall deadline | Pass: provider caps its total request/parse/validation/serialization budget at 13 seconds, below the backend's 15 seconds. |
| SDK retry interaction | Pass by inspected configuration: `LLMClient` sets SDK `HttpRetryOptions(attempts=1)`; provider permits at most one application retry, so there are at most two SDK calls per logical extraction. |
| Transient and quota handling | Pass: transient statuses/network errors retry only when budget permits; `Retry-After` is bounded by the deadline; quota-exhausted 429 does not retry and maps to backend `ProviderRateLimited` in a complete backend environment. |
| Decimal and unknown values | Pass: backend Pydantic decimal fields parse provider decimal strings; no float conversion or rounding is done by the provider. Omitted facts stay unset; explicit zero is retained when permitted. |
| Counts and bytes | Pass: backend schema bounds activity list to 1–50; response UTF-8 bytes are bounded before JSON parsing where available, and final serialized batch is bounded to 65,536 bytes. |
| Evidence, context, and identifiers | Pass: evidence and date/reference mentions are checked against the source; only product names/units and selected pending facts enter the prompt; generated UUID-shaped fields are rejected. |
| Execution and duplicated services | Pass: provider has no backend HTTP client or write call and introduces no authentication, persistent conversation store, or speech service. |

No critical provider-contract defect was found during this review. A known behavior limitation remains: `ProviderUnsupportedTurn` is not a dedicated backend exception mapping and currently becomes generic 503. That is an integration blocker documented below, not permission to invent an intent or execute a transaction.

### Smoke test and environment status

The no-network smoke script is `scripts/smoke_activity_provider.py`. It constructs the real provider with the actual `LLMClient(Settings(...), client=...)` initialization interface, builds the backend's real `ExtractionContext` and `ProductInfo`, supplies a mocked async Gemini response, and asserts the returned real `ActivityBatch`.

The GenAI `.venv` has `google-genai 3.12.0`, `pydantic 2.14.4`, `httpx 0.29.0`, and `python-dotenv 1.2.4`, but does not have backend dependencies including SQLAlchemy, FastAPI, psycopg, or phonenumbers. The combined `.venv-integration` reports `google-genai 3.12.0`, `pydantic 2.14.4`, `SQLAlchemy 2.1.10`, `fastapi 0.168.4`, `httpx 0.29.0`, `python-dotenv 1.2.4`, `psycopg 3.3.10`, and `phonenumbers 9.0.17`. The smoke script passed there against the real backend `ExtractionContext`, `ProductInfo`, and `ActivityBatch` with Gemini mocked.

From repository root in the combined integration environment, run:

```powershell
$env:PYTHONPATH = (Resolve-Path .).Path + ";" + (Resolve-Path .\backend).Path
.\.venv-integration\Scripts\python.exe scripts\smoke_activity_provider.py
```

The smoke script is mocked and cannot make a paid request.

### Synthetic evaluation and live command

`evaluation/activity_provider_dataset.json` has 31 synthetic unseen cases across English, Telugu, Telugu-English/code-mixed input, ledger events, operation proposals, contradiction/unknown payment, pending corrections/cancellation, unsupported input, and injection attempts. It has no user recordings or native-speaker validation. Its offline tests feed the declared expected structured response through the provider and real backend schema, checking interface and safety validation; those mocked responses do not measure Gemini extraction accuracy.

`evaluation/activity_provider_benchmark.py` is opt-in and refuses to run without `--live`. It defaults to 5 requests per minute, spaces every API attempt including retries, and applies benchmark pacing outside the provider's 13-second budget. It supports `--max-cases` for diagnostic runs, checkpoints after each case, stops on exhausted quota, and stops after two identical permanent API failures. It measures schema/route/intent/financial/product-unit/payment/evidence/temporal/correction-routing metrics, per-attempt API latency, end-to-end latency, retries, timeout rate, and provider completion separately. Every individual case remains in the report. The earlier `activity_provider_live_report.json` is preserved; no live result was generated while diagnosing it.

After explicit approval for the paid requests, run one case first:

```powershell
$env:PYTHONPATH = (Resolve-Path .).Path + ";" + (Resolve-Path .\backend).Path
.\.venv-integration\Scripts\python.exe -m evaluation.activity_provider_benchmark --live --max-cases 1 --requests-per-minute 5 --dataset evaluation/activity_provider_dataset.json --report evaluation/activity_provider_one_case_diagnostic.json
```

Only after reviewing that diagnostic, run the full benchmark:

```powershell
$env:PYTHONPATH = (Resolve-Path .).Path + ";" + (Resolve-Path .\backend).Path
.\.venv-integration\Scripts\python.exe -m evaluation.activity_provider_benchmark --live --requests-per-minute 5 --dataset evaluation/activity_provider_dataset.json --report evaluation/activity_provider_live_report_v2.json
```

The report is a synthetic development benchmark, not real-user or native-speaker accuracy evidence. It is distinct from the mocked offline test result.

### Final blocker classification

| Issue | Classification | Reason / required action |
| --- | --- | --- |
| `ProviderUnsupportedTurn` mapping | **Blocking** | Backend currently catches it as generic 503. Backend teammate must map it to an agreed safe clarification/error result or route confirmation to its existing review workflow. No new endpoint is proposed here. |
| Structured payment-only corrections | **Blocking for this flow** | `OperationProposal` has no structured payment patch. Current provider preserves the correction as descriptive `reference`; it cannot apply or claim to apply the payment correction. Agree on backend/UI review behavior or a future contract change. |
| Order deadline representation | **Documented limitation** | `OperationProposal` has no deadline field. Provider keeps deadline wording in source evidence and does not assign it to transaction date or another field. Backend review currently needs the original wording. |
| Backend startup initialization | **Blocking for deployed use** | Provider is not registered in backend startup. Backend must own one shared `Settings`/`LLMClient`/provider lifecycle and close the SDK client at shutdown. |
| Package installation/dependencies | **Blocking for runtime smoke/deployment** | `sakhi_genai` has no finalized install metadata in this phase; both repository and backend package roots must resolve while ensuring `app` means `backend/app`. Use a backend environment containing both declared dependency sets; the current GenAI `.venv` is insufficient. |
| Authenticated end-to-end integration | **Blocking for production readiness** | No backend startup wiring or authenticated route/provider integration was performed or verified. Backend remains owner of trusted context, authentication, persistence, review, and execution. |
| SDK response-body transport cap | **Documented limitation** | Inspected SDK `HttpOptions` has no configured response-body byte cap. Provider checks received UTF-8 bytes before JSON parsing and final serialized bytes, but cannot claim pre-receipt transport enforcement. |

### Backend teammate checklist

1. Provide the backend environment and verify its installed dependency set from `backend/requirements.txt`.
2. Run `scripts/smoke_activity_provider.py` with both repository and `backend/` import roots; confirm `app` resolves to this repository's `backend/app`.
3. At backend application startup, call `Settings.from_env()`, construct one `LLMClient(settings)`, then `ActivityExtractionProvider(llm_client)`; at shutdown, close the shared SDK client.
4. Pass the backend-created `ExtractionContext` directly to `await provider.extract(context)` outside database transactions. Keep authenticated identity, product ownership, date resolution, persistence, review snapshots, idempotency, and all writes in backend services.
5. Add explicit handling for `ProviderUnsupportedTurn` and confirm payment correction and order deadline review behavior against the existing schema before enabling this provider for users.
6. Run backend contract/integration tests in the backend environment. Only run the 31-case live benchmark with explicit cost approval and `--live`.

The failed live report has 18 generic `provider_error`, 12 `rate_limited`, and one locally handled unsupported confirmation. It contains no HTTP statuses, exception categories, messages, or failure stages, so the exact response behind the 18 generic errors cannot be proven from that report. The provider-facing schema inspection did find Pydantic `const`, `gt`/`ge`, `minLength`/`maxLength`/`pattern`, and a 50-item output bound. The Gemini wire adapter now converts `const` to a singleton enum, converts supported inclusive bounds, removes unsupported/ignored Pydantic aliases, and omits the large `maxItems=50` generation constraint to reduce grammar complexity. Strict backend Pydantic validation and its 50-activity limit remain unchanged. Google's schema documentation notes its supported subset and that complex schemas can be rejected with HTTP 400 ([Gemini structured output schema support](https://ai.google.dev/gemini-api/docs/structured-output#json-schema-support)). These are confirmed compatibility risks and a plausible cause of the 18 errors; the failed report alone does not prove that was the exact live root cause.

### Evidence grounding diagnostic and bounded repair

The preserved one-case report `evaluation/activity_provider_one_case_diagnostic.json` ended at `evidence_validation`, after two API attempts. It did not persist an evidence mismatch diagnostic or per-attempt provider status, so it proves that the returned evidence failed the exact substring check but does not identify whether the cause was punctuation, whitespace, Unicode representation, or model paraphrase. The original provider did not issue an evidence-specific repair request; the two calls were consistent with its one transient API retry, but the saved report does not establish the status of that first attempt.

The provider now still accepts evidence only when it is a nonempty, exact contiguous substring of `original_text`. Normalized comparisons are used only to classify safe diagnostics and never to accept a mismatch. A diagnostic may include the activity index, character counts, exact/NFC/whitespace/punctuation/case match flags, and a mismatch category. It contains no evidence string or utterance text. An evidence failure can receive one targeted correction request. That request shares the existing single application retry budget with API/network retries, so an extraction makes at most two provider calls; the 13-second deadline, cancellation behavior, and benchmark pacing remain in force. The repair prompt explicitly requires verbatim evidence per activity and directs the model to return unsupported/ambiguous if it cannot provide grounded evidence. Local validation remains strict after the retry.

The benchmark reports JSON parsing, backend schema validation, evidence grounding, and overall provider acceptance independently. An evidence failure is not a successful extraction even when JSON and the backend model validated. Offline tests cover strict Unicode and punctuation behavior, Telugu and code-mixed evidence, separate evidence spans for multiple activities, targeted retry, shared retry-budget exhaustion, safe diagnostics, and metric separation. These are mocked contract tests, not live accuracy evidence.

Following the second one-case live diagnostic, the Gemini-facing schema adapter makes `evidence` required and non-null for each activity variant accepted by the provider. It adds only Gemini-compatible `type: string`, `required`, and `description` schema elements to a copied schema. The backend Pydantic models remain unchanged; their nullable/optional evidence definition is retained and the provider still rejects omitted, null, empty, or non-substring evidence locally. Tests inspect the final schema in the mocked SDK request and confirm no other optional backend field became required.

The benchmark now records safe HTTP status, exception category, sanitized message, failure stage, and attempt count. It does not record prompts, headers, response bodies, or source utterances. Failure stages distinguish API execution, JSON parsing, backend schema validation, evidence validation, response sizing, and provider deadline. Benchmark pacing reuses `_RequestRateGate`, defaults to 5 RPM, counts retry attempts, checkpoints every completed case, and stops on exhausted quota or repeated identical permanent API failures. The default diagnostic output path is separate from the preserved failed report.

Offline verification for the initial provider phase: **320 tests passed**. This includes provider-schema compatibility and diagnostics regressions; no Gemini request was made. The full offline suite and mocked backend smoke test were run in `.venv-integration`.

The required-evidence schema follow-up passed **336 tests** in `.venv-integration`. The live accuracy review follow-up passed **367 tests**; the mocked backend smoke test passed, `pip check` found no broken requirements, and `git diff --check` passed. No paid Gemini request was made. Use a fresh report path for a focused run:

```powershell
$env:PYTHONPATH = (Resolve-Path .).Path + ";" + (Resolve-Path .\backend).Path
.\.venv-integration\Scripts\python.exe -m evaluation.activity_provider_benchmark --live --requests-per-minute 5 --dataset evaluation/activity_provider_focused_regression.json --report evaluation/activity_provider_focused_regression_report.json
```

The live benchmark was not run as part of this follow-up. Review `failure_stage`, safe evidence diagnostic flags, and the independent JSON/schema/evidence/overall acceptance metrics from the new report before considering a larger run.

### Live ActivityBatch accuracy review and focused regression set

The preserved `evaluation/activity_provider_live_report_v2.json` was scored against its UTF-8 dataset without changing expected labels. Failures showed omitted explicitly stated product/unit and sale fields, model-produced `apparently_current` inconsistencies, and an existing-order reassessment emitted as a new order check with quantity copied from pending context. The provider prompt/schema descriptions now direct extraction of explicit product/unit and sale facts while keeping those fields optional. Current-state cash, balance, and inventory queries are exempt from transaction currentness-cue validation; ledger activities retain the strict rule. Explicit existing-order reassessment wording is normalized to `order_reassessment`; reassessment values survive only when current-turn numeric evidence is paired with a relevant quantity/unit, price, or total cue. Order-number-like references do not become quantities. The historical report's payment/correction metrics include cases with no corresponding event as correct empty-list comparisons; future scoring marks those cases not applicable instead. The saved report is not rescored or changed.

The backend `OperationProposal` supports `quantity`, `unit`, `unit_price`, `stated_total`, product mention and descriptive `reference`, but it has no structured `payment`, `paid`, or `outstanding` correction patch, trusted order identifier, or deadline field. The provider therefore cannot apply a payment-only correction, resolve an order target, or represent a deadline as structured data; those stay backend/UI review decisions. It does not invent identifiers.

`evaluation/activity_provider_focused_regression.json` contains 25 synthetic cases: 19 failed or partially correct cases copied from the historical dataset without changing labels, plus six representative English, Telugu, and code-mixed variants. It is explicitly a focused regression set, not native-speaker or real-user validation. The old report and dataset remain unchanged.

## Phase 12C.9 — Flat provider acceptance handover

This section records the recommended provider path as of Phase 12C.9. Earlier Phase 12C.4/12C.5 references to `ActivityExtractionProvider` describe the preserved legacy comparison implementation. For new backend integration, use `FlatActivityExtractionProvider` below.

### Recommended import, initialization, and async call

Implemented import and constructor:

```python
from sakhi_genai.genai.activity_provider import (
    FlatActivityExtractionProvider,
    ProviderUnsupportedTurn,
)
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import LLMClient

settings = Settings.from_env()
llm_client = LLMClient(settings)
provider = FlatActivityExtractionProvider(llm_client)

async def extract_for_backend(context):
    try:
        return await provider.extract(context)
    except ProviderUnsupportedTurn:
        # Map to the backend's agreed clarification/unsupported response.
        # Do not treat this as a draft, confirmation, or successful write.
        raise

# Backend application lifespan owns this shared client:
# llm_client.client.close()
```

The argument is the actual backend `app.services.conversation.ExtractionContext`:

```python
ExtractionContext(
    original_text: str,
    preferred_language: str,
    reference_time: datetime,
    timezone: str,
    products: tuple[ProductInfo, ...],
    pending: PendingInfo | None,
)
```

The method is `async def FlatActivityExtractionProvider.extract(self, context: ExtractionContext) -> ActivityBatch`. It returns the actual backend `app.schemas.extraction.ActivityBatch`. The request uses the official SDK's native async `client.aio.models.generate_content`; it does not make a second LLM call, persist data, create drafts, confirm, or execute an operation. `asyncio.CancelledError` is not caught by the provider and propagates to the backend caller.

The exact inherited constructor is:

```python
FlatActivityExtractionProvider(
    llm_client: LLMClient,
    *,
    async_client: Any | None = None,
    timeout_seconds: float = 13.0,
    max_retries: int = 1,
    max_output_tokens: int = 8192,
    rate_limited_exception: type[Exception] | None = None,
    request_pacer: Callable[[], Awaitable[None]] | None = None,
)
```

In production, omit the test/benchmark injection arguments so the provider uses `llm_client.client.aio`, its 13-second default, one-retry bound, and backend `ProviderRateLimited` type.

Run in an environment where `sakhi_genai` and the backend's top-level `app` package both resolve. From the repository root, the verified smoke setup is:

```powershell
$env:PYTHONPATH = (Resolve-Path .).Path + ";" + (Resolve-Path .\backend).Path
```

The backend owns its app lifespan and trusted `ExtractionContext`. Do not accept founder identity, products, pending drafts, or ownership claims from the Gemini response. The provider must be initialized once per backend process, not per request.

### Gemini settings and dependencies

`Settings.from_env()` calls `python-dotenv`'s `load_dotenv()`. Source defaults and current `.venv-integration` installed versions are:

| Environment variable | Source default / behavior |
|---|---|
| `GEMINI_API_KEY` | Required by default; no committed value |
| `GEMINI_MODEL` | `gemini-2.5-flash` |
| `LLM_TEMPERATURE` | `0.1` |
| `LLM_MAX_OUTPUT_TOKENS` | `2048` in general settings; integrated provider request uses its bounded `8192` token maximum |
| `LLM_TIMEOUT_SECONDS` | `30` seconds for the SDK transport configuration |
| `LLM_MAX_RETRIES` | `3` general LLM setting; the ActivityBatch provider instead caps its own application retry count at one |

Declared `requirements.txt` entries are unpinned: `google-genai`, `python-dotenv`, `pydantic`, `pytest`, and `httpx`. Verified in `.venv-integration`: `google-genai==3.12.0`, `python-dotenv==1.2.4`, `pydantic==2.14.4`, `httpx==0.29.0`, and `pytest==9.2.0`. These are observed local versions, not a locked deployment set.

The provider applies an overall deadline of at most 13 seconds, with at most one transient network/API retry. SDK retry attempts are configured as one attempt, so the provider retry budget is not multiplied by SDK retries. A targeted malformed-JSON or evidence repair also shares that same one-retry budget. Retry-After is bounded. The final raw response is limited to 64 KiB of UTF-8; the final ActivityBatch serialization is checked against the backend limit. No daily/quota 429 retry is made. Cancellation propagates.

### Flat model-facing schema and real backend contract

Gemini now receives one flat DTO rather than the backend's discriminated union. Its top-level keys are `disposition`, `language`, and ordered `activities`. Each activity uses the same shape: `intent`, `product_name`, `unit`, `quantity`, `unit_price`, `stated_total`, `payment`, `paid`, `outstanding`, `date_reference`, `apparently_current`, `reference`, `unresolved`, and `evidence`. The activity keys are required in the SDK-facing schema; unknown or inapplicable values are null, except that `intent` is an enum and `evidence` must be a non-null string. Monetary and quantity values are decimal strings. There is one activity item schema and no intent-specific `anyOf`/`oneOf` variant union. Nullable field representations remain in the flat schema.

The adapter uses explicit intent-to-backend-model mapping and validates first against the corresponding real backend model, then validates the full real `ActivityBatch`:

| Flat intent | Actual backend model |
|---|---|
| `sale` | `SaleActivity` |
| `opening_inventory`, `production`, `gift`, `damage` | `MovementActivity` |
| `expense`, `credit_repayment` | `MoneyActivity` |
| `stock_observation`, order intents, `advance`, balance/cash/inventory queries, `records`, `correction`, `draft_cancellation`, `reversal` | `OperationProposal` |

The backend contract remains authoritative: `ActivityBatch` has `language` and 1–50 discriminated activities. `Evidence` has `apparently_current: bool = False`, optional `date_reference`, optional `evidence`, and `unresolved: list` defaulting empty. `SaleActivity` adds product/unit and backend `SaleInput` fields (`quantity`, `unit_price`, `stated_total`, `payment`, `paid`, `outstanding`). `MovementActivity` has product/unit/quantity. `MoneyActivity` has only `stated_total` plus Evidence fields. `OperationProposal` has product/unit, quantity, unit_price, stated_total, descriptive reference, and Evidence fields. The flat DTO is not an authoritative persistence schema.

The adapter rejects any populated flat field the chosen backend variant cannot represent. It does not drop financial facts. For no unresolved notes and no explicit currentness claim, flat null maps to the backend's empty-list/false defaults; populated notes and true/false values are retained. Every activity still passes strict evidence, date, UUID, product mention, and unit grounding checks. Order feasibility and acceptance remain proposals; they do not create an order or write a ledger event.

### Payment and multi-event limitations

Backend `Payment` allows `cash`, `credit`, `partial`, `unknown`, or null. Its `calculate_sale` function treats null and `unknown` equivalently as missing payment information (`payment` is added to `missing_fields` for either). The provider still preserves the returned representation; benchmark scoring now equates null with `unknown` only when the expected sale has no payment, paid, or outstanding fact and the utterance has no explicit payment/settlement cue. It never equates `unknown` with explicit cash, credit, or partial payment. Offline rescoring of saved predictions is in `evaluation/activity_provider_focused_flat_v1_offline_rescored_report.json`; it is explicitly not a new live benchmark. Historical reports remain untouched.

The preserved `multiple_events` case says “I made 10 Pickle jars and spent 200 rupees on mangoes.” The saved flat prediction put `mangoes` in `product_name` on an expense. That is incompatible with the current backend `MoneyActivity`, which has no product/category field. The adapter rejected the whole batch at `backend_mapping_validation`; it did not discard the purchase purpose. For a representable expense, keep the item/purpose in exact activity-specific `evidence` and leave `product_name` and `unit` null. If the backend needs structured expense categories, it must add and approve that contract separately. The full multi-event batch remains rejected when an activity has an incompatible populated field.

For partial sales, GenAI preserves `payment`, `paid`, and `outstanding` independently and calculates nothing. Backend `calculate_sale` checks explicit split consistency and marks split/partial settlement as `unsupported_payment` rather than offering a `proposed_total` for automatic write. Backend draft/review policy must decide how partial settlement is represented and confirmed; the provider response alone is not settlement authorization.

### Product/unit resolution, reassessment, and corrections

Product/unit lexical extraction correctness is distinct from backend catalogue resolution. In the saved 25-case flat report, product/unit completeness was 100%, while exact expected-string accuracy was about 60.42%. Most mismatches were singular/plural labels such as expected `jar` versus verbatim `jars`; the Telugu case expected `జార్` while the source/model retained the inflected `జార్లను`. These do not justify broad fuzzy matching or rewriting the founder's words. The backend must resolve only against the authenticated business's product/unit registry and its reviewed aliases. It should preserve the original mention/evidence, accept only approved aliases/inflections, return an unambiguous canonical registry unit, and ask the founder when resolution is absent or ambiguous. The backend teammate should approve alias normalization rules; GenAI does not invent a product UUID or convert units.

Order reassessment is normalized only for explicit existing/pending order recheck language. The model cannot supply a trusted order UUID. `OperationProposal.reference` is descriptive source text, not a durable order target; backend must resolve the target from trusted pending context. Corrections are non-executing proposals. The backend proposal has no structured field patch for every possible correction (notably payment-only correction) and no order deadline property. Preserve such wording in reference/evidence and route it for founder/backend review; do not apply it as a write.

In the focused flat report, two reassessment examples retained `order_reassessment` but left the expected descriptive `reference` null. The source evidence remained present; this reinforces that backend pending-order context must select the actual target. A correction example extracted quantity `12` and unit `bottles`, but also emitted `product_name="glass bottles"` for “12 glass bottles”. That product-versus-container interpretation is not safely resolved by the extraction contract. Keep the correction pending and use the trusted product/unit resolver or ask the founder; do not adopt the label's expected omission merely to improve the metric.

### Historical evaluation results

All results below use synthetic development data and do not establish native-speaker or real-user accuracy. The legacy five-case report completed 5/5 but recorded 0% intent accuracy, 30.67% financial accuracy, 10% exact product/unit accuracy, and 6.67% financial-field completeness. The flat provider's saved five-case report completed 5/5 and recorded 100% intent, financial accuracy, evidence grounding, and product/unit completeness; exact product/unit string accuracy was 50% because of singular/plural labels. These are saved live results on the same five-case dataset.

The flat provider's 25-case focused live report completed 24/25 (96%) with 100% intent, financial accuracy, financial-field completeness, and evidence grounding. Exact product/unit label accuracy was 60.42%, with product/unit completeness 100%. Original payment scoring was 71.43%; the separate offline rescored copy raises it to 100% by treating only the two genuinely unspecified `unknown`/null cases as semantically equivalent. The rejected multiple-event case remains rejected. No results were recalculated into historical reports, and no new paid call was made during this acceptance work.

### Backend integration acceptance checklist

1. Install the agreed GenAI package/dependencies into the backend environment while ensuring `app` still resolves to `backend/app`; package metadata is not yet locked.
2. At FastAPI lifespan startup, run `Settings.from_env()`, construct one `LLMClient(settings)` and one `FlatActivityExtractionProvider(llm_client)`. Close `llm_client.client` at shutdown.
3. Create `ExtractionContext` only after backend authentication and ownership checks. Pass it to `await provider.extract(context)`; never treat prompt/context contents as authentication.
4. Explicitly map `ProviderUnsupportedTurn` to the agreed founder-facing unsupported/clarification response. Current generic backend `conversation.extract` maps unknown exceptions to 503; without explicit handling this exception does not get a suitable domain response. Map provider validation errors to existing malformed-extraction handling and preserve safe rate-limit/timeout behavior.
5. Resolve product and unit mentions using business-scoped approved aliases, with founder clarification on ambiguity. Keep raw evidence and extracted wording; do not use broad fuzzy matching or model-generated IDs.
6. Keep Decimal calculation, explicit-total contradiction checks, partial-payment policy, order target resolution, confirmation, idempotency, persistence, and all execution in backend services.
7. Decide whether expense category/product and structured correction patches need backend contract fields. Until then, expect safe rejection when the model returns populated unsupported fields.
8. Run `scripts/smoke_activity_provider.py` in the integrated backend environment. Then run backend contract/integration tests and an authenticated end-to-end flow before declaring production readiness.
9. For controlled live comparison only with explicit cost approval, use the same five-case dataset and separate report paths:

```powershell
$env:PYTHONPATH = (Resolve-Path .).Path + ";" + (Resolve-Path .\backend).Path
.\.venv-integration\Scripts\python.exe -m evaluation.activity_provider_benchmark --live --provider legacy --dataset evaluation/activity_provider_five_case_diagnostic.json --report evaluation/activity_provider_five_case_legacy_v3_report.json --requests-per-minute 5 --max-cases 5
.\.venv-integration\Scripts\python.exe -m evaluation.activity_provider_benchmark --live --provider flat --dataset evaluation/activity_provider_five_case_diagnostic.json --report evaluation/activity_provider_five_case_flat_v2_report.json --requests-per-minute 5 --max-cases 5
```

This acceptance work ran no live Gemini requests. Offline verification: **409 GenAI tests passed**; both legacy and flat mocked backend-provider smoke paths passed; `pip check` found no broken requirements; `git diff --check` passed. The separate backend test suite passed **388 tests with 88 skipped**. No backend or frontend file was changed.

## Phase 12D.2 - runtime configuration and provider lifecycle

The provider lifecycle is implemented in `backend/app/services/genai_runtime.py` and entered once by the FastAPI lifespan in `backend/app/main.py`. It reuses the existing `sakhi_genai.genai.config.Settings`, `LLMClient`, and `FlatActivityExtractionProvider`; no settings class or speech provider was added. The initialized provider is stored on `app.state.genai_provider` for the later conversation-wiring phase. `app.state.genai_initialized` and `app.state.genai_status` describe construction only; the conversation route is still not connected.

The backend's `AsyncExitStack` enters the GenAI provider pool, then the existing speech and transcription pools. On normal shutdown, they close in reverse order. If a later pool fails during startup, already-entered pools, including GenAI, are closed. GenAI cleanup calls the installed SDK 3.12.0 async transport's `aclose()` and sync client's `close()`. If provider construction fails after the LLM client exists, both transports are closed before the startup error is re-raised. Cleanup errors are logged as generic safe messages without exception contents or credentials.

`GEMINI_API_KEY` is optional for startup in this phase. When absent, the app starts with status `disabled_missing_credentials`, `genai_initialized=False`, and no client/provider. No Gemini request is made to validate credentials. Invalid model/numeric configuration fails startup; an invalid or revoked non-empty key can only be discovered on a later provider request. Process environment overrides the private `backend/.env`. The lifecycle explicitly loads that file before invoking `Settings.from_env(require_api_key=False)`, because the existing GenAI Settings loader otherwise searches relative to its own module location. The backend example contains an empty key field only.

Backend dependency declarations use the existing pinned `backend/requirements.txt`, with `google-genai==3.12.0` added; `python-dotenv==1.2.4`, `pydantic==2.14.4`, and `httpx==0.29.0` were already declared. The source checkout must expose both package roots while keeping backend `app` first/resolvable: from the repository root, set `PYTHONPATH` to the repository root followed by `backend`; the backend README's Windows launch command now does so. The local combined environment has these exact SDK/dotenv versions.

Installed SDK shutdown signatures were checked locally: `google.genai.Client.close(self) -> None` and `google.genai.client.AsyncClient.aclose(self) -> None`; there is no async-client `close()` method. No live API calls are part of startup or lifecycle tests.

The next phase should wire the existing `extraction_provider` FastAPI dependency to `request.app.state.genai_provider`, return an explicit unavailable result when `genai_initialized` is false, and add the agreed `ProviderUnsupportedTurn` mapping. That phase must preserve authenticated trusted context creation in `ConversationService`, current provider timeout/error mapping, backend reauthorization, and all backend persistence boundaries.

## Phase 12D.3 - authenticated conversation provider wiring

The dependency `backend/app/api/conversation.py::extraction_provider(request: Request)` now returns `request.app.state.genai_provider` only when `genai_initialized` is true. It does not construct clients or providers. FastAPI dependency overrides remain available to existing tests. When initialization was disabled, the dependency returns `None`; the existing `ConversationService.extract` boundary returns HTTP 503 `extraction_unavailable` only when a fresh extraction is needed. Stored-batch replay continues to return before provider invocation.

The existing endpoint sequence is unchanged: authenticated `POST /api/v1/utterances` stores the source; `POST /api/v1/utterances/{id}/understand` captures a trusted `ExtractionContext`, closes the capture transaction, awaits the provider, then reopens a transaction and reauthorizes before persistence. The provider receives only that context and returns the actual backend `ActivityBatch`. Existing extraction adapter, database transaction boundaries, owner checks, pending revision checks, conflict handling, and review-only draft behavior remain authoritative. No direct transaction execution or automatic confirmation was added.

| Provider outcome | Backend mapping |
|---|---|
| `ProviderUnsupportedTurn` | HTTP 422 `unsupported_utterance`, fixed safe clarification/rephrase message, no draft persisted |
| Backend `ProviderRateLimited` | HTTP 429 `rate_limited` |
| `ActivityProviderTimeout` / service deadline | HTTP 504 `extraction_timeout` |
| Provider/model/evidence/backend-mapping Pydantic validation error | HTTP 502 `invalid_extraction` |
| Other provider availability/API error | HTTP 503 `extraction_unavailable` |
| Request cancellation | Propagates; it is not converted to a provider error |

The unsupported path uses the existing `LedgerError`/error-envelope boundary with HTTP 422. `Understanding` has no unsupported-turn result field, so the service does not fabricate an empty `ActivityBatch` or incompatible success response. `backend/docs/conversation.md` records this mapping.

New coverage includes dependency reuse/disabled state and unauthenticated no-call tests in `backend/tests/test_conversation.py`; app-state flat-provider, real backend adapter, replay, and unsupported-turn/no-draft tests in the existing guarded `backend/tests/test_conversation_postgres.py`; and lifecycle tests in `backend/tests/test_genai_runtime.py`. Existing provider-override tests remain unchanged. The PostgreSQL-specific route cases require `TEST_DB_NAME=sakhi_test` and were skipped when that guarded database was not enabled.

Offline verification after this wiring: **417 GenAI tests passed**; **404 backend tests passed and 90 guarded PostgreSQL tests skipped**. The mocked provider smoke script passed, `pip check` reported no broken requirements, and `git diff --check` passed. No paid Gemini request was made.

## Phase 12D.4 - deterministic backend product and unit resolution

`backend/app/services/extraction.py` now compares product labels after Unicode NFC normalization, Unicode case-folding, and whitespace collapsing. Product lookup remains exact and uses only the active products loaded for the authenticated business. There is no product alias field or alias table in the backend contract, so names such as `Pickle jars` do not resolve as product `Pickle`. A missing, unknown, or ambiguous product does not fall back to the sole active product or generate a UUID.

Unit comparison uses a small explicit table. Each spelling maps only to a comparison key; quantity is unchanged. English aliases are `jar/jars`, `bottle/bottles`, `packet/packets`, `piece/pieces`, `kilogram/kilograms/kg`, `gram/grams/g`, and `litre/litres/liter/liters`. Telugu mappings are `జార్`, `జార్లు`, and `జార్లను` to `jar`; `సీసా` and `సీసాలు` to `bottle`. Forms seen in synthetic evaluation data are not native-speaker-validated. The `జాడీ/జాడీలు` family is intentionally not mapped because its intended catalogue unit is not approved here; it causes clarification. No cross-unit conversion or jar/bottle substitution occurs. Original activity evidence and extracted unit wording remain in the stored ActivityBatch provenance.

`DraftService` reuses the same exact normalized product-name comparison after adapter resolution. For a correction proposal that supplies product or unit details, `ConversationService.review` checks the details against the trusted active product context. An unknown product or incompatible unit adds a safe unresolved question to the returned proposal. The proposal remains non-executing; no product ID or draft patch is created. Product registry aliases would require an explicitly approved persistent schema/API contract and are not part of this phase.

This phase changes no GenAI extraction schema, backend financial calculation, route, confirmation, or persistence rule. Backend extraction tests cover English alias pairs, exact normalization, Telugu aliases and evidence preservation, unknown regional words, incompatible units, ambiguity, a single product with a missing name, a correction mentioning `glass bottles`, independent units across activities, and unchanged Decimal sale totals. Guarded PostgreSQL coverage verifies that trusted extraction context omits another business's product. All Telugu alias examples are synthetic and require native-speaker review before being treated as production language policy.

Phase 12D.4 offline verification: **417 GenAI tests passed**; **432 backend tests passed and 91 guarded PostgreSQL tests skipped**. Both mocked provider smoke paths passed, `pip check` and `git diff --check` passed. No historical evaluation report was modified and no live benchmark was run.

## Phase 12D.7 - final integration and frontend handover

This section was verified against the checked-out FastAPI routes, Pydantic schemas, backend conversation documentation, and the three saved Phase 12D.6 reports. These are the implemented backend endpoints. They use the configured API prefix, currently `/api/v1`.

### Frontend authentication and request rules

The browser must use cookie credentials and the exact configured trusted `Origin`. Do not send a founder or business ID as authorization. The backend derives owner and business scope from its authenticated session. On unsafe cookie-authenticated requests, send the `csrf_token` returned by authentication in the configured `X-CSRF-Token` header. Send one IANA timezone in `X-Timezone`; use `Asia/Kolkata` when that is the founder's selected zone. Responses under the API prefix are `Cache-Control: no-store`.

1. `POST /api/v1/auth/request-otp` with `{"phone_number":"+91…"}` returns a challenge. `POST /api/v1/auth/verify-otp` with `{"challenge_id":"<uuid>","otp":"<code>"}` establishes the session cookie and returns `AuthIdentity`, including `csrf_token`. Keep the token in memory, not persistent browser storage. `GET /api/v1/auth/me` refreshes identity. `POST /api/v1/auth/logout` requires the session and CSRF header.
2. `GET /api/v1/businesses/me`, `GET /api/v1/products`, and `GET /api/v1/summary` provide authenticated business, active product/unit, and balance context. Preserve decimal values and `Reading.state`; `unknown` is not zero.
3. `POST /api/v1/utterances` accepts `{"original_text":"I sold 12 Pickle jars at 130 rupees each in cash today.","language":"en-IN"}` and returns a 201 `UtteranceResponse` with its `id`, original text, language, business ID, timestamp, and initially empty `draft_ids`.
4. `POST /api/v1/utterances/{id}/understand` accepts `{}` or `{"pending_draft_id":"<owned-pending-draft-uuid>"}`. It returns `Understanding`: `status` (`review_required`, `clarification_required`, `operations_proposed`, or `closed`), `language`, `drafts`, `original_sales`, `clarifications`, and `proposals`. This endpoint extracts/prepares a review; it does not confirm or post ledger transactions.
5. For each returned draft, `GET /api/v1/drafts/{id}` fetches the current review. `PATCH /api/v1/drafts/{id}` accepts a nonempty `DraftUpdate` containing only founder-reviewed fields, such as `{"occurred_at":"2026-12-28"}` or an explicit field clear with `null`. Fetch the draft again after any edit; do not confirm an earlier snapshot. `POST /api/v1/drafts/{id}/cancel` cancels a pending draft and records no ledger event.
6. Only after the founder reviews and explicitly approves the current complete `fields` snapshot, call `POST /api/v1/drafts/{id}/confirm` with `{"idempotency_key":"<stable-action-key>","fields":{"event_type":"cash_sale","occurred_at":"<exact-time-with-offset>","product_id":"<backend-returned-product-uuid>","quantity":"12","amount":"1560.00","order_id":null,"related_event_id":null,"reverses_id":null}}`. The example illustrates the backend contract; the frontend must use values from the current draft and must not calculate the amount or invent IDs. A successful confirmation returns 201 `EventResponse`. Reuse the same key and identical reviewed fields for a retry of that same action.

Use the `X-Error-Code` header and standard `{error:{status,code,message}}` body. In particular: 401 means authenticate again; 403 means check trusted Origin/CSRF; 404 is an unavailable owned resource; 409 requires refreshing the review; 422 can mean invalid input or `unsupported_utterance`; 429 requires backoff; 502 is malformed extraction; 503 is unavailable extraction; 504 is timeout. Never display raw provider diagnostics.

### Clarification and confirmation UX

When `status` is `clarification_required`, show the draft's current `missing_fields`, `ambiguities`, and `contradictions`, plus matching `clarifications[].questions` and suggested values. Preserve the original utterance as evidence and let the founder choose/edit explicitly. The contract has no general-purpose chat answer endpoint: a clarification is applied either as an explicit `PATCH /drafts/{id}` to supported draft fields, or as a new utterance followed by `understand` with an owned `pending_draft_id` when context is needed. Never write a clarification response directly into a financial field without validating it against the draft contract.

For `review_required`, render the complete current draft fields, provenance, missing information, contradictions, and original-sale calculation. A `review_required` state is not permission to write. Confirmation is a distinct founder action against the current fetched snapshot. Corrections require refetch/review and invalidate any earlier snapshot. A repeated identical confirm request uses the same idempotency key; show the returned existing event rather than presenting it as a second sale. Cancellation is a separate action and must never be represented as a sale/stock event.

`operations_proposed` contains inert proposals, not completed operations. Use only the corresponding existing backend route after a separate founder review: `POST /api/v1/reconciliations` and its review/explanation/confirm routes; `POST /api/v1/orders/check`; `GET /api/v1/orders/{id}/decision`; `POST /api/v1/orders/{id}/accept`; `POST /api/v1/orders/{id}/advance`; or `GET /api/v1/records`. Obtain UUIDs from authenticated backend responses/context, never from GenAI. New order check creates a pending proposal according to backend behavior and requires its own authorization/review treatment. Order reassessment is a read-only GET and is distinct from acceptance.

### Phase 12D.6 report review

Reports remain separate; the historical reports were not edited or rescored.

| Report | Saved outcome | Acceptance interpretation |
|---|---|---|
| `evaluation/phase12d6_live_gemini_fixturefix.json` | One cash-sale case, one API attempt; intent, fields, calculation, evidence and workflow all scored 100%. It records a 201 confirmation, replayed event ID, one sale, cash `1560.00`, inventory `88.000`, and stored understanding replay that skipped the model. | Confirms the report contains explicit reviewed confirmation/idempotency/replay evidence. However, its `summary_after_understand` already shows the post-sale balance while `no_effect_before_confirmation` is true and event count is unchanged. That snapshot is internally inconsistent and cannot establish the pre-confirmation balance. Do not reuse it as proof that no effects occurred before confirm. Backend transaction tests and the corrected runner's separate snapshots are the reliable checks for that invariant.
| `evaluation/phase12d6_live_gemini_smoke_v2.json` | Historical eight-case run: 7 supported, 1 unsupported; supported intent 85.71%, financial-field 82.35% (14/17), product/unit 86.67%, clarification 57.14%, evidence 100%, 5/8 backend workflows; 8 API attempts, 0 retries. One case timed out after pacing consumed the backend route deadline. | Historical scoring predates corrected outcome handling and clarification labels. Its per-case post-understand cash snapshot has the same timing/reporting defect, and one unavailable case was not separated cleanly in accuracy. Retain these as historical values only, not corrected acceptance metrics.
| `evaluation/phase12d6_live_gemini_targeted_remediation.json` | Three of three requests completed: intent 100%; financial fields 8/8; applicable calculations 100% (2 verified, 1 correctly withheld); product mention, unit mention, registered-resolution outcome, clarification, and evidence each 100%; 3/3 backend workflows; 3 API attempts, 0 retries. API latency mean/median/P95: 2047/1896/2568 ms; pacing wait total 19321 ms; endpoint latency mean 2099 ms; end-to-end latency mean 8590 ms. | Telugu credit sale preserved the Telugu product wording; exact registered product did not resolve, and the expected/safe outcome was clarification (`clarification_alias`), not a UUID match. Missing payment stayed `unknown`, correctly withheld a calculated amount, and remained unconfirmed. The production-plus-expense batch preserved order/evidence, requested the missing per-activity date, and remained unconfirmed. All three reports show unchanged ledger event count across understand. These outcomes establish safe review/clarification for these cases; they do not establish a confirmed credit sale, payment settlement, or a posted multi-event batch.

The targeted report used `requests_per_minute=5`, sequential execution, a 13-second provider deadline, provider-internal retries disabled for this run, at most one runner retry per case, and a 16-attempt global cap. It used 3 actual attempts and 0 retries. Its recorded pacing waits (0, 9321, and 10000 ms) show the request starts were paced outside the endpoint call. The fixture-fix one-case report and the historical v2 report do not independently demonstrate pacing intervals. Offline mocked tests exercise the pacer ordering and retry budget; no live request was made during this acceptance review.

### Remaining integration limitations

- Product aliases are not implemented. Telugu `పికిల్` was preserved but did not resolve to registered English `Pickle`; the safe result is founder clarification. Any aliases need a backend-owned, business-scoped, founder-approved contract. Unit aliases are a small explicit list, not a general translation service.
- Partial-payment settlement is unsupported. Preserve paid and outstanding facts, request review, and do not coerce them into cash or credit. Backend draft schema has one amount field and no allocation/partial-settlement contract.
- Product/unit extraction and provider language labels have only synthetic evaluation evidence. None of the saved benchmark examples establishes native-speaker or real-world voice accuracy. Sarvam language confidence is not transcription confidence; transcript amounts still require founder review.
- The live targeted remediation did not confirm any of its three cases. Confirmation/idempotency/stored replay evidence is from the separate cash-sale report with the noted pre-confirm snapshot inconsistency, backed by offline authenticated PostgreSQL tests.
- The frontend is not implemented or browser-tested. Cookie, CSRF, origin, CORS, accessibility, shared-device privacy, and end-to-end frontend behavior remain integration acceptance work.

### Backend/frontend acceptance checklist

1. Install and launch both packages with backend `app` remaining the resolved top-level application package and GenAI imported as `sakhi_genai`.
2. Keep the app-scoped flat provider lifecycle; missing/failed initialization must surface unavailable status and never silently fall back to a fake success.
3. Derive owner/business/product/draft IDs and pending context only on the backend after cookie-session authentication and ownership checks.
4. Preserve the extraction boundary, backend ActivityBatch validation, Decimal calculations, explicit-total contradiction checks, and review-only persistence.
5. Confirm only the exact latest founder-reviewed draft snapshot; use stable idempotency keys and test stored replay without a model call.
6. Keep product alias, partial-payment, order proposal, correction, and operation-proposal gaps visible. Do not add frontend inference or direct ledger writes to compensate.
7. Frontend must implement the endpoint sequence above with explicit clarification/edit/review/confirm/cancel actions, no optimistic financial success, and no caching of private business records on shared devices.
