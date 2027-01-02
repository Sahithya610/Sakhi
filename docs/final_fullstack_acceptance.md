# Sakhi full-stack acceptance

1 January 2027 · Windows · branch `genai` · starting commit `f95c188`

**Local demo verdict — core workflows verified, with limits on live provider coverage.** The browser reached actual FastAPI, PostgreSQL, authentication, draft review, confirmation, reconciliation, decisions and records. External model responses were controlled in the browser tests. A separate approved live check exercised the providers. One Gemini request failed, and no live test covered every regional voice. This audit establishes local demo behavior only.

## Findings and changes

| Severity | Finding and cause | Resolution and evidence |
| --- | --- | --- |
| High | Both voice providers were disabled even though the private Sarvam key was populated. Speech routes had no active client pools. | Enabled both providers in the ignored local configuration. Live synthesis and transcription each returned 200. Kept the sample configuration disabled by default. |
| High | The backend GenAI lifespan loaded every private dotenv setting into process environment. Password mode then leaked into OTP-only test configurations that explicitly bypassed dotenv. This caused authentication, speech and dependent database tests to fail in suite order. | Read the explicit backend file into a private mapping with process overrides. Kept standalone GenAI loading behavior. Added assertions for no exported password flag or Gemini key. The original database run had 83 failures, 48 setup errors, 473 passes and one skip. The corrected suite passed. |
| High | Late TTS failures and timeouts returned a clean end to a partial MP3. A browser could treat partial playback as complete and resume listening. Raising inside the streamer alone still let the HTTP middleware finish the response. | Abort the transfer after headers on a late failure. Forward ASGI frames directly while preserving timezone validation, context reset, CORS and no-store headers. Check final ASGI frame in tests. A deliberately broken stream in Chrome now reports “Voice was interrupted.” The initial HTTP status can still be 200 because the headers already went out. |
| Medium | The Understand composer allowed input longer than FastAPI's 4,000-character maximum. Sending it could clear the editable draft and return generic 422 feedback. Combined text and speech used UTF-16 length inconsistently. | Count Unicode code points, retain the draft, block oversized submission in the controller and UI, and show a localized length hint. Chrome checked 4,001 characters. Automated coverage includes the exact limit with supplementary characters. |
| Medium | Unsupported utterances, transcription outages and playback outages shared overly broad messages. | Map the specific error codes to actionable guidance in all four interface languages. No raw provider diagnostics are displayed. An incomplete sale takes the normal clarification path. |
| Medium | One of eight approved Gemini attempts returned 503 during credit-sale extraction. The safe response alone does not establish the upstream cause. | A later separate extraction succeeded. Kept bounded retries and existing deadlines. This remains a live availability risk. A retry uses the acknowledged utterance ID. |
| Medium | Local setup instructions included a plain Uvicorn command that leaves password routes unavailable and outdated claims that the extraction provider was disconnected. | Updated backend README and documented the dedicated launcher below. The running demo uses loopback only. |
| Low | Concurrent Vite middleware tests and dev servers shared the same Windows dependency cache. A rename failed with EPERM during the voice panel test. | Give Node test files separate Vite cache directories. All 264 frontend tests then passed with the dev servers running. |
| Low | Several browser harness starts timed out during concurrent Chrome launches. The Vite root still returned 200. | Retried the affected flows individually. No application timeout was increased. These runs do not establish performance under load. |

### Scope and files

Reviewed frontend services, connected screens, localization and previews, backend routes, services and schemas, Alembic revisions, GenAI configuration and extraction, test fixtures, evaluation material and setup documentation. Existing changes to `backend/.env.example`, `tests/test_multilingual.py` and the untracked `docs/backend_integration_acceptance.md` were preserved. No commits or pushes.

- Local only — `backend/.env` provider switches. No credentials were added to source, reports or the browser. Both private env files are ignored. The 26 built JS assets contained zero matches for the configured Gemini, Sarvam and OTP secret values.
- Runtime — `backend/app/main.py`, `backend/app/services/speech.py`, `backend/app/services/genai_runtime.py`, `sakhi_genai/genai/config.py`.
- Frontend — `frontend/src/pages/Understand.jsx`, `frontend/src/features/understand/conversation.js`, `frontend/src/services/sarvam.js`, `frontend/src/i18n/{conversation,kannada,speechErrors}.js`, `frontend/vite.config.js`.
- Regression coverage — `backend/tests/test_genai_runtime.py`, `backend/tests/test_speech.py`, `frontend/tests/connectedConversation.test.js`, `frontend/tests/sarvam.test.js`.
- Documentation — `backend/README.md` and this report. Temporary Chrome automation used Playwright Core in an ignored audit directory. No application dependency or lockfile changes.

