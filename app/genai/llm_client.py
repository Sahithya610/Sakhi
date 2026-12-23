"""Small, reusable wrapper around the official Google GenAI SDK."""

import logging
import time
from typing import Any, TypeVar

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.genai.config import Settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMClientError(RuntimeError):
    """Safe, caller-facing LLM request error."""


class LLMClient:
    def __init__(self, settings: Settings, client: Any | None = None):
        self.settings = settings
        self.client = client or genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(
                timeout=int(settings.llm_timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def _generate(self, prompt: str, system_instruction: str | None, schema: Any = None) -> Any:
        config: dict[str, Any] = {
            "temperature": self.settings.llm_temperature,
            "max_output_tokens": self.settings.llm_max_output_tokens,
        }
        if system_instruction:
            config["system_instruction"] = system_instruction
        if schema is not None:
            config.update(response_mime_type="application/json", response_schema=schema)
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                return self.client.models.generate_content(
                    model=self.settings.gemini_model, contents=prompt,
                    config=types.GenerateContentConfig(**config),
                )
            except errors.APIError as exc:
                status = getattr(exc, "code", None)
                if status not in (408, 429, 500, 502, 503, 504):
                    logger.error("Gemini request failed with permanent status %s", status)
                    raise LLMClientError("Gemini rejected the request; check credentials and configuration.") from exc
                if attempt >= self.settings.llm_max_retries:
                    break
                logger.warning("Transient Gemini response (status %s); retry %d", status, attempt + 1)
            except (TimeoutError, ConnectionError, OSError) as exc:
                if attempt >= self.settings.llm_max_retries:
                    break
                logger.warning("Transient Gemini network failure; retry %d", attempt + 1)
            time.sleep(min(2 ** attempt, 8))
        raise LLMClientError("Gemini request failed after the configured retries.")

    def generate_response(self, prompt: str, system_instruction: str | None = None) -> str:
        response = self._generate(prompt, system_instruction)
        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip():
            raise LLMClientError("Gemini returned an empty response.")
        return text

    def generate_structured_response(self, prompt: str, response_schema: type[T],
                                     system_instruction: str | None = None) -> T:
        response = self._generate(prompt, system_instruction, response_schema)
        raw = getattr(response, "text", None)
        if not isinstance(raw, str) or not raw.strip():
            raise LLMClientError("Gemini returned an empty structured response.")
        try:
            return response_schema.model_validate_json(raw)
        except (ValidationError, ValueError, TypeError) as exc:
            raise LLMClientError("Gemini returned malformed structured output.") from exc
