"""Small safety helpers for the explicitly invoked live Gemini smoke test."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import time
from typing import Any, Awaitable, Callable
from uuid import uuid4

import httpx
from google.genai import errors

from sakhi_genai.genai.llm_client import _error_category


class AttemptBudgetExhausted(RuntimeError):
    pass


def parse_case_ids(raw: str | None, available: list[str], maximum: int) -> list[str] | None:
    if raw is None or not raw.strip():
        return None
    selected = [value.strip() for value in raw.split(",") if value.strip()]
    if (
        not 1 <= maximum <= 8
        or not selected
        or len(selected) > maximum
        or len(set(selected)) != len(selected)
        or any(value not in available for value in selected)
    ):
        raise ValueError("Invalid live smoke case selection")
    return selected


class AttemptBudget:
    def __init__(self, maximum: int = 16):
        if not 1 <= maximum <= 16:
            raise ValueError("Live Gemini attempt budget must be between 1 and 16")
        self.maximum = maximum
        self.used = 0

    def retries_for_next_case(self, configured_retries: int) -> int | None:
        remaining = self.maximum - self.used
        if remaining <= 0:
            return None
        return min(configured_retries, remaining - 1)

    def consume(self) -> None:
        if self.used >= self.maximum:
            raise AttemptBudgetExhausted("Live Gemini attempt budget exhausted")
        self.used += 1


class RequestPacer:
    """Sequential request start spacing; provider calls it outside its deadline."""

    def __init__(self, rpm: int, *, clock=time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        if not 1 <= rpm <= 5:
            raise ValueError("Live Gemini pacing must be between 1 and 5 requests per minute")
        self.interval = 60.0 / rpm
        self._clock = clock
        self._sleep = sleep
        self._last_started: float | None = None
        self.wait_seconds: list[float] = []

    async def __call__(self) -> None:
        now = self._clock()
        wait = 0.0 if self._last_started is None else max(
            0.0, self._last_started + self.interval - now
        )
        self.wait_seconds.append(wait)
        if wait:
            await self._sleep(wait)
        self._last_started = self._clock()


class AttemptRecorder:
    """Counts real SDK generate_content calls and keeps diagnostics sanitized."""

    def __init__(self, budget: AttemptBudget):
        self.budget = budget
        self.case_attempts: list[dict[str, Any]] = []

    async def call(self, original, **kwargs):
        self.budget.consume()
        started = time.perf_counter()
        diagnostic: dict[str, Any] = {"status": None, "category": None}
        try:
            return await original(**kwargs)
        except Exception as exc:
            status = getattr(exc, "code", None) if isinstance(exc, errors.APIError) else None
            if isinstance(exc, errors.APIError):
                category = _error_category(status, getattr(exc, "details", None))
            elif isinstance(exc, (TimeoutError, httpx.TimeoutException)):
                category = "timeout"
            elif isinstance(exc, (httpx.TransportError, ConnectionError, OSError)):
                category = "network_error"
            else:
                category = "provider_error"
            diagnostic = {
                "status": status,
                "category": category,
                "exception_type": type(exc).__name__,
            }
            raise
        finally:
            diagnostic["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
            self.case_attempts.append(diagnostic)


def ensure_new_report_path(path: Path) -> Path:
    resolved = path.resolve()
    if resolved.exists():
        raise FileExistsError("Refusing to overwrite an existing live smoke report")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved


def checkpoint(path: Path, report: dict[str, Any]) -> None:
    """Write a UTF-8 checkpoint atomically without logging report contents."""
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def permanent_stop_category(category: str | None) -> bool:
    return category in {
        "authentication_or_permission", "quota_exhausted", "invalid_request",
    }
