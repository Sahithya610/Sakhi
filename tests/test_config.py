import pytest

from sakhi_genai.genai.config import Settings


def test_defaults(monkeypatch):
    monkeypatch.setattr("sakhi_genai.genai.config.load_dotenv", lambda: None)
    monkeypatch.setenv("GEMINI_API_KEY", "key")
    for name in ("GEMINI_MODEL", "LLM_TEMPERATURE", "LLM_MAX_OUTPUT_TOKENS", "LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings.from_env()
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert settings.llm_temperature == 0.1
    assert settings.llm_max_output_tokens == 2048


def test_missing_key():
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GEMINI_API_KEY", raising=False)
        mp.setattr("sakhi_genai.genai.config.load_dotenv", lambda: None)
        with pytest.raises(ValueError, match="GEMINI_API_KEY"):
            Settings.from_env()


def test_rejects_bad_setting(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "key")
    monkeypatch.setenv("LLM_TEMPERATURE", "3")
    with pytest.raises(ValueError, match="between 0 and 2"):
        Settings.from_env()
