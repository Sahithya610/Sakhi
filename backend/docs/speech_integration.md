# Optional Sarvam transcription and synthesis

Both services are disabled by default. Enabling either involves external processing. Obtain consent, use synthetic verification data and keep the shared key in private server configuration. Never put credentials in .env.example. Replace any exposed key before use. The team verified REST streaming TTS in English, Telugu, mixed speech and financial pronunciation before Phase 7F. The new transcription tests use mocks and await execution. Live STT verification is pending.

## Phase 7F · record and transcribe

POST /api/v1/speech/stt accepts multipart/form-data. Use the same browser session, Origin and CSRF as playback. Start only on a deliberate action, stop within 30 seconds and stop microphone tracks on completion or cancellation. Prefer 16000 Hz mono if available. Reject oversize recordings locally. Never crop the clip to fit. Do not manually set Content-Type because the browser supplies the boundary.

```js
const form = new FormData()
form.append("file", recordingBlob, "recording.webm")
form.append("language_code", "unknown")
const response = await fetch(api + "/speech/stt", {
  method: "POST", credentials: "include",
  headers: {"X-CSRF-Token": csrf},
  body: form, signal: controller.signal
})
const data = await response.json()
if (!response.ok) handleSpeechFailure(data.error, response.headers.get("Retry-After"))
else showEditableTranscript(data.transcript, data.language_code)
```

