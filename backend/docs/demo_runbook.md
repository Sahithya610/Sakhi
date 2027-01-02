# Sakhi demo runbook · Stages 10A–10B

Use a private Windows workstation and synthetic data. Record results in the [acceptance checklist](demo_acceptance_checklist.md). The reported 476 passing backend tests are a baseline. Live acceptance is pending.

**What works independently of Gemini** — check startup, login, onboarding, speech if enabled, utterance storage and safe failure. New draft generation requires a real extraction provider. The current dependency returns HTTP 503 for new extractions. Stop the financial walkthrough there until integrated. Never inject raw activities, seed balances or expose a mock provider to work around this gate.

## Prepare the workstation

Use PowerShell 7.2+ in private, unrecorded terminals, Python 3.13 with the Windows py launcher, a running local PostgreSQL instance with psql on PATH, and Node.js 22.12+ on the 22.x line with npm for Vite. Use a browser with microphone permission only for the speech demo. Start each terminal at the repository root. Commands below are manual.

In terminal A, reuse the existing backend environment. On a fresh checkout, create it only if missing.

```powershell
Set-Location .\backend
if (-not (Test-Path .\.venv\Scripts\python.exe)) { py -3.13 -m venv .venv }
$python = '.\.venv\Scripts\python.exe'
& $python --version
& $python -m pip install -r requirements.txt
& $python -m pip check
```

Stop on setup errors or a Python version mismatch. See [backend setup](../README.md). Keep existing private settings. Use .env.example as the key reference. Process variables override file settings. Never print the environment, paste real secrets into commands or put them in frontend variables. The following process-only example assumes an existing dedicated local database and login. Adjust non-secret names to match the approved demo instance. Enter the password at the masked prompt in place of a literal DB_PASSWORD=<private password>.

```powershell
$env:DB_HOST = 'localhost'
$env:DB_PORT = '5432'
$env:DB_NAME = 'sakhi_db'
$env:DB_USER = 'sakhi_user'
$env:DB_PASSWORD = Read-Host 'Private local database password' -MaskInput
$env:ENVIRONMENT = 'development'
$env:DEBUG = 'false'
$env:API_PREFIX = '/api/v1'
$env:OTP_PROVIDER = 'disabled'
$env:STT_PROVIDER = 'disabled'
$env:TTS_PROVIDER = 'disabled'
```

### Verify PostgreSQL before startup

Use a dedicated owner or authorized migration role with schema privileges and an existing empty demo database or previously migrated demo database. If missing, have the local administrator provision these first. Keep production and the isolated sakhi_test database out of the demo. TEST_DB_NAME does not redirect Alembic.

```powershell
psql -h $env:DB_HOST -p $env:DB_PORT -U $env:DB_USER -d $env:DB_NAME -W -c 'SELECT current_database(), current_user, current_schema();'
& $python -m alembic heads
& $python -m alembic current
```

Confirm the intended target and one expected repository head, currently d92be46c710a. If already current, skip the upgrade. For a known older revision or a verified empty demo schema, back up any existing data and apply the following once. Stop on unknown revisions, multiple heads or unexpected existing tables.

```powershell
& $python -m alembic upgrade head
```

Verify the database revision matches heads and check reports no new upgrade operations.

```powershell
& $python -m alembic current
& $python -m alembic check
```

### Optional speech and pending Gemini integration

For a text-only demo leave both speech switches disabled. For a live demo obtain consent for external processing and use synthetic speech. In A before launch, enable either or both services. SARVAM_API_KEY=<private server key> stays in the backend process.

```powershell
$env:SARVAM_API_KEY = Read-Host 'Sarvam key' -MaskInput
$env:STT_PROVIDER = 'sarvam'
$env:SARVAM_STT_MODEL = 'saaras:v4'
$env:SARVAM_STT_MODE = 'codemix'
$env:TTS_PROVIDER = 'sarvam'
$env:SARVAM_TTS_MODEL = 'bulbul:v4-flash'
$env:SARVAM_TTS_SPEAKER = 'aarti_hi_customer'
$env:SARVAM_TTS_CODEC = 'mp3'
```

**Gemini pending** — no final key name, model selection or live provider is wired into app.api.conversation.extraction_provider. Do not invent an environment variable or send a key to the browser. Before live acceptance, connect the reviewed async provider, verify cancellation and throttling, and approve data handling. See [conversation contract](conversation.md).

## Launch privately

In A use the dedicated single-worker interactive launcher. This HTTP cookie exception is exclusively for local development. Keep the terminal off screen shares. Never tunnel, reverse proxy, forward ports, enable forwarding headers or bind the simulator publicly.

