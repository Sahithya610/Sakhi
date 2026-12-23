# Sakhi

## GenAI setup

Use Python 3.10 or newer, install dependencies with `python -m pip install -r requirements.txt`, and copy `.env.example` to `.env`. Set `GEMINI_API_KEY` in `.env`; keep that file private. `GEMINI_MODEL`, `LLM_TEMPERATURE`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_TIMEOUT_SECONDS`, and `LLM_MAX_RETRIES` are configurable. The SDK request timeout is configured in milliseconds from `LLM_TIMEOUT_SECONDS`; retries are managed by `LLMClient`.

Run mocked unit tests with `python -m pytest tests/test_config.py tests/test_llm_client.py`. To make an explicit live (billable) connection check, run `python scripts/test_llm_connection.py` after setting credentials.
