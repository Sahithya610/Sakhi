"""Opt-in live benchmark for the finalized backend ActivityBatch provider.

This command makes paid Gemini requests only when invoked with ``--live``.
Synthetic dataset scores are development evidence, not human or user accuracy.
Run it in the backend environment so the real ExtractionContext is importable.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from decimal import InvalidOperation
import json
from pathlib import Path
import re
import sys
import time
from typing import Any

import httpx
from google.genai import errors as genai_errors

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPOSITORY_ROOT / "backend"
for path in (str(REPOSITORY_ROOT), str(BACKEND_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from app.services.conversation import ExtractionContext, PendingInfo, ProductInfo  # noqa: E402
from app.services.conversation import ProviderRateLimited  # noqa: E402
from app.services.financial import calculate_sale  # noqa: E402
from evaluation.benchmark import _RequestRateGate  # noqa: E402
from sakhi_genai.genai.activity_provider import (  # noqa: E402
    ActivityProviderError,
    ActivityExtractionProvider,
    FlatActivityExtractionProvider,
    ProviderUnsupportedTurn,
)
from sakhi_genai.genai.config import Settings  # noqa: E402
from sakhi_genai.genai.llm_client import LLMClient  # noqa: E402
from sakhi_genai.genai.llm_client import _error_category  # noqa: E402

_FINANCIAL_VALUE_FIELDS = ("quantity", "unit_price", "stated_total", "paid", "outstanding", "payment")
_REGIONAL_DATASETS = {"synthetic_hi_kn_activity_provider": 24, "synthetic_hi_kn_five_case_regression": 5}


def _value_presence(mapping: dict[str, Any], field: str) -> str:
    if field not in mapping:
        return "omitted"
    return "null" if mapping[field] is None else "value"


def _financial_field_comparison(expected: dict[str, Any], actual: dict[str, Any],
                                field: str) -> tuple[bool, str]:
    expected_value = expected.get(field)
    actual_value = actual.get(field)
    if expected_value is None and actual_value is None:
        return True, "both_unspecified"
    if expected_value is None or actual_value is None:
        return False, "value_presence_mismatch"
    if field == "payment":
        return expected_value == actual_value, (
            "exact_match" if expected_value == actual_value else "payment_value_mismatch"
        )
    try:
        expected_decimal = Decimal(str(expected_value))
        actual_decimal = Decimal(str(actual_value))
    except (InvalidOperation, ValueError, TypeError):
        return expected_value == actual_value, (
            "exact_match" if expected_value == actual_value else "non_numeric_value_mismatch"
        )
    if not expected_decimal.is_finite() or not actual_decimal.is_finite():
        return False, "invalid_decimal_value"
    if expected_decimal != actual_decimal:
        return False, "decimal_value_mismatch"
    if str(expected_value) == str(actual_value):
        return True, "exact_match"
    return True, "decimal_scale_only"


def _safe_financial_field_diagnostics(case_id: str, expected_activities: list[dict[str, Any]],
                                      actual_activities: list[dict[str, Any]] | None
                                      ) -> list[dict[str, str]]:
    diagnostics: list[dict[str, str]] = []
    if actual_activities is None:
        actual_activities = []
        unavailable = True
    else:
        unavailable = False
    for index in range(max(len(expected_activities), len(actual_activities))):
        expected = expected_activities[index] if index < len(expected_activities) else {}
        actual = actual_activities[index] if index < len(actual_activities) else {}
        for field in _FINANCIAL_VALUE_FIELDS:
            if field not in expected and field not in actual:
                continue
            if unavailable:
                category = "provider_failure"
                actual_presence = "unavailable"
            else:
                _, category = _financial_field_comparison(expected, actual, field)
                actual_presence = _value_presence(actual, field)
            diagnostics.append({
                "case_id": case_id,
                "financial_field": field,
                "expected_presence": _value_presence(expected, field),
                "actual_presence": actual_presence,
                "match_or_mismatch_category": category,
            })
    return diagnostics


class TimedAsyncClient:
    """Transparent async SDK facade recording each underlying API attempt."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.models = self
        self.request_latencies_ms: list[float] = []
        self.request_events: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> Any:
        options = getattr(kwargs.get("config"), "http_options", None)
        timeout_ms = getattr(options, "timeout", None)
        started = time.perf_counter()
        status_code = None
        category = None
        message = None
        try:
            return await self._client.models.generate_content(**kwargs)
        except genai_errors.APIError as exc:
            status_code = getattr(exc, "code", None)
            category = _error_category(status_code, getattr(exc, "details", None))
            message = f"Gemini request failed ({category})" + (
                f" with HTTP {status_code}." if status_code is not None else "."
            )
            raise
        except asyncio.CancelledError:
            category = "cancelled"
            raise
        except (TimeoutError, httpx.TimeoutException):
            category = "timeout"
            message = "Gemini request timed out."
            raise
        except (ConnectionError, OSError):
            category = "network_error"
            message = "Gemini network request failed."
            raise
        finally:
            latency_ms = (time.perf_counter() - started) * 1000
            self.request_latencies_ms.append(latency_ms)
            self.request_events.append({
                "status_code": status_code,
                "category": category,
                "sanitized_message": message,
                "latency_ms": latency_ms,
                "sdk_timeout_ms": timeout_ms,
                # A large overrun can include a suspended host or blocked loop.
                # Do not attribute all elapsed time to the remote service.
                "elapsed_over_budget": timeout_ms is not None and latency_ms > timeout_ms + 1000,
            })


