# Sakhi final conversational acceptance

2 January 2027 · Windows · Chrome · Vite · FastAPI · PostgreSQL

**Verdict — Offline integration passed. Live hackathon demo readiness remains unverified.** The corrected transaction reached the ledger once, and the website displayed the correct balances. The approved budget was offline only. There were zero live Gemini, Sarvam STT or Sarvam TTS attempts. API keys were present in the configured settings. Their validity, quotas, live latency and provider behavior remain unknown.

## Scope and evidence

The browser used a temporary Vite site and FastAPI server on loopback ports 5189 and 8019. Synthetic founders used real session authentication, CSRF tokens and business onboarding. The tests used the existing extraction provider with synthetic SDK responses, plus injected failures. Speech tests used local transport fixtures. The browser, API, draft checks, Decimal calculations, explicit confirmation, database and My Business reads ran locally.

Read-only checks before and after testing verified PostgreSQL database `sakhi_test`, port 5433 and read-only guard transactions. The integration fixtures performed writes in isolated migrated schemas. No matching temporary schemas remained after shutdown. No real founder records were used or changed. The founder authorized reviewed synthetic confirmations and replay only.

## Complete regression results

| Check | Result |
| --- | --- |
| GenAI and evaluation, repository root, `python -m pytest -q tests` | 508 passed in 18.84 s after the checkpoint fix |
| Backend, from `backend` with repository root on `PYTHONPATH` and `TEST_DB_NAME=sakhi_test`, `python -m pytest -q tests` | 626 passed, 1 skipped in 486.77 s |
| Frontend, from `frontend`, `node --test tests/*.test.js` | 267 passed in 20.66 s after the reload fix |
| Frontend `npm run lint` and `npm run build` | Passed with local API base configured for the build |
| Integration environment `python -m pip check` | No broken requirements |

**1,401 tests passed, one skipped.** Counts exclude earlier runs and manual scenarios. The opt-in live Gemini smoke test was the sole skip. The complete backend run included both Hindi and Kannada cases of `test_localized_adapter_review`. They preserved the Python-calculated total of 2,469,135.78 with payment unknown, kept review blocked, and withheld the total for partial settlement.

## Problems identified and changes

| Finding | Cause and resolution |
| --- | --- |
| A pending sale disappeared on reload | Before the fix, PostgreSQL still reported pending, while returning to Understand showed a blank conversation. The mounted controller held the only reference. The tab now keeps a draft ID in browser history state. Reopening text mode reads the authorized draft and retrieves its stored review. A closed or inaccessible draft clears the reference. Reset clears it too. No message, amount, audio, credential or confirmation key is cached by this mechanism. |
| The offline benchmark intermittently reported an incomplete run | The first run had 507 passes and one failure. A single executor worker could start the next case before the coordinator published the previous checkpoint. The observer's failed read surfaced as a request failure on a fake client. Serial mode now submits each case after checkpointing its predecessor. Parallel mode retains bounded concurrency. Final reports also use atomic replacement. The regression checks the checkpoint at the second call. |
| Repeated product, quantity and price questions in the earlier implementation | Earlier changes retained compatible counts during product clarification, supported scoped piece-count variants and preserved known totals while payment was missing. Previously the composer started another utterance. The current flow sends a contextual answer with the original utterance, pending draft and revision. These behaviors were verified in this pass. |

Files changed in this acceptance pass

- `frontend/src/features/understand/conversation.js` and `frontend/src/pages/Understand.jsx` implement authorized text review recovery.
- `frontend/tests/clarifications.test.js` covers recovery, the request sequence, the reference-only history entry and clearing a closed draft.
- `evaluation/benchmark.py` and `tests/test_evaluation.py` fix and test checkpoint ordering.
- `docs/final_conversational_acceptance.md` records this run.

## Conversational acceptance matrix

All rows used offline provider responses. **Live acceptance for every row is pending.** The scripted responses test how Sakhi handles supplied interpretations. They cannot measure whether Gemini will produce them from unfamiliar wording.

| Founder action or case | Observed result | Evidence |
| --- | --- | --- |
| “I sold 5 sarees.” | Recognized the registered piece-counted product and 5. Asked for total selling price without repeating product or quantity. | Chrome |
| “2500 rupees, cash.” | Same draft, ₹2,500 and cash together. Only date remained missing. | Chrome |
| “Today.” | Complete review appeared. No sale posted. | Chrome |
| “Actually, it was 6 sarees.” | Same draft after three updates. Quantity 6, price ₹2,500, cash, product and date retained. Stock still 20, cash ₹0 before approval. | Chrome and API |
| Explicit Confirm & record, then replay | One sale, stock 14, cash ₹2,500. Replay returned the same event ID. My Business updated on first visit and after reload. Full history showed one cash sale. | Chrome, summary, events and records |
| Reload while waiting for price | Returning via Type instead recovered the question. The next answer updated the same ID. Only one utterance was created and there were zero posted events in the recovery case. | Chrome and API |
| Missing payment | A ₹700 total remained while Sakhi asked about payment. “Cash.” completed the draft. | Chrome and API |
| Credit, production, cash and expense | From 20 pieces and ₹0, sold 3 on credit for ₹900, produced 4, sold 5 for ₹700 cash and spent ₹100. My Business showed 16 pieces, ₹600 cash and ₹900 receivable. Five events included opening stock. | Chrome and API |
| Cancellation | Explicitly rejected each corrected multilingual review. Confirmed balances stayed unchanged. | Chrome and API |
| Insufficient inventory | A requested sale of 200 against 20 returned HTTP 409 on synthetic approval. No ledger effect. | API |
| Conflicting amounts | 5 at ₹100 each with stated total ₹700 raised a contradiction and withheld the proposed amount. No confirmation. | API and regression suite |
| Two activities in one utterance | Production and expense returned separate ordered drafts. Both were cancelled. | API |
| Unrelated request and provider failures | Unsupported input returned 422. Invalid output, timeout, unavailable provider and rate limiting returned 502, 504, 503 and 429 respectively. Subsequent valid requests succeeded. | Injected API cases |

