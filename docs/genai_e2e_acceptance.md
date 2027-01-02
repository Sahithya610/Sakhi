# Sakhi Phase 12D.5B — Authenticated E2E Acceptance

## Result and scope

The PostgreSQL-guarded acceptance run completed on 2026-12-28 against the verified test database `localhost:5433/sakhi_test` as `sakhi_user`. Backend tests use the repository's guarded random-schema fixtures. No paid Gemini or live Sarvam requests were made.

One complete authenticated transaction flow now exercises the real `FlatActivityExtractionProvider` with a mocked Gemini SDK response, the FastAPI conversation route, the real backend extraction adapter, persisted pending draft, review snapshot, authenticated confirmation route, PostgreSQL ledger effects, duplicate confirmation, and stored extraction replay. The provider is placed in the actual application's `app.state` and resolved through the production dependency. App-lifespan construction/cleanup is separately covered by the runtime tests.

The rest of the 20-case matrix is mapped to existing tests in [`evaluation/e2e_acceptance_cases.json`](../evaluation/e2e_acceptance_cases.json). Those references are checked by `tests/test_e2e_acceptance_mocked.py::test_acceptance_plan_has_all_twenty_scenarios_and_contract_fields`. A `split_coverage` result means the provider/adapter behavior and the backend behavior pass in separate tests; it does not claim a single end-to-end route for that scenario.

## Full authenticated sale: observed database effects

Test: `backend/tests/test_conversation_postgres.py::test_app_scoped_flat_provider_authenticated_cash_sale_confirmation_and_replay`

Founder setup is authenticated through the existing browser/session test fixture. The business has the active registered product `Pickle` with unit `jar`, opening cash explicitly initialized to 0, and one confirmed opening-stock event for 20 jars. The mock Gemini output supplies the extracted product, plural unit `jars`, quantity 12, unit price 130, cash payment, and the exact original utterance as evidence.

- Before extraction: inventory 20; available cash 0; one opening-stock event.
- After `/utterances/{id}/understand`: one persisted pending cash-sale draft with the business product UUID, quantity 12 and backend-calculated amount 1560.00. Inventory remains 20, available cash remains 0, and there is no cash-sale event.
- Review: the authenticated founder fetches the persisted draft and confirms its exact current fields.
- First confirmation: returns one cash-sale event for quantity 12 and amount 1560.00.
- After confirmation: inventory 8, available cash 1560.00, net cash movement 1560.00, and exactly one cash-sale event.
- Duplicate confirmation with the same idempotency key and fields: returns the same event ID. Event count and all balances remain unchanged.
- Replaying the understand request: returns the stored confirmed draft, does not call the mocked model again, and creates no duplicate event.

This proves backend Decimal calculation and transaction/idempotency behavior for the tested mocked extraction. It does not establish live Gemini extraction accuracy.

## Twenty-scenario result map

All named tests below passed in the complete offline suites. Coverage boundaries are explicit; the machine-readable case file contains the full test reference list per scenario.