def _pending(value: dict[str, Any] | None) -> PendingInfo | None:
    if value is None:
        return None
    return PendingInfo(
        event_type=value.get("event_type"),
        quantity=Decimal(value["quantity"]) if value.get("quantity") is not None else None,
        amount=Decimal(value["amount"]) if value.get("amount") is not None else None,
        occurred_at=None,
        product=value.get("product"),
    )


def _context(case: dict[str, Any]) -> ExtractionContext:
    return ExtractionContext(
        original_text=case["input"],
        preferred_language=case["language"],
        reference_time=datetime.now(UTC),
        timezone="Asia/Kolkata",
        products=tuple(ProductInfo(item["name"], item["unit"])
                       for item in case.get("products", [])),
        pending=_pending(case.get("pending")),
    )


def _score(expected: dict[str, Any], result: Any, error: str | None,
           source: str, stage: str | None = None,
           diagnostic: dict[str, Any] | None = None,
           case_id: str = "unknown") -> dict[str, Any]:
    expected_route = expected["routing"]
    if error is not None:
        route_ok = expected_route in {"unsupported", "ambiguous"} and error == "unsupported_turn"
        parsed_stages = {"required_key_validation", "backend_schema_validation", "evidence_validation", "temporal_validation",
                         "reference_validation", "product_grounding_validation",
                         "unit_grounding_validation", "identifier_validation", "output_serialization"}
        json_valid = (False if stage == "json_parsing"
                      else True if stage in parsed_stages else None)
        backend_valid = (False if stage == "backend_schema_validation"
                         else True if stage in parsed_stages - {"backend_schema_validation"} else None)
        evidence_grounded = (False if stage == "evidence_validation"
                             else True if stage in {"temporal_validation", "reference_validation",
                                                    "product_grounding_validation",
                                                    "unit_grounding_validation", "output_serialization"}
                             else None)
        key_counts = (diagnostic or {})
        required_count = key_counts.get("required_key_count")
        present_count = key_counts.get("present_key_count")
        required_key_completeness = (
            present_count / required_count
            if stage == "required_key_validation" and isinstance(required_count, int)
            and required_count > 0 and isinstance(present_count, int)
            else False if stage == "required_key_validation"
            else 1.0 if stage in parsed_stages else None
        )
        return {"schema_valid": backend_valid, "json_parse_valid": json_valid,
                "backend_schema_valid": backend_valid, "evidence_grounded": evidence_grounded,
                "required_key_completeness": required_key_completeness,
                "product_unit_completeness": None, "financial_field_completeness": None,
                "overall_provider_accepted": False,
                "route_correct": route_ok, "intent_correct": None,
                "financial_correct": None, "product_unit_correct": None,
                "payment_correct": None,
                "financial_field_diagnostics": _safe_financial_field_diagnostics(
                    case_id, expected.get("activities", []), None
                ),
                "temporal_correct": None, "clarification_correction_correct": None}

    payload = result.model_dump(mode="json", exclude_unset=True)
    actual_activities = payload["activities"]
    expected_activities = expected.get("activities", [])
    route_ok = expected_route == "activity_batch"
    intents_ok = [item.get("intent") for item in expected_activities] == [
        item.get("intent") for item in actual_activities
    ]
    financial_fields = {"quantity", "unit_price", "stated_total", "paid", "outstanding"}
    financial_pairs = list(zip(expected_activities, actual_activities))
    financial = sum(
        _financial_field_comparison(e, a, key)[0]
        for e, a in financial_pairs
        for key in financial_fields
        if key in e or key in a
    )
    financial_n = sum(
        key in e or key in a
        for e, a in financial_pairs
        for key in financial_fields
    )
    product_fields = {"product_name", "unit"}
    product = sum(
        e.get(key) == a.get(key)
        for e, a in financial_pairs
        for key in product_fields
        if key in e or key in a
    )
    product_n = sum(
        key in e or key in a
        for e, a in financial_pairs
        for key in product_fields
    )
    expected_product_values = sum(
        e.get(key) is not None for e, _ in financial_pairs for key in product_fields
    )
    present_product_values = sum(
        e.get(key) is not None and a.get(key) is not None
        for e, a in financial_pairs for key in product_fields
    )
    complete_financial_fields = financial_fields | {"payment"}
    expected_financial_values = sum(
        e.get(key) is not None for e, _ in financial_pairs for key in complete_financial_fields
    )
    present_financial_values = sum(
        e.get(key) is not None and a.get(key) is not None
        for e, a in financial_pairs for key in complete_financial_fields
    )
    expected_dates = [e.get("date_reference") for e in expected_activities]
    actual_dates = [a.get("date_reference") for a in actual_activities]
    evidence_ok = all(a.get("evidence") and a["evidence"] in source for a in actual_activities)
    routing_expected = [e["intent"] for e in expected_activities
                        if e["intent"] in {"correction", "draft_cancellation"}]
    routing_actual = [a["intent"] for a in actual_activities
                      if a["intent"] in {"correction", "draft_cancellation"}]
    payment_correct = _payment_score(expected_activities, actual_activities, source)
    correction_correct = (routing_expected == routing_actual
                          if routing_expected or routing_actual else None)
    clarification_expected = expected.get("clarification_required")
    clarification_pairs = [
        a for _, a in financial_pairs if a.get("intent") == "sale"
    ] if isinstance(clarification_expected, bool) else []
    clarification_need_correct = None
    if clarification_pairs:
        checks = []
        for actual in clarification_pairs:
            calculation = calculate_sale({
                key: actual.get(key)
                for key in ("quantity", "unit_price", "stated_total", "payment", "paid", "outstanding")
                if key in actual
            })
            checks.append((calculation.status != "ready_for_review") == clarification_expected)
        clarification_need_correct = sum(checks) / len(checks)
    return {
        "schema_valid": True,
        "json_parse_valid": True,
        "backend_schema_valid": True,
        "required_key_completeness": 1.0,
        "product_unit_completeness": (present_product_values / expected_product_values
                                       if expected_product_values else None),
        "financial_field_completeness": (present_financial_values / expected_financial_values
                                         if expected_financial_values else None),
        "overall_provider_accepted": True,
        "route_correct": route_ok,
        "intent_correct": intents_ok,
        "financial_correct": (financial / financial_n) if financial_n else None,
        "financial_field_diagnostics": _safe_financial_field_diagnostics(
            case_id, expected_activities, actual_activities
        ),
        "product_unit_correct": (product / product_n) if product_n else None,
        "payment_correct": payment_correct,
        "evidence_grounded": evidence_ok,
        "temporal_correct": expected_dates == actual_dates,
        "clarification_need_correct": clarification_need_correct,
        "clarification_correction_correct": correction_correct,
    }


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


