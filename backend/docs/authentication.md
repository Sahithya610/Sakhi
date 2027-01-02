# Local authentication

## Optional username and password

Install backend/requirements.txt and upgrade to revision e10ad2c457ab before
using this version, including OTP-only installations. Existing owners retain
their UUIDs and phone bindings. The migration refuses to downgrade while
password accounts exist. No account is seeded.

For private local HTTP development use ENVIRONMENT=development,
LOCAL_PASSWORD_AUTH=true (default false), COOKIE_SECURE=false,
COOKIE_SAMESITE=lax and CORS_ORIGINS=["http://127.0.0.1:5173"].
Keep a private random 32-byte hex OTP_DIGEST_SECRET for CSRF and rate buckets
even with OTP_PROVIDER=disabled. Use OTP_PROVIDER=simulated for concurrent
phone access. Run **python -m app.local_demo** from the backend directory.
The dedicated loopback launcher is required. Never expose this demo publicly.

Both endpoints require the exact trusted browser Origin and JSON containing
only username and password. Include credentials on fetch requests.

| POST under /api/v1 | Success | Behavior |
|---|---|---|
| /auth/register | 201 | Create an ordinary founder and session requiring onboarding |
| /auth/login | 200 | Create a fresh session and check existing business ownership |

Usernames are trimmed, lowercased and stored uniquely (3-32 ASCII letters,
digits or underscores). The name admin is reserved. Registration accepts
15-128 characters including spaces, excluding all-blank passwords. Passwords
are case-sensitive and stored as salted Argon2id hashes. Neither endpoint
links to an existing phone identity. The response and cookie match OTP verification
with both phone fields null for password accounts. Use the same /auth/me,
CSRF, logout and onboarding flow. Never store or log credentials or response tokens.

Unknown users and wrong passwords both return 401 invalid_credentials.
Unavailable names return 409, invalid bodies 422, untrusted origins 403,
disabled authentication 503 and throttling 429. Within AUTH_WINDOW_SECONDS
(default 900), REGISTER_IP_LIMIT defaults to 5, LOGIN_IP_LIMIT to 30 and
LOGIN_USERNAME_LIMIT to 10. Limits count successful and rejected attempts.
Never retry a registration automatically.

## Optional local demo founder

The account uses username `admin` and password `admin`. These public credentials
are for synthetic data on a private machine only. The founder has no special
permissions. Never use a shared database, proxy, public tunnel or port forwarding.
The migration and app startup never seed the account.

For later setup, use a new PowerShell window. The commands below assume the
local PostgreSQL instance on port 5433. Confirm the target and back it up
before applying migrations. This workspace is separate from SAKHI_BACKEND.

```powershell
Set-Location "$HOME\Desktop\SAKHI_GHCI\backend"
if (-not (Test-Path .\.venv\Scripts\python.exe)) {
    py -3.13 -m venv .venv
    if ($LASTEXITCODE) { throw "Could not create the Python environment" }
}
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE) { throw "Dependency installation failed" }
$env:PYTHONPATH = (Resolve-Path ..).Path
$env:ENVIRONMENT = "development"
$env:DB_HOST = "127.0.0.1"
$env:DB_PORT = "5433"
$env:DB_NAME = "sakhi_db"
$env:DB_USER = "sakhi_user"
$privatePassword = Read-Host "Local PostgreSQL password" -AsSecureString
$env:DB_PASSWORD = [System.Net.NetworkCredential]::new("", $privatePassword).Password
Remove-Variable privatePassword
$env:LOCAL_PASSWORD_AUTH = "true"
$env:DEMO_ACCOUNT_ENABLED = "true"
$env:OTP_PROVIDER = "disabled"
$env:OTP_DIGEST_SECRET = & $python -c "import secrets; print(secrets.token_hex(32))"
$env:COOKIE_SECURE = "false"
$env:COOKIE_SAMESITE = "lax"
$env:CORS_ORIGINS = '["http://127.0.0.1:5173"]'
& $python -m alembic current
if ($LASTEXITCODE) { throw "Check the database target and credentials" }
```

After verifying the target, continue in the same window. The upgrade applies
pending migrations. Only the explicit seed command creates the demo founder.

```powershell
& $python -m alembic upgrade head
if ($LASTEXITCODE) { throw "Migration failed" }
& $python -m app.seed_demo
if ($LASTEXITCODE) { throw "Demo seed refused or failed" }
& $python -m app.local_demo
```