| # | Scenario | Result | Executed evidence and boundary |
|---:|---|---|---|
| 1 | English cash sale | **Pass — full E2E** | `test_app_scoped_flat_provider_authenticated_cash_sale_confirmation_and_replay`; exact database effects above. |
| 2 | Telugu credit sale | **Pass — split coverage** | `test_flat_telugu_credit_sale_and_code_mixed_partial_payment`; `test_unknown_payment_and_unresolved_input`; `test_opening_stock_production_and_credit_sale_are_distinct`. No single Telugu route-to-confirmation flow. |
| 3 | Telugu-English production | **Pass — partial coverage** | `test_ordered_production_and_expense_prepare_as_two_drafts_without_lossy_mapping`; `test_multilingual_sale_and_multiple_activities_keep_nullable_fields_separate`; `test_multiple_activities_resolve_each_registered_unit_independently`. The exact code-mixed utterance is not run through the authenticated route. |
| 4 | Missing payment | **Pass — split coverage** | `test_missing_payment_stays_unknown_and_does_not_become_cash`; `test_unknown_payment_and_unresolved_input`. Missing payment is not inferred as cash; a full clarification round-trip is not tested as one route flow. |
| 5 | Contradictory amounts | **Pass — split coverage** | `test_contradictory_total_is_preserved_without_calculation`; `test_contradiction_direct_and_reconciliation_guard`. Contradiction blocks confirmation pending correction. |
| 6 | Partial payment | **Pass — unsupported settlement preserved** | `test_flat_telugu_credit_sale_and_code_mixed_partial_payment`; `test_partial_cannot_be_relabelled`. Facts remain distinct; backend rejects relabelling as cash or credit. Partial posting is not supported. |
| 7 | Multiple activities | **Pass — split coverage** | `test_multiple_flat_events_preserve_order_and_activity_specific_evidence`; `test_ordered_production_and_expense_prepare_as_two_drafts_without_lossy_mapping`; `test_proposals_only_and_atomic_rollback`; `test_batch_rolls_back_after_first_insert`. No partial batch persists on tested failure paths. |
| 8 | Opening inventory | **Pass — split coverage** | `test_supported_backend_intents_are_validated_without_execution`; `test_opening_stock_production_and_credit_sale_are_distinct`; `test_golden_with_observation`. Provider intent mapping and backend posting are separate tests. |
| 9 | Physical stock reconciliation | **Pass — split coverage** | `test_supported_backend_intents_are_validated_without_execution`; `test_observation_and_explanations_remain_separate_without_reconciliation`; `test_golden`; `test_protected_api`. Observation does not directly adjust stock; reconciliation requires its own review. |
| 10 | Expense | **Pass — split coverage** | `test_ordered_production_and_expense_prepare_as_two_drafts_without_lossy_mapping`; `test_authenticated_routes`. Provider mapping and authenticated backend confirmation are separate. |
| 11 | Credit repayment | **Pass — split coverage** | `test_credit_repayment_is_not_classified_as_a_new_sale`; `test_golden_with_observation`; `test_repaid_credit_sale_cannot_be_reversed_first`. Provider-to-route target resolution is not one combined flow. |
| 12 | New order feasibility | **Pass — proposal and backend route separately** | `test_order_check_remains_inert_proposal_during_adapter_preparation`; `test_order_intent_safeguards_remain_after_flat_mapping`; `test_authenticated_routes`. GenAI emits an inert proposal; only the authorized backend route creates a pending order. Provider-to-order route handoff is not combined. |
| 13 | Existing order reassessment | **Pass — split coverage** | `test_pending_order_reassessment_does_not_become_new_order_check`; `test_golden_reassessment_is_read_only`. Classification and backend reassessment pass separately; trusted target selection is not integrated in one flow. |
| 14 | Pending draft correction | **Pass — split coverage** | `test_correction_and_cancellation_remain_non_executing_proposals`; `test_review_retry_and_correction`; `test_mock_batch_review_retry_cancel_and_confirm`. Backend correction invalidates the old reviewed snapshot. Provider-routed correction is not in the route test. |
| 15 | Draft cancellation | **Pass — split coverage** | `test_correction_and_cancellation_remain_non_executing_proposals`; `test_mock_batch_review_retry_cancel_and_confirm`. Backend cancellation creates no ledger event; provider-to-cancel dispatch is unverified. |
| 16 | Explicit confirmation | **Pass — full E2E** | `test_app_scoped_flat_provider_authenticated_cash_sale_confirmation_and_replay`; founder confirms the exact persisted review fields through the authenticated endpoint. |
| 17 | Duplicate confirmation | **Pass — full E2E** | `test_app_scoped_flat_provider_authenticated_cash_sale_confirmation_and_replay`; `test_retries_and_reversal`. Same idempotency replay returns the original event ID and one sale remains. |
| 18 | Cross-user access | **Pass — split coverage** | `test_security_and_disabled_provider`; `test_foreign_batch_rolls_back_and_routes_isolate`; `test_cookie_authentication_business_and_logout`. Foreign resources are owner-scoped and return non-enumerating errors. |
| 19 | Provider failure and timeout | **Pass — safe failure paths** | `test_failure_then_proposal_only_retry`; `test_provider_failure_maps_to_backend_unavailable_without_batch`; `test_safe_provider_errors`. No draft/event is produced from failed extraction. No live availability claim. |
| 20 | Unsupported or ambiguous utterance | **Pass — safe rejection** | `test_flat_unsupported_turn_stays_unsupported`; `test_unsupported_turn_maps_to_safe_422_without_creating_draft`. 422 response, no draft and no ledger event. |

## Safety acceptance checks

- No sale event exists after extraction or draft creation and before confirmation.
- The backend computes 12 × 130 as Decimal 1560.00; the provider supplies unit price and does not send a calculated total.
- Registered product identity comes from authenticated business context. The plural `jars` resolves to the registered unit `jar`; no model-generated UUID is trusted.
- Founder confirmation submits the exact currently fetched draft fields. Duplicate confirmation is idempotent.
- Missing payment remains unknown; partial payment remains unsupported and cannot be coerced into a cash or credit sale.
- Correction, cancellation, foreign-resource and failure tests preserve no-write or stale-review protections.

## Full test results and commands

Backend, with PostgreSQL tests enabled:

```powershell
cd backend
$env:PYTHONPATH = (Resolve-Path ..).Path + [IO.Path]::PathSeparator + (Resolve-Path .).Path
$env:TEST_DB_NAME = 'sakhi_test'
..\.venv-integration\Scripts\python.exe -m pytest -q -rs
```