_EXPLICIT_PAYMENT_CUE_RE = re.compile(
    r"(?iu)(?:\b(?:cash|credit|partial|paid|payment|balance|pending|outstanding|"
    r"udhaar|advance|settled|baaki|saalakke)\b|ನಗದು|ಸಾಲ|ಪಾವತಿ|ಬಾಕಿ|नकद|उधार|आंशिक|भुगतान|बाकी|"
    r"நக|கடன்|பகுதி|செலுத்த|பாக்கி|నగదు|అప్పు|పాక్షిక|చెల్ల|బాకీ)"
)


def _payment_unspecified(expected: dict[str, Any], source: str) -> bool:
    """Only equate null and 'unknown' when the case states no settlement facts."""
    if expected.get("payment") not in (None, "unknown"):
        return False
    if expected.get("paid") is not None or expected.get("outstanding") is not None:
        return False
    return _EXPLICIT_PAYMENT_CUE_RE.search(source) is None


def _payment_score(expected_activities: list[dict[str, Any]],
                   actual_activities: list[dict[str, Any]], source: str) -> bool | None:
    expected_sales = [item for item in expected_activities if item.get("intent") == "sale"]
    actual_sales = [item for item in actual_activities if item.get("intent") == "sale"]
    if not expected_sales and not actual_sales:
        return None
    if len(expected_sales) != len(actual_sales):
        return False
    for expected, actual in zip(expected_sales, actual_sales):
        expected_payment = expected.get("payment")
        actual_payment = actual.get("payment")
        if expected_payment == actual_payment:
            continue
        if {expected_payment, actual_payment} <= {None, "unknown"} and _payment_unspecified(
                expected, source):
            continue
        return False
    return True