## Environment and verification

| Check | Evidence |
| --- | --- |
| Python | Repo `.venv-integration`, Python 3.14.4. pip check clean. Offline dry run against both requirement files found installed dependencies. FastAPI 0.168.4, Uvicorn 0.58.0, SQLAlchemy 2.1.10, psycopg 3.3.10, google-genai 3.12.0, httpx 0.29.0 and argon2-cffi 25.1.0. |
| Web | Node 24.15.0, npm 11.12.1, React and React DOM 19.3.1, Vite 8.4.5, ESLint 10.17.0. npm ls reported the direct dependencies installed. |
| Database | Read-only connections verified sakhi_db and sakhi_test on localhost port 5433. Development is at Alembic head e10ad2c457ab. Test schemas migrated from scratch under the existing guarded fixture. A final read-only query found zero matching test, ledger_test or password_upgrade schemas. No migrations, test account writes or destructive tests against development or production during this audit. |
| Services | Existing Vite on 127.0.0.1:5173 returned 200. Restarted app.local_demo on 127.0.0.1:8000. Separate Vite and FastAPI instances on 5189 and 8019 isolated browser tests. Normal Vite launch detected its existing project lock, so the temporary server used a separate port and the supported bypass flag. |
| Browser boundary | Credentialed requests, exact origins, private cookies, CSRF on authenticated writes, no-store and session expiry handling checked. Unauthenticated GET /api/v1/auth/me returned 401 with the expected origin and credential headers. Use 127.0.0.1 consistently for same-site cookies. |
| Providers | Gemini and Sarvam keys present and accepted in limited checks. Gemini model gemini-3.5-flash-lite. Saaras saaras:v4 in codemix mode. Bulbul bulbul:v4-flash, aarti_hi_customer, pace 1.05, 24 kHz MP3. OTP secret and database credentials populated. |

## Contract review

Paths below are relative to `/api/v1`. The shared client sends cookies, JSON or multipart as appropriate, rejects redirects and checks session ownership after async work. Authenticated mutations include X-CSRF-Token. Business calls and restoration send X-Timezone Asia/Kolkata. Other auth requests use the backend default. No service keys belong in Vite variables.

| Consumer | Method and path | Payload and response checks |
| --- | --- | --- |
| Authentication | POST /auth/register, /auth/login, /auth/request-otp, /auth/verify-otp, /auth/logout. GET /auth/me | Username and password or phone number then challenge ID and OTP string. Session identity, expiry, onboarding flag and CSRF token checked. Logout expects 204. |
| Setup | GET /businesses/me, POST /businesses, GET and POST /products, PUT /businesses/me/opening-cash | Name, product name and unit, decimal cash string. Re-read setup to verify owner, IDs and saved values. |
| Understand | POST /utterances, POST /utterances/{id}/understand | Original text and language, then empty object or pending draft ID. Validate utterance ID, batch status, drafts, clarifications, proposals and original sales. |
| Review | GET and PATCH /drafts/{id}, POST /drafts/{id}/cancel and /confirm, GET /events and /summary | Only edited fields on PATCH. Confirmation uses full reviewed fields and a stable idempotency key. Compare event identity and financial fields. Recover lost responses by checking status. |
| Reconcile | POST /reconciliations, GET /reconciliations/{id}, PUT /reconciliations/{id}/explanations, POST /reconciliations/{id}/confirm and /cancel | Product, physical quantity, observation time and request key. Validate draft IDs, remaining discrepancy and latest review before confirming. |
| Decide | PUT /cost-profile, POST /orders/check, GET /orders/{id}/decision, POST /orders/{id}/accept and /advance | Batch costs and capacity, product, quantity, unit price and deadline. Validate returned terms and decision. Acceptance and actual advance use separate keys. |
| My Business | GET /summary and /records | Product-specific readings and paginated events with offset, limit and optional local dates. Checks business ownership and count changes. |
| Voice | POST /speech/stt and /speech/tts | Multipart file and language_code. Transcript and language checked. JSON text and language_code for synthesis. Require audio/mpeg and a readable, nonempty blob. |

No path or method mismatch was found in these clients. DELETE /users/me and POST /events/{id}/reverse exist on the backend without corresponding connected actions in the inspected UI. Account deletion safeguards were tested at API level. Preview screens and simulated data are gated by Vite DEV flags. Home prompts are starter text. Browser financial results came from backend responses.

