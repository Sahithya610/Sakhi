# Sakhi demo acceptance checklist · Stages 10A–10B

Follow the [private demo runbook](demo_runbook.md). Copy this sheet per run. The reported 476 passing backend tests do not establish browser or live provider acceptance. Every check below is pending.

| Run details | Actual |
| --- | --- |
| Date, local time, operator and run alias | ____ |
| Backend and frontend build identifiers | ____ |
| PostgreSQL revision and synthetic dataset alias | ____ |
| Browser, OS, microphone and network | ____ |
| Origin, API base and timezone | ____ |
| STT, extraction and TTS provider/model or disabled | ____ |
| Browser, API-only or mock scope | ____ |

Record observed outcomes and sanitized issue references. Mark Pass or Fail only after observing the check. Leave blocked checks Pending with the blocker in Observed. An API-only run does not qualify as browser acceptance. Never attach phone numbers, codes, cookies, CSRF values, keys, raw network captures or personal recordings.

## Environment and identity

| Check | Expected | Observed | Status |
| --- | --- | --- | --- |
| Database | Intended local DB, current equals head, clean Alembic check | ____ | Pending |
| Startup | UI on 127.0.0.1:5173, API on 127.0.0.1:8000, both health routes ok, Swagger loads | ____ | Pending |
| Browser connection | Real API calls, exact allowed origin, credentials included, Asia/Kolkata preserved | ____ | Pending |
| Private OTP | Challenge read once in private launcher, successful session, consumed code rejected | ____ | Pending |
| Session | Refresh restores /auth/me, anonymous protected call returns 401 | ____ | Pending |
| CSRF and origin | Missing CSRF or untrusted Origin on authenticated write returns 403, no mutation | ____ | Pending |
| Account isolation | Separate founder B with own business and session cannot read A's draft, understand A's utterance or reassess A's order. Expect 404 and unchanged records | ____ | Pending |

## Language, speech and draft review

Use separate practice utterances with the same explicit trading date substituted for DATE. Cancel practice drafts. Run the canonical sale exactly once. For each language compare the recording, editable transcript, saved utterance and extracted facts.

| Check | Expected | Observed | Status |
| --- | --- | --- | --- |
| English | “On DATE I sold 22 jars of Pickle for cash at 130 rupees each.” Correct product, date, cash, 22 × ₹130 | ____ | Pending |
| Telugu | “DATE నాడు పచ్చడి 22 జాడీలు ఒక్కొక్కటి 130 రూపాయలకు అమ్మాను. మొత్తం డబ్బు నగదుగా అందింది.” Same facts. Clarify an unmatched product name before selecting Pickle | ____ | Pending |
| Code-mixed | “DATE నాడు Pickle 22 jars ఒక్కొక్కటి 130 rupees కి cash sale చేశాను.” Same facts, no language-driven change in numbers | ____ | Pending |
| Editable STT | Stop recording, review and edit a number before submitting. Only corrected text is saved. STT alone produces no draft | ____ | Pending |
| Live GenAI | Real configured provider returns pending reviews, provenance and correct activity count. No model-supplied ownership or confirmation | ____ | Pending |
| Decimal calculation | 22 × ₹130 gives ₹2,860.00. An explicitly conflicting ₹2,800 remains visible and blocks confirmation until resolved | ____ | Pending |
| Clarification | Unknown payment stays unresolved. Unknown product is never substituted. Omitted product or apparently current date suggestions require approval | ____ | Pending |
| Correct and review | PATCH a practice draft, refresh review, old complete confirmation returns 409. Cancel it and verify unchanged summary | ____ | Pending |
| Price correction | Cancel bad immutable price evidence and create a new source. Old draft remains rejected | ____ | Pending |
| Spoken read-back | English and Telugu playback distinguish pending from recorded, pronounce totals and units accurately, and stop on request | ____ | Pending |
| Explicit confirmation | Review has no ledger effect. Only founder approval posts the reviewed event once | ____ | Pending |

## Canonical business walkthrough

Use a clean founder. Record actual values from the UI and API. Verify the earlier explanation dates against the observation instant before confirming the reconciliation.

