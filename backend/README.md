# Sakhi backend

The FastAPI liveness endpoints run without PostgreSQL. Phase 2 adds the PostgreSQL schema and synchronous session infrastructure.

## Phase 9D authenticated conversation

Save the utterance, then call [understand](docs/conversation.md) with its ID. New extractions return 503 until a provider is wired internally. The tests inject a mock. Understanding never confirms a draft.

## Phase 9C internal extraction adapter

See [the adapter contract and manual tests](docs/extraction_adapter.md) for provider-neutral batch submission, clarification and financial safeguards. The adapter creates pending drafts only. Separate operation proposals require their own workflows. No new endpoint, migration, provider or dependency is required.

## Phase 7F transcription and Phase 7E speech

POST /api/v1/speech/stt returns a reviewable transcript without writing business data. POST /api/v1/speech/tts streams MP3 using aarti_hi_customer at pace 1.05. Both require a verified session, trusted Origin and CSRF. Each is disabled by default and uses the same private Sarvam key when enabled. Never populate the example key. No migration is required.

From backend, install the new parser before importing the app. Use this directory for all Python commands so `app` resolves to `backend/app`. The GenAI package is loaded from the repository root using `PYTHONPATH` in the Windows startup instructions below.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q tests/test_transcription.py tests/test_speech.py tests/test_api_contract.py
```

See [speech setup and verification](docs/speech_integration.md) and [Person B and C handover](docs/integration_handover.md). The team reported 289 tests passing before Phase 7F and successful live TTS playback including financial pronunciation. STT tests, live transcription and remaining Phase 8 manual checks await verification.

## Phase 8 business records and privacy

See [the API examples and deletion policy](docs/business_records_and_privacy.md). GET /api/v1/records returns private self-reported activity and current recorded balances. DELETE /api/v1/users/me permanently removes the authenticated account after explicit confirmation. Use synthetic accounts only for demonstrations. No dependency or schema changes are required. The migration head remains d92be46c710a.

Run manually from backend in PowerShell. Integration tests require the existing dedicated sakhi_test database and create isolated temporary schemas.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_phase8_contract.py tests/test_api_contract.py
$previous = $env:TEST_DB_NAME
try {
    $env:TEST_DB_NAME = 'sakhi_test'
    .\.venv\Scripts\python.exe -m pytest -v -rs tests/test_records_postgres.py tests/test_deletion_postgres.py
    .\.venv\Scripts\python.exe -m pytest -q -rs
} finally {
    $env:TEST_DB_NAME = $previous
}
```

## Phase 7B.1 time and decimal contracts

See [time and decimals](docs/time_and_decimals.md) for browser and extraction examples. Refresh the existing virtual environment from requirements.txt. Python zoneinfo uses the host timezone database when available and the pinned tzdata package as a fallback on Windows and minimal Linux installations. No schema change is required.

From backend in PowerShell, check zone availability and run the suite with the existing isolated test database configured.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "from zoneinfo import ZoneInfo; print(ZoneInfo('Asia/Kolkata'), ZoneInfo('America/New_York'))"
.\.venv\Scripts\python.exe -m pytest -q
```

## Phase 7B backend integration

Read the [integration handover](docs/integration_handover.md) and [API contract](docs/api_contract.md). Product lookup, draft cancellation, order reassessment and reconciliation review routes are available behind the existing session boundary. Extraction is an internal Python call tested with validated fixtures. No AI SDK, database migration or additional package is needed. The Alembic head remains d92be46c710a.

From backend/ run the contract tests and then the isolated integration and regression suites manually. The integration tests use the existing guarded sakhi_test schema fixture and simulated OTP login.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_integration_contracts.py tests/test_api_contract.py
$env:TEST_DB_NAME = 'sakhi_test'
try {
    .\.venv\Scripts\python.exe -m pytest -v -rs tests/test_integration_postgres.py
    .\.venv\Scripts\python.exe -m pytest -q -rs
} finally {
    Remove-Item Env:TEST_DB_NAME
}
```

## Phase 7A mobile authentication

Use [the private OTP demonstration and frontend guide](docs/authentication.md) for login, registration, onboarding, session cookies and CSRF. **SMS and WhatsApp delivery is simulated.** Verification, session storage and owner-scoped authorization use PostgreSQL. No real messaging provider is installed. Normal Uvicorn intentionally leaves OTP delivery disabled. The dedicated local launcher is the only interactive demonstration path.