## Workflow acceptance

Chrome used synthetic accounts, a fake microphone, real browser cookies and live HTTP to the isolated FastAPI instance. PostgreSQL, authentication, business services and draft validation were real. The browser harness replaced the Gemini SDK output and Sarvam transport. Live checks are identified separately.

| Workflow | Evidence and result |
| --- | --- |
| Registration, login, logout, restoration | **Pass in Chrome.** Registration 201, logout 204, login 200. Restored cookies in new browser contexts and verified /auth/me and protected navigation. |
| Simulated OTP | **Pass in Chrome.** Development auth-local preview with the in-memory delivery provider and synthetic number returned 200 for request and verification. No SMS or WhatsApp was sent. The ordinary demo starts with password login. |
| Onboarding and navigation | **Pass in Chrome.** English selection, business, Chicken Pickle, Jars and ₹1,000 opening cash saved. Setup returned to the requested protected page. My Business showed live balances. Opening inventory is a separate reviewed activity. |
| Opening inventory | **Pass in Chrome.** Reviewed 20 jars as opening stock. Confirmation returned 201 and My Business showed 20 jars. |
| I sold something today. | **Pass.** Live request returned clarification_required. Chrome walked payment, product, quantity and amount, reached review and cancelled. Four edits reused the saved utterance, then cancellation returned 200. |
| I sold five jars of Chicken Pickle for 500 rupees in cash today. | **Pass.** Live review draft had quantity 5 and ₹500.00. Browser account confirmed production of 20 and sale of 5. Dashboard showed 15 jars, ₹1,500 cash, zero due and both events. |
| Yesterday I spent 300 rupees on ingredients. | **Pass.** Live pending expense of ₹300. Browser confirmation reduced cash from ₹1,650 to ₹1,350. |
| I made 20 jars today. | **Pass with clarification.** A unit alone did not verify the product. The backend withheld the quantity until product and unit verification. The explicit Chicken Pickle version reached review in Chrome. |
| I sold 5 jars on credit for 500 rupees. | **Partial live.** First request returned 503. A later direct live provider call captured credit, 5 and ₹500, but treated “jars” as a product mention. Chrome asked for a date with the incomplete fixture. A fully specified credit sale was reviewed and confirmed through reconciliation. Do not assume the only registered product. |
| Contradictory details | **Pass with mock.** Two jars at ₹100 each with stated total ₹500 elicited an amount question. No confirmation button was available. |
| Corrections and cancellation | **Pass in Chrome.** Edited production to 31 December before confirming. Updated the sale time during reconciliation. Cancelling a pending sale left it out of the ledger. |
| Reconciliation | **Pass in Chrome.** An existing date-only stock movement on count day correctly returned 409 ambiguous_activity_time. A separate account with previous-day production recorded 20, counted 15, linked an explicit five-jar credit sale at 11:00 IST, reviewed and confirmed. The result showed 15 jars and ₹500 due. |
| Repayment and records | **Pass in Chrome.** Confirmed ₹100 repayment. Full records showed ₹500 credit sales, ₹100 repaid and ₹100 net cash movement. The expected remaining receivable is ₹400. The records view showed the prior-day production and the sale time. |
| Decide | **Pass in Chrome.** Missing profile returned an insufficient-information recommendation. Saved ₹250 per 10 jars and capacity of 20 per day. With 15 available for an order of 20, reassessment estimated ₹125 materials for the remaining 5. The changed decision required a fresh check. A fresh order was accepted. A separate six-jar order accepted and recorded ₹150 actual advance, yielding ₹1,650 and unchanged 15 jars. Updated prices and stale decisions also have automated coverage. |
| English, Telugu, Telugu-English, Hindi, Hindi-English, Kannada, Kannada-English | **Pass with controlled providers.** Regional PostgreSQL cases exercise ledger posting and clarification. Chrome switched the date question across all four UI locales. Mixed language input uses the corresponding regional locale and codemix, with no separate mixed-language buttons. Live speech was English only. |
| Voice capture and playback | **Pass in controlled browser checks.** Chrome granted synthetic mic access, recorded about two seconds, uploaded through the real audio parser and received a transcript. The spoken message reached clarification, displayed Edit transcript, and began playback. An intentionally truncated stream showed an interruption error after the middleware fix. Consent, pause, replay, cancellation, transcript editing and auto-listening locks also have automated coverage. |
| Voice live | **Limited pass.** One approved Bulbul request produced 69,120 bytes of MP3. One Saaras request on that clip returned “I sold five jars of chicken pickle for five hundred rupees in cash today.” No physical microphone, human listening panel or full live voice-to-ledger run. Continuous mode sends speech automatically after consent and offers later editing. Manual review mode permits editing before sending. |
| Financial safeguards | **Pass in guarded tests.** Exact Decimal parsing excludes float, nonfinite and excess precision. Event effects, ownership, replay, concurrent writers, rollback, stale checks, duplicate keys, date interpretation, partial payments and deletion guards exercised. The live HTTP extraction series retained only its single seeded stock event. No live provider response was confirmed. |
| Layout and responsiveness | **Sampled.** Browser pages at 390 px had matching document width. The credit clarification also fit 1280 px. No uncaught JS exception in the successful sampled paths. Browser permission denial, alternate codecs, slow real networks and physical mobile devices still need device testing. |