| Check | Expected | Observed | Status |
| --- | --- | --- | --- |
| Opening | Pickle in jars, opening stock 10, explicitly confirmed opening cash ₹0 | ____ | Pending |
| Production | +30 jars gives 40, cash ₹0 | ____ | Pending |
| Cash sale | −22 jars gives 18, cash ₹2,860 | ____ | Pending |
| Expense | ₹1,370 expense leaves ₹1,490 cash, 18 jars, ₹0 receivables | ____ | Pending |
| Count | Physical 12, expected 18, discrepancy −6. Recorded stock stays 18 | ____ | Pending |
| Multi-event extraction | Three separate pending drafts, gift 3, credit sale 2 for ₹300 total, damage 1. Each dated before count | ____ | Pending |
| Preview | Explained −6, unresolved 0, unchanged cash and stock before approval | ____ | Pending |
| Atomic reconciliation | One confirmation gives 12 jars, cash ₹1,490, receivables ₹300 | ____ | Pending |
| Profile and check | ₹1,810 per 30 jars, capacity unknown, 40 jars × ₹130 due in 15 days. No new expense or sale | ____ | Pending |
| Decision | Conditional, 28 additional jars, ₹1,689.34 estimated materials, ₹199.34 gap, ₹5,200 projected revenue | ____ | Pending |
| Acceptance | Missing acknowledgement returns 409. Explicit acknowledgement accepts the order, cash still ₹1,490 | ____ | Pending |
| Actual advance | Confirm ₹200 received once, cash ₹1,690, inventory 12, receivables ₹300 | ____ | Pending |
| Reassessment | Same order, gap ₹0.00, conditional because capacity remains unknown | ____ | Pending |
| Progress record | GET /records shows self-reported designation, generation time, zone, production 30, stock 12 and one accepted order | ____ | Pending |
| Separate amounts | Cash sales ₹2,860, expenses ₹1,370, credit sales ₹300, repayments ₹0, advances ₹200, net cash movement ₹1,690 | ____ | Pending |

## Retries, failure recovery and shutdown

| Check | Expected | Observed | Status |
| --- | --- | --- | --- |
| Extraction retry | Same saved utterance with drafts returns original draft IDs and latest reviews. No duplicate activity | ____ | Pending |
| Write retry | Replay identical confirmation and advance bodies with original keys. Same event IDs, single ₹200 receipt and unchanged totals | ____ | Pending |
| STT unavailable | Text entry remains available, no empty submission or discarded edits | ____ | Pending |
| Extraction unavailable | Disabled provider gives 503 extraction_unavailable. Preserve saved text and source ID for retry, no ledger effects | ____ | Pending |
| Timeout or throttling | Safe structured error, no provider body or automatic retry loop, honor retry delay | ____ | Pending |
| TTS unavailable | Readable review and explicit controls remain usable without audio | ____ | Pending |
| Logout | /auth/me returns 401, private terminals closed, no public access or sensitive evidence retained | ____ | Pending |

## Actual latency measurements

Use a monotonic client timer or browser timings in milliseconds. Record cold and warm observations separately, with language, audio duration and network conditions. Exclude founder thinking time from service timings. Record timeouts and errors separately. Do not infer performance from mocked results.

| Interval | Cold ms | Warm 1 ms | Warm 2 ms | Notes | Status |
| --- | --- | --- | --- | --- | --- |
| Stop recording → editable transcript | ____ | ____ | ____ | ____ | Pending |
| Submit text → utterance ID | ____ | ____ | ____ | ____ | Pending |
| Understand request → visible draft review | ____ | ____ | ____ | ____ | Pending |
| Read-back request → first audible sound | ____ | ____ | ____ | ____ | Pending |
| Confirm → refreshed summary | ____ | ____ | ____ | ____ | Pending |
| Reconciliation approval → refreshed stock | ____ | ____ | ____ | ____ | Pending |
| Order check → visible decision | ____ | ____ | ____ | ____ | Pending |
| Advance confirmation → updated decision | ____ | ____ | ____ | ____ | Pending |
| Progress request → rendered record | ____ | ____ | ____ | ____ | Pending |

**Decision** · Pending  
**Open blockers and owners** · ____  
**Retest date and reviewer** · ____
