"""Validated settings for the Gemini client."""

import os
from pathlib import Path
from dataclasses import dataclass

from dotenv import dotenv_values, load_dotenv


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    gemini_model: str = "gemini-3.5-flash-lite"
    llm_temperature: float = 0.1
    llm_max_output_tokens: int = 2048
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 3

    @classmethod
    def from_env(cls, *, require_api_key: bool = True, env_file: Path | None = None) -> "Settings":
        if env_file is None:
            load_dotenv()
            values = os.environ
        else:
            # The backend shares its file with auth and database settings.
            # Read it locally so startup cannot change other settings sources.
            values = {k: v for k, v in dotenv_values(env_file).items() if v is not None}
            values.update(os.environ)
        key = values.get("GEMINI_API_KEY", "").strip()
        if require_api_key and not key:
            raise ValueError("GEMINI_API_KEY is required. Set it in your environment or .env file.")
        model = values.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        if not model:
            raise ValueError("GEMINI_MODEL must not be empty.")
        try:
            temperature = float(values.get("LLM_TEMPERATURE", "0.1"))
            tokens = int(values.get("LLM_MAX_OUTPUT_TOKENS", "2048"))
            timeout = float(values.get("LLM_TIMEOUT_SECONDS", "30"))
            retries = int(values.get("LLM_MAX_RETRIES", "3"))
        except ValueError as exc:
            raise ValueError(f"Invalid numeric LLM configuration: {exc}") from exc
        if not 0 <= temperature <= 2:
            raise ValueError("LLM_TEMPERATURE must be between 0 and 2.")
        if tokens < 1:
            raise ValueError("LLM_MAX_OUTPUT_TOKENS must be at least 1.")
        if timeout <= 0:
            raise ValueError("LLM_TIMEOUT_SECONDS must be greater than 0.")
        if retries < 0 or retries > 10:
            raise ValueError("LLM_MAX_RETRIES must be between 0 and 10.")
        return cls(key, model, temperature, tokens, timeout, retries)