Use one file and at most one language_code. Omission means unknown (automatic detection). Explicit hints are te-IN and en-IN. The backend calls [Sarvam REST transcription](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) with saaras:v4 and codemix, a generic filename, the original audio and the shared api-subscription-key. It forwards no user or business identity. See [Sarvam's REST guide](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/rest-api).

Example HTTP 200 JSON responses, with Cache-Control no-store

```json
{"transcript":"నేను 12 jars అమ్మాను.","language_code":"te-IN","language_probability":0.93}
```

```json
{"transcript":"I sold 12 jars.","language_code":"en-IN","language_probability":null}
```

Use the provider text verbatim for review. Language probability (0–1 or null) only concerns the detected language. It cannot validate words, quantities, money or transcription accuracy. Never relabel a language to match the hint. Keep the transcript editable. Ask the founder to verify numbers before a separate POST /utterances. STT creates no utterance, draft, ledger entry or persistent recording. Audio may contain personal and business information. Provider retention is outside Sakhi's deletion boundary. Disable request and response body logging and avoid storing transcripts in analytics or local browser storage.

| STT setting | Default |
| --- | --- |
| STT_PROVIDER | disabled (set sarvam to enable) |
| SARVAM_STT_MODEL | saaras:v4 |
| SARVAM_STT_MODE | codemix |
| STT_MAX_AUDIO_BYTES | 5242880 (5 MiB maximum) |
| STT_MAX_AUDIO_SECONDS | 30 (maximum) |
| STT_CONNECT_SECONDS | 3 |
| STT_READ_SECONDS | 20 |
| STT_TOTAL_SECONDS | 30 including upload |
| STT_REQUESTS_PER_MINUTE | 6 per founder |
| STT_MAX_STREAMS | 4 per worker |

One concurrent transcription per founder. STT has separate slots, rolling budgets and HTTP connections from TTS. An admitted upload attempt counts even when invalid. Limits are per process and reset on restart. No automatic retries or redirects. Stop on 429 and respect Retry-After. A client cancellation does not guarantee the provider stops or refunds processing.

Authentication precedes multipart parsing. The parser counts received bytes even without Content-Length, permits 16 KiB of envelope overhead, limits headers and fields, uses memory only and closes on failure. It checks file structure independently of client filename and MIME. Supported inputs include mono/stereo PCM WAV, MP3, WebM/Opus, Ogg Opus/Vorbis and AAC M4A/MP4. The checks do not decode audio. WAV sample counts and MP3 frames enforce duration locally. Opus granules and declared MP4 movie duration are checked where present. Metadata can be absent or unreliable, especially for WebM, Ogg Vorbis and fragmented M4A. Always enforce the recording limit in the browser and rely on Sarvam's 30-second cap for these clips. A lower configured limit must also be applied in the browser. Unusual container variants or encoder padding can cause rejection.

Example HTTP 422

```json
{"error":{"status":422,"code":"unsupported_language","message":"Please speak Telugu or Indian English"}}
```

Other STT failures use 401 unauthorized, 403 forbidden, 422 validation_error (multipart, hint, type, size or duration), 422 invalid_audio (provider rejection), 422 language_undetected, 429 rate_limited, 502 transcription_failed (invalid result or upstream failure), 503 transcription_unavailable or 504 transcription_timeout. Offer text entry if unavailable. Never forward raw provider errors.

### Manual STT verification from backend in PowerShell

Install the parser and run offline tests first.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -v -rs tests/test_transcription.py tests/test_speech.py tests/test_api_contract.py
```

Use the [private two-terminal login procedure](authentication.md). In terminal one set its local OTP environment first. For a disabled check set STT_PROVIDER to disabled. For a live, potentially billable check use the following instead of the launch line. Use a fresh key and no terminal transcript.

```powershell
$key = Read-Host 'Sarvam subscription key' -AsSecureString
try {
    $env:SARVAM_API_KEY = [System.Net.NetworkCredential]::new('', $key).Password
    $env:STT_PROVIDER = 'sarvam'
    $env:TTS_PROVIDER = 'disabled'
    .\.venv\Scripts\python.exe -m app.local_demo
} finally {
    Remove-Item Env:SARVAM_API_KEY,Env:STT_PROVIDER,Env:TTS_PROVIDER -ErrorAction SilentlyContinue
    $key.Dispose()
}
```

In terminal two use PowerShell 7 for -Form. Complete OTP login after startup to set $base, $jar and $headers including Origin and CSRF. Select a synthetic recording of at most 30 seconds.

```powershell
$clip = Get-Item -LiteralPath (Read-Host 'Synthetic recording path')
$form = @{ file = $clip; language_code = 'unknown' }
$result = Invoke-RestMethod -Method Post -Uri "$base/speech/stt" -WebSession $jar -Headers $headers -Form $form
$result | Select-Object language_code,language_probability,@{Name='Characters';Expression={$_.transcript.Length}}
```

Expect 503 when disabled. When enabled, privately check the original transcript against the clip including money and quantities. Repeat deliberately for en-IN, te-IN and mixed speech. Check unsupported speech, malformed input and an over-limit WAV. Confirm no new events or drafts. Close both shells after verification.

## Phase 7E · REST Stream TTS

## Person C · request and playback

```http
POST /api/v1/speech/tts HTTP/1.1
Host: 127.0.0.1:8000
Origin: http://127.0.0.1:5173
Cookie: sakhi_local=<session>
X-CSRF-Token: <session CSRF token>
Content-Type: application/json

{"text":"మీ దగ్గర 12 jars ఉన్నాయి.","language_code":"te-IN"}
```

The browser supplies Origin and the cookie. Use the existing [session flow](authentication.md) and configured CSRF header. Only text and language_code are accepted. Send te-IN for Telugu or Telugu mixed with English and en-IN for Indian English. Keep native script, units and financial values intact. Text is sent unchanged. The provider may normalize pronunciation of numbers and English words. Always retain the original visible text.

```http
HTTP/1.1 200 OK
Content-Type: audio/mpeg
Cache-Control: no-store
X-Content-Type-Options: nosniff

<binary MP3 bytes>
```

For simple buffered playback use a user gesture and an AbortController. This example assumes the caller owns the audio element and supplies api including /api/v1.

```js
const response = await fetch(api + "/speech/tts", {
  method: "POST",
  credentials: "include",
  headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf},
  body: JSON.stringify({text, language_code: language}),
  signal: controller.signal
})
if (!response.ok) {
  const {error} = await response.json()
  handleSpeechFailure(error, response.headers.get("Retry-After"))
} else {
  const url = URL.createObjectURL(await response.blob())
  const release = () => URL.revokeObjectURL(url)
  audio.onended = audio.onerror = release
  audio.src = url
  try { await audio.play() } catch (err) { release(); throw err }
}
```

response.blob() waits for the entire response. For progressive playback, feature-detect MediaSource.isTypeSupported("audio/mpeg"), read response.body with a reader and append chunks serially to a SourceBuffer after each updateend. End the media source when the reader finishes. Use buffered playback where MP3 MediaSource is unsupported. A direct audio src cannot issue this authenticated POST with JSON and CSRF. On stop or navigation abort fetch, pause playback, release readers, revoke object URLs and remove listeners. Avoid auto-play and repeated requests on rerender.

## Errors and fallback

Before the first audio frame errors follow the standard JSON envelope. For example, disabled or incomplete configuration returns HTTP 503.

```json
{"error":{"status":503,"message":"Speech synthesis unavailable","code":"speech_unavailable"}}
```

| Status | Code | Client action |
| --- | --- | --- |
| 401 | unauthorized | Restore login |
| 403 | forbidden | Check exact Origin and refresh CSRF |
| 422 | validation_error | Review text, language and size. Do not silently truncate |
| 429 | rate_limited | Respect Retry-After in seconds, then wait for a new user action |
| 502 | speech_failed | Provider rejected the request, transport failed or audio was invalid |
| 503 | speech_unavailable | Feature disabled, incomplete configuration or provider unavailable |
| 504 | speech_timeout | Synthesis timed out before playback |

After HTTP 200 a failure can truncate playback. No error JSON is appended. Keep the text visible and offer browser speech synthesis if the user wants it. Browser voices may also use remote services. Never retry automatically, overlap voices or restart playback after deliberate cancellation.

## Operator configuration

Use the [Sarvam quickstart](https://docs.sarvam.ai/api/getting-started/quickstart) to create a dashboard key. Check credits and model access. The approved Aarti persona ID is aarti_hi_customer. Explicit environment overrides take precedence over new defaults.

Use server environment variables. Never ship the key to a browser or put it in a command literal, ticket or committed file. Restart the private backend after configuration changes. The [HTTP streaming specification](https://docs.sarvam.ai/api-reference/text-to-speech/convert-stream) defines the endpoint and parameter limits. See also [speech best practices](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/best-practices).

| Variable | Default | Meaning |
| --- | --- | --- |
| TTS_PROVIDER | disabled | Set sarvam to opt in |
| SARVAM_API_KEY | empty | Private subscription key |
| SARVAM_TTS_MODEL | bulbul:v4-flash | Fixed model |
| SARVAM_TTS_SPEAKER | aarti_hi_customer | Confirmed lowercase persona ID |
| SARVAM_TTS_PACE | 1.05 | 0.5–2 |
| SARVAM_TTS_LOUDNESS | 1.0 | 0.1–2.5 |
| SARVAM_TTS_PITCH | 0.0 | −0.5–0.5 |
| SARVAM_TTS_SAMPLE_RATE | 24000 | 8000, 16000, 22050 or 24000 Hz |
| SARVAM_TTS_CODEC | mp3 | Fixed codec, provider default bitrate |
| TTS_MAX_CHARS | 1000 | 1–3500 Unicode code points |
| TTS_CONNECT_SECONDS | 3 | Positive, at most 15 |
| TTS_READ_SECONDS | 10 | Positive, at most 60 per read |
| TTS_TOTAL_SECONDS | 30 | Positive, at most 120 for synthesis and forwarding |
| TTS_REQUESTS_PER_MINUTE | 6 | 1–60 attempts per founder in a rolling minute |
| TTS_MAX_STREAMS | 4 | 1–32 simultaneous streams per worker |

Only the backend calls https://api.sarvam.ai/text-to-speech/stream with the api-subscription-key header, requested text, language and synthesis configuration. Preprocessing is enabled. A lifespan-scoped asynchronous HTTPX pool uses TLS verification, no environment proxies, no redirects and no automatic retries. The session check releases its database session first. Upstream status, MIME type and the first MP3 frame are checked before returning audio. Optional leading ID3 metadata is bounded to 16 KiB. This is a structural check, not a full audio decoder. Requests end on timeout or disconnect with up to two additional seconds for shielded upstream cleanup.

## Privacy and costs

Explain external processing before use. Even short text can reveal business information. Send the minimum required phrase and exclude phone numbers, identifiers, codes, passwords and full records. The API rejects unknown fields, blank text, common Indian mobile numbers, UUIDs, credential patterns and JSON-like records. These heuristics may reject some valid numbers and cannot identify every secret in free text. Never rely on them as complete redaction. JSON body size is limited to 1024 plus 12 times TTS_MAX_CHARS bytes. Keep request, audio and header logging disabled throughout proxies and instrumentation.

No audio is persisted by Sakhi. Sarvam processing and retention are outside Sakhi's deletion boundary. Review vendor terms before real business use. One stream per founder is allowed. Failed provider attempts consume the rolling budget. At most 4096 recent founder buckets are retained per worker, pruned on subsequent attempts. Limits reset on restart and multiply with workers. Use one worker for the MVP, monitor trial credits and configure provider spending limits where available. Cancellation cannot guarantee a charge is avoided.

## Manual PowerShell verification

From backend, use the existing virtual environment. These tests use mocked speech transport. Run the full regression suite with the existing guarded sakhi_test setup in the README.

```powershell
.\.venv\Scripts\python.exe -m pytest -v -rs tests/test_speech.py tests/test_api_contract.py
```

For a local smoke check, use [the two-terminal private login instructions](authentication.md). For a disabled check set $env:TTS_PROVIDER = 'disabled' before starting the local demo. An authenticated request should return 503 without contacting Sarvam. For an optional **billable** check, stop the demo and add these process-only settings to the first terminal before relaunching. Use synthetic data and no transcript.

```powershell
$env:SARVAM_TTS_SPEAKER = 'aarti_hi_customer'
$env:SARVAM_TTS_PACE = '1.05'
$key = Read-Host 'Sarvam subscription key' -AsSecureString
try {
    $env:SARVAM_API_KEY = [System.Net.NetworkCredential]::new('', $key).Password
    $env:TTS_PROVIDER = 'sarvam'
    .\.venv\Scripts\python.exe -m app.local_demo
} finally {
    Remove-Item Env:SARVAM_API_KEY,Env:SARVAM_TTS_SPEAKER,Env:SARVAM_TTS_PACE,Env:TTS_PROVIDER -ErrorAction SilentlyContinue
    $key.Dispose()
}
```

In the second terminal complete OTP verification again to populate $base, $jar and $headers, including CSRF. This single request buffers synthetic audio in memory for inspection without writing a file.

```powershell
$json = @{ text = 'మీ దగ్గర 12 jars ఉన్నాయి.'; language_code = 'te-IN' } | ConvertTo-Json -Compress
$audio = Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$base/speech/tts" -WebSession $jar -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($json))
$audio.StatusCode
$audio.Headers['Content-Type']
$audio.Headers['Cache-Control']
$audio.RawContentLength
Remove-Variable audio
```

Expect 200, audio/mpeg, no-store and nonzero length. Confirm voice, Telugu pronunciation and amount accuracy by listening in the browser before enabling wider use. Stop the private demo with Ctrl+C and close both terminals.