async def run(dataset_path: Path, report_path: Path, *,
              requests_per_minute: float = 5.0,
              max_cases: int | None = None,
              provider_path: str = "legacy",
              safe_report: bool = False) -> dict[str, Any]:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    if report_path.resolve() == dataset_path.resolve():
        raise ValueError("Use a separate output path for the benchmark report")
    dataset_type = dataset.get("dataset_type")
    if dataset_type not in {
        *_REGIONAL_DATASETS,
        "synthetic_unseen_activity_provider_development",
        "synthetic_activity_provider_focused_regression",
        "synthetic_activity_provider_five_case_diagnostic",
        "synthetic_activity_provider_nine_case_demo_diagnostic",
        "synthetic_activity_provider_six_case_financial_regression",
        "synthetic_activity_provider_single_case_diagnostic",
    }:
        raise ValueError("unexpected dataset type")
    cases = dataset.get("cases")
    if not isinstance(cases, list):
        raise ValueError("dataset cases must be a list")
    if dataset_type in _REGIONAL_DATASETS:
        count = _REGIONAL_DATASETS[dataset_type]
        if len(cases) != count or provider_path != "flat":
            raise ValueError(f"Hindi/Kannada evaluation requires {count} cases and --provider flat")
        safe_report = True
    elif dataset_type == "synthetic_activity_provider_five_case_diagnostic":
        if len(cases) != 5:
            raise ValueError("five-case diagnostic dataset must contain exactly five cases")
    elif dataset_type == "synthetic_activity_provider_nine_case_demo_diagnostic":
        if len(cases) != 9:
            raise ValueError("nine-case demo diagnostic dataset must contain exactly nine cases")
    elif dataset_type == "synthetic_activity_provider_six_case_financial_regression":
        if len(cases) != 6:
            raise ValueError("six-case financial regression dataset must contain exactly six cases")
    elif dataset_type == "synthetic_activity_provider_single_case_diagnostic":
        if len(cases) != 1:
            raise ValueError("single-case diagnostic dataset must contain exactly one case")
    elif not 25 <= len(cases) <= 35:
        raise ValueError("expected approximately 30 synthetic cases")
    if requests_per_minute <= 0:
        raise ValueError("requests_per_minute must be greater than zero")
    if max_cases is not None and max_cases < 1:
        raise ValueError("max_cases must be at least one")
    provider_classes = {
        "legacy": ActivityExtractionProvider,
        "flat": FlatActivityExtractionProvider,
    }
    if provider_path not in provider_classes:
        raise ValueError("provider_path must be 'legacy' or 'flat'")
    provider_class = provider_classes[provider_path]
    cases = cases[:max_cases]

    settings = Settings.from_env()
    if dataset_type in _REGIONAL_DATASETS and settings.gemini_model != "gemini-3.5-flash-lite":
        raise ValueError("Set GEMINI_MODEL=gemini-3.5-flash-lite before regional evaluation")
    llm_client = LLMClient(settings)
    timed_client = TimedAsyncClient(llm_client.client.aio)
    request_gate = _RequestRateGate(requests_per_minute)
    rows: list[dict[str, Any]] = []
    permanent_failure: tuple[int | None, str | None, str | None] | None = None
    permanent_failure_count = 0
    stopped_reason = None

    def checkpoint(*, complete: bool) -> None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot = {
            "dataset_type": dataset["dataset_type"],
            "model": settings.gemini_model,
            "temperature": settings.llm_temperature,
            "complete": complete,
            "completed_cases": len(rows),
            "case_count": len(cases),
            "requests_per_minute_cap": requests_per_minute,
            "provider_path": provider_path,
            "stopped_reason": stopped_reason,
            "cases": rows,
        }
        temporary = report_path.with_name(report_path.name + ".tmp")
        temporary.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        temporary.replace(report_path)

    try:
        for index, case in enumerate(cases, start=1):
            started = time.perf_counter()
            calls_before = len(timed_client.request_latencies_ms)
            rate_wait_ms = 0.0

            async def pace_one_attempt() -> None:
                nonlocal rate_wait_ms
                rate_wait_ms += await asyncio.to_thread(request_gate.acquire)

            provider = provider_class(
                llm_client, async_client=timed_client, request_pacer=pace_one_attempt,
            )
            result = None
            error = None
            provider_outcome = "activity_batch"
            status_code = None
            failure_stage = None
            sanitized_message = None
            diagnostic = None
            try:
                result = await provider.extract(_context(case))
            except ProviderUnsupportedTurn:
                provider_outcome = "unsupported_turn"
                if case["expected"]["routing"] not in {"unsupported", "ambiguous"}:
                    error = "unsupported_turn"
                    failure_stage = "intent_routing"
                    sanitized_message = "Provider returned unsupported for a representable test case."
            except ProviderRateLimited as exc:
                error = getattr(exc, "category", "rate_limit")
                provider_outcome = error
                status_code = getattr(exc, "status_code", 429)
                failure_stage = getattr(exc, "stage", "api_execution")
                sanitized_message = getattr(exc, "sanitized_message",
                                            "Gemini rate limit or quota restriction.")
            except TimeoutError as exc:
                error = "timeout"
                provider_outcome = "timeout"
                failure_stage = "sdk_timeout" if getattr(exc, "stage", None) == "sdk_timeout" else "provider_deadline"
                sanitized_message = "Integrated GenAI extraction budget exhausted."
            except ActivityProviderError as exc:
                error = exc.category
                provider_outcome = error
                status_code = exc.status_code
                failure_stage = exc.stage
                sanitized_message = exc.sanitized_message
                if exc.status_code is not None and exc.status_code not in {408, 429, 500, 502, 503, 504}:
                    failure_key = (exc.status_code, exc.category, exc.stage)
                    if failure_key == permanent_failure:
                        permanent_failure_count += 1
                    else:
                        permanent_failure = failure_key
                        permanent_failure_count = 1
            except Exception as exc:  # Store only a category, never raw provider text.
                error = getattr(exc, "category", "validation_error"
                                if type(exc).__name__ == "ValidationError" else "provider_error")
                provider_outcome = error
                status_code = getattr(exc, "status_code", None)
                failure_stage = getattr(exc, "stage", "backend_schema_validation"
                                         if type(exc).__name__ == "ValidationError" else "provider")
                sanitized_message = getattr(exc, "sanitized_message",
                                            "Provider output did not pass local validation."
                                            if type(exc).__name__ == "ValidationError"
                                            else "Provider call failed with a sanitized error.")
                diagnostic = getattr(exc, "diagnostic", None)
            api_calls = timed_client.request_latencies_ms[calls_before:]
            api_events = timed_client.request_events[calls_before:]
            expected = case["expected"]
            metric_error = provider_outcome if result is None and error is None else error
            metrics = _score(expected, result, metric_error, case["input"], failure_stage,
                             diagnostic=diagnostic, case_id=case["id"])
            row = {
                "case_id": case["id"], "language": case["language"],
                "provider_outcome": provider_outcome, "error_category": error,
                "status_code": status_code, "failure_stage": failure_stage,
                "sanitized_message": sanitized_message,
                "diagnostic": diagnostic,
                "attempt_count": len(api_calls), "rate_limit_wait_ms": rate_wait_ms,
                "retry_count": max(0, len(api_calls) - 1), "api_request_count": len(api_calls),
                "api_latency_ms": api_calls,
                "api_attempts": api_events,
                "end_to_end_latency_ms": (time.perf_counter() - started) * 1000,
                "metrics": metrics,
            }
            if safe_report:
                row.pop("diagnostic")
                row.pop("sanitized_message")
            else:
                row["actual"] = result.model_dump(mode="json", exclude_unset=True) if result is not None else None
            rows.append(row)
            checkpoint(complete=False)
            print(f"[{index:02}/{len(cases)}] {case['language']} {case['id']}: "
                  f"stage={failure_stage or 'complete'} category={error or 'none'} "
                  f"status={status_code or 'none'} elapsed={row['end_to_end_latency_ms']:.0f} ms "
                  f"attempts={len(api_calls)} rate_wait={rate_wait_ms:.0f} ms", flush=True)
            if error == "quota_exhausted":
                stopped_reason = "confirmed_exhausted_quota"
                break
            if permanent_failure_count >= 2:
                stopped_reason = "repeated_identical_permanent_failure"
                break
    finally:
        llm_client.client.close()

    complete = len(rows)
    successful = sum(row["error_category"] is None for row in rows)
    metric_names = ("json_parse_valid", "backend_schema_valid", "schema_valid",
                    "required_key_completeness", "product_unit_completeness",
                    "financial_field_completeness",
                    "evidence_grounded", "overall_provider_accepted", "route_correct",
                    "intent_correct", "financial_correct", "product_unit_correct", "payment_correct",
                    "temporal_correct", "clarification_need_correct",
                    "clarification_correction_correct")
    summary = {name: _mean([float(row["metrics"][name]) for row in rows
                            if row["metrics"].get(name) is not None]) for name in metric_names}
    report = {
        "dataset_type": dataset["dataset_type"],
        "provider_path": provider_path,
        "safe_report": safe_report,
        "model": settings.gemini_model,
        "temperature": settings.llm_temperature,
        "completed_cases": complete,
        "case_count": len(cases),
        "complete": complete == len(cases) and stopped_reason is None,
        "stopped_reason": stopped_reason,
        "requests_per_minute_cap": requests_per_minute,
        "successful_provider_cases": successful,
        "failed_provider_cases": complete - successful,
        "completion_rate": successful / complete if complete else 0.0,
        "retry_count": sum(row["retry_count"] for row in rows),
        "timeout_rate": sum(row["error_category"] == "timeout" for row in rows) / complete if complete else 0.0,
        "cases_with_retries_rate": sum(row["retry_count"] > 0 for row in rows) / complete if complete else 0.0,
        "mean_api_latency_ms": _mean([latency for row in rows for latency in row["api_latency_ms"]]),
        "mean_end_to_end_latency_ms": _mean([row["end_to_end_latency_ms"] for row in rows]),
        "metrics": summary,
        "cases": rows,
        "methodology": "Provider-only synthetic evaluation; mocked tests are separate. Every case is a single logical provider call with bounded provider retries. Failed calls remain in completion reporting; no human or native-speaker validation is claimed.",
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = report_path.with_name(report_path.name + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(report_path)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path,
                        default=REPOSITORY_ROOT / "evaluation/activity_provider_dataset.json")
    parser.add_argument("--report", type=Path,
                        default=REPOSITORY_ROOT / "evaluation/activity_provider_diagnostic_report.json")
    parser.add_argument("--requests-per-minute", type=float, default=5.0)
    parser.add_argument("--max-cases", type=int, default=None)
    parser.add_argument("--provider", choices=("legacy", "flat"), default="legacy",
                        help="legacy union-schema path or flat model-facing schema path")
    parser.add_argument("--live", action="store_true",
                        help="explicitly allow paid live Gemini requests")
    parser.add_argument("--safe-report", action="store_true",
                        help="omit extracted response values from the report")
    args = parser.parse_args()
    if not args.live:
        parser.error("live requests are disabled by default; pass --live only when authorized")
    asyncio.run(run(args.dataset, args.report,
                    requests_per_minute=args.requests_per_minute,
                    max_cases=args.max_cases,
                    provider_path=args.provider,
                    safe_report=args.safe_report))


if __name__ == "__main__":
    main()
