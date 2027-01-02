# Sakhi backend integration acceptance

30 December 2026 · FastAPI, PostgreSQL and FlatActivityExtractionProvider · Gemini 3.5 Flash-Lite SDK responses mocked

**Verdict — Pass for authenticated backend integration with the local test identity provider.** All seven modes reached authenticated review and ledger confirmation. Live extraction accuracy, real speech quality, frontend behavior and production identity delivery remain outside this sign-off.

## Results

| Check | Result |
| --- | --- |
| GenAI suite | 508 passed |
| Backend suite with PostgreSQL | 573 passed, 1 skipped |
| Total | 1,081 passed, no failures, 1 skipped |
| Dependency consistency | pip check passed in .venv-integration |
| Working tree and staged changes | Both diff whitespace checks passed |

The sole skip was the intentionally gated live Gemini smoke test. No Gemini or Sarvam requests were made. Counts exclude separate focused reruns. Relative to 561 backend passes, the suite added six regional posting scenarios, four clarification scenarios and two temporal checks. Existing tests received additional assertions.

Before each database run a read-only connection checked the configured testing URL, current_database() = sakhi_test, inet_server_port() = 5433 and transaction_read_only = on. The existing fixtures used isolated migrated schemas with rollback or cleanup. The count of matching test schemas was zero before and after testing. No application migration or data changes were applied to development or production.

## Authenticated posting matrix

Each row is an independent business. Each started with 20 jars, zero receivables and ₹1,000 cash, except the existing English test which started with ₹0. The inventory figure is in jars. Cash and receivables are final rupee balances. Every row passed.

| Mode | Scenario and calendar reference | Inventory | Cash | Receivables |
| --- | --- | ---: | ---: | ---: |
| English | Today, cash sale of 12 at ₹130 each | 8 | 1,560.00 | 0.00 |
| Telugu | ఈరోజు, credit sale of 5 at ₹200 each, unit జార్లను | 15 | 1,000.00 | 1,000.00 |
| Telugu-English | Ninna, ₹250 expense | 20 | 750.00 | 0.00 |
| Hindi | आज, production corrected from 3 जार to 4 | 24 | 1,000.00 | 0.00 |
| Hindi-English | Aaj, 3 at ₹100.25 each, full payment mila | 17 | 1,300.75 | 0.00 |
| Kannada | ನಿನ್ನೆ, 2 ಜಾರ್ sold on credit for ₹200 total | 18 | 1,000.00 | 200.00 |
| Kannada-English | Ninne, expense recovered from text at ₹50.25 and corrected to ₹50.75 | 20 | 949.25 | 0.00 |

The tests used the session and CSRF flow with simulated OTP delivery. Mock Gemini SDK responses entered the real flat provider and actual backend schemas. The app-scoped provider received the registered product context. The backend resolved UUIDs for product movements, preserved original text and evidence in PostgreSQL and retained the selected language despite the mock returning mixed. Expenses had no product movement. For unit-price sales, stored extraction totals were null and the backend calculated the amount with Decimal. No change to the event list or summary occurred at extraction. Replay reused stored drafts. Each successful confirmation created exactly one additional event.

## Safety and lifecycle matrix

