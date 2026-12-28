"""Small, reusable wrapper around the official Google GenAI SDK."""

import logging
import random
import time
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from sakhi_genai.genai.config import Settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
MAX_RETRY_DELAY_SECONDS = 60.0


def _error_category(status: int | None, provider_details: Any = None,
                    error_type: str | None = None) -> str:
    if error_type == "timeout":
        return "timeout"
    if error_type == "network":
        return "network_error"
    if status == 429:
        detail = str(provider_details).lower()
        markers = ("per_day", "perday", "requestsperday", "requests per day",
                   "daily quota", "daily_limit", "quota exhausted")
        return "quota_exhausted" if any(marker in detail for marker in markers) else "rate_limit"
    if status == 503:
        return "service_unavailable"
    if status in (408, 500, 502, 504):
        return "temporary_provider_error"
    if status in (401, 403):
        return "authentication_or_permission"
    if status is not None and 400 <= status < 500:
        return "invalid_request"
    return "provider_error"


def _retry_after_seconds(exc: errors.APIError) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    value = headers.get("Retry-After") if headers else None
    if value is None and isinstance(getattr(exc, "details", None), dict):
        details = exc.details
        value = details.get("retry_after") or details.get("retryAfter")
    if value is None:
        return None
    try:
        return max(0.0, min(float(value), MAX_RETRY_DELAY_SECONDS))
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(str(value))
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, min((retry_at - datetime.now(timezone.utc)).total_seconds(),
                               MAX_RETRY_DELAY_SECONDS))
        except (TypeError, ValueError, OverflowError):
            return None


def _retry_delay(attempt: int, retry_after: float | None = None) -> float:
    if retry_after is not None:
        return min(MAX_RETRY_DELAY_SECONDS, retry_after + random.uniform(0.0, 0.25))
    base = min(2 ** attempt, 8)
    return min(MAX_RETRY_DELAY_SECONDS, base + random.uniform(0.0, base * 0.25))


def _gemini_developer_json_schema(response_schema: Any) -> dict[str, Any]:
    """Build the supported JSON Schema subset for Gemini Developer API.

    Pydantic's ``extra='forbid'`` emits ``additionalProperties: false`` (and
    dictionary fields emit an ``additionalProperties`` schema). Gemini's
    Developer API rejects that keyword even though the SDK's general JSON
    Schema field accepts it. This only adapts the wire schema; local Pydantic
    validation still enforces the complete original model.
    """
    if isinstance(response_schema, type) and issubclass(response_schema, BaseModel):
        schema = response_schema.model_json_schema(mode="validation")
    elif isinstance(response_schema, dict):
        schema = deepcopy(response_schema)
    else:
        raise TypeError("structured response schema must be a Pydantic model or JSON Schema dict")

    def adapt(value: Any) -> Any:
        if isinstance(value, list):
            return [adapt(item) for item in value]
        if isinstance(value, dict):
            converted = {key: adapt(item) for key, item in value.items()
                         if key not in {"additionalProperties", "default", "gt", "ge", "lt", "le",
                                        "minLength", "maxLength", "pattern"}}
            # Pydantic emits these Python/JSON-Schema-adjacent constraints for
            # Literal and Decimal fields. The Gemini wire subset has enum and
            # inclusive minimum/maximum; strict exclusivity and all omitted
            # validation rules remain enforced by local Pydantic validation.
            if "const" in value:
                converted["enum"] = [adapt(value["const"])]
                converted.pop("const", None)
            if "ge" in value:
                converted["minimum"] = adapt(value["ge"])
            if "le" in value:
                converted["maximum"] = adapt(value["le"])
            # Large maxItems bounds expand Gemini's constrained-decoding
            # grammar. Backend ActivityBatch still enforces its 50 item cap.
            if converted.get("maxItems", 0) > 12:
                converted.pop("maxItems", None)
            return converted
        return value

    return adapt(schema)


