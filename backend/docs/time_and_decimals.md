# Time and decimals for Phase 7B.1

## Person C · browser requests

Use the same timezone header on each API request. Keep the existing cookie, CSRF and idempotency handling. The timezone conveys calendar context only.

```js
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
if (zone) headers.set("X-Timezone", zone)
```

Omission selects Asia/Kolkata. Empty, duplicate or unknown names return HTTP 422 with error.code validation_error and detail code invalid_timezone. Use an IANA identifier such as America/New_York. An offset alone cannot describe daylight saving rules.

For POST /api/v1/orders/check with X-Timezone set to America/New_York, send a date picker value unchanged.

```json
{
  "product_id": "47fd4b23-716d-40a2-8152-688918466aaf",
  "quantity": "40.000",
  "unit_selling_price": "75",
  "deadline": "2030-07-15"
}
```

The assessment inputs include these fields (excerpt).

```json
{
  "terms": {
    "quantity": "40",
    "unit_selling_price": "75.00",
    "deadline": "2030-07-16T03:59:59.999999Z"
  },
  "deadline_context": {
    "precision": "date",
    "timezone": "America/New_York",
    "original": "2030-07-15"
  }
}
```

A date includes the entire local day. A nonexistent local date is invalid. For a precise deadline send e.g. `"deadline":"2030-07-15T18:30:00.123456+05:30"`. The instant is 2030-07-15T13:00:00.123456Z. Its context records precision instant and the original offset-aware ISO value. ISO spelling may normalize. Naive timestamps are invalid. Use the saved zone for calendar calculations even after a device changes zones. Production days count calendar boundaries, including 23- and 25-hour days.

Display original dates as calendar dates. Converting them to JavaScript Date objects can shift the day. For immediate order acceptance, advances and reversals, omit occurred_at for server time. For example an advance body can be `{"idempotency_key":"8182902b-aede-422a-b69e-d2fbc6bd7d30","amount":"50.00"}`. Retry the same body with the same key. Explicit null and date-only values are invalid on these actions. An explicit occurred_at must be an aware instant.

## Person B · historical extraction

Capture the trusted server reference instant and request zone together at intake via app.core.temporal.reference_time(). For deferred processing carry both with the job. Resolve "yesterday" by subtracting a calendar day from the reference date in that zone. Never use worker execution time. Pass the captured name to the service.

```python
reviews = ledger.submit_extraction(
    source_utterance_id, validated, timezone_name=captured_zone
)
```

Examples of draft field fragments and corresponding context follow. Supply the other required event fields as usual. The service produces activity_context outside the editable fields.

| Draft fields fragment | Response activity_context in America/New_York |
| --- | --- |
| `{"occurred_at":"2025-11-02"}` | `{"precision":"date","timezone":"America/New_York","original":"2025-11-02"}` |
| `{"occurred_at":"2025-11-02T01:30:00-04:00"}` | `{"precision":"instant","timezone":"America/New_York","original":"2025-11-02T01:30:00-04:00"}` |
| `{"occurred_at":null}` | `null` |

Keep unknown activity dates unresolved for review. Ask for clarification when a wall time is ambiguous. Never infer midnight, an offset or a precise time from a day alone. A draft needs a known date or instant and explicit confirmation before posting. Future local days and future activity instants cannot post. A posted date-only event returns the date in occurred_at. A physical count still needs an aware observed_at. Same-local-day comparisons with date-only activity return 409 ambiguous_activity_time because the sequence is unknown.

## Persistence and compatibility

Order assessment snapshots store deadline_context. Draft provenance stores the original extraction, extraction zone and current activity context. Unrelated edits preserve that context. System-generated action times use precision system, timezone UTC and original null. Legacy data without evidence of original precision can have absent context or precision legacy with the Asia/Kolkata fallback. Do not describe those values as founder-confirmed times.

No migration or backfill is needed. Existing timestamp columns hold instants. For date-only activity the stored UTC value represents the inclusive upper bound of the day, potentially later than the posting time. Direct SQL consumers must consult draft provenance before ordering or comparing events. A count on a different local date avoids the ambiguity. Supporting imprecise counts would require an explicit ordering or interval contract.

## Decimal values

Send strings and retain decimal precision in the client. Money serializes as `"0.00"`, `"12.50"` or `"-4.00"` where signed values are allowed. Quantity examples include `"0"`, `"10"`, `"2.5"` and `"0.125"`. Missing values remain null where permitted. Equivalent input forms such as `"2.500"` and `"2.5"` denote the same quantity. Keep the original idempotency key for retries. Avoid binary floating-point arithmetic.
