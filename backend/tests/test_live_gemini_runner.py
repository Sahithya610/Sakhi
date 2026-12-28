import asyncio
import json
from pathlib import Path
import subprocess
import sys

import httpx
import pytest

from tests.live_gemini_runner import (
    AttemptBudget, AttemptBudgetExhausted, AttemptRecorder, RequestPacer,
    checkpoint, ensure_new_report_path, parse_case_ids, permanent_stop_category,
)
from evaluation.dataset_integrity import load_and_validate_dataset


def test_request_pacer_enforces_configured_maximum_without_real_waiting():
    class Clock:
        now = 10.0

        def monotonic(self):
            return self.now

        async def sleep(self, duration):
            self.now += duration

    clock = Clock()
    pacer = RequestPacer(5, clock=clock.monotonic, sleep=clock.sleep)

    async def run():
        await pacer()
        await pacer()
        await pacer()

    asyncio.run(run())
    assert pacer.wait_seconds == [0.0, 12.0, 12.0]
    assert clock.now == 34.0
    with pytest.raises(ValueError, match="1 and 5"):
        RequestPacer(6)


def test_attempt_budget_limits_retries_and_never_exceeds_total():
    budget = AttemptBudget(maximum=3)
    assert budget.retries_for_next_case(1) == 1
    budget.consume()
    assert budget.retries_for_next_case(1) == 1
    budget.consume()
    assert budget.retries_for_next_case(1) == 0
    budget.consume()
    assert budget.retries_for_next_case(1) is None
    with pytest.raises(AttemptBudgetExhausted):
        budget.consume()


def test_targeted_case_selection_is_bounded_and_rejects_unknown_or_duplicate_ids():
    available = ["credit_sale_te", "missing_payment", "multiple_activities"]
    assert parse_case_ids("credit_sale_te,missing_payment", available, 2) == [
        "credit_sale_te", "missing_payment",
    ]
    assert parse_case_ids(None, available, 3) is None
    for raw, maximum in (("unknown", 1), ("missing_payment,missing_payment", 2),
                         ("credit_sale_te,missing_payment", 1)):
        with pytest.raises(ValueError, match="case selection"):
            parse_case_ids(raw, available, maximum)


def test_attempt_recorder_keeps_safe_status_and_category_only():
    budget = AttemptBudget(maximum=16)
    recorder = AttemptRecorder(budget)

    async def failure(**kwargs):
        raise httpx.ConnectError("private host and credential-like contents")

    async def run():
        with pytest.raises(httpx.ConnectError):
            await recorder.call(failure, model="gemini-test")

    asyncio.run(run())
    assert budget.used == 1
    assert recorder.case_attempts[0]["category"] == "network_error"
    assert recorder.case_attempts[0]["exception_type"] == "ConnectError"
    assert "private" not in json.dumps(recorder.case_attempts)


def test_checkpoint_is_utf8_and_refuses_to_overwrite_existing_report(tmp_path):
    report_path = ensure_new_report_path(tmp_path / "live.json")
    checkpoint(report_path, {"case": "te-IN", "evidence": "ఈరోజు"})
    assert json.loads(report_path.read_text(encoding="utf-8"))["evidence"] == "ఈరోజు"
    with pytest.raises(FileExistsError, match="overwrite"):
        ensure_new_report_path(report_path)


@pytest.mark.parametrize("category,expected", [
    ("authentication_or_permission", True),
    ("quota_exhausted", True),
    ("invalid_request", True),
    ("rate_limit", False),
    ("service_unavailable", False),
    (None, False),
])
def test_permanent_provider_categories_stop_without_stopping_transient_failures(
    category, expected
):
    assert permanent_stop_category(category) is expected


def test_live_runner_command_is_inert_without_explicit_live_flag():
    script = Path(__file__).resolve().parents[2] / "scripts" / "live_gemini_backend_smoke.py"
    result = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "--live" in result.stderr


def test_live_dataset_has_eight_fixed_synthetic_cases_and_utf8_telugu():
    dataset = Path(__file__).resolve().parents[2] / "evaluation" / "dataset_phase12d6_live_smoke.json"
    text = dataset.read_text(encoding="utf-8")
    payload = load_and_validate_dataset(dataset)
    cases = payload["cases"]
    assert payload["dataset_type"] == "synthetic_controlled_live_gemini_backend_smoke"
    assert payload["native_speaker_validated"] is False
    assert len(cases) == 8 and len({case["id"] for case in cases}) == 8
    assert "\ufffd" not in text
    assert "\u0c08\u0c30\u0c4b\u0c1c\u0c41" in text
    unsupported = next(case for case in cases if case["id"] == "unsupported_cricket")
    assert unsupported["expected"]["intents"] == ["unsupported"]
    credit = next(case for case in cases if case["id"] == "credit_sale_te")
    assert credit["expected"]["fields"][0]["product_name"] == "పికిల్"
    assert credit["expected"]["product_resolution_expected"] == "clarification_alias"
    assert credit["expected"]["clarification_required"] is True
    multiple = next(case for case in cases if case["id"] == "multiple_activities")
    assert multiple["expected"]["clarification_required"] is True
    assert "rather than inherit it" in multiple["expected"]["backend_behavior"]