Current Phase 12D.6 result: **538 passed, 1 skipped**. The skipped test is the opt-in live Gemini case; it was not run. PostgreSQL fixtures connected only to `sakhi_test` and used guarded isolated schemas. The read-only database identity check verified `localhost:5433`, database `sakhi_test`, user `sakhi_user`.

GenAI offline suite:

```powershell
cd ..
.\.venv-integration\Scripts\python.exe -m pytest -q tests
```

Result: **417 passed**. This suite includes the updated acceptance-map reference integrity test.

`pip check` reported no broken requirements, and `git diff --check` passed after the Phase 12D.6 edits.

## Passed, unsupported, and unverified

- **Passed full E2E:** cash sale, explicit confirmation, duplicate confirmation, and stored replay (cases 1, 16, 17).
- **Passed split/component coverage:** cases 2–15 and 18–19. Their referenced tests pass, but the exact provider-backed authenticated workflow is not proven as a single run.
- **Passed safe rejection:** unsupported turn (case 20).
- **Expected unsupported backend operation:** partial-sale settlement (case 6). The test passes by proving it cannot be relabelled or posted.
- **Failed tests:** none.
- **Not verified:** live Gemini extraction; exact Telugu credit-sale and code-mixed production route workflows; full provider-to-route expense/repayment/reconciliation/order operation dispatch; native-speaker accuracy; live provider quota and latency.

## Phase 12D.6 readiness

**Ready for a controlled live Gemini test**, limited to validating model output and provider behavior. The authenticated cash-sale path, backend calculation, confirmation and idempotency are independently verified with mocked Gemini and PostgreSQL. Live testing must use a small, explicitly bounded case set and must not automatically confirm or post transactions. Do not treat this verdict as production readiness or as evidence of live multilingual accuracy.

## Phase 12D.6 controlled live runner prepared

Prepared, but **not executed**. The runner is `scripts/live_gemini_backend_smoke.py`; its authenticated pytest case is `backend/tests/test_live_gemini_conversation.py::test_controlled_authenticated_live_smoke`. Normal pytest skips the live test before starting its fixtures. The launcher rejects execution unless `--live` is explicitly supplied.

The latest masked preflight confirmed that a `GEMINI_API_KEY` is configured (its value was not displayed), the model is `gemini-2.5-flash`, and a read-only connection verified `localhost:5433/sakhi_test` as `sakhi_user`. The live runner remains unexecuted pending explicit approval; this preflight made no Gemini request and created no synthetic business data.

Eight fixed synthetic cases and labels are in [`evaluation/dataset_phase12d6_live_smoke.json`](../evaluation/dataset_phase12d6_live_smoke.json): English cash sale; Telugu credit sale; Telugu-English code-mixed production; missing payment; contradictory sale totals; ordered production plus expense; new order feasibility; and an unsupported cricket-score request. The Telugu wording uses the founder-provided forms, and the trusted test business registers exactly `Pickle` / `jar`. These examples are synthetic and have not been native-speaker validated. Existing acceptance and historical benchmark reports remain unchanged.

The explicit command, after approval, is:

```powershell
.\.venv-integration\Scripts\python.exe scripts\live_gemini_backend_smoke.py --live --max-cases 8 --rpm 5 --report evaluation\phase12d6_live_gemini_smoke_v3.json
```

The output path must not already exist; the runner refuses to overwrite it. `--max-cases` is bounded to 1–8 and `--rpm` to 1–5. Requests run sequentially with the provider's 13-second and backend's 15-second execution deadlines unchanged. Benchmark pacing happens before each authenticated `understand` HTTP request, outside both deadlines. For the live benchmark only, the runner disables the provider's in-endpoint retry and performs at most one sequential endpoint retry after pacing; this keeps retries within the 5 RPM physical-call limit. SDK retries remain one attempt. Each physical `generate_content` call is counted, and the total provider-attempt budget cannot exceed 16.

Preflight checks credentials only as a boolean, reports the configured model without printing credentials, requires `gemini-2.5-flash`, verifies the flat provider and its limits after app startup, and connects read-only to verify `localhost:5433/sakhi_test` as `sakhi_user`. Business, product, opening cash and stock are synthetic and use guarded PostgreSQL test fixtures in isolated schemas. The runner checkpoints a UTF-8 report before and after each case. Authentication/permission, exhausted quota, and permanent invalid-request failures stop further cases; transient failures remain visible in per-attempt diagnostics. No raw provider error body, auth material, or API key is written to the report.

Only the English cash-sale case can confirm a draft. It does so only if the fetched review snapshot exactly matches the predeclared sale, registered product, quantity, amount, intent and grounded evidence. Every other case remains unconfirmed. Unsupported rejection is reported separately from supported financial extraction accuracy. The report separates extraction metrics from backend workflow effects, and records actual/expected intents, field checks, clarification, evidence, unit/product resolution, endpoint and provider latency, attempts, failures, and database changes.

