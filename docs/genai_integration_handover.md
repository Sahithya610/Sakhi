# Sakhi GenAI Integration Handover ? Phase 12B

**Purpose:** verified handover for the agreed architecture `Frontend -> FastAPI -> GenAI -> Backend draft service -> Founder confirmation -> PostgreSQL`. This is documentation and package migration only. No backend or frontend integration is implemented here.

Terminology: **Implemented** means verified in this checkout. **Proposed** means an interface/contract for the backend teammate to review; it is not a deployed API.

## 1. Repository state and package boundary

At handover preparation time, the current branch was `genai` and `HEAD` was `41bf666d0652442aae5c17a092f5db6037caf596`. The GenAI package rename/import migration and this document are working-tree changes after that commit; no Git write operation was performed. The checkout contains root `sakhi_genai/`, `evaluation/`, `tests/`, `scripts/`, and `frontend/`. It has no `backend/` directory in this working tree, so backend teammate changes, endpoint schemas, and the reported 289 backend tests cannot be independently verified here. The frontend tree was not changed.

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

## 3. Proposed server-side extraction boundary (not implemented)

The backend should call an in-process extraction service only after its own authentication dependency verifies the request. Do not pass bearer tokens to Gemini. The extraction service should have no database writes, transaction endpoints, financial calculations, or product-ID invention.

```python
@dataclass(frozen=True)
class TrustedBusinessContext:  # proposed; backend constructs after authentication
    founder_id: UUID
    session_id: str
    timezone: str
    preferred_language: str | None
    active_products: tuple[ActiveProductContext, ...]

@dataclass(frozen=True)
class ActiveProductContext:  # proposed; data loaded by backend for this founder
    product_id: UUID
    display_name: str
    aliases: tuple[str, ...]
    unit_name: str | None

@dataclass(frozen=True)
class ConversationTurnContext:  # proposed; bounded, relevant context only
    role: Literal["founder", "sakhi"]
    text: str
    state: str | None

@dataclass(frozen=True)
class ExtractionRequest:  # proposed internal service input
    original_utterance: str
    language: str | None
    timezone: str
    relevant_conversation_context: tuple[ConversationTurnContext, ...]

@dataclass(frozen=True)
class ExtractionResponse:  # proposed internal service output
    extraction: ExtractionResult
    validation: ValidationResult
    clarification: ClarificationResult | None

async def extract_business_event(
    context: TrustedBusinessContext,
    request: ExtractionRequest,
) -> ExtractionResponse: ...
```

The exact function is proposed; the existing synchronous `EntityExtractor.extract()` is implemented as documented above. The model may use active product names/aliases as disambiguation context, but must return founder wording/provenance. A deterministic backend resolver must verify the selected product against the founder's active catalogue and assign `product_id`. The model must never generate UUIDs. Preserve the exact utterance and timezone/date wording; any normalized date contract is still to be agreed.

For the agreed architecture, backend should create/own the draft and state transitions after extraction. GenAI can return extraction, deterministic validation and a clarification candidate. The backend remains authority for product ownership, draft persistence, final confirmation state, calculations, authorization, transaction execution and PostgreSQL.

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
