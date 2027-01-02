# Hindi and Kannada five-case investigation

The original activity_provider_hi_kn.json and activity_provider_hi_kn_report.json remain unchanged. The report is sanitized. It records which fields were populated and how they scored, but omits raw Gemini responses, exact mismatched values and evidence spans. The following causes distinguish observed behavior from possible model interpretations.

| Case | Observed and expected | Decision |
| --- | --- | --- |
| kn_cash | The quantity and ₹500 sale total matched. ಪೂರ್ಣ ಹಣ ನಗದು ಸಿಕ್ಕಿತು confirms full cash receipt. There is no separate amount attached to receipt. The report shows a populated paid field. | Keep payment=cash and paid absent. The adapter never calculated paid, but accepted a populated model field. A duplicate total in a status-only clause is now removed. A separately stated payment survives. |
| kn_en_credit | Ninne eradu pickle jars 200 rupees ge credit mele maaride describes two jars sold for ₹200 on credit yesterday. The report shows a unit price and no stated total. | Keep stated_total=200. The amount applies to the group. Credit describes payment terms. There is no each or per-jar cue. |
| kn_en_partial | Ivattu 2 pickle jars 200 rupees ge maaride gives a group price. The following 80 paid and 120 baaki were correctly extracted. The report shows a unit price and no stated total. | Preserve stated_total=200, paid=80 and outstanding=120 separately. The explicitly stated price is the source. No sum, division or multiplication is used to infer a field. Partial posting stays unsupported. |
| kn_en_expense | Monne oil ge 50 rupees spend madide explicitly gives ₹50 for oil two days ago. The intent and date matched, but stated_total was null. | Keep ₹50. The original number was digits. The old word normalizer skipped nulls. A narrow expense construction now recovers one exact amount, including selected words such as ಐವತ್ತು and aivattu. Ranges and excess precision are excluded. |
| hi_en_unknown | Kal 5 pickle jars 500 rupees mein beche contains the sale total and no settlement status. No provider result was available. | Keep the literal Kal and unknown payment. The past tense favors yesterday, but the existing backend conservatively requests an exact date for bare kal. Payment independently requires clarification. |

Previously the flat schema allowed each monetary field independently and checked source spans without checking the price role. The prompt now describes field roles. For single Kannada activities the adapter checks narrow grounded patterns, including explicit per-item cues. An unclear price basis in the supported pattern generates a Kannada unresolved question. The existing backend blocks unresolved drafts. The checks are deliberately limited and do not constitute a general Kannada parser. The offline tests simulate the reported field shapes. Live model accuracy remains unmeasured.

## Timeout reconstruction

The report records one SDK attempt at 1,822.049 seconds, 3.988 seconds of pacing, 1,826.041 seconds end to end and zero retries. The outer provider_deadline classification came from a TimeoutError. The original timer recorded cancelled calls in a finally block without distinguishing cancellation from a successful attempt. Elapsed time therefore includes time when the host could not run Python.

Working backwards from the report modification time and subsequent case durations gives an approximate SDK interval of 12:40:43 to 13:11:05 IST on 30 December 2026. Small checkpoint and scheduling costs are excluded. Windows System events from Microsoft-Windows-Kernel-Power record Modern Standby entry at 12:40:15 (506, idle) and exit at 13:11:05 (507, keyboard). Modern Standby can include brief running periods. The alignment strongly supports host suspension or delayed event-loop scheduling. The exact instant of process suspension and remote service time cannot be determined from this report.

The provider already used asyncio.timeout with 13 seconds shared across attempts, backoff and validation. Benchmark pacing pauses that budget. The SDK client default was 30 seconds with one SDK attempt. Cancellation is cooperative. A suspended process cannot enforce wall time until scheduled again. Each SDK call now receives the smaller of the client timeout and remaining budget, rounded down to milliseconds. Zero is never passed because the SDK treats it as unbounded. Late responses and batches are rejected even if cancellation was swallowed. Caller cancellation propagates. SDK timeouts are handled before the broader OSError retry branch. The benchmark reports cancellation, SDK timeout milliseconds and elapsed_over_budget when elapsed time exceeds that allowance by over one second. This flag alone cannot prove suspension.

## Opt-in targeted rerun

Use an awake machine with a stable connection, the integrated environment and authorized billing. Run from Sakhi. Only the five original cases are copied, including unchanged labels. The new report path keeps the original intact. The runner requires flat mode and Gemini 3.5 Flash-Lite and forces safe reports. A bounded retry may add requests.

~~~powershell
.\.venv-integration\Scripts\python.exe evaluation/activity_provider_benchmark.py --dataset evaluation/activity_provider_hi_kn_five.json --provider flat --safe-report --report evaluation/activity_provider_hi_kn_five_report.json --requests-per-minute 5 --live
~~~

Inspect field presence and payment classification, clarification requirements, attempt counts, SDK timeouts and elapsed overruns. Keep any host interruption separate from model-quality conclusions.