## Phase 12D.6B remediation notes

The saved eight-case report shows the missing-payment endpoint timing out after a 4.53-second Gemini attempt while pacing was inside the route. The provider's own 13-second timer paused for pacing, but the backend's independent 15-second `anyio.fail_after` did not. The runner now paces before the HTTP request and moves its one retry to a separately paced endpoint request. It reports pacing wait, SDK latency, endpoint latency, and total case latency separately.

The Telugu sale preserves the surface product mention `పికిల్`. Product lookup is still exact and business-scoped; the registered product is `Pickle`, and the backend has no product-alias field or API. The correct current path is clarification. A future alias design needs an explicit founder-approved, business-scoped alias store and exact normalized matching; no alias schema or endpoint was added here.

The multiple-activity utterance explicitly dates production as today but does not state a date in the separate expense clause. Backend preparation validates dates per activity and does not inherit a neighboring event date, so the fixed expected result now requires date clarification for the expense. A backend unit test covers this rule.

New reports record independent before-understand, after-understand, and after-confirmation snapshots. Calculation metrics distinguish verified amounts, correctly withheld amounts, incorrect, failed, unavailable, and not-applicable cases. Historical live reports were preserved and not rescored because they lack the saved per-event date and immediate post-understand snapshot needed for reliable rescoring.

The focused rerun selects only the three affected scenarios. At most three logical cases and six Gemini attempts are possible (one retry per case); the global cap remains 16 attempts and pacing remains at most five starts per minute:

```powershell
.\.venv-integration\Scripts\python.exe scripts\live_gemini_backend_smoke.py --live --case-ids credit_sale_te,missing_payment,multiple_activities --max-cases 3 --rpm 5 --report evaluation\phase12d6_live_gemini_targeted_remediation.json
```

This command is prepared but has not been run. Approval is still required before live requests. Offline coverage includes the mocked authenticated runner, an external retry with fake pacing, report snapshots, calculation classification, case selection, and the per-activity date rule.

## Phase 12D.7 saved-report acceptance review

The three reports are historical artifacts and remain unchanged. The one-case fixture-fix report and eight-case `smoke_v2` report were produced before the runner separated the immediate post-understand database snapshot from post-confirmation effects. In both, the cash-sale `summary_after_understand` shows the later confirmed cash/inventory values even though the report says `no_effect_before_confirmation=true` and the event count did not change. This internal contradiction means those balance snapshots cannot prove the pre-confirmation invariant. Their explicit confirm response, replayed event ID and single sale are evidence of the confirmation result; guarded PostgreSQL route tests establish that extraction itself leaves ledger effects unchanged.

The targeted report `evaluation/phase12d6_live_gemini_targeted_remediation.json` is the corrected three-case run. All three requests completed with 3 attempts and no retries under the five-RPM limit. It reports 100% intent, 8/8 expected financial fields, 100% applicable calculation handling (two backend-calculated amounts verified and one appropriately withheld), 100% evidence, clarification and expected product-resolution outcomes. The Telugu product mention did not resolve to a registered UUID: the expected safe behavior was clarification because no approved business alias existed. Missing payment stayed `unknown`; no cash assumption or confirmation occurred. The multi-activity batch was preserved, but its undated expense required clarification and was not confirmed. All three cases kept the ledger event count and balances unchanged through `understand`.

The pacing report records 19.321 seconds total wait (0, 9.321, 10.000 seconds across cases), separate from mean API latency of 2.047 seconds and mean endpoint latency of 2.099 seconds. The targeted run had a 13-second provider deadline, at most one runner retry per case, provider-internal retries disabled for that run, and a 16-attempt total cap; it used 3 attempts and 0 retries. The historical timeout was caused by pacing inside the request path, not a 4.53-second model response exceeding the route deadline. No live call was made during this acceptance review.

The full frontend contract and actual endpoint sequence are in [`genai_integration_handover.md`](genai_integration_handover.md), including cookie/CSRF authentication, utterance submission, understanding, draft review/edit/cancel, explicit confirmation, and error handling. The clarification endpoint is not a free-form chat API: supported draft edits use `PATCH /drafts/{id}`, or the founder may submit a new utterance and request owned pending context. No frontend implementation or browser acceptance has been performed.

Remaining limitations: product aliases require a backend-owned business-scoped contract; partial-payment settlement is unsupported; the three remediation cases did not exercise confirmation; and synthetic multilingual cases do not establish native-speaker or real-world voice accuracy. The one-case cash confirmation report has the noted snapshot inconsistency, so confirmation safety is corroborated by separate guarded PostgreSQL tests, not that pre-confirm summary. No results from the three reports have been pooled or relabeled as one benchmark.

