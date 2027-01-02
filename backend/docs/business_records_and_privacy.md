# Phase 8 · Business records and privacy

Both endpoints use the existing private [cookie session](authentication.md) and return Cache-Control no-store. Use credentials include. Never send an identity selector. Examples use synthetic data. Authentication still requires the private local demo or test setup.

## Self-reported records

```http
GET /api/v1/records?start_date=2025-03-01&end_date=2025-03-31&offset=0&limit=50 HTTP/1.1
Host: localhost:8000
X-Timezone: Asia/Kolkata
Cookie: sakhi_local=<session>
```

Example HTTP 200 for a business with one confirmed production entry and no confirmed opening cash.

```json
{
  "designation": "Self-reported business records",
  "business_id": "12222222-2222-4222-8222-222222222222",
  "business_name": "Kitchen",
  "generated_at": "2025-04-01T09:00:00Z",
  "timezone": "Asia/Kolkata",
  "start_date": "2025-03-01",
  "end_date": "2025-03-31",
  "confirmed_activity": {
    "cash_sales": "0.00", "credit_sales": "0.00", "repayments": "0.00",
    "expenses": "0.00", "advances": "0.00", "net_cash_movement": "0.00",
    "orders_accepted": 0
  },
  "sale_receipts": {
    "total_sales": "0.00", "received_at_sale": "0.00",
    "immediate_partial_payments": "0.00", "later_repayments": "0.00"
  },
  "immediate_receipts": [],
  "current": {
    "available_cash": {"state": "unknown", "value": null},
    "outstanding_receivables": {"state": "confirmed", "value": "0.00"},
    "accepted_orders": 0, "pending_checks": 0, "fulfilled_orders": 0, "cancelled_orders": 0
  },
  "products": [{
    "product_id": "33333333-3333-4333-8333-333333333333",
    "name": "Pickle", "unit": "jar", "period_production": "12",
    "current_recorded_inventory": {"state": "confirmed", "value": "12"}
  }],
  "total_events": 1, "offset": 0, "limit": 50,
  "events": [{
    "id": "44444444-4444-4444-8444-444444444444",
    "business_id": "12222222-2222-4222-8222-222222222222",
    "draft_id": "55555555-5555-4555-8555-555555555555",
    "created_at": "2025-03-09T11:00:00Z",
    "event_type": "production", "occurred_at": "2025-03-08",
    "activity_context": {"precision": "date", "timezone": "Asia/Kolkata", "original": "2025-03-08"},
    "product_id": "33333333-3333-4333-8333-333333333333",
    "quantity": "12", "amount": null, "order_id": null,
    "related_event_id": null, "reverses_id": null, "reconciliation_id": null
  }],
  "drafts": []
}
```

### Diary and ledger views

The default ledger view pages individual confirmed events. Use `view=diary` to count and page business activities. A partial sale and its verified immediate receipt occupy one diary row. The `immediate_receipts` array identifies verified receipts for either side of a pair on the page. Join each receipt to its sale by `related_event_id`. Keep other repayments separate, even if they reference that sale.

The period's `sale_receipts.received_at_sale` already includes `immediate_partial_payments`. Use `later_repayments` for collections of existing debt. The ledger category `confirmed_activity.repayments` includes both kinds of linked and unlinked receipts on credit sales. Current receivables cover all sales, including entries outside the selected period.

### Canonical Sakhi golden scenario

Confirm ₹0 opening cash. Start with 10 jars, produce 30 and sell 22 for ₹2,860 cash. Record ₹1,370 in expenses. The ledger shows 18 jars until the founder confirms the explanation for the physical count of 12 jars. Three jars were gifts, two were sold on credit for ₹300 and one was damaged.

For a report covering all these entries, compare the values before and after accepting an order and confirming a ₹200 advance.

| Records field | After reconciliation | After advance |
| --- | ---: | ---: |
| confirmed_activity.cash_sales | 2860.00 | 2860.00 |
| confirmed_activity.expenses | 1370.00 | 1370.00 |
| confirmed_activity.credit_sales | 300.00 | 300.00 |
| confirmed_activity.advances | 0.00 | 200.00 |
| confirmed_activity.net_cash_movement | 1490.00 | 1690.00 |
| current.available_cash.value | 1490.00 | 1690.00 |
| current.outstanding_receivables.value | 300.00 | 300.00 |
| products[0].current_recorded_inventory.value | 12 | 12 |

The advance increases cash while sales, outstanding udhaar and inventory stay unchanged.

### Reading and printing the report

