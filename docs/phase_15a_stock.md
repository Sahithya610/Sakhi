# Phase 15A · Stock management

The local work starts at `4c098e1` on `origin/backend`. The main branch did not yet contain Phase 14 or the initial Stock report. No branch was published.

## Deployment

Run the project’s normal Alembic upgrade to head against the intended environment before enabling Stock receipts. Revision `a51c81e7f302` extends the existing business event constraint and requires a product and quantity for a receipt. It rejects cash amounts and order links on receipts. Downgrade fails if receipts exist, preserving history. Only guarded PostgreSQL test schemas were migrated during this work.

## Owner workflow

Open **Stock** after setup. The dashboard shows the active product, its registered unit, confirmed quantity, net production and sales today, the most recent non-cancelled physical count, pending reviews and paginated history. The UI requests India time. A reversal contributes its signed effect on the reversal date. A previous day's reversal can therefore make a daily total negative.

| Action | Effect after confirmation |
| --- | --- |
| Stock received | Increases inventory without counting production or spending cash |
| Production | Increases inventory and production |
| Gift or sample | Reduces inventory |
| Damaged or spoiled | Reduces inventory |
| Check my stock | Saves an observation and opens Reconcile. Inventory stays unchanged until explained corrections are confirmed. |

Choose a movement, enter a positive quantity with up to three decimal places, review the signed change and select **Confirm & record**. Immediate actions use server time. Record any related payment separately. For opening stock, dated activities or a sale with unrecorded stock, use the existing Understand workflows. Free-form adjustments remain unavailable.

To resume a count, choose **Review corrections**. Reconcile reloads reserved drafts and their saved extraction evidence. Review and save the selection again if it has changed or was restored after a reload. Follow the existing explanation, exact-time, validation and confirmation steps. A legacy count without a saved proposal remains visible as a physical reading and requires a fresh check. This does not close historical reviews or change Decide's safeguards.

## Integration and safeguards

- `GET /api/v1/records/stock?offset=0&limit=10` reads confirmed events, including corrections and reversals, and separate physical observations.
- `POST /api/v1/stock/confirm` accepts only `kind`, `product_id`, `quantity`, `idempotency_key` and `confirmed: true`. Allowed kinds are `stock_received`, `production`, `gift` and `damage`. The session determines ownership. CSRF, a business lock, active product validation, decimal checks and the existing ledger posting and reversal rules apply.
- Retries reuse the reviewed request key. The UI holds uncertain requests in memory across module changes and warns before unloading. After a full reload, check history before recreating an uncertain entry.
- Stock starts observations through the existing reconciliation service with `require_new_check`. Replaying the same count key returns its original review. A new count is blocked while a resumable check exists.
- Successful entries invalidate the shared summary, return history to its newest page and trigger a fresh decision check on returning to a saved result or acceptance screen. Understand queries and My Business use the same ledger. Other tabs need a refresh.
- UI copy covers English, Telugu, Hindi and Kannada. Existing multilingual conversational and speech routes are unchanged. Direct stock entry is a structured review, with spoken explanations available through Reconcile.

## Offline verification

| Check | Result |
| --- | --- |
| Backend suite including guarded PostgreSQL on port 5433 | 690 passed, one opt-in provider smoke test skipped |
| Stock, reconciliation, integration and temporal tests after the final legacy-count change | 20 passed, including one new legacy test. These overlap the full run. |
| GenAI and mocked acceptance | 530 passed |
| Frontend including rendered translations, review, retry, cache and order reassessment | 290 passed |
| Frontend lint, production build and pip check | Passed |

The authenticated PostgreSQL scenario receives 10.125 units, produces 5, removes 1 damaged unit and 2 gifts, then sells 4 for ₹100. It verifies 8.125 recorded units and ₹100 net cash movement. A count of 7.125 leaves inventory unchanged until approval of a one-unit damage explanation. Reversing the correction restores 8.125. Tests also reject cross-owner products, missing CSRF, conflicting keys, overdraw and invalid quantities.

The regression suite now generates fixed-width synthetic phone numbers across more than 100 accounts. The mock batch test separately verifies contradiction rejection and successful clean confirmation. The missing-payment test checks the existing full, partial and credit prompt while ensuring no payment is assumed.

Live browser and provider verification is deferred until all Phase 15 work is complete. At that point verify the new migration in the target environment, mobile navigation and keyboard use, provider-backed explanations, returning after reload, and the same movement sequence across Stock, Understand, Reconcile, Decide and My Business.

## Files changed

- Backend under `backend/app/` — `api/operations.py`, `models/ledger.py`, `schemas/events.py`, `schemas/operations.py`, `services/drafts.py`, `services/ledger.py`, `services/reconciliation.py`, `services/transactions.py`.
- Migration — `backend/alembic/versions/a51c81e7f302_stock_received.py`.
- Backend tests under `backend/tests/` — `test_api_contract.py`, `test_auth_postgres.py`, `test_integration_postgres.py`, `test_stock_dashboard_postgres.py`. Root acceptance test — `tests/test_e2e_acceptance_mocked.py`.
- Frontend under `frontend/src/` — `App.jsx`, `components/layout/MobileNavigation.jsx`, `components/layout/NavItems.jsx`, `constants/navigation.js`, `pages/Home.jsx`, `pages/Stock.jsx`, `features/stock/entry.js`, `features/business/Diary.jsx`, `features/business/data.js`, `features/business/format.js`, `features/decide/advisor.js`, `features/reconcile/flow.js`, `i18n/kannada.js`, `i18n/stock.js`.
- Frontend tests — `frontend/tests/navigation.test.js`, `frontend/tests/stock.test.js`.
- Documentation — `docs/phase_15a_stock.md`.
