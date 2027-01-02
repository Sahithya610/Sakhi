# Phase 15B · Simplified stock

## Founder journey

Understand, Stock, Decide and My Business are the four main sections. Home remains the landing page. Stock owns the correction screens. Existing reconciliation records, routes and history remain available.

After registering the first product, Sakhi asks “How many products do you currently have ready to sell?” The owner can type a number, use the microphone and check the transcript, or skip. Skipping or entering zero creates no stock movement. A positive number requires review and explicit confirmation. The owner can return to Add stock later.

| Stock action | What happens |
| --- | --- |
| Add stock | With no movement history, choose products already held or products received. Later additions record only the extra quantity. Use Correct stock for a total. |
| Made products | Enter the newly made quantity. No cost or payment is required. |
| Record sale | Opens Understand with a sale prompt. Existing pending work takes precedence. Supply product, quantity, price, payment and date in one message or across turns. |
| Correct stock | Count what is physically present. Verify the difference, explain missing or extra units, review and confirm. A matching count needs no reason. |

Gift or sample and Damaged or spoiled remain available below the four actions. The dashboard shows recorded quantities, today's production and sales, latest count, pending checks and movement history. A blank history is described as unrecorded stock. It says nothing about what is physically present.

## Design and safeguards

- The existing Gemini activity provider accepts a distinct `stock_received` movement. Receiving finished stock does not create production, a sale or an expense. An explicit payment is a separate financial fact. The backend resolves the product, validates the unit and date and keeps control of all quantities and posting.
- An unambiguous current physical count can open Correct stock with the quantity filled in. Only an owner-scoped product match can prefill a count. The founder still submits the count. Unresolved or historical references require checking the value manually.
- For a shortage, the existing pending sale stays in place. Sakhi collects missing financial details and asks for the total held immediately before the sale. The review shows the count, addition, sale quantity, amount and remaining quantity. Without prior stock history the addition is opening stock. With history a reported total uses the existing linked correction. A separate delivery uses the receipt operation. A version and draft revision protect the joint review. Posting uses the existing business lock, atomic transaction and retry key. An invalid, ambiguous or inadequate count cannot fund a sale.
- A date alone cannot tell whether an activity preceded a count. If today's records include date-only movements, the Stock page asks the founder to acknowledge that the count came after them. The server records that decision with the observation, checks the movement version and creation times, and still rejects ambiguous historical counts. New explanations on the count date may need an exact time. Confirmation rechecks stock and the approved explanations.
- Saving an explanation can advance directly to review. Proposed amounts remain separate from confirmed changes. Cancellation releases reserved drafts. The original approval, negative-inventory, reversal, Decimal, authentication, CSRF and ownership checks still apply.
- Confirmations refresh the shared summary and current Stock report. My Business reads fresh records and Decide reassesses a previously displayed order when reopened after changes. Pending and cancelled entries cannot move stock, cash or receivables. Existing unresolved-count warnings in Decide still apply.

## Offline verification

| Suite | Result |
| --- | --- |
| GenAI and mocked acceptance | 532 passed |
| Backend including guarded PostgreSQL integration | 693 passed, 1 opt-in live test skipped |
| Frontend | 294 passed |
| Frontend lint and production build | Passed |
| Total | 1,519 passed, 1 skipped |

The tests used isolated authenticated synthetic businesses in temporary schemas on `sakhi_test` at port 5433. The post-run guard found no remaining test schemas. The SDK responses were simulated. The API, database, product checks, calculations, confirmations and order assessment were real.

| Scenario | Verified outcome |
| --- | --- |
| Register Saree in pieces with zero opening cash | Zero recorded units |
| Confirm 20 existing, make 10, sell 5 for ₹2,500 cash and record 2 damaged | 23 units, ₹2,500 available, 4 events, 10 made and 5 sold today |
| Reassess the same order | 23 available |
| Report 22 on hand and explain one unrecorded gift | 23 until approval, 22 after approval, 5 events, cash unchanged, Decide sees 22 |
| Retry opening, sale and count approvals | Same events, no duplicates |
| Separate founder with zero recorded stock | Sale of 5 for ₹2,500, then “Cash today” and “Yes, I had 20.” retain the sale. One joint approval leaves 15 units and ₹2,500. Replaying it leaves two events. |
| Subsequent purchase of 15 more sarees | Date follow-up keeps the receipt. Stock reaches 30, cash unchanged. |

Frontend tests cover rendered controls, language dictionaries, scoped count suggestions, sale review, cancellation, retry, shared refresh and order reassessment. Count recognition covers English, Telugu, Telugu-English, Hindi, Hindi-English, Kannada and Kannada-English transcripts. The app keeps its four display locales and existing mixed-language speech support.

## Changed files

Phase 15B builds on the uncommitted Phase 15A work listed in [the Stock report](phase_15a_stock.md).

- GenAI — `sakhi_genai/genai/activity_provider.py`, `tests/test_activity_provider.py`, `tests/test_activity_provider_flat.py`.
- Backend — `backend/app/schemas/{extraction,operations}.py`, `backend/app/services/{conversation,drafts,reconciliation,transactions}.py`, `backend/tests/test_simple_stock_postgres.py`.
- Navigation and pages under `frontend/src/` — `App.jsx`, `constants/navigation.js`, `components/layout/MobileNavigation.jsx`, `components/ui/BusinessEffects.jsx`, `pages/{Home,Stock,Understand,Reconcile}.jsx`.
- Under `frontend/src/features/` — `stock/{entry.js,MovementForm.jsx,QuantityInput.jsx}`, `onboarding/{SetupGate,ReadyStock}.jsx`, `reconcile/{Explanations.jsx,Stock.jsx,flow.js,rules.js}`, `decide/guidance.js`, `understand/{ActivityReview.jsx,DraftReview.jsx,activities.js,clarifications.js,conversation.js,readBack.js,review.js,reviewActions.js,spokenAnswer.js}`.
- Localization and frontend tests — `frontend/src/i18n/{stock,kannada}.js`, `frontend/tests/{activityReview,navigation,stock}.test.js`.

## Remaining limits

- The earlier Phase 15 plan defers live browser verification until the phase is complete. Persistence was checked with fresh authenticated API reads and frontend regression tests. A real browser reload, microphone, audio playback, live Gemini interpretation and Sarvam accuracy remain unverified. No paid calls were made.
- The short quantity input expects a single number, optionally with a matching unit or recognized product. Longer sentences belong in Understand. Corrections still require sufficient evidence to place the activity before the count.
- The Phase 15A receipt migration `a51c81e7f302` must be applied to the target database before deploying receipts. Only isolated test schemas were migrated. Phase 15B adds no further migration.
- Other tabs need a refresh. On a lost response, retry the same request within the session. After fully reloading, check history before recreating an uncertain entry.

