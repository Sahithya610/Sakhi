# Sakhi

## GenAI setup

Use Python 3.10 or newer, install dependencies with `python -m pip install -r requirements.txt`, and copy `.env.example` to `.env`. Set `GEMINI_API_KEY` in `.env`; keep that file private. `GEMINI_MODEL`, `LLM_TEMPERATURE`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_TIMEOUT_SECONDS`, and `LLM_MAX_RETRIES` are configurable. The SDK request timeout is configured in milliseconds from `LLM_TIMEOUT_SECONDS`; retries are managed by `LLMClient`.

Run mocked unit tests with `python -m pytest tests/test_config.py tests/test_llm_client.py`. To make an explicit live (billable) connection check, run `python scripts/test_llm_connection.py` after setting credentials.

## Multilingual voice

The language registry covers Telugu (`te-IN`), English (`en-IN`), Hindi (`hi-IN`), Tamil (`ta-IN`), Kannada (`kn-IN`), Malayalam (`ml-IN`), Marathi (`mr-IN`), Bengali (`bn-IN`), Gujarati (`gu-IN`), Odia (`od-IN`), and Punjabi (`pa-IN`). The configured Sarvam REST models are Saaras v4 for STT and Bulbul v3 for TTS. Saaras v4 supports automatic detection and code-mixed output; explicit input preference is passed as the documented BCP-47 language code. Bulbul v3 supports all eleven listed output languages; speaker defaults come from Sarvam's v3 language recommendations. Unknown provider-detected languages do not silently switch to English, and unavailable TTS leaves a text response for the dashboard.

Odia's REST code is `od-IN`; some other Sarvam APIs use `or-IN`. The exact REST support matrix and model details are documented by [Sarvam's supported-language reference](https://docs.sarvam.ai/api/getting-started/supported-languages), [Saaras model guide](https://docs.sarvam.ai/api/api-guides-tutorials/models/saaras), and [Bulbul v3 speaker guide](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/bulbul-v3-best-practices). New evaluation examples are synthetic development cases, not native-speaker-validated results. Live or held-out evaluation remains opt-in and requires consent.