Use `OTP_PROVIDER=simulated` instead if the private interactive OTP simulator
is also needed. Keep the server bound to loopback. The first demo login needs
onboarding. Repeating the seed preserves the password hash, UUID, business and
ledger. An unrelated account with that username stops the command.

Log out before stopping the server. Close the private PowerShell window to
discard these process settings. To continue ordinary password authentication
without demo access, restart with `DEMO_ACCOUNT_ENABLED=false` (the default).
This blocks demo login and session restoration without deleting the records.
It does not revoke outstanding cookies if the flag is later re-enabled.

## Simulated mobile authentication

SMS and WhatsApp delivery are **simulated**. OTP verification, database-backed browser sessions and business authorization use the real application code. No external request, provider credential, email or password is involved. This is a private local demonstration. It does not prove possession of an actual phone and must never be exposed publicly.

## Identity and onboarding

1. POST /api/v1/auth/request-otp with phone_number. The backend validates Indian mobile numbers using phonenumbers, accepts domestic or +91 form, and stores canonical E.164. There is no channel parameter.
2. One challenge and one random code are used for both channels. sms_sent and whatsapp_sent describe the simulator only. A single successful channel is enough. Two failures close the challenge and return 503. Responses do not disclose whether an account exists.
3. POST /api/v1/auth/verify-otp with challenge_id and the code as a string, preserving leading zeros. Verification serializes on the challenge row. It consumes the challenge, finds or creates the phone identity and issues a new session in one transaction. A returning owner keeps the same UUID and business.
4. If onboarding_required is true, create a business, register its product and optionally initialize opening cash after owner confirmation. Returning users can load GET /businesses/me and GET /summary after product setup. Multiple businesses still require manual resolution. User IDs and identity headers never select the owner.
5. GET /api/v1/auth/me restores the session and CSRF token. POST /api/v1/auth/logout revokes the current session and clears the cookie.

Example request and abbreviated response, with illustrative values

```json
{"phone_number":"+919876543210"}
```

```json
{
  "challenge_id":"00000000-0000-4000-8000-000000000031",
  "delivery":"simulated",
  "sms_sent":true,
  "whatsapp_sent":true,
  "expires_at":"2026-12-23T10:05:00Z",
  "resend_at":"2026-12-23T10:01:00Z"
}
```

Use the actual code from the private terminal in place of the placeholder below.

```json
{"challenge_id":"00000000-0000-4000-8000-000000000031","otp":"<six digits>"}
```

Verification and /me return the following shape. The opaque session token travels only in Set-Cookie.

```json
{
  "user_id":"00000000-0000-4000-8000-000000000032",
  "display_name":"Sakhi user",
  "phone_number":"+919876543210",
  "phone_verified_at":"2026-12-23T10:01:00Z",
  "onboarding_required":true,
  "csrf_token":"<in-memory CSRF value>",
  "expires_at":"2027-01-22T10:01:00Z"
}
```

## Configuration

Use backend/.env.example for key names. Keep existing private DB settings. Process variables override the private file. Never commit secrets. Do not use real customer data in a demo.

| Setting | Default | Meaning |
| --- | --- | --- |
| ENVIRONMENT | development | Only development and isolated test permit simulation |
| OTP_PROVIDER | disabled | simulated requires the dedicated launcher or test injection |
| OTP_DIGEST_SECRET | empty | Generate 32 independent random bytes encoded as 64 hex characters. Keep private and consistent across workers. |
| OTP_LENGTH | 6 | Configurable from 6 to 8. Use a numeric string. |
| OTP_TTL_SECONDS / OTP_COOLDOWN_SECONDS | 300 / 60 | Code lifetime and delay before requesting a replacement |
| OTP_MAX_ATTEMPTS | 5 | Close the challenge on the fifth wrong code |
| AUTH_WINDOW_SECONDS | 900 | Fixed duration beginning at each bucket's first attempt |
| OTP_REQUEST_PHONE_LIMIT / OTP_REQUEST_IP_LIMIT | 5 / 25 | Request limits per phone and direct client IP |
| OTP_VERIFY_PHONE_LIMIT / OTP_VERIFY_IP_LIMIT | 15 / 75 | Verification limits per phone and direct client IP |
| SESSION_DAYS | 30 | Absolute session lifetime without sliding refresh |
| COOKIE_SECURE / COOKIE_SAMESITE | true / lax | Secure is required outside local use and for SameSite=None |
| CORS_ORIGINS | ["http://localhost:5173"] | Exact trusted frontend origins. Credentials enabled. Wildcards rejected. |
| CSRF_HEADER | X-CSRF-Token | Send the current CSRF value on protected mutations and logout |

