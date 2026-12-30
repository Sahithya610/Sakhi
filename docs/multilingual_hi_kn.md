# Sakhi multilingual handover

## Language and frontend contract

| Selection | Speech and saved utterance locale | Additional text preference aliases |
| --- | --- | --- |
| English | en-IN | en |
| Telugu or Telugu-English | te-IN | te, te-en, Telugu-English |
| Hindi or Hindi-English | hi-IN | hi, hi-en, Hindi-English |
| Kannada or Kannada-English | kn-IN | kn, kn-en, Kannada-English |

Retain the selected regional locale across mixed turns, even if Gemini labels its output mixed. Bare mixed and code_mixed remain legacy text labels and do not identify a regional voice. With no preference, use a supported detected locale or ask the founder to select one.

The default API prefix is /api/v1. Preserve consent, authenticated session, CSRF and timezone handling. Keep recordings, transcripts, review text and credentials out of logs.

1. POST /speech/stt takes multipart file and optional language_code. Omit the hint or send unknown for automatic detection. Limits remain 30 seconds and 5 MiB maximum. Preserve transcript exactly, including English tokens. language_probability describes language detection and cannot authorize a write.
2. Let the founder check the transcript. POST /utterances with original_text and language, then POST /utterances/{id}/understand with {} or pending_draft_id. The response adds read_backs, a map from draft UUID to localized Hindi or Kannada text for complete pending drafts. It may be empty. Show clarifications[].questions and respect action, contradictions and duplicate warnings. Provider-supplied unresolved text may vary in language.
3. POST /speech/tts takes JSON with text and a concrete language_code and returns audio/mpeg. The default server limit is 1,000 characters. Retain visible review if playback fails. Never silently truncate a read-back.
4. Correct via PATCH /drafts/{id} or cancel via POST /drafts/{id}/cancel. Refresh understanding after edits and discard old approval. Require fresh explicit confirmation of current reviewed fields before POST /drafts/{id}/confirm with fields and idempotency_key. Keep exact decimal strings. The API has no free-text posting endpoint. Use an explicit confirmation control. Never treat transcripts, acknowledgements, proposals or corrections as authority to post. The conversation gate accepts exact हाँ and ಹೌದು and rejects जी, ಸರಿ, questions and qualified replies.

## Audit and limitations

- language_registry.py already held hi and kn. It now resolves regional English mixtures and bounded number words. Its legacy speaker names are separate from the integrated backend persona.
- activity_provider.py previously emphasized English and Telugu. The flat prompt and grounded normalization now cover Hindi, Kannada and their Latin forms. Evidence must remain a contiguous source substring. Unsupported number words need an unambiguous provider decimal or clarification. Invalid precision fails validation.
- backend/app/schemas/speech.py now supplies the four-locale contract to services/audio_upload.py, services/transcription.py and api/speech.py. They previously restricted uploads, results and OpenAPI to two languages. services/speech.py already forwards validated locales without changes. No second pipeline is active.
- services/extraction.py preserves exact product matching, recognizes explicit unit aliases without conversion and uses the captured local calendar. आज/aaj and ಇಂದು/ಇವತ್ತು/ivattu mean today. ನಿನ್ನೆ/ninne and ಮೊನ್ನೆ/monne mean one and two days ago. बीता कल and beeta kal are explicitly past. Bare कल/kal always needs a date, even when tense suggests one. Future dates cannot post.
- services/conversation.py renders review text from current fields, registered products and existing Decimal calculations. Partial settlements remain unsupported for posting. Unknown payment requires review.
- Set GEMINI_MODEL=gemini-3.5-flash-lite in deployment. Process values override dotenv files. FastAPI uses FlatActivityExtractionProvider, Saaras v4 codemix and streaming Bulbul v4-flash.

Sarvam documents [Saaras locales and detection](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/specify-language-codes) and [codemix output](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/select-output-mode). [Bulbul language guidance](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/how-to/set-the-language) permits cross-language personas. [Bulbul best practices](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/best-practices) lists aarti_hi_customer.

## Opt-in evaluation

Offline verification passed 482 GenAI tests and 521 backend tests. The backend skipped 40 PostgreSQL tests and one live Gemini test. The benchmark CLI rejected an invocation without --live before any provider call.

From the Sakhi root, run the following only with authorization for paid Gemini calls. Use --max-cases 1 for a pilot. A logical case can involve retries.

~~~powershell
.\.venv-integration\Scripts\python.exe evaluation/activity_provider_benchmark.py --dataset evaluation/activity_provider_hi_kn.json --provider flat --safe-report --report evaluation/hi_kn_live_report.json --requests-per-minute 5 --live
~~~

The 24 synthetic cases include six per group. The runner enforces flat mode, the model and sanitized output for this dataset. Keep reports separate from inputs. Provider metrics cannot establish speech accuracy. Validate English retention, amounts, negation, dates and pronunciation with consenting native speakers under explicit hints and detection. Run PostgreSQL tests only against the dedicated sakhi_test database per backend/README.md.

The previous nine-case input path contained a sanitized report, preserved byte-for-byte in evaluation/activity_provider_nine_case_demo_archived_report.json. The rebuilt fixture uses six preserved financial cases and three replacement production cases from existing datasets. Do not compare historical nine-case scores with this fixture.

## Changed files

| Directory | Files |
| --- | --- |
| Repository root | .env, .env.example |
| backend | .env, .env.example, README.md |
| sakhi_genai/genai | activity_provider.py, clarification.py, config.py, confirmation.py, language_registry.py, orchestrator.py, response_generator.py |
| backend/app | api/speech.py, schemas/speech.py, services/audio_upload.py, services/conversation.py, services/extraction.py, services/transcription.py |
| tests | test_activity_provider_benchmark.py, test_activity_provider_flat.py, test_config.py, test_multilingual.py |
| backend/tests | test_conversation.py, test_extraction.py, test_live_gemini_conversation.py, test_speech.py, test_transcription.py |
| evaluation | activity_provider_benchmark.py, activity_provider_hi_kn.json, activity_provider_nine_case_demo.json, activity_provider_nine_case_demo_archived_report.json |
| docs | multilingual_hi_kn.md |