```powershell
$env:OTP_PROVIDER = 'simulated'
$env:OTP_DIGEST_SECRET = & $python -c "import secrets; print(secrets.token_hex(32))"
$env:COOKIE_SECURE = 'false'
$env:COOKIE_SAMESITE = 'lax'
$env:CSRF_HEADER = 'X-CSRF-Token'
$env:CORS_ORIGINS = '["http://127.0.0.1:5173"]'
& $python -m app.local_demo
```

For **health-only** startup instead, in a separate clean backend shell with OTP_PROVIDER disabled, use `./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers`. Ordinary Uvicorn cannot deliver simulated codes. Run only one backend.

In terminal B, use the frontend lockfile and fixed port.

```powershell
Set-Location .\frontend
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open http://127.0.0.1:5173. The integration target is http://127.0.0.1:8000/api/v1. Vite has no configured API proxy. Confirm the client actually calls this URL in browser network tools. A rendered page alone does not establish integration. If the UI is unfinished, use terminal C for API checks and leave browser checks pending.

In terminal C verify HTTP 200 on all routes, status ok on both health routes and Swagger at http://127.0.0.1:8000/docs.

```powershell
$hostUrl = 'http://127.0.0.1:8000'
$base = "$hostUrl/api/v1"
Invoke-RestMethod "$hostUrl/"
Invoke-RestMethod "$hostUrl/health"
Invoke-RestMethod "$base/health"
(Invoke-WebRequest "$hostUrl/docs").StatusCode
(Invoke-RestMethod "$hostUrl/openapi.json").paths.PSObject.Properties.Name
```

Health checks establish liveness only. Check login, database access and providers separately.

## Authenticate and capture context

Use one client throughout a run. Browser fetch needs credentials set to include, including OTP verification. Allow exactly http://127.0.0.1:5173 with no trailing slash. Keep the same host spelling across ports. The browser supplies Origin. Local sakhi_local is host-only, HttpOnly, Path=/ and SameSite=Lax. Do not extract it into JavaScript. Restore identity with GET /auth/me. Keep csrf_token in memory and send X-CSRF-Token plus trusted Origin on protected writes including speech and logout. Both OTP POSTs require Origin. Send one valid X-Timezone header on every request. Use Asia/Kolkata consistently for this scenario, also the backend fallback. Do not send owner headers.

For API-only checks in C use a fresh synthetic Indian mobile identity with no previous business. The browser and PowerShell cookie jars are independent.

```powershell
$headers = @{Origin='http://127.0.0.1:5173'; 'X-Timezone'='Asia/Kolkata'}
$number = Read-Host 'Approved synthetic Indian mobile number'
$challenge = Invoke-RestMethod -Method Post -Uri "$base/auth/request-otp" -Headers $headers -SessionVariable jar -ContentType 'application/json' -Body (@{phone_number=$number} | ConvertTo-Json)
$challenge.challenge_id
```

Enter only the challenge UUID in A. Read the one-time code privately. No SMS or WhatsApp is sent. Enter it as a string in C within 300 seconds, preserving leading zeros. Wait at least 60 seconds before requesting another. Do not repeatedly guess.

```powershell
function Invoke-SakhiDemo {
    param([string]$Method, [string]$Path, [hashtable]$Payload)
    $options = @{Method=$Method; Uri="$base$Path"; Headers=$headers; WebSession=$jar; ErrorAction='Stop'}
    if ($null -ne $Payload) {
        $options.ContentType = 'application/json; charset=utf-8'
        $options.Body = ConvertTo-Json -InputObject $Payload -Depth 12 -Compress
    }
    Invoke-RestMethod @options
}
$identity = Invoke-SakhiDemo POST '/auth/verify-otp' @{challenge_id=$challenge.challenge_id; otp=(Read-Host 'OTP' -MaskInput)}
$headers['X-CSRF-Token'] = $identity.csrf_token
(Invoke-SakhiDemo GET '/auth/me').onboarding_required
```

If returning, inspect GET /businesses/me, /products and /summary first. Use a separate clean synthetic founder for the canonical run. Never reset an existing founder's data.

## Canonical acceptance walkthrough

All paths below are relative to $base. Use the UI or the helper in C, for example `Invoke-SakhiDemo GET '/summary'`. Replace angle-bracket placeholders with actual IDs and dates. Preserve decimal strings. Use one run identifier for action keys, with a different suffix per logical action. Save the original body and key for retries.

```powershell
$run = [guid]::NewGuid().ToString('N')
$today = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTimeOffset]::UtcNow, 'India Standard Time').Date
$opening = $today.AddDays(-3).ToString('yyyy-MM-dd')
$trading = $today.AddDays(-2).ToString('yyyy-MM-dd')
$explained = $today.AddDays(-1).ToString('yyyy-MM-dd')
$deadline = $today.AddDays(15).ToString('yyyy-MM-dd')
$business = Invoke-SakhiDemo POST '/businesses' @{name='Demo Kitchen'}
$product = Invoke-SakhiDemo POST '/products' @{name='Pickle'; unit='jar'}
```

### 1. Enter, review and explicitly confirm

For speech, POST /speech/stt multipart with one file field named file and optional language_code unknown, en-IN or te-IN. Let the browser set the multipart boundary. Default maximum 30 seconds and 5 MiB. Edit transcript and check numbers before saving. For text, enter the same wording directly. POST /speech/tts with `{"text":"Draft for review. Twenty two jars for 2860 rupees.","language_code":"en-IN"}` returns audio/mpeg when enabled. Telugu uses te-IN. Read back only reviewed, safe text within the default 1000 characters. Never read credentials or announce success before confirmation. See [speech guide](speech_integration.md).

For each activity use the actual calendar date in the utterance. Example for the first row below.

```powershell
$source = Invoke-SakhiDemo POST '/utterances' @{original_text="Opening stock on $opening was 10 jars of Pickle."; language='en-IN'}
$review = Invoke-SakhiDemo POST "/utterances/$($source.id)/understand" @{}
$review.drafts | Select-Object id,status,fields,missing_fields,contradictions,ambiguities
```

Expect 201 with empty draft_ids on save. Reuse that ID for understanding retries. **If 503 extraction_unavailable, pause here.** After integration, inspect every pending draft and original_sales. Resolve questions through explicit choices. Correct via PATCH /drafts/{id}, for example `{"quantity":"10"}`, and review again. For wrong immutable price evidence cancel the pending draft via POST /drafts/{id}/cancel and create a corrected utterance for only that activity. No pending draft changes /summary.

| Sequence | Founder statement or action | Reviewed fields or effect |
| --- | --- | --- |
| 1 | Opening stock on $opening | opening_stock, product.id, quantity 10, no amount |
| 2 | Confirm opening cash at ledger inception | PUT /businesses/me/opening-cash with `{"opening_cash":"0.00"}` once |
| 3 | Produced 30 jars of Pickle on $trading | production, product.id, quantity 30 |
| 4 | Sold 22 jars of Pickle for cash at ₹130 each on $trading | cash_sale, product.id, quantity 22, amount 2860.00 |
| 5 | Spent ₹1,370 on $trading | expense, amount 1370.00, no product or quantity |

For rows 1, 3, 4 and 5, confirm each separately in sequence after checking occurred_at and all fields. Example for row 1 only, replacing the suffix for each later action.

```powershell
$draft = Invoke-SakhiDemo GET "/drafts/$($review.drafts[0].id)"
$draft.fields
```

Only after explicit approval run the confirmation.

```powershell
$confirmation = @{idempotency_key="$run-opening"; fields=$draft.fields}
$event = Invoke-SakhiDemo POST "/drafts/$($draft.id)/confirm" $confirmation
```

After row 5, GET /summary must show recorded_inventory.value 18 (10 + 30 − 22), available_cash.value 1490.00 (0 + 2860 − 1370) and outstanding_receivables.value 0.00.

### 2. Reconcile the physical count

Confirm the clock is synchronized and still on the same Kolkata day. Capture the actual observation instant, no later than server time. All inventory dates above and the three explanations must precede the count. Same-day date-only activity can cause 409 ambiguous_activity_time.

```powershell
$observed = [DateTimeOffset]::UtcNow.ToString('o')
$count = Invoke-SakhiDemo POST '/reconciliations' @{observation=@{product_id=$product.id; quantity='12'; observed_at=$observed}; idempotency_key="$run-count"}
```

Expected stock 18, observed 12, discrepancy −6. Save and understand a new utterance, “On <yesterday's ISO date> I gifted 3 jars of Pickle, sold 2 jars of Pickle on credit for ₹300 total and damaged 1 jar of Pickle.” Use $explained for all three occurred_at dates. Verify three distinct pending drafts for the same product. Gift and damage have no amount. Credit sale has amount 300.00. Correct and review before linking. **Do not confirm these individually.**

```powershell
$ids = @('<gift UUID>', '<credit sale UUID>', '<damage UUID>')
$path = "/reconciliations/$($count.id)"
$preview = Invoke-SakhiDemo PUT "$path/explanations" @{draft_ids=$ids}
Invoke-SakhiDemo GET $path
```

Check explained_discrepancy.value −6, unresolved_discrepancy.value 0 and unchanged summary. After explicit approval of the entire set run the following.

```powershell
$resolved = Invoke-SakhiDemo POST "$path/confirm" @{idempotency_key="$run-reconcile"; draft_ids=$ids}
Invoke-SakhiDemo GET '/summary'
```

Expect 12 jars, ₹1,490 available cash and ₹300 outstanding receivables.

### 3. Check the order and record only actual receipts

Use the supplied batch figure as the profile input and leave daily capacity unknown. The projected material requirement is an estimate. **Do not post ₹1,810 or ₹1,689.34 as an expense.** If the founder labels the profile input itself uncertain, set cost_estimated=true and expect an additional estimate warning.

```powershell
$costProfile = Invoke-SakhiDemo PUT '/cost-profile' @{product_id=$product.id; batch_quantity='30'; batch_material_cost='1810.00'; daily_capacity=$null}
$check = Invoke-SakhiDemo POST '/orders/check' @{product_id=$product.id; quantity='40'; unit_selling_price='130.00'; deadline=$deadline}
$check
$orderPath = "/orders/$($check.order_id)"
```

Expect conditional, capacity_assessment unknown, 15 days, 40 − 12 = 28 additional jars. Round 28 × 1810 ÷ 30 upward to paise for ₹1,689.34. cash_shortfall.value is ₹199.34. Projected revenue ₹5,200 does not change cash. Explain the funding and capacity risks. Only if the founder explicitly accepts those conditions run the next action.

```powershell
$accepted = Invoke-SakhiDemo POST "$orderPath/accept" @{idempotency_key="$run-accept"; acknowledge_conditions=$true}
Invoke-SakhiDemo GET '/summary'
```

Expect status accepted and cash still ₹1,490. Only after the founder confirms an actual ₹200 receipt in the demo scenario record it once.

```powershell
$receipt = @{idempotency_key="$run-advance"; amount='200.00'}
$advance = Invoke-SakhiDemo POST "$orderPath/advance" $receipt
Invoke-SakhiDemo GET "$orderPath/decision"
Invoke-SakhiDemo GET '/summary'
$record = Invoke-SakhiDemo GET '/records'
$record.confirmed_activity
$record.current
$record.products
```

Reassess the **same order**. Expect available_cash.value 1690.00, cash_shortfall.value 0.00, capacity_assessment unknown and feasibility_status conditional. Acceptance is a commitment. No goods have shipped.

Display the generated “Self-reported business records” with generated_at and timezone. Unfiltered confirmed_activity should show cash_sales 2860.00, expenses 1370.00, credit_sales 300.00, repayments 0.00, advances 200.00, net_cash_movement 1690.00 and orders_accepted 1. Verify current cash ₹1,690, receivables ₹300, production 30 and recorded inventory 12. No PDF export is assumed.

## Troubleshooting and closeout

| Symptom | Check |
| --- | --- |
| Connection refused or wrong UI | Verify both ports, loopback spelling, Vite strictPort and API base. Check actual network requests. |
| Health green but DB fails | Check database identity, role permissions, current revision and alembic check. |
| 401 or 403 | Restore /auth/me, reauthenticate if expired, check cookie jar, exact Origin, credentials and current CSRF. Never bypass guards. |
| 409 | Refresh draft, reconciliation or order. Check stale fields, date precision and acknowledgement. Review before retrying. |
| 422 | Check JSON fields, decimal strings, IANA zone, actual audio container and duration. |
| 429 | Respect Retry-After when present. Pause retries. Speech defaults to six requests per founder per minute per service. |
| 502, 503 or 504 | Inspect safe error code. Check local launcher, provider switches and integration status. Use editable text for STT failures and visible text for TTS failures. Extraction failure leaves the saved utterance for retry. Never claim a transaction succeeded. |
| Lost response | Reuse original source ID or identical action body and idempotency key. Repeated initial utterance creation and order checks can create new resources. Proposal-only results have no stored receipt. |

Log out with POST /auth/logout using the same headers and session, verify GET /auth/me returns 401, stop both servers with Ctrl+C and close private shells. Retain only sanitized checklist evidence.

## Deployment gates

Keep public deployment blocked until production phone delivery and session runtime replace the loopback-only authentication path, HTTPS and Secure cookies are verified, exact deployed origins and SameSite policy are reviewed, and cross-account and CSRF checks pass. Never deploy app.local_demo. Complete provider integration, browser wiring, independent speech checks, latency measurements, secret handling, database backup and restore rehearsal, and production rate-limit review. Speech limits are process-local. Review provider privacy and retention before using founder data.