class LLMClientError(RuntimeError):
    """Safe, caller-facing LLM request error."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 category: str = "provider_error"):
        super().__init__(message)
        self.status_code = status_code
        self.category = category


class LLMClient:
    def __init__(self, settings: Settings, client: Any | None = None):
        self.settings = settings
        self._telemetry = ContextVar(f"llm_telemetry_{id(self)}", default=(None, {}, None))
        self.client = client or genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(
                timeout=int(settings.llm_timeout_seconds * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    @contextmanager
    def request_telemetry(self, callback, *, request_context: dict[str, Any] | None = None,
                          request_gate=None):
        """Scope safe request events to the current thread/async context."""
        token = self._telemetry.set((callback, request_context or {}, request_gate))
        try:
            yield
        finally:
            self._telemetry.reset(token)

    def _emit(self, event: str, **details) -> None:
        callback, context, _ = self._telemetry.get()
        if callback is not None:
            callback({**context, "event": event, **details})

    def _generate(self, prompt: str, system_instruction: str | None, schema: Any = None) -> Any:
        config: dict[str, Any] = {
            "temperature": self.settings.llm_temperature,
            "max_output_tokens": self.settings.llm_max_output_tokens,
        }
        if system_instruction:
            config["system_instruction"] = system_instruction
        if schema is not None:
            config.update(response_mime_type="application/json",
                          response_json_schema=_gemini_developer_json_schema(schema))
        max_attempts = self.settings.llm_max_retries + 1
        last_status = None
        last_category = "provider_error"
        for attempt in range(max_attempts):
            _, _, request_gate = self._telemetry.get()
            if request_gate is not None:
                rate_wait_ms = request_gate.acquire()
                self._emit("rate_limit_wait", attempt=attempt + 1, wait_ms=rate_wait_ms)
            started = time.perf_counter()
            self._emit("request_started", attempt=attempt + 1, max_attempts=max_attempts)
            try:
                response = self.client.models.generate_content(
                    model=self.settings.gemini_model, contents=prompt,
                    config=types.GenerateContentConfig(**config),
                )
                self._emit("request_succeeded", attempt=attempt + 1,
                           elapsed_ms=(time.perf_counter() - started) * 1000)
                return response
            except errors.APIError as exc:
                status = getattr(exc, "code", None)
                category = _error_category(status, getattr(exc, "details", None))
                last_status, last_category = status, category
                if status not in (408, 429, 500, 502, 503, 504):
                    self._emit("request_failed", attempt=attempt + 1,
                               elapsed_ms=(time.perf_counter() - started) * 1000,
                               retrying=False, status=status, category=category)
                    logger.error("Gemini request failed with permanent status %s", status)
                    raise LLMClientError("Gemini rejected the request; check credentials and configuration.",
                                         status_code=status, category=category) from exc
                if category == "quota_exhausted":
                    self._emit("request_failed", attempt=attempt + 1,
                               elapsed_ms=(time.perf_counter() - started) * 1000,
                               retrying=False, status=status, category=category)
                    raise LLMClientError("Gemini quota is exhausted for this request window.",
                                         status_code=status, category=category) from exc
                if attempt >= self.settings.llm_max_retries:
                    self._emit("request_failed", attempt=attempt + 1,
                               elapsed_ms=(time.perf_counter() - started) * 1000,
                               retrying=False, status=status, category=category)
                    break
                wait_seconds = _retry_delay(attempt, _retry_after_seconds(exc))
                self._emit("request_retry", attempt=attempt + 1,
                           elapsed_ms=(time.perf_counter() - started) * 1000,
                           next_attempt=attempt + 2, wait_seconds=wait_seconds, status=status,
                           category=category)
                logger.warning("Transient Gemini response (status %s); retry %d", status, attempt + 1)
                time.sleep(wait_seconds)
            except (TimeoutError, ConnectionError, OSError) as exc:
                last_status = None
                last_category = _error_category(
                    None, error_type="timeout" if isinstance(exc, TimeoutError) else "network")
                if attempt >= self.settings.llm_max_retries:
                    self._emit("request_failed", attempt=attempt + 1,
                               elapsed_ms=(time.perf_counter() - started) * 1000,
                               retrying=False, error_type=type(exc).__name__, category=last_category)
                    break
                wait_seconds = _retry_delay(attempt)
                self._emit("request_retry", attempt=attempt + 1,
                           elapsed_ms=(time.perf_counter() - started) * 1000,
                           next_attempt=attempt + 2, wait_seconds=wait_seconds,
                           error_type=type(exc).__name__, category=last_category)
                logger.warning("Transient Gemini network failure; retry %d", attempt + 1)
                time.sleep(wait_seconds)
        raise LLMClientError("Gemini request failed after the configured retries.",
                             status_code=last_status, category=last_category)

    def generate_response(self, prompt: str, system_instruction: str | None = None) -> str:
        response = self._generate(prompt, system_instruction)
        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip():
            raise LLMClientError("Gemini returned an empty response.", category="empty_response")
        return text

    def generate_structured_response(self, prompt: str, response_schema: type[T],
                                     system_instruction: str | None = None) -> T:
        response = self._generate(prompt, system_instruction, response_schema)
        raw = getattr(response, "text", None)
        if not isinstance(raw, str) or not raw.strip():
            raise LLMClientError("Gemini returned an empty structured response.",
                                 category="empty_response")
        try:
            return response_schema.model_validate_json(raw)
        except (ValidationError, ValueError, TypeError) as exc:
            raise LLMClientError("Gemini returned malformed structured output.",
                                 category="invalid_model_output") from exc