Run these commands manually from backend/ using the existing Python 3.13 environment. Review the database target and backup before the online upgrade. A downgrade removes phone bindings and authentication state.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m alembic heads
.\.venv\Scripts\python.exe -m alembic upgrade c83f62ab10d4:d92be46c710a --sql
.\.venv\Scripts\python.exe -m alembic downgrade d92be46c710a:c83f62ab10d4 --sql
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m pytest -v tests/test_auth.py
$env:TEST_DB_NAME = 'sakhi_test'
try {
    .\.venv\Scripts\python.exe -m pytest -v -rs tests/test_auth_postgres.py
    .\.venv\Scripts\python.exe -m pytest -q -rs
} finally {
    Remove-Item Env:TEST_DB_NAME
}
```

The auth tests enable simulation in-process and inject only isolated test sessions. No paid credentials or demo server are needed. Use the auth guide's two-terminal workflow to exercise real cookies without showing secrets in Swagger.

## Windows PowerShell

From the repository root, use the existing Python 3.13 environment. On a fresh checkout, the first conditional creates it.

```powershell
Set-Location backend
if (!(Test-Path .\.venv\Scripts\python.exe)) { py -3.13 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
$repoRoot = (Resolve-Path ..).Path
$env:PYTHONPATH = $repoRoot + [IO.Path]::PathSeparator + (Resolve-Path .).Path
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --no-access-log
```

Open [Swagger UI](http://127.0.0.1:8000/docs) or fetch the schema at `/openapi.json`.
GET `/` returns the name and version. GET `/health` and `/api/v1/health` return `{"status":"ok"}`.
API errors include `error.status` and `error.message`. The startup command disables access logs to keep URLs and query strings out of logs.

## Configuration

Edit backend/.env and restart the server. Process environment variables override the file. Keep .env private.

| Variable | Default | Purpose |
| --- | --- | --- |
| APP_NAME | Sakhi | Service and documentation title |
| APP_VERSION | 0.1.0 | Service version |
| ENVIRONMENT | development | development, test, staging or production |
| DEBUG | false | Reserved for local diagnostics. HTTP tracebacks stay disabled. |
| API_PREFIX | /api/v1 | Versioned route prefix without a trailing slash |
| CORS_ORIGINS | ["http://localhost:5173"] | JSON array of HTTP or HTTPS origins without paths. Use [] to disable cross-origin access. |

Set CORS_ORIGINS explicitly for deployment. Keep DEBUG false outside local development.

### Optional GenAI provider lifecycle

The FastAPI lifespan creates one `FlatActivityExtractionProvider` and one `LLMClient` per application process when `GEMINI_API_KEY` is present. The key is read from process environment or the private `backend/.env`; process environment wins. No credentials are included in `.env.example`. If the key is absent, startup continues with GenAI status `disabled_missing_credentials`; startup makes no Gemini request. Invalid non-credential GenAI configuration fails startup. A malformed or revoked key cannot be verified without a provider request, so that authentication failure is handled only when extraction is connected in Phase 12D.3.

| Variable | Default | Behavior |
| --- | --- | --- |
| `GEMINI_API_KEY` | unset | Optional for this lifecycle phase; absent means provider disabled |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | See the [multilingual handover](../docs/multilingual_hi_kn.md) |
| `LLM_TEMPERATURE` | `0.1` | Inclusive range 0 through 2 |
| `LLM_MAX_OUTPUT_TOKENS` | `2048` | Positive integer |
| `LLM_TIMEOUT_SECONDS` | `30` | Positive seconds; SDK HTTP timeout is set in milliseconds |
| `LLM_MAX_RETRIES` | `3` | Integer from 0 through 10; the integrated activity provider independently caps its request retry budget at one |

Backend dependencies add `google-genai==3.12.0` to the existing pinned requirements; `python-dotenv==1.2.4` was already declared. The provider lifecycle closes the SDK async client with `aclose()` and sync client with `close()` at shutdown, and closes an already-created client if provider construction fails. The conversation dependency remains disabled until Phase 12D.3.

## Tests

Stop the server with Ctrl+C or open another PowerShell window in backend.

```powershell
$repoRoot = (Resolve-Path ..).Path
$env:PYTHONPATH = $repoRoot + [IO.Path]::PathSeparator + (Resolve-Path .).Path
.\.venv\Scripts\python.exe -m pytest -q
```

Tests run in process without a running server.

## PostgreSQL setup

Run the following commands from backend/ with PostgreSQL 14 and its command-line tools on PATH. Use the existing sakhi_user role and sakhi_db database. For a new installation only, an administrator can provision them with interactive password prompts.

```powershell
createuser -U postgres --pwprompt sakhi_user
createdb -U postgres -O sakhi_user -E UTF8 -T template0 sakhi_db
```

Configure these variables in the private .env file. The role must have permission to create tables in the target schema.

| Variable | Default | Purpose |
| --- | --- | --- |
| DB_HOST | localhost | PostgreSQL host |
| DB_PORT | 5432 | Port from 1 through 65535 |
| DB_NAME | sakhi_db | Application database |
| DB_USER | sakhi_user | Application role |
| DB_PASSWORD | empty | Required for database access. Enter the raw password using dotenv quoting as needed. |
| TEST_DB_NAME | unset | Only sakhi_test enables integration tests |

SQLAlchemy builds the Psycopg 3 URL from individual fields. Keep passwords out of alembic.ini and shell history. The session factory initializes on demand with pool pre-ping and hidden SQL parameters. FastAPI's get_db yields one synchronous session. The caller commits successful transactions. Failures roll back and the session always closes.

## Schema verification and migrations

Alembic owns schema changes. Preview both directions offline without accessing PostgreSQL.

```powershell
.\.venv\Scripts\python.exe -m alembic heads
.\.venv\Scripts\python.exe -m alembic upgrade head --sql
.\.venv\Scripts\python.exe -m alembic downgrade head:base --sql
```

Check the configured application database before applying the initial migration. Back up any existing data first. Run manually when ready.

```powershell
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic check
```

Expect d92be46c710a at head and no pending model changes. The optional command `python -m alembic downgrade base` using the activated environment removes all application tables and their data. Use only on a disposable database after confirming the target. TEST_DB_NAME does not redirect the Alembic CLI.

## Model responsibilities and assumptions for review

All records have ORM-generated UUIDs and timezone-aware creation timestamps. Use offset-aware instants for deadlines, observations and event times. Composite foreign keys enforce business ownership across references.

- Each business belongs to one user. Products keep a unit label and history. A business can have zero or one active product.
- Utterances retain original UTF-8 text and an optional language label. Event drafts store JSONB payloads and provenance, with optional source utterance. Proposed states are pending, confirmed and rejected. JSON shapes remain open.
- Each business event requires a draft and a business-scoped idempotency key. A draft can produce at most one event. Confirmation updates draft state and inserts the event atomically. The database enforces uniqueness. Services must enforce transitions and consistency of linked product and order details.
- Stock observations are physical counts with no ledger effect. Reconciliation discrepancy means observed minus expected quantity at observation time. One reconciliation can explain multiple resulting events via business_events.reconciliation_id.
- Cost profiles capture batch quantity, total material cost and optional capacity in product units per day. Orders hold quantity, unit price, deadline and optional JSONB feasibility snapshot. Proposed states are pending, accepted, fulfilled and cancelled.

Proposed quantities use NUMERIC(18,3) in the product's recorded unit. Money uses Decimal and NUMERIC(18,2) in one currency per business. The team still needs to agree on currency, rounding and unit conventions. Event amount means total value. Direction comes from event type. No cached balances are stored.

| Event | Stock | Cash | Receivables |
| --- | --- | --- | --- |
| production, opening_stock | increase | unchanged | unchanged |
| cash_sale | decrease | increase | unchanged |
| credit_sale | decrease | unchanged | increase |
| gift, damage | decrease | unchanged | unchanged |
| expense | unchanged | decrease | unchanged |
| credit_repayment | unchanged | increase | decrease |
| order_acceptance | unchanged | unchanged | unchanged |
| advance | unchanged | increase | unchanged pending allocation |
| reversal | undo referenced event once | undo referenced event once | undo referenced event once |

Use related_event_id for links such as repayment to credit sale and order_id for order context. A reversal references its original through reverses_id. Phase 4 implements confirmation, reversal and ledger calculations. Phase 5 adds reconciliation. Phase 6 adds deterministic order decisions. Phase 3 defines provisional API contracts.

## Database tests

Run smoke and offline tests without a database.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_smoke.py tests/test_database.py
```

For integration tests, create a dedicated local UTF-8 database once. Use the same host, port and role as the application. The following assumes the local defaults. Never reuse an application database.

```powershell
createdb -h localhost -p 5432 -U postgres -O sakhi_user -E UTF8 -T template0 sakhi_test
$env:TEST_DB_NAME = 'sakhi_test'
.\.venv\Scripts\python.exe -m pytest -q -rs tests/test_postgres.py
Remove-Item Env:TEST_DB_NAME
```

Without explicit opt-in, PostgreSQL tests skip. The fixture checks the exact database name before connecting and verifies current_database() before writing. It migrates a random schema inside a transaction, isolates tests with savepoints and rolls back the outer transaction. It never drops or truncates a database.

## Phase 6 order decisions

See [order decision rules](docs/order_decision_rules.md) and [API examples](docs/api_contract.md#phase-6-order-decisions). Opening cash is a one-time balance before all ledger movements. Enter it only after owner review. Pending checks do not reserve resources. Acceptance creates a commitment. An advance records actual received money. Phase 7A requires a verified session for business requests.

Revision c83f62ab10d4 follows b714d9e36c52. Existing opening cash stays unknown. Existing cost profiles are treated as estimates. From backend/ review the SQL and confirm the configured development target before manually applying the upgrade. Downgrade discards opening confirmation and profile confidence data.

```powershell
.\.venv\Scripts\python.exe -m alembic heads
.\.venv\Scripts\python.exe -m alembic upgrade b714d9e36c52:c83f62ab10d4 --sql
.\.venv\Scripts\python.exe -m alembic downgrade c83f62ab10d4:b714d9e36c52 --sql
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
```

Only use the existing isolated sakhi_test database for integration tests. Fixtures migrate separate temporary schemas there. TEST_DB_NAME does not change the Alembic CLI target.

```powershell
.\.venv\Scripts\python.exe -m pytest -v tests/test_order_decision.py
$env:TEST_DB_NAME = 'sakhi_test'
try {
    .\.venv\Scripts\python.exe -m pytest -v -rs tests/test_orders_postgres.py
    .\.venv\Scripts\python.exe -m pytest -q -rs
} finally {
    Remove-Item Env:TEST_DB_NAME
}
```

## Phase 5 reconciliation

Read the [reconciliation rules](docs/reconciliation_rules.md) and [API examples](docs/api_contract.md#phase-5-reconciliation). Physical observations never overwrite stock. The owner must confirm the entire explanation batch. Both protected POST endpoints require a session and CSRF header.

Revision b714d9e36c52 extends reconciliations with review metadata and lifecycle constraints. From backend/ preview the change before applying it manually to the intended development database. The Alembic CLI uses DB_NAME. The original migration is unchanged.

```powershell
.\.venv\Scripts\python.exe -m alembic heads
.\.venv\Scripts\python.exe -m alembic upgrade a25c3b718fd0:b714d9e36c52 --sql
.\.venv\Scripts\python.exe -m alembic downgrade b714d9e36c52:a25c3b718fd0 --sql
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
```

Only sakhi_test is permitted for integration tests. The fixtures migrate their own isolated schemas.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_reconciliation.py
$env:TEST_DB_NAME = 'sakhi_test'
try {
    .\.venv\Scripts\python.exe -m pytest -v -rs tests/test_reconciliation_postgres.py
    .\.venv\Scripts\python.exe -m pytest -q -rs
} finally {
    Remove-Item Env:TEST_DB_NAME
}
```

## Phase 4 ledger

Read [ledger rules](docs/ledger_rules.md) for event directions, locking, draft review and opening cash assumptions. LedgerService takes a fresh SQLAlchemy session and trusted owner UUID. Do not accept client identity headers. Protected requests without a session return 401.

From backend/ run ledger unit tests and the offline regression suite.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_ledger.py
.\.venv\Scripts\python.exe -m pytest -q --ignore=tests/test_postgres.py --ignore=tests/test_ledger_postgres.py --ignore=tests/test_reconciliation_postgres.py --ignore=tests/test_orders_postgres.py --ignore=tests/test_auth_postgres.py
```

For the existing dedicated sakhi_test database, concurrency tests require schema creation permission. They commit changes only in a generated temporary schema and remove that schema on teardown. Other integration tests use rollback-only isolation.

```powershell
$env:TEST_DB_NAME = 'sakhi_test'
try {
    .\.venv\Scripts\python.exe -m pytest -v -rs tests/test_ledger_postgres.py
    .\.venv\Scripts\python.exe -m pytest -q -rs
} finally {
    Remove-Item Env:TEST_DB_NAME
}
```

## Phase 3 API contracts

See [the provisional integration guide](docs/api_contract.md) for request examples, response types, ownership boundaries and open team decisions. Use /docs for interactive schema inspection and /openapi.json for tooling.

The root and both health checks remain live. Valid business requests without a session return HTTP 401. Invalid request bodies or path identifiers return HTTP 422. No Phase 3 schema migration or additional package is required.

From backend/ run the new contract tests without PostgreSQL, then optionally the entire offline suite.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_schemas.py tests/test_api_contract.py
.\.venv\Scripts\python.exe -m pytest -q --ignore=tests/test_postgres.py --ignore=tests/test_ledger_postgres.py --ignore=tests/test_reconciliation_postgres.py --ignore=tests/test_orders_postgres.py --ignore=tests/test_auth_postgres.py
```

For all tests including PostgreSQL, follow the dedicated sakhi_test instructions above and run `python -m pytest -q -rs` with the virtual environment active and TEST_DB_NAME set.