Only the dedicated development process sets up an in-memory inbox. Normal Uvicorn, staging and production have no delivery provider and fail closed. A valid login request there returns 503. Only local origins are allowed in simulated mode. In simulated OTP mode the launcher requires an interactive terminal, disables proxy header processing and access logging, and binds a single worker to 127.0.0.1. The request guard checks the server, Host and socket peer and rejects forwarding headers. Never use a public tunnel, reverse proxy, port forward, shared terminal, public bind or remote screen recording with this demo.

## Manual PowerShell demonstration

Install requirements and apply revision e10ad2c457ab as described in the README. Run the next block in a private interactive PowerShell window from backend/. A fresh process-only secret is generated without printing it. Use synthetic data in the intended local development database. Close this shell after the demo. No change to .env is necessary for these overrides.

```powershell
$env:ENVIRONMENT = 'development'
$env:OTP_PROVIDER = 'simulated'
$env:COOKIE_SECURE = 'false'
$env:COOKIE_SAMESITE = 'lax'
$env:CORS_ORIGINS = '["http://127.0.0.1:5173"]'
$env:OTP_DIGEST_SECRET = & .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
.\.venv\Scripts\python.exe -m app.local_demo
```

Use a second private PowerShell window. Do not start a transcript. Set the same frontend origin and keep the cookie jar in memory. If startup is still in progress, wait for /health to respond.

```powershell
$base = 'http://127.0.0.1:8000/api/v1'
$headers = @{ Origin = 'http://127.0.0.1:5173' }
$number = Read-Host 'Enter a demo Indian mobile number'
$challenge = Invoke-RestMethod -Method Post -Uri "$base/auth/request-otp" -Headers $headers -ContentType 'application/json' -Body (@{phone_number=$number} | ConvertTo-Json) -SessionVariable jar
$challenge | Select-Object challenge_id,delivery,sms_sent,whatsapp_sent,expires_at,resend_at
```

Paste only the challenge UUID into the first window's interactive prompt. It displays the code once in that private terminal. No HTTP retrieval route or universal code exists. The clipboard is unnecessary for the OTP. An expired, consumed or replaced challenge is unusable even if an old inbox entry was not read. If the code is lost, wait for the cooldown and request a new one.

Back in the second window, enter the code at the hidden prompt. Keep the session and CSRF value out of console output.

```powershell
$pin = Read-Host 'OTP' -AsSecureString
try {
    $payload = @{challenge_id=$challenge.challenge_id; otp=([System.Net.NetworkCredential]::new('', $pin)).Password} | ConvertTo-Json
    $identity = Invoke-RestMethod -Method Post -Uri "$base/auth/verify-otp" -WebSession $jar -Headers $headers -ContentType 'application/json' -Body $payload
} finally {
    Remove-Variable pin,payload -ErrorAction SilentlyContinue
}
$identity | Select-Object display_name,onboarding_required,expires_at
$headers['X-CSRF-Token'] = $identity.csrf_token
Invoke-RestMethod -Uri "$base/auth/me" -WebSession $jar | Select-Object display_name,onboarding_required
```

Optional onboarding writes a real local demo business and product. Run only for a new demonstration account.

```powershell
if ($identity.onboarding_required) {
    Invoke-RestMethod -Method Post -Uri "$base/businesses" -WebSession $jar -Headers $headers -ContentType 'application/json' -Body '{"name":"Demo Kitchen"}'
    Invoke-RestMethod -Method Post -Uri "$base/products" -WebSession $jar -Headers $headers -ContentType 'application/json' -Body '{"name":"Pickle","unit":"jar"}'
}
Invoke-RestMethod -Uri "$base/businesses/me" -WebSession $jar
Invoke-RestMethod -Method Post -Uri "$base/auth/logout" -WebSession $jar -Headers $headers
Remove-Variable identity,jar,headers,number,challenge
```