Authentication, cross-business access, CSRF, stale revisions, inactive or ambiguous products, partial settlement, conflicting totals, interrupted confirmation and duplicate writes were covered by regression tests. Model output stayed on the draft side of the confirmation boundary. No changes were made to financial validation or authentication.

## Multilingual and voice results

Each mode passed a four-turn browser review and a separate authenticated API sequence. Mock SDK output supplied word forms for 5 and 6. The provider normalized these, the backend matched the product, resolved the date and preserved the amount and payment through the correction. Chrome checked the localized price and date prompts. Mixed modes used the corresponding regional interface.

| Mode | Count and correction | Product wording | Relative date | Offline outcome |
| --- | --- | --- | --- | --- |
| English | five → six | sarees | Today | Pass |
| Telugu | ఐదు → ఆరు | చీరలు | నిన్న | Pass |
| Telugu-English | ఐదు → ఆరు | sarees | eeroju | Pass |
| Hindi | पाँच → छह | साड़ियाँ | आज | Pass |
| Hindi-English | paanch → chhe | sarees | aaj | Pass |
| Kannada | ಐದು → ಆರು | ಸೀರೆಗಳು | ನಿನ್ನೆ | Pass |
| Kannada-English | aidu → aaru | sarees | ivattu | Pass |

Four offline audio cases sent synthetic WAV data through the STT endpoint, used the supplied mock transcript for extraction and backend review, and sent localized clarification text to the TTS endpoint. All four returned mock MPEG streams. A separate Chrome check loaded the returned fixture through Sakhi's player. In each interface language the player recovered from an injected load failure, entered playback and reported completion. This tested transport, decoding and recovery with synthetic frames. Microphone fidelity, real transcription, pronunciation, prosody, code-switching and live voice turn latency were not evaluated.

## API latency and failures

One isolated API matrix measured 113 loopback HTTP requests using a monotonic client timer. There were 107 successful responses, six expected rejections and zero unexpected failures in that matrix. Successful request times below include local API and database work with provider fixtures. P95 uses the nearest rank. Small samples are descriptive only. Browser runs, setup retries and regression suites are excluded.

| API operation | Requests | Expected non-2xx | Median ms | P95 ms | Max ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Create utterance | 21 | 0 | 25.3 | 35.0 | 37.1 |
| Understand or answer | 44 | 5 | 58.4 | 92.9 | 132.9 |
| Confirm | 6 | 1 | 39.2 | 49.0 | 49.0 |
| Cancel | 12 | 0 | 26.85 | 37.1 | 37.1 |
| Summary | 6 | 0 | 28.65 | 35.6 | 35.6 |
| Events | 6 | 0 | 23.75 | 35.5 | 35.5 |
| Records | 6 | 0 | 34.45 | 49.7 | 49.7 |
| STT fixture | 4 | 0 | 18.85 | 165.7 | 165.7 |
| TTS fixture | 4 | 0 | 17.35 | 20.2 | 20.2 |

Four additional successful setup calls covered registration, business, product and opening cash. Outside the timed matrix, one browser playback attempt hit a missing fixture mapping and returned 503. A subsequent registration hit the local 429 throttle. The throttle was left intact. Playback was verified separately through the player using the returned mock audio. Live provider latency and error rates are unknown.

## Remaining limitations and demo decision

- The offline demonstrations used a temporary test harness. The normal app still relies on configured providers. No permanent mock mode was added.
- Recovery restores the pending review in the same browser history entry when returning to text mode. It does not reconstruct prior chat bubbles, restore unsent input, start recording, or provide a cross-device inbox.
- Ambiguous product names, unsupported partial settlements and incompatible units still require safe clarification or replacement. Cancellations used the explicit review control. Free-form cancellation interpretation remains unverified.
- Before relying on a live hackathon demo, authorize a separate bounded run against synthetic accounts. Verify Gemini's actual four-turn extraction and corrections, mixed-language speech, audible Sarvam responses, provider latency and recovery. Keep explicit review and approval before any ledger write.

**Sign-off is limited to the offline integration paths above.**
