"""Explicitly invoked, synthetic-only Gemini-to-authenticated-backend smoke test.

Normal pytest collects this file but skips the live test before fixtures start.
The script scripts/live_gemini_backend_smoke.py is the only supported opt-in.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import math
import time
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import create_engine, select, text

from app.main import app
from app.models import EventDraft
from app.schemas.extraction import ActivityBatch
from app.services.extraction import normalize_product_name, normalize_unit
from app.services.genai_runtime import genai_provider_pool
from app.services.orders import OrderService
from sakhi_genai.genai.activity_provider import FlatActivityExtractionProvider
from sakhi_genai.genai.config import Settings as GenAISettings
from sakhi_genai.genai.llm_client import LLMClient
from tests.test_auth_postgres import BASE, cfg, isolated_browser, login, phone, writers
from tests.test_ledger_postgres import post
from tests.live_gemini_runner import (
    AttemptBudget,
    AttemptRecorder,
    RequestPacer,
    checkpoint,
    ensure_new_report_path,
    parse_case_ids,
    permanent_stop_category,
)


_RUNNER_TOKEN = "sakhi-phase12d6-explicit-live-runner"
LIVE_DATASET_PATH = Path(__file__).resolve().parents[2] / "evaluation" / "dataset_phase12d6_live_smoke.json"
CASES: tuple[dict[str, Any], ...] = tuple(
    json.loads(LIVE_DATASET_PATH.read_text(encoding="utf-8"))["cases"]
)

@pytest.fixture
def live_preflight():
    if os.environ.get("SAKHI_LIVE_GEMINI_RUNNER") != _RUNNER_TOKEN:
        pytest.skip("Live Gemini requires the explicit smoke runner")
    genai_settings = GenAISettings.from_env(require_api_key=False)
    if not genai_settings.gemini_api_key:
        pytest.fail("Live smoke preflight failed: Gemini credentials are not configured")
    if genai_settings.gemini_model != "gemini-3.5-flash-lite":
        pytest.fail("Live smoke preflight failed: configured model is not gemini-3.5-flash-lite")

    from app.core.config import Settings as BackendSettings

    backend_settings = BackendSettings()
    if (
        backend_settings.db_host != "localhost"
        or backend_settings.db_port != 5433
        or backend_settings.db_name != "sakhi_db"
        or backend_settings.db_user != "sakhi_user"
        or backend_settings.test_db_name != "sakhi_test"
    ):
        pytest.fail("Live smoke preflight failed: backend database configuration is not the verified test target")

    engine = create_engine(
        backend_settings.database_url(testing=True),
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    try:
        with engine.connect() as connection:
            database, user, port = connection.execute(text(
                "select current_database(), current_user, inet_server_port()"
            )).one()
    finally:
        engine.dispose()
    if (database, user, port) != ("sakhi_test", "sakhi_user", 5433):
        pytest.fail("Live smoke preflight failed: connected database identity did not match the test target")
    return genai_settings


@pytest.fixture
def live_report_path(live_preflight):
    del live_preflight
    configured = os.environ.get("SAKHI_LIVE_GEMINI_REPORT_PATH")
    if not configured:
        pytest.fail("Live smoke report path must be supplied by the explicit runner command")
    return ensure_new_report_path(Path(configured))


@pytest.fixture
def live_authenticated_business(live_report_path, cfg, writers, monkeypatch):
    del live_report_path
    # Only this fixture, after live preflight, enables the real Gemini pool.
    # The mocked runner in this module still uses the offline defaults.
    monkeypatch.setattr("app.main.genai_provider_pool", genai_provider_pool)
    with isolated_browser(writers, cfg) as (client, delivery):
        provider = getattr(app.state, "genai_provider", None)
        if not getattr(app.state, "genai_initialized", False):
            pytest.fail("Live smoke preflight failed: app-scoped GenAI provider is unavailable")
        if not isinstance(provider, FlatActivityExtractionProvider):
            pytest.fail("Live smoke preflight failed: app-scoped provider is not the flat provider")
        if provider.llm_client.settings.gemini_model != "gemini-3.5-flash-lite":
            pytest.fail("Live smoke preflight failed: app-scoped provider model does not match configuration")
        if provider.timeout_seconds > 13 or provider.max_retries > 1:
            pytest.fail("Live smoke preflight failed: integrated timeout/retry limits changed")

        identity, _ = login(client, delivery, phone())
        headers = {"X-CSRF-Token": identity["csrf_token"]}
        if client.post(BASE + "/businesses", headers=headers,
                       json={"name": "Synthetic Live Smoke Shop"}).status_code != 201:
            pytest.fail("Synthetic business setup failed")
        product_response = client.post(
            BASE + "/products", headers=headers,
            json={"name": "Pickle", "unit": "jar"},
        )
        if product_response.status_code != 201:
            pytest.fail("Synthetic registered product setup failed")
        product_id = UUID(product_response.json()["id"])
        cash_response = client.put(
            BASE + "/businesses/me/opening-cash", headers=headers,
            json={"opening_cash": "0.00"},
        )
        if cash_response.status_code != 200:
            pytest.fail("Synthetic opening cash setup failed")

        with writers() as db:
            service = OrderService(db, UUID(identity["user_id"]))
            opening_stock = post(service, "opening_stock", quantity=100)
            yield client, headers, service, provider, product_id, opening_stock


@contextmanager
def _app_provider(provider):
    old_provider = getattr(app.state, "genai_provider", None)
    old_initialized = getattr(app.state, "genai_initialized", False)
    old_status = getattr(app.state, "genai_status", "not_started")
    app.state.genai_provider = provider
    app.state.genai_initialized = True
    app.state.genai_status = "initialized_not_wired"
    try:
        yield
    finally:
        app.state.genai_provider = old_provider
        app.state.genai_initialized = old_initialized
        app.state.genai_status = old_status


class _MockGeminiModels:
    def __init__(self, responses, events=None):
        self.responses = list(responses) if isinstance(responses, (list, tuple)) else [responses]
        self.calls: list[dict[str, Any]] = []
        self.events = events if events is not None else []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        self.events.append("sdk_attempt")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return SimpleNamespace(text=response)


class _RecordingPacer:
    def __init__(self, events):
        self.events = events
        self.wait_seconds: list[float] = []

    async def __call__(self):
        self.events.append("pacing")
        self.wait_seconds.append(0.0 if not self.wait_seconds else 12.0)


def _decimal_text(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return format(Decimal(str(value)), "f")
    except Exception:
        return str(value)


def _decimal_equal(actual: Any, expected: Any) -> bool:
    if actual is None or expected is None:
        return actual is expected
    try:
        return Decimal(str(actual)) == Decimal(str(expected))
    except Exception:
        return False


def _expected_field_matches(actual: list[dict[str, Any]], expected: list[dict[str, Any]]):
    matches: dict[str, bool] = {}
    for index, fields in enumerate(expected):
        for name, expected_value in fields.items():
            actual_value = actual[index].get(name) if index < len(actual) else None
            if name in {"quantity", "unit_price", "stated_total", "paid", "outstanding"}:
                try:
                    equal = (
                        actual_value is not None and expected_value is not None
                        and Decimal(str(actual_value)) == Decimal(str(expected_value))
                    )
                except Exception:
                    equal = False
            elif name == "product_name" and isinstance(actual_value, str):
                equal = normalize_product_name(actual_value) == normalize_product_name(expected_value)
            elif name == "unit" and isinstance(actual_value, str):
                equal = normalize_unit(actual_value) == normalize_unit(expected_value)
            else:
                equal = actual_value == expected_value
            matches[f"activity_{index}.{name}"] = equal
    return matches


def _stored_batch(session_factory, utterance_id: UUID) -> ActivityBatch | None:
    with session_factory() as db:
        rows = db.scalars(select(EventDraft).filter_by(utterance_id=utterance_id)).all()
        rows.sort(key=lambda row: row.provenance.get("batch_position", -1))
        raw = rows[0].provenance.get("activity_batch") if rows else None
        return ActivityBatch.model_validate(raw) if raw else None


def _intent_and_fields(batch: ActivityBatch | None, body: dict[str, Any], source: str):
    if batch is not None:
        activities = batch.activities
        return [item.intent for item in activities], [
            {
                "intent": item.intent,
                "product_name": getattr(item, "product_name", None),
                "unit": getattr(item, "unit", None),
                "quantity": _decimal_text(getattr(item, "quantity", None)),
                "unit_price": _decimal_text(getattr(item, "unit_price", None)),
                "stated_total": _decimal_text(getattr(item, "stated_total", None)),
                "payment": getattr(item, "payment", None),
                "paid": _decimal_text(getattr(item, "paid", None)),
                "outstanding": _decimal_text(getattr(item, "outstanding", None)),
                "evidence_valid": bool(item.evidence and item.evidence in source),
            }
            for item in activities
        ]
    proposals = body.get("proposals", [])
    intents = [item.get("intent") for item in proposals]
    actual = [{**item, "evidence_valid": bool(
        item.get("evidence") and item["evidence"] in source
    )} for item in proposals]
    return intents, actual


def _summary_values(summary):
    return {
        "inventory": _decimal_text(summary.recorded_inventory.value),
        "cash": _decimal_text(summary.available_cash.value),
        "net_cash_movement": _decimal_text(summary.net_cash_movement.value),
    }


def _safe_http_failure(status: int, body: dict[str, Any]) -> str:
    return str(body.get("error", {}).get("code") or f"backend_http_{status}")


def _calculation_outcomes(case, response_status, actual_intents, backend_amounts,
                         clarification_actual) -> list[dict[str, Any]]:
    expected = case["expected"]
    outcomes: list[dict[str, Any]] = []
    for index, expected_amount in enumerate(expected["backend_amounts"]):
        intent = expected["intents"][index] if index < len(expected["intents"]) else None
        actual_amount = backend_amounts[index] if index < len(backend_amounts) else None
        row: dict[str, Any] = {"activity_index": index}
        if expected_amount is not None:
            if response_status != 200:
                status = "unavailable"
            elif _decimal_equal(actual_amount, expected_amount):
                status = "verified"
            else:
                status = "incorrect"
            row.update(status=status, expected_amount=expected_amount,
                       actual_amount=actual_amount)
        elif intent == "sale" and expected["clarification_required"] is True:
            if response_status != 200:
                status = "unavailable"
            elif (
                index < len(actual_intents)
                and actual_intents[index] == "sale"
                and actual_amount is None
                and clarification_actual is True
            ):
                status = "withheld_correctly"
            else:
                status = "failed"
            row.update(status=status, expected_amount=None, actual_amount=actual_amount)
        else:
            row.update(status="not_applicable", expected_amount=None,
                       actual_amount=actual_amount)
        outcomes.append(row)
    return outcomes


def _mismatch_reasons(*, response_status: int, failure_reason: str | None,
                      intent_correct: bool, financial_correctness: dict[str, bool],
                      entity_correctness: dict[str, bool], clarification_correct: bool | None,
                      evidence_valid: bool | None, calculation_outcomes: list[dict[str, Any]],
                      no_effect_before_confirmation: bool,
                      confirmation_result: dict[str, Any] | None,
                      expected_confirmation: bool) -> list[str]:
    reasons: list[str] = []
    if response_status not in {200, 422}:
        reasons.append(f"backend_response:{failure_reason or response_status}")
    if not intent_correct:
        if intent_correct is False:
            reasons.append("intent_mismatch")
        else:
            reasons.append("intent_unavailable")
    for key, correct in financial_correctness.items():
        if correct is False:
            reasons.append(f"financial_field_mismatch:{key}")
    for key, correct in entity_correctness.items():
        if correct is False:
            reasons.append(f"entity_field_mismatch:{key}")
    if clarification_correct is False:
        reasons.append("clarification_mismatch")
    if evidence_valid is False:
        reasons.append("evidence_not_grounded")
    if not no_effect_before_confirmation:
        reasons.append("ledger_effect_before_confirmation")
    for row in calculation_outcomes:
        if row["status"] in {"incorrect", "failed", "unavailable"}:
            reasons.append(f"backend_calculation_{row['status']}:activity_{row['activity_index']}")
    if expected_confirmation and not (
        confirmation_result
        and confirmation_result.get("event_id_replayed") is True
        and confirmation_result.get("sale_event_count") == 1
    ):
        reasons.append("reviewed_confirmation_workflow_incomplete")
    return reasons


def _metric_summary(cases: list[dict[str, Any]]) -> dict[str, Any]:
    supported = [case for case in cases if case.get("expected_intents") != ["unsupported"]]
    evaluated_intents = [case["intent_correct"] for case in supported
                         if isinstance(case.get("intent_correct"), bool)]
    intent_correct = sum(value is True for value in evaluated_intents)
    all_financial_fields = [
        value for case in supported
        for value in case.get("financial_field_correctness", {}).values()
    ]
    evaluated_financial_fields = [value for value in all_financial_fields
                                  if isinstance(value, bool)]
    correct_field_count = sum(
        value is True for value in evaluated_financial_fields
    )
    unsupported = [case for case in cases if case.get("expected_intents") == ["unsupported"]]
    safely_rejected = sum(case.get("safe_rejection") is True for case in unsupported)
    workflow_success = sum(case.get("backend_workflow_success") is True for case in cases)
    product_checks = [
        value
        for case in cases
        for key, value in case.get("entity_field_correctness", {}).items()
        if key.rsplit(".", 1)[-1] == "product_name" and isinstance(value, bool)
    ]
    unit_checks = [
        value
        for case in cases
        for key, value in case.get("entity_field_correctness", {}).items()
        if key.rsplit(".", 1)[-1] == "unit" and isinstance(value, bool)
    ]
    resolution_checks = [
        case.get("product_resolution_correct")
        for case in cases if isinstance(case.get("product_resolution_correct"), bool)
    ]
    clarification_cases = [
        case for case in cases if case.get("clarification_correctness") is not None
    ]
    evidence_cases = [case for case in cases if case.get("evidence_valid") is not None]
    calculation_rows = [
        row for case in supported for row in case.get("backend_calculation_outcomes", [])
    ]
    applicable_calculations = [
        row for row in calculation_rows if row["status"] != "not_applicable"
    ]
    correct_calculations = sum(
        row["status"] in {"verified", "withheld_correctly"}
        for row in applicable_calculations
    )
    latencies = sorted(
        latency for case in cases for latency in case.get("api_latency_ms", [])
    )
    endpoint_latencies = sorted(
        latency for case in cases for latency in case.get("endpoint_latency_ms", [])
    )
    end_to_end = sorted(
        case["end_to_end_latency_ms"] for case in cases
        if isinstance(case.get("end_to_end_latency_ms"), (int, float))
    )

    def percentile(values: list[float], fraction: float) -> float | None:
        if not values:
            return None
        return values[max(0, math.ceil(fraction * len(values)) - 1)]

    return {
        "supported_cases_run": len(supported),
        "supported_intent_accuracy": intent_correct / len(evaluated_intents)
        if evaluated_intents else None,
        "supported_intents_evaluated": len(evaluated_intents),
        "supported_intents_unavailable": len(supported) - len(evaluated_intents),
        "successful_supported_extractions": sum(
            case.get("extraction_success") is True for case in supported
        ),
        "supported_extraction_completion_rate": sum(
            case.get("extraction_success") is True for case in supported
        ) / len(supported) if supported else None,
        "financial_fields_expected": len(all_financial_fields),
        "financial_fields_evaluated": len(evaluated_financial_fields),
        "financial_fields_unavailable": len(all_financial_fields) - len(evaluated_financial_fields),
        "financial_field_accuracy": correct_field_count / len(evaluated_financial_fields)
        if evaluated_financial_fields else None,
        "calculation_outcome_counts": {
            status: sum(row["status"] == status for row in calculation_rows)
            for status in ("verified", "withheld_correctly", "incorrect", "failed",
                           "unavailable", "not_applicable")
        },
        "applicable_calculation_correctness": correct_calculations / len(applicable_calculations)
        if applicable_calculations else None,
        "product_mention_accuracy": sum(product_checks) / len(product_checks)
        if product_checks else None,
        "unit_mention_accuracy": sum(unit_checks) / len(unit_checks) if unit_checks else None,
        "registered_product_resolution_accuracy": sum(resolution_checks) / len(resolution_checks)
        if resolution_checks else None,
        "registered_product_resolution_cases": len(resolution_checks),
        "registered_product_resolution_unavailable": sum(
            case.get("product_resolution_status") == "unavailable" for case in cases
        ),
        "clarification_accuracy": sum(
            case.get("clarification_correctness") is True for case in clarification_cases
        ) / len(clarification_cases) if clarification_cases else None,
        "evidence_validity_rate": sum(
            case.get("evidence_valid") is True for case in evidence_cases
        ) / len(evidence_cases) if evidence_cases else None,
        "unsupported_cases_run": len(unsupported),
        "safe_unsupported_rejections": safely_rejected,
        "backend_workflow_successes": workflow_success,
        "endpoint_attempts": sum(case.get("endpoint_attempts", 0) for case in cases),
        "api_attempts": sum(case.get("provider_attempts", 0) for case in cases),
        "retries": sum(max(0, case.get("provider_attempts", 0) - 1) for case in cases),
        "pacing_wait_ms_total": sum(case.get("pacing_wait_ms", 0) for case in cases),
        "pacing_wait_ms_mean_per_case": sum(case.get("pacing_wait_ms", 0) for case in cases)
        / len(cases) if cases else None,
        "api_latency_ms_mean": sum(latencies) / len(latencies) if latencies else None,
        "api_latency_ms_median": percentile(latencies, 0.5),
        "api_latency_ms_p95": percentile(latencies, 0.95),
        "endpoint_latency_ms_mean": sum(endpoint_latencies) / len(endpoint_latencies)
        if endpoint_latencies else None,
        "endpoint_latency_ms_median": percentile(endpoint_latencies, 0.5),
        "endpoint_latency_ms_p95": percentile(endpoint_latencies, 0.95),
        "end_to_end_ms_mean": sum(end_to_end) / len(end_to_end) if end_to_end else None,
        "end_to_end_ms_median": percentile(end_to_end, 0.5),
        "end_to_end_ms_p95": percentile(end_to_end, 0.95),
    }


def test_calculation_metrics_distinguish_verified_withheld_unavailable_and_na():
    unknown_payment = {
        "expected": {
            "intents": ["sale"], "backend_amounts": [None],
            "clarification_required": True,
        },
    }
    assert _calculation_outcomes(
        unknown_payment, 504, [], [], None,
    )[0]["status"] == "unavailable"
    assert _calculation_outcomes(
        unknown_payment, 200, ["sale"], [None], True,
    )[0]["status"] == "withheld_correctly"

    multiple = {
        "expected": {
            "intents": ["production", "expense"],
            "backend_amounts": [None, "200.00"],
            "clarification_required": True,
        },
    }
    outcomes = _calculation_outcomes(
        multiple, 200, ["production", "expense"], [None, "200.00"], True,
    )
    assert [row["status"] for row in outcomes] == ["not_applicable", "verified"]
    metrics = _metric_summary([{
        "expected_intents": ["sale"],
        "backend_calculation_outcomes": _calculation_outcomes(
            unknown_payment, 504, [], [], None,
        ),
    }])
    assert metrics["calculation_outcome_counts"]["unavailable"] == 1
    assert metrics["calculation_outcome_counts"]["withheld_correctly"] == 0
    reasons = _mismatch_reasons(
        response_status=200, failure_reason=None, intent_correct=True,
        financial_correctness={}, entity_correctness={},
        clarification_correct=False, evidence_valid=True,
        calculation_outcomes=[], no_effect_before_confirmation=True,
        confirmation_result=None, expected_confirmation=False,
    )
    assert reasons == ["clarification_mismatch"]


def _run_controlled_authenticated_smoke(
    live_authenticated_business, live_report_path, session_factory, *, max_cases=None, rpm=None,
    request_pacer=None, case_ids=None,
):
    client, headers, service, provider, product_id, opening_stock = live_authenticated_business
    max_cases = max_cases if max_cases is not None else int(
        os.environ.get("SAKHI_LIVE_GEMINI_MAX_CASES", "8")
    )
    rpm = rpm if rpm is not None else int(os.environ.get("SAKHI_LIVE_GEMINI_RPM", "5"))
    if not 1 <= max_cases <= 8 or not 1 <= rpm <= 5:
        pytest.fail("Live smoke limits must be at most eight cases and five requests per minute")

    if case_ids is None:
        case_ids = parse_case_ids(
            os.environ.get("SAKHI_LIVE_GEMINI_CASE_IDS"),
            [case["id"] for case in CASES], max_cases,
        )
    else:
        case_ids = parse_case_ids(
            ",".join(case_ids), [case["id"] for case in CASES], max_cases,
        )
    by_id = {case["id"]: case for case in CASES}
    selected_cases = tuple(by_id[case_id] for case_id in case_ids) if case_ids else CASES[:max_cases]

    budget = AttemptBudget(16)
    recorder = AttemptRecorder(budget)
    pacer = request_pacer or RequestPacer(rpm)
    old_pacer, old_retries = provider.request_pacer, provider.max_retries
    models = provider.async_client.models
    original_generate_content = models.generate_content

    async def monitored_generate_content(**kwargs):
        return await recorder.call(original_generate_content, **kwargs)

    models.generate_content = monitored_generate_content
    # Rate-limit waits must finish before the authenticated HTTP request starts;
    # otherwise the backend's independent 15-second deadline includes them.
    # Keep the single retry in this runner and execute each provider invocation
    # in its own endpoint request, paced outside the route. Production provider
    # retry/deadline settings are restored in finally below.
    provider.request_pacer = None
    provider.max_retries = 0

    report: dict[str, Any] = {
        "report_type": "synthetic_controlled_live_gemini_backend_smoke",
        "status": "running",
        "started_at": datetime.now(UTC).isoformat(),
        "provider": "FlatActivityExtractionProvider",
        "model": provider.llm_client.settings.gemini_model,
        "database_target": {
            "host": "localhost", "port": 5433,
            "database": "sakhi_test", "user": "sakhi_user",
            "isolation": "guarded random schema in sakhi_test",
        },
        "limits": {
            "max_logical_requests": max_cases,
            "max_provider_attempts": budget.maximum,
            "requests_per_minute": rpm,
            "provider_timeout_seconds": provider.timeout_seconds,
            "provider_internal_retry_limit": 0,
            "runner_retry_limit_per_case": old_retries,
            "execution": "sequential",
        },
        "selected_case_ids": [case["id"] for case in selected_cases],
        "attempt_budget_used": 0,
        "case_count": 0,
        "cases": [],
        "metrics": {},
        "stopped_reason": None,
    }
    checkpoint(live_report_path, report)
    initial_events = [item.id for item in service.events()]
    assert initial_events == [opening_stock.id]
    assert service.summary().recorded_inventory.value == 100

    permanent_failure = False
    try:
        for case_index, case in enumerate(selected_cases, start=1):
            if budget.used >= budget.maximum:
                report["stopped_reason"] = "provider_attempt_budget_exhausted"
                break
            allowed_retries = budget.retries_for_next_case(old_retries)
            assert allowed_retries is not None
            provider.max_retries = 0
            attempt_start = len(recorder.case_attempts)
            case_started = time.perf_counter()
            baseline_events = [item.id for item in service.events()]
            baseline_summary = _summary_values(service.summary())
            pacing_wait_start = len(pacer.wait_seconds)
            endpoint_latencies: list[float] = []
            outcome: dict[str, Any] = {
                "case_number": case_index,
                "case_id": case["id"],
                "language": case["language"],
                "provider_language": case["provider_language"],
                "expected_intents": case["expected"]["intents"],
                "expected_fields": case["expected"]["fields"],
                "status": "running",
                "backend_response_status": None,
            }
            report["cases"].append(outcome)
            report["case_count"] = len(report["cases"])
            checkpoint(live_report_path, report)
            print(f"[live-gemini] case {case_index}/{max_cases} {case['id']} stage=submit", flush=True)
            failure_stage = "submit"

            try:
                saved = client.post(
                    BASE + "/utterances", headers=headers,
                    json={"original_text": case["text"], "language": case["provider_language"]},
                )
                if saved.status_code != 201:
                    outcome.update(status="intake_failed", failure_reason=_safe_http_failure(
                        saved.status_code, saved.json() if saved.headers.get("content-type", "").startswith("application/json") else {}
                    ))
                else:
                    utterance_id = UUID(saved.json()["id"])
                    response = None
                    endpoint_retry_limit = allowed_retries
                    for endpoint_attempt in range(endpoint_retry_limit + 1):
                        if budget.used >= budget.maximum:
                            report["stopped_reason"] = "provider_attempt_budget_exhausted"
                            break
                        print(
                            f"[live-gemini] case {case_index}/{max_cases} {case['id']} "
                            f"stage=understand attempt={endpoint_attempt + 1}", flush=True,
                        )
                        failure_stage = "benchmark_pacing"
                        asyncio.run(pacer())
                        failure_stage = "understand"
                        api_started = time.perf_counter()
                        response = client.post(
                            f"{BASE}/utterances/{utterance_id}/understand",
                            headers=headers,
                            json={},
                        )
                        endpoint_latencies.append((time.perf_counter() - api_started) * 1000)
                        outcome["backend_response_status"] = response.status_code
                        body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
                        last_attempt_rows = recorder.case_attempts[attempt_start:]
                        last_categories = [row.get("category") for row in last_attempt_rows]
                        permanent_categories = [
                            category for category in last_categories
                            if permanent_stop_category(category)
                        ]
                        if permanent_categories:
                            report["stopped_reason"] = f"permanent_provider_{permanent_categories[-1]}"
                            permanent_failure = True
                            break
                        retryable_response = response.status_code in {429, 502, 503, 504}
                        if not retryable_response or endpoint_attempt >= endpoint_retry_limit:
                            break
                        outcome.update({
                            "status": "retry_scheduled",
                            "endpoint_attempts": endpoint_attempt + 1,
                            "provider_attempts": len(recorder.case_attempts) - attempt_start,
                        })
                        report["attempt_budget_used"] = budget.used
                        checkpoint(live_report_path, report)
                    if response is None:
                        raise RuntimeError("understand endpoint was not attempted")
                    endpoint_ms = sum(endpoint_latencies)
                    outcome["backend_response_status"] = response.status_code
                    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
                    failure_stage = "database_inspection"
                    batch = _stored_batch(session_factory, utterance_id)
                    events_after_understand = [item.id for item in service.events()]
                    summary_after_understand = _summary_values(service.summary())
                    failure_stage = "result_scoring"
                    actual_intents, actual_activities = _intent_and_fields(
                        batch, body, case["text"]
                    )
                    expected_intents = case["expected"]["intents"]
                    is_unsupported = expected_intents == ["unsupported"]
                    safe_rejection = bool(
                        is_unsupported and response.status_code == 422
                        and body.get("error", {}).get("code") == "unsupported_utterance"
                    )
                    if is_unsupported:
                        intent_correct = safe_rejection
                    elif response.status_code == 200:
                        intent_correct = actual_intents == expected_intents
                    else:
                        intent_correct = None
                    if is_unsupported:
                        field_correctness = {}
                    elif response.status_code == 200:
                        field_correctness = _expected_field_matches(
                            actual_activities, case["expected"]["fields"]
                        )
                    else:
                        field_correctness = {
                            key: None for key in _expected_field_matches(
                                [], case["expected"]["fields"],
                            )
                        }
                    financial_names = {
                        "quantity", "unit_price", "stated_total", "payment", "paid", "outstanding",
                    }
                    financial_correctness = {
                        key: value for key, value in field_correctness.items()
                        if key.rsplit(".", 1)[-1] in financial_names
                    }
                    clarification_actual = None
                    if response.status_code == 200:
                        clarification_actual = (
                            body.get("status") == "clarification_required"
                            or bool(body.get("clarifications"))
                        )
                    clarification_correct = (
                        None if case["expected"]["clarification_required"] is None else
                        None if clarification_actual is None else
                        clarification_actual == case["expected"]["clarification_required"]
                    )
                    evidence_valid = (
                        all(item.get("evidence_valid") for item in actual_activities)
                        if actual_activities else False
                    ) if response.status_code == 200 else None

                    backend_amounts = [
                        _decimal_text(item.get("fields", {}).get("amount"))
                        for item in body.get("drafts", [])
                    ] if response.status_code == 200 else []
                    calculation_outcomes = _calculation_outcomes(
                        case, response.status_code, actual_intents, backend_amounts,
                        clarification_actual,
                    )

                    product_unit_resolution: dict[str, Any] = {"status": "not_applicable"}
                    product_resolution_correct: bool | None = None
                    product_resolution_status = "not_applicable"
                    if case["expected"]["requires_product"] and response.status_code != 200:
                        product_unit_resolution = {"status": "unavailable"}
                        product_resolution_status = "unavailable"
                    elif case["expected"]["requires_product"] and batch is not None:
                        product_activities = [
                            item for item in batch.activities
                            if getattr(item, "product_name", None) is not None
                        ]
                        resolved_draft_ids = {
                            item.get("fields", {}).get("product_id")
                            for item in body.get("drafts", [])
                        }
                        raw_names_match = all(
                            normalize_product_name(item.product_name) == "pickle"
                            for item in product_activities
                        ) and bool(product_activities)
                        raw_units_match = all(
                            item.unit is None or normalize_unit(item.unit) == "jar"
                            for item in product_activities
                        ) and bool(product_activities)
                        backend_ids_match = bool(product_activities) and all(
                            str(product_id) in resolved_draft_ids
                            for _ in product_activities
                        )
                        expected_resolution = case["expected"].get(
                            "product_resolution_expected", "resolved",
                        )
                        if expected_resolution == "clarification_alias":
                            product_resolution_correct = (
                                not backend_ids_match and clarification_actual is True
                            )
                        else:
                            product_resolution_correct = backend_ids_match
                        product_resolution_status = (
                            "correct" if product_resolution_correct else "incorrect"
                        )
                        product_unit_resolution = {
                            "product_name_match": raw_names_match,
                            "registered_unit_match": raw_units_match,
                            "backend_product_id_resolved": backend_ids_match,
                            "expected_resolution": expected_resolution,
                        }
                    elif case["expected"]["requires_product"]:
                        product_resolution_status = "incorrect"
                        product_resolution_correct = False
                        product_unit_resolution = {"status": "incorrect"}

                    unchanged_before_confirmation = (
                        events_after_understand == baseline_events
                        and summary_after_understand == baseline_summary
                    )
                    if not unchanged_before_confirmation:
                        raise AssertionError("Unexpected ledger effect before founder confirmation")

                    confirmation_result: dict[str, Any] | None = None
                    summary_after_confirmation: dict[str, Any] | None = None
                    event_count_after_confirmation: int | None = None
                    if case["expected"]["confirm_after_review"] and response.status_code == 200:
                        drafts = body.get("drafts", [])
                        if drafts:
                            failure_stage = "draft_review"
                            draft_id = UUID(drafts[0]["id"])
                            review_response = client.get(f"{BASE}/drafts/{draft_id}", headers=headers)
                            failure_stage = "review_snapshot_read"
                            reviewed_fields = review_response.json().get("fields", {}) if review_response.status_code == 200 else {}
                            failure_stage = "review_snapshot_validation"
                            exact_review_ok = (
                                review_response.status_code == 200
                                and review_response.json().get("status") == "pending"
                                and reviewed_fields.get("event_type") == "cash_sale"
                                and reviewed_fields.get("product_id") == str(product_id)
                                and _decimal_text(reviewed_fields.get("quantity")) == "12"
                                and _decimal_text(reviewed_fields.get("amount")) == "1560.00"
                                and actual_intents == ["sale"]
                                and all(field_correctness.values())
                                and evidence_valid is True
                            )
                            if exact_review_ok:
                                failure_stage = "confirmation"
                                confirm_response = client.post(
                                    f"{BASE}/drafts/{draft_id}/confirm",
                                    headers=headers,
                                    json={
                                        "idempotency_key": "phase12d6-live-cash-sale-confirm",
                                        "fields": reviewed_fields,
                                    },
                                )
                                confirmation_result = {
                                    "review_snapshot_matched": True,
                                    "status": confirm_response.status_code,
                                }
                                if confirm_response.status_code == 201:
                                    failure_stage = "post_confirmation_database_verification"
                                    event_id = confirm_response.json().get("id")
                                    duplicate = client.post(
                                        f"{BASE}/drafts/{draft_id}/confirm",
                                        headers=headers,
                                        json={
                                            "idempotency_key": "phase12d6-live-cash-sale-confirm",
                                            "fields": reviewed_fields,
                                        },
                                    )
                                    final_summary = service.summary()
                                    final_events = service.events()
                                    summary_after_confirmation = _summary_values(final_summary)
                                    event_count_after_confirmation = len(final_events)
                                    sale_events = [event for event in final_events
                                                   if event.event_type == "cash_sale"]
                                    confirmation_result.update({
                                        "event_id_replayed": duplicate.status_code == 201
                                        and duplicate.json().get("id") == event_id,
                                        "cash_after": _decimal_text(final_summary.available_cash.value),
                                        "inventory_after": _decimal_text(final_summary.recorded_inventory.value),
                                        "sale_event_count": len(sale_events),
                                        "sale_amount": _decimal_text(sale_events[0].amount)
                                        if sale_events else None,
                                        "sale_quantity": _decimal_text(sale_events[0].quantity)
                                        if sale_events else None,
                                    })
                                    if not (
                                        duplicate.status_code == 201
                                        and duplicate.json().get("id") == event_id
                                        and len(sale_events) == 1
                        and _decimal_equal(final_summary.available_cash.value, "1560.00")
                        and _decimal_equal(final_summary.recorded_inventory.value, "88")
                        and _decimal_equal(sale_events[0].amount, "1560.00")
                        and _decimal_equal(sale_events[0].quantity, "12")
                                    ):
                                        raise AssertionError("Confirmed sale effects or idempotency did not match")
                                    stored_replay = client.post(
                                        f"{BASE}/utterances/{utterance_id}/understand",
                                        headers=headers, json={},
                                    )
                                    confirmation_result["stored_result_replay_status"] = stored_replay.status_code
                                    confirmation_result["stored_result_replay_draft_status"] = (
                                        stored_replay.json().get("drafts", [{}])[0].get("status")
                                        if stored_replay.status_code == 200 else None
                                    )
                                    confirmation_result["stored_result_replay_skipped_model"] = (
                                        budget.used == len(recorder.case_attempts)
                                    )
                                else:
                                    confirmation_result["failure_reason"] = _safe_http_failure(
                                        confirm_response.status_code,
                                        confirm_response.json() if confirm_response.headers.get("content-type", "").startswith("application/json") else {},
                                    )
                            else:
                                confirmation_result = {
                                    "review_snapshot_matched": False,
                                    "confirmation_skipped": "extracted fields did not match the reviewed acceptance label",
                                }

                    if is_unsupported:
                        workflow_success = safe_rejection
                    elif case["expected"]["confirm_after_review"]:
                        workflow_success = bool(
                            confirmation_result
                            and confirmation_result.get("event_id_replayed") is True
                            and confirmation_result.get("sale_event_count") == 1
                        )
                    else:
                        workflow_success = bool(
                            response.status_code == 200
                            and unchanged_before_confirmation
                            and clarification_correct is not False
                        )

                    final_failure_reason = (
                        _safe_http_failure(response.status_code, body)
                        if response.status_code not in {200, 422} else None
                    )
                    mismatch_reasons = _mismatch_reasons(
                        response_status=response.status_code,
                        failure_reason=final_failure_reason,
                        intent_correct=intent_correct,
                        financial_correctness=financial_correctness,
                        entity_correctness={
                            key: value for key, value in field_correctness.items()
                            if key.rsplit(".", 1)[-1] in {"product_name", "unit"}
                        },
                        clarification_correct=clarification_correct,
                        evidence_valid=evidence_valid,
                        calculation_outcomes=calculation_outcomes,
                        no_effect_before_confirmation=unchanged_before_confirmation,
                        confirmation_result=confirmation_result,
                        expected_confirmation=case["expected"]["confirm_after_review"],
                    )
                    if product_resolution_correct is False:
                        mismatch_reasons.append("registered_product_resolution_mismatch")
                    if not workflow_success and not mismatch_reasons:
                        mismatch_reasons.append("backend_workflow_incomplete")

                    attempt_rows = recorder.case_attempts[attempt_start:]
                    provider_failures = [
                        {key: value for key, value in item.items() if key != "latency_ms"}
                        for item in attempt_rows if item.get("category") is not None
                    ]
                    outcome.update({
                        "status": "response_received" if response.status_code in {200, 422} else "backend_error",
                        "actual_intents": actual_intents,
                        "actual_language": body.get("language") if response.status_code == 200 else None,
                        "expected_fields": case["expected"]["fields"],
                        "actual_fields": actual_activities,
                        "intent_correct": intent_correct,
                        "extraction_success": response.status_code == 200 and not is_unsupported,
                        "safe_rejection": safe_rejection,
                        "product_unit_resolution": product_unit_resolution,
                        "product_resolution_status": product_resolution_status,
                        "product_resolution_correct": product_resolution_correct,
                        "financial_field_correctness": financial_correctness,
                        "entity_field_correctness": {
                            key: value for key, value in field_correctness.items()
                            if key.rsplit(".", 1)[-1] in {"product_name", "unit"}
                        },
                        "backend_calculation_outcomes": calculation_outcomes,
                        "clarification_correctness": clarification_correct,
                        "evidence_valid": evidence_valid,
                        "backend_workflow_success": workflow_success,
                        "api_latency_ms": [item["latency_ms"] for item in attempt_rows],
                        "endpoint_attempts": len(endpoint_latencies),
                        "endpoint_latency_ms": [round(value, 2) for value in endpoint_latencies],
                        "understand_endpoint_latency_ms": round(endpoint_ms, 2),
                        "pacing_wait_ms": round(
                            sum(pacer.wait_seconds[pacing_wait_start:]) * 1000, 2,
                        ),
                        "end_to_end_latency_ms": round((time.perf_counter() - case_started) * 1000, 2),
                        "provider_attempts": len(attempt_rows),
                        "provider_failures": provider_failures,
                        "database_effects": {
                            "event_count_before": len(baseline_events),
                            "event_count_after_understand": len(events_after_understand),
                            "no_effect_before_confirmation": unchanged_before_confirmation,
                            "summary_before": baseline_summary,
                            "summary_after_understand": summary_after_understand,
                            "event_count_after_confirmation": event_count_after_confirmation,
                            "summary_after_confirmation": summary_after_confirmation,
                            "confirmation": confirmation_result,
                        },
                        "failure_reason": final_failure_reason,
                        "mismatch_reasons": mismatch_reasons,
                    })

                    for item in provider_failures:
                        if permanent_stop_category(item.get("category")):
                            report["stopped_reason"] = f"permanent_provider_{item['category']}"
                            permanent_failure = True
                            break
                    print(
                        f"[live-gemini] case {case_index}/{max_cases} {case['id']} "
                        f"stage=complete elapsed_ms={outcome['end_to_end_latency_ms']:.0f} "
                        f"attempts={outcome['provider_attempts']} status={outcome['backend_response_status']}",
                        flush=True,
                    )
            except Exception as exc:
                failure_details = {
                    "status": "runner_or_backend_failure",
                    "failure_reason": type(exc).__name__,
                    "failure_stage": failure_stage,
                }
                # Dict-key names are useful for runner diagnosis and do not
                # include provider output or user text. Keep this tightly
                # bounded to simple identifier-like keys.
                if isinstance(exc, KeyError) and exc.args and isinstance(exc.args[0], str):
                    key = exc.args[0]
                    if len(key) <= 64 and key.replace("_", "").replace("-", "").replace(".", "").isalnum():
                        failure_details["failure_key"] = key
                failure_details["mismatch_reasons"] = [
                    f"runner_failure:{type(exc).__name__}"
                ]
                outcome.update(failure_details)
                if isinstance(exc, (AssertionError,)):
                    report["stopped_reason"] = "safety_assertion_failed"
                    permanent_failure = True
            finally:
                attempt_rows = recorder.case_attempts[attempt_start:]
                outcome.setdefault("provider_attempts", len(attempt_rows))
                outcome.setdefault("api_latency_ms", [item["latency_ms"] for item in attempt_rows])
                outcome.setdefault("endpoint_attempts", len(endpoint_latencies))
                outcome.setdefault("endpoint_latency_ms", [round(value, 2) for value in endpoint_latencies])
                outcome.setdefault("pacing_wait_ms", round(
                    sum(pacer.wait_seconds[pacing_wait_start:]) * 1000, 2,
                ))
                outcome.setdefault("end_to_end_latency_ms", round((time.perf_counter() - case_started) * 1000, 2))
                report["attempt_budget_used"] = budget.used
                report["metrics"] = _metric_summary(report["cases"])
                checkpoint(live_report_path, report)

            if permanent_failure:
                break

        report["status"] = "completed" if report["stopped_reason"] is None else "stopped"
        report["finished_at"] = datetime.now(UTC).isoformat()
        report["metrics"] = _metric_summary(report["cases"])
        checkpoint(live_report_path, report)
        assert not permanent_failure, "Live smoke stopped after a permanent provider or safety failure; inspect checkpoint report"
    finally:
        provider.request_pacer = old_pacer
        provider.max_retries = old_retries
        models.generate_content = original_generate_content


@pytest.mark.skipif(
    os.environ.get("SAKHI_LIVE_GEMINI_RUNNER") != _RUNNER_TOKEN,
    reason="Live Gemini tests require scripts/live_gemini_backend_smoke.py --live",
)
def test_controlled_authenticated_live_smoke(
    live_authenticated_business, live_report_path, writers,
):
    _run_controlled_authenticated_smoke(
        live_authenticated_business, live_report_path, writers,
    )


def test_mocked_live_runner_uses_injected_session_factory_end_to_end(
    cfg, writers, tmp_path,
):
    """Exercise the exact runner path without a Gemini request.

    The ``writers`` argument is the fixture-provided session factory. Passing
    it into the runner catches accidental use of the imported fixture symbol.
    """
    with isolated_browser(writers, cfg) as (client, delivery):
        identity, _ = login(client, delivery, phone())
        headers = {"X-CSRF-Token": identity["csrf_token"]}
        assert client.post(
            BASE + "/businesses", headers=headers,
            json={"name": "Synthetic Mocked Runner Shop"},
        ).status_code == 201
        product_response = client.post(
            BASE + "/products", headers=headers,
            json={"name": "Pickle", "unit": "jar"},
        )
        assert product_response.status_code == 201
        product_id = UUID(product_response.json()["id"])
        assert client.put(
            BASE + "/businesses/me/opening-cash", headers=headers,
            json={"opening_cash": "0.00"},
        ).status_code == 200

        with writers() as db:
            service = OrderService(db, UUID(identity["user_id"]))
            opening_stock = post(service, "opening_stock", quantity=100)
            source = CASES[0]["text"]
            activity = {
                "intent": "sale", "product_name": "Pickle", "unit": "jars",
                "quantity": "12", "unit_price": "130", "stated_total": None,
                "payment": "cash", "paid": None, "outstanding": None,
                "date_reference": "today", "apparently_current": None,
                "reference": None, "unresolved": None, "evidence": source,
            }
            multiple_source = CASES[5]["text"]
            multiple_activities = [
                {
                    "intent": "production", "product_name": "Pickle", "unit": "jars",
                    "quantity": "10", "unit_price": None, "stated_total": None,
                    "payment": None, "paid": None, "outstanding": None,
                    "date_reference": "today", "apparently_current": None,
                    "reference": None, "unresolved": None,
                    "evidence": "I made 10 Pickle jars today",
                },
                {
                    "intent": "expense", "product_name": None, "unit": None,
                    "quantity": None, "unit_price": None, "stated_total": "200",
                    "payment": None, "paid": None, "outstanding": None,
                    "date_reference": None, "apparently_current": None,
                    "reference": None, "unresolved": None,
                    "evidence": "spent 200 rupees",
                },
            ]
            events = []
            models = _MockGeminiModels([
                httpx.ConnectError("synthetic transient failure"),
                json.dumps({
                    "disposition": "activity_batch", "language": "en-IN",
                    "activities": [activity],
                }, ensure_ascii=False),
                json.dumps({
                    "disposition": "activity_batch", "language": "en-IN",
                    "activities": multiple_activities,
                }, ensure_ascii=False),
            ], events)
            sdk = SimpleNamespace(models=models)
            llm_client = LLMClient(
                GenAISettings("mock-key"), client=SimpleNamespace(aio=sdk),
            )
            provider = FlatActivityExtractionProvider(
                llm_client, async_client=sdk, max_retries=1,
            )
            report_path = ensure_new_report_path(tmp_path / "mocked-live-runner.json")
            context = (
                client, headers, service, provider, product_id, opening_stock,
            )
            pacer = _RecordingPacer(events)
            with _app_provider(provider):
                _run_controlled_authenticated_smoke(
                    context, report_path, writers, max_cases=2, rpm=5,
                    request_pacer=pacer,
                    case_ids=["cash_sale_en", "multiple_activities"],
                )

            assert len(models.calls) == 3
            report = json.loads(report_path.read_text(encoding="utf-8"))
            assert report["status"] == "completed"
            assert report["case_count"] == 2
            assert events == [
                "pacing", "sdk_attempt", "pacing", "sdk_attempt",
                "pacing", "sdk_attempt",
            ]
            case = report["cases"][0]
            assert case["case_id"] == "cash_sale_en"
            assert case["intent_correct"] is True
            assert case["database_effects"]["no_effect_before_confirmation"] is True
            assert case["database_effects"]["event_count_before"] == 1
            assert case["database_effects"]["event_count_after_understand"] == 1
            assert case["database_effects"]["summary_after_understand"] == {
                "inventory": "100.000", "cash": "0.00", "net_cash_movement": "0",
            }
            assert case["database_effects"]["confirmation"]["event_id_replayed"] is True
            assert case["database_effects"]["confirmation"]["sale_event_count"] == 1
            assert _decimal_equal(
                case["database_effects"]["confirmation"]["cash_after"], "1560.00",
            )
            assert _decimal_equal(
                case["database_effects"]["confirmation"]["inventory_after"], "88",
            )
            assert case["provider_attempts"] == 2
            assert case["endpoint_attempts"] == 2
            assert case["pacing_wait_ms"] == 12000
            assert case["database_effects"]["event_count_after_confirmation"] == 2
            assert case["database_effects"]["summary_after_confirmation"]["cash"] == "1560.00"
            assert case["mismatch_reasons"] == []
            multiple_case = report["cases"][1]
            assert multiple_case["case_id"] == "multiple_activities"
            assert multiple_case["clarification_correctness"] is True
            assert multiple_case["backend_workflow_success"] is True
            assert multiple_case["mismatch_reasons"] == []
            assert multiple_case["backend_calculation_outcomes"] == [
                {"activity_index": 0, "status": "not_applicable",
                 "expected_amount": None, "actual_amount": None},
                {"activity_index": 1, "status": "verified",
                 "expected_amount": "200.00", "actual_amount": "200.00"},
            ]
            assert report_path.is_file()