Repeat login with the same number after cooldown to check returning-user behavior. Stop the server using Ctrl+C. A new process secret invalidates pending challenges, CSRF values and keyed limit bucket lookup. It does not revoke existing sessions. Always log out on shared devices.

## Browser integration

Use the same host spelling for frontend and backend in local HTTP development, for example 127.0.0.1 on ports 5173 and 8000. Include credentials on every fetch, including verification. Let the browser send Origin. Login POSTs require an allowed origin, without an existing session. After verification keep csrf_token in memory. Reload it from /auth/me after a page reload. Never put the OTP, session cookie, authentication response or CSRF value into localStorage, URLs, analytics or logs.

```js
const api = "http://127.0.0.1:8000/api/v1";
const me = await fetch(api + "/auth/me", {credentials: "include", cache: "no-store"});
if (!me.ok) throw new Error("Sign in again");
const identity = await me.json();
const result = await fetch(api + "/auth/logout", {
  method: "POST", credentials: "include",
  headers: {"X-CSRF-Token": identity.csrf_token}
});
if (result.status !== 204) throw new Error("Logout failed");
```

All protected POST, PUT, PATCH and DELETE requests require both an exact trusted Origin and the session-bound CSRF header. GET reads use the cookie. Handle 401 by clearing local identity state. For 403 check the origin and reload /auth/me before asking the user to retry. Do not blindly replay writes. A 400 invalid_otp covers wrong, expired, consumed and unknown challenges. A 422 means malformed input. A 429 requires waiting. A 503 indicates disabled or unavailable delivery. Responses use Cache-Control: no-store.

Separate deployment origins require an explicit HTTPS CORS allowlist, credentialed fetch and host-only Secure cookies. Same-site subdomains are preferable. A truly cross-site cookie requires SameSite=None and Secure and may still be blocked by browser privacy controls. No live provider is enabled in this phase.

## Irreversible deletion

DELETE /api/v1/users/me requires a verified session less than five minutes old, trusted Origin, session CSRF and an explicit [confirmation body](business_records_and_privacy.md). Sign in again using the account's normal rate-limited authentication method. Restoring the session does not renew its age. Deletion removes all sessions and any associated phone challenges while preserving active keyed rate limits and cooldown. See the linked guide for retention, backups and cleanup.

## Storage, security and deployment limits

- One cryptographically random code serves both channels. PostgreSQL stores a challenge-specific HMAC-SHA256 digest. Verification uses constant-time comparison. Only a short-lived process-local simulated inbox holds the code for manual retrieval. Both channel outcomes are recorded independently. Delivery exceptions are not logged.
- A partial unique index permits one open challenge per phone. Replacement closes the prior challenge. Cooldown applies even after success. Database-backed counters use keyed scopes and row locks shared across workers. Cooldown requests and invalid attempts consume rate budget. Unknown IDs count against the IP budget. Never enable arbitrary proxy header trust.
- A fresh 256-bit opaque token is issued on success. Only its SHA-256 hash is stored. The persistent host-only HttpOnly cookie is named __Host-sakhi over HTTPS and sakhi_local for private HTTP use. Logout revokes that session. Other devices remain signed in until expiry or revocation. A session-bound HMAC protects unsafe cookie requests alongside exact Origin checks.
- Revision d92be46c710a follows c83f62ab10d4. Nullable unique phone identity and verification timestamp preserve legacy users, ownership and business history. No email field existed. A new verified user receives the neutral display name Sakhi user. No automatic merging or phone reassignment occurs. Sessions cascade on user deletion. Phone changes remain outside this phase.
- Downgrade removes all authentication tables and phone bindings. User IDs and business rows remain but phone-only accounts lose their login mapping. Restoring a backup or a verified recovery workflow is necessary before resuming user access. Never downgrade populated environments without a recovery plan.
- Shared phones, SIM swaps, recycled numbers and shared WhatsApp access can expose an account. Two deliveries of one OTP are one factor. Real launch requires recovery and reassignment policy, session management on shared devices, retention and cleanup for expired rows, monitoring, abuse controls, privacy review and secure secret management.
- Future providers implement the Delivery interface and return each channel's outcome. Add explicit deployment configuration, secure real provider selection and a separately reviewed network boundary. Use bounded timeouts and a reliable delivery workflow. Never fall back to simulation. No live messaging service or SDK is installed here.