| Scenario | Verified result |
| --- | --- |
| Missing payment | Kannada unknown payment kept event type and amount unset. The review asked for payment details. |
| Ambiguous date | Hindi-English Kal with unknown payment produced separate date and payment questions. Bare कल also remained unresolved in temporal tests. |
| Contradictory total | Hindi 2 × ₹100.25 versus ₹220 preserved the contradiction. The backend calculated ₹200.50. Confirming the conflicting amount returned 409 financial_review. |
| Partial payment | Kannada-English ₹200 with ₹80 paid and ₹120 due remained blocked. Relabeling it cash returned 409 unsupported_settlement. |
| Correction and stale review | Hindi production and Kannada expense returned revised localized read-backs. Old fields returned 409 stale_draft. Concurrent changes to pending extraction context returned 409 context_changed. |
| Cancellation | Cancelled drafts became rejected. Subsequent confirmation was blocked. No ledger entry was added. |
| Unsafe confirmation | Extra reply fields on an otherwise complete HTTP confirmation returned 422. The conversation gate independently rejected acknowledgements, uncertainty, questions and qualified replies. |
| Explicit confirmation | The authenticated route returned 201 for reviewed fields and an idempotency key. Hindi and Kannada conversation tests separately checked explicit affirmative text and single-use authorization. |
| Duplicate confirmation | The identical retry returned the same event ID. A new key on an already confirmed regional draft returned 409. Existing concurrent writer tests cover duplicate requests, competing keys and last-item races. |
| Business isolation | A valid foreign confirmation returned 404. The other business retained a pending draft with no event. Existing tests exercised foreign extraction, cancellation, product isolation, CSRF, origin and revoked sessions. |
| Timezones and dates | Relative calendar dates followed the saved timestamp in Pacific/Honolulu. Replay under Pacific/Auckland preserved the review. Existing calendar tests cover India, US and year boundaries. |
| Localized responses | Hindi and Kannada clarification and review were checked on the authenticated route. Correction, cancellation and affirmative text were also checked in the conversation helpers. HTTP cancellation and confirmation return structured state and event data. |
| Financial precision | Existing service tests verify exact products, paise rounding, maximum precision and invalid input. The regional route verified ₹300.75 from 3 × ₹100.25. |

## Coverage and changes

- backend/app/services/extraction.py contains the only runtime fix. Ninna and Eeroju failed to resolve before the change. They now use the same yesterday and today offsets as నిన్న and ఈరోజు.
- backend/tests/test_conversation_postgres.py reuses the authenticated founder, isolated writers, app-scoped provider and mocked SDK. It extends English evidence checks and adds the regional posting and clarification cases.
- backend/tests/test_extraction.py covers both transliterated dates at a year boundary.
- backend/tests/test_integration_postgres.py verifies foreign confirmation rejection.
- tests/test_multilingual.py checks localized correction, cancellation and confirmation messages.
- docs/backend_integration_acceptance.md records this acceptance run.

Existing tests in test_extraction_postgres.py, test_ledger_postgres.py, test_temporal_postgres.py, test_auth_postgres.py, test_financial.py and test_confirmation.py supplied the remaining financial, concurrency, time, authentication and confirmation coverage. No frontend files, credentials or deployment settings changed.

## Frontend contract

1. Use the default /api/v1 prefix, authenticated session cookie, trusted origin, X-CSRF-Token on writes and an IANA X-Timezone. Never submit owner or business identity as authorization.
2. For text use en-IN, te-IN, hi-IN or kn-IN. Preserve the selected regional locale for Telugu-English, Hindi-English or Kannada-English. For optional speech, POST /speech/stt with multipart file and optional language_code. Omission or unknown requests detection. POST /speech/tts takes text and a concrete language_code. Keep consent and user transcript review.
3. POST /utterances with original_text and language. POST /utterances/{id}/understand with {} or pending_draft_id. Inspect status, drafts, original_sales, clarifications, proposals and read_backs keyed by draft UUID. Treat proposals and read-backs as review data. Show unresolved issues and duplicate warnings. Preserve decimal strings and returned date precision.
4. PATCH /drafts/{id} with corrections. Refresh understanding and discard prior approval. Follow review_payment, edit or cancel_and_replace guidance. POST /drafts/{id}/cancel for cancellation. Do not recast partial settlements.
5. Only after explicit approval of the current review send POST /drafts/{id}/confirm with the complete reviewed fields and idempotency_key. Reuse the identical payload and key on a transport retry. A 409 requires inspection and fresh review. Refresh GET /summary and GET /events after success. The API cannot determine user intent from a syntactically valid confirmation. Never convert raw speech or an ambiguous acknowledgement directly into a confirmation request.

## Boundaries

The real database and routes were tested locally. The simulated OTP runtime is restricted to local development and test. This run does not establish production authentication, live model quality, transcription accuracy, pronunciation, or browser behavior. Exact product matching and approved unit aliases still apply. Partial settlements remain unsupported for posting. No live benchmark was triggered.
