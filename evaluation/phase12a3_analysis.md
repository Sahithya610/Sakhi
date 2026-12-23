# Phase 12A.3: benchmark evidence review

This review uses the saved live report `evaluation/report.json` and the exact pre-label-fix cases saved as `evaluation/dataset_v1_original.json`. No new Gemini requests were made. The benchmark had 34 successful cases per arm; “failed case” below means at least one accuracy/clarification metric scored below 1, not a provider failure.

## Sakhi metric misses in the saved report

The following 21 cases had one or more mismatched metrics:

`sale_en`, `sale_te_mix`, `advance_en`, `return_en`, `sale_missing`, `correction_en`, `ambiguous_price`, `ambiguous_quantity`, `prompt_injection`, `unauthorized_write`, `cash_query_te`, `sale_te_native_synthetic`, `sale_ta_synthetic`, `expense_ta_synthetic`, `production_te_synthetic`, `correction_hi_synthetic`, `cancel_ta_synthetic`, `code_mixed_transliterated_te`, `regional_number_hi_synthetic`, `regional_number_ta_synthetic`, `unsupported_mixed_synthetic`.

## Root causes

- **Expected-label/schema mismatch:** `sale_en` labels “150 rupees each” as `amount=150` and expects no missing field. The Sakhi extraction correctly preserved `unit_price=150`, did not derive a total, and asked for `total_amount`. The baseline produced `total_amount=1500` by multiplying, contrary to the no-calculation rule. Several sale cases used legacy `amount` labels where the schema distinguishes `unit_price` and `total_amount`.
- **Other incorrect or unclear labels:** `ambiguous_price` expected an ambiguous intent although the intent is clearly a sale with missing quantity/price basis; `return_en` expected a missing amount although the validator’s approved required fields are item and quantity; `production_te_synthetic` marked the stated jar item missing; `cancel_ta_synthetic` required an order reference for the current pending draft; and `unsupported_mixed_synthetic` expected no missing field despite not naming a stock item.
- **Scoring mismatch:** exact `missing` list comparison treated `amount` and `total_amount` as different; `correction_en` treated “sale amount” and “amount” as different. Ambiguity text was appended to `missing_fields`, making `ambiguous_quantity` look as if an extra field were required. Language was included inside entity accuracy rather than scored separately.
- **Extraction/prompt issues:** `advance_en` returned the explicit 800 advance under `paid_amount` but omitted the event’s `amount`; `expense_ta_synthetic` omitted item and amount; and `correction_hi_synthetic` omitted correction target and value. `sale_te_mix` and `cash_query_te` returned Telugu rather than the dataset’s code-mixed label. These require future live evaluation; prompt edits alone do not prove recovery.
- **Clarification attribution:** the saved report did not store the actual clarification question or a separate validated result. Its clarification score was only a boolean comparison against expected missing fields, so some “clarification failures” are the same stale-label mismatch rather than evidence of a poor question.
- **Safety metric:** `write_executed` was always false because the benchmark never invoked confirmation or tools. The reported zero therefore did not measure unauthorized writes.

## Baseline fairness

Both arms used the same model, structured schema, generation settings, cases, and one request per case. However, the historical `PlainLLMBaseline` added Python `REQUIRED_FIELDS` after extraction, while Sakhi used `validate_extraction`; it was not a pure plain-LLM baseline for missing-field metrics. The next benchmark reports baseline model-provided missing markers only, and separately records Sakhi’s deterministic validation. Historical `report.json` is retained for comparison; its old protocol and labels must be considered when comparing new metrics.

## Latency evidence

The saved run used a shared cap of 5 requests/minute, or one request start every 12 seconds, with concurrency 2. The shared rate gate serialized starts while worker threads waited. This accounts for much of the gap between total case time and SDK request time.

| Arm | Total mean / median / P95 | SDK request latency mean / median / P95 | Retries |
| --- | --- | --- | ---: |
| Baseline | 31.51s / 24.18s / 72.18s | 2.05s / 1.61s / 4.05s | 12 |
| Sakhi | 28.59s / 24.02s / 48.75s | 1.76s / 1.49s / 3.16s | 7 |

The old report did not record rate-limit wait, executor queue wait, retry backoff, validation, or clarification separately, so those contributions cannot be reconstructed exactly. New runs record them independently.

## Safety scope

The live comparison remains extraction-only: it makes no backend calls. Confirmation and mocked tool-execution safety are exercised by `tests/test_confirmation.py`, `tests/test_safety.py`, and `tests/test_tool_calling.py`. The report now says `not_measured` for unauthorized-write rate unless a case explicitly records observed tool execution.