- Person C should display and print **Self-reported business records**, business name, date bounds, timezone and generation time. Include “Based on entries confirmed by the business owner. Entries may be incomplete.” Avoid any suggestion of independent verification or endorsement. Escape names as text. Avoid printing internal identifiers.
- Omit either inclusive YYYY-MM-DD bound for an open end. Both omitted means all recorded activity. Filter on occurrence, independent of posting time. Convert instants to X-Timezone (default Asia/Kolkata). Preserve date-only entries on their original calendar day even during travel. See [time precision](time_and_decimals.md). Invalid dates, reversed ranges, invalid zones and unsupported query fields return 422.
- Entries sort by calendar day ascending, date-only group first, then timed entries by instant, with UUID as tie-breaker. Group position makes no claim about sequence within a day. Start offset at 0, limit 1–100 (default 50). Only events are paged. Totals apply to the entire selection. Advance by returned length until total_events is reached. Each page is a fresh read. If data changes, reload before printing and avoid duplicated pages. No immutable multi-page snapshot is provided.
- Only posted events from confirmed drafts and, where applicable, confirmed reconciliations count. The compatibility drafts array stays empty. Pending proposals, observations and estimates contribute nothing. Production excludes opening stock. A reversal deducts from the original category on the reversal's own date, even across periods. Negative period categories are possible.
- Recorded sales equal cash sales plus credit sales. Net cash movement equals cash sales plus repayments plus advances less expenses. Outstanding udhaar equals all recorded credit sales less all recorded repayments. Current cash adds all-time net cash movement to confirmed opening cash. Without that opening amount display Unknown. A confirmed zero means zero recorded, with no guarantee of completeness. Preserve decimal strings and product units.
- Current order counts reflect saved statuses. Pending checks are proposals. Period orders_accepted counts confirmed acceptance events. Projected revenue, estimated costs and profit are excluded. Current stock is all recorded opening stock plus production less sales, gifts and damage, adjusted for reversals. It is neither a physical count nor historical closing stock. Keep current figures in a separate section even for past periods.
- No business returns 404 missing_business. Multiple businesses return 409 multiple_businesses. An existing business without products can still have a report. A blank activity selection has zero movements and retains current figures. Computing current balances scans the founder's ledger under the business lock. Page size bounds response detail, not scan cost.

## Irreversible account deletion

Person C should show the founder which account is active and warn “Permanently delete this account and all its business data? You will be signed out on every device. This cannot be undone.” Require a separate deliberate confirmation. Do not send on page load, automatically retry, or put confirmation in a URL.

```http
DELETE /api/v1/users/me HTTP/1.1
Host: localhost:8000
Origin: http://localhost:5173
Cookie: sakhi_local=<session>
X-CSRF-Token: <current session CSRF>
Content-Type: application/json

{"confirmation":"DELETE MY ACCOUNT"}
```

The browser supplies Origin and the cookie. Use the configured CSRF header. The only body field is the exact case-sensitive confirmation string. Successful response for local HTTP (cookie expiry date varies):

```http
HTTP/1.1 204 No Content
Cache-Control: no-store
Set-Cookie: sakhi_local=""; expires=Tue, 01 Apr 2025 09:00:00 GMT; HttpOnly; Max-Age=0; Path=/; SameSite=lax
```

For HTTPS the secure cookie is __Host-sakhi with the configured SameSite. Do not parse JSON after 204. Clear identity, CSRF, report previews, cached business data and pending operations across tabs. Return to signed-out state. Never persist secrets or private records in analytics. A repeated request with the old cookie returns 401. After an uncertain network result check session state before requesting further action. A 401 alone cannot prove deletion.

### Error examples

HTTP 401 for an absent or invalid session on either route

```json
{"error":{"status":401,"code":"unauthorized","message":"Authentication required"}}
```

HTTP 403 for missing or invalid CSRF or untrusted Origin

```json
{"error":{"status":403,"code":"forbidden","message":"Access denied"}}
```

HTTP 403 when session age reaches five minutes

```json
{"error":{"status":403,"code":"reauthentication_required","message":"Verify your phone again"}}
```

Run normal request-otp and verify-otp with the same phone. Respect cooldown and 429. GET /auth/me does not refresh session age. Use the new CSRF token, verify the same founder identity and ask for explicit confirmation again. Never automatically replay deletion. A recently verified session suffices within five minutes. This is not a separate OTP challenge bound to deletion.

HTTP 422 for an empty JSON object with a valid session and CSRF

```json
{"error":{"status":422,"message":"Invalid request","code":"validation_error","details":[{"location":["body","confirmation"],"code":"missing","message":"Required field"}]}}
```

### Deletion boundaries

The service locks the phone request and verification buckets, rechecks the session under lock, locks the user and all owned businesses, and checks session age. It refuses an unexpected opening-cash confirmation reference from another founder's business with 409 account_conflict. Business creation locks the owner and existing writers lock the business. A racing write either completes before cleanup or loses access to the deleted row.

One transaction removes all challenges for that phone, business events including linked reversals, reconciliations, observations, orders, cost profiles, drafts and provenance, utterances, products, businesses and the user. Session rows cascade. Database failure before commit rolls back the transaction. The simulated inbox discards corresponding codes after commit. A later verified registration creates a new identity with no recovered business. There is no undo endpoint.

Pseudonymous keyed rate buckets for phone and IP persist to prevent abuse, including shared IP limits. The deleted-resend marker stores the original cooldown deadline without the phone number. Active counters retain their configured window (default 900 seconds). Each OTP request opportunistically removes up to 32 unlocked rows older than one window, measured from the cooldown deadline for that marker. Expired entries can physically remain longer during inactivity or backlog. The keys are pseudonymous, not anonymous. No live messaging provider is enabled.

Deletion covers the active application database. It cannot recall already delivered or in-flight responses, printed or downloaded reports, backups, database recovery logs, infrastructure logs, other processes' memory or copies at external providers. Establish separate retention, restoration and provider procedures before deployment. No schema revision or downgrade step is needed. Downgrading code cannot recover deleted data.