## Test record

| Check | Result |
| --- | --- |
| GenAI | 508 passed |
| Backend with TEST_DB_NAME=sakhi_test | 604 passed, one gated live-runner test skipped |
| Frontend Node tests | 264 passed |
| Total automated | 1,376 passed, one skipped |
| ESLint and Vite production build | Both succeeded with the API base explicitly configured for this local build |
| Browser | Separate Playwright Core / installed Chrome checks described above. Individual audit runs excluded from the automated count. |
| Approved live budget | Eight Gemini attempts with integrated retries disabled, one TTS and one STT. Seven Gemini successes and one 503. Four successful extractions through authenticated FastAPI, three direct provider successes. No further paid calls. |

Successful authenticated live extractions took about 1.3–2.5 seconds in this sample. This is too small for a latency guarantee. The saved-ID retry path and draft refresh avoid repeating the original submission. The additional reconciliation reads check freshness before posting. No timeout increases, automatic financial confirmation or speculative product matching were added.

## Launch

The existing demo is at [Sakhi](http://127.0.0.1:5173) with [API health](http://127.0.0.1:8000/api/v1/health). Use the following after shutdown. Leave the current servers alone if they are already running.

PowerShell terminal 1, from the checkout with PostgreSQL running and the existing private configuration in place

```powershell
Set-Location C:\Hackathon\Sakhi
$env:PYTHONPATH = $PWD.Path
Set-Location backend
..\.venv-integration\Scripts\python.exe -m alembic current
..\.venv-integration\Scripts\python.exe -m app.local_demo
```

PowerShell terminal 2

```powershell
Set-Location C:\Hackathon\Sakhi\frontend
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'
npm.cmd run dev
```

For the optional interactive simulated OTP flow, set `$env:OTP_PROVIDER = 'simulated'` in terminal 1 before starting the launcher from a private interactive console. Open [local OTP](http://127.0.0.1:5173/?preview=auth-local). Use the challenge UUID in that console. Keep the code private. Password authentication works without this override.

### Configuration and remaining action

No missing keys detected in the existing checkout. Keep all secrets in the private backend environment. A fresh checkout needs the DB connection, both provider keys, a private random 32-byte hex OTP digest secret, development mode, LOCAL_PASSWORD_AUTH=true, COOKIE_SECURE=false for loopback HTTP, COOKIE_SAMESITE=lax, the exact browser origin, and STT_PROVIDER=sarvam and TTS_PROVIDER=sarvam. The sample file deliberately keeps sensitive features off. Never expose this local launcher publicly. Real provider usage can incur charges.

Before presenting, check physical microphone permissions and audible playback on the demo device. Use a fully specified product, unit, payment, total and date for a predictable sale demo. Same-day counts cannot safely order previously confirmed date-only movements. Use a prior-day opening balance for a synthetic reconciliation demonstration. No production deployment, real identity delivery, load test or seven-language live accuracy sign-off was performed.

### Repeat automated checks

Run with the existing isolated test database only. The test fixtures verify current_database() before creating temporary schemas. Keep live-runner flags unset.

```powershell
Set-Location C:\Hackathon\Sakhi
.\.venv-integration\Scripts\python.exe -m pip check
.\.venv-integration\Scripts\python.exe -m pytest -q tests
$env:PYTHONPATH = $PWD.Path
$env:TEST_DB_NAME = 'sakhi_test'
Set-Location backend
..\.venv-integration\Scripts\python.exe -m pytest -q -rs tests
Remove-Item Env:TEST_DB_NAME
Set-Location ..\frontend
node --test tests/*.test.js
npm.cmd run lint
$env:VITE_API_BASE_URL = 'http://127.0.0.1:8000/api/v1'
npm.cmd run build
```
