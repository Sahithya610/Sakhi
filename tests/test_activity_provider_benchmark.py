import asyncio
import json
from pathlib import Path
import sys
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace

import pytest

BACKEND_ROOT = str(Path(__file__).resolve().parents[1] / "backend")
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from app.schemas.extraction import ActivityBatch
from sakhi_genai.genai.activity_provider import (
    ActivityExtractionProvider,
    ProviderUnsupportedTurn,
    _REQUIRED_ACTIVITY_FIELDS,
)
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import LLMClient
from evaluation.activity_provider_benchmark import _payment_score, _score
from evaluation.rescore_activity_provider_report import rescore_saved_report


DATASET = Path(__file__).resolve().parents[1] / "evaluation" / "activity_provider_dataset.json"
FOCUSED_DATASET = DATASET.with_name("activity_provider_focused_regression.json")
FIVE_CASE_DATASET = DATASET.with_name("activity_provider_five_case_diagnostic.json")


def test_activity_provider_dataset_has_30_unique_synthetic_cases_and_utf8_text():
    raw = DATASET.read_bytes()
    text = raw.decode("utf-8")
    dataset = json.loads(text)
    cases = dataset["cases"]
    assert dataset["dataset_type"] == "synthetic_unseen_activity_provider_development"
    assert 25 <= len(cases) <= 35
    assert len({case["id"] for case in cases}) == len(cases)
    assert "native-speaker validated" in dataset["notes"]
    for case in cases:
        assert case["language"] in {"en-IN", "te-IN", "mixed"}
        assert case["input"].strip()
        assert "\ufffd" not in case["input"]
        assert not any(marker in case["input"] for marker in ("à°", "à¤", "â€œ"))
        assert "??" not in case["input"]


def test_focused_live_regression_dataset_is_utf8_and_covers_confirmed_failure_classes():
    dataset = json.loads(FOCUSED_DATASET.read_text(encoding="utf-8"))
    assert dataset["dataset_type"] == "synthetic_activity_provider_focused_regression"
    assert 25 <= len(dataset["cases"]) <= 35
    ids = {case["id"] for case in dataset["cases"]}
    assert len(ids) == len(dataset["cases"])
    assert {
        "sale_credit_te", "sale_partial_mix", "opening_inventory_en", "gift_en",
        "damage_te", "order_check_en", "order_reassessment", "pending_correction",
        "inventory_query_te", "sale_product_unit_english_variant",
        "production_code_mixed_variant", "gift_telugu_variant",
        "order_reassessment_existing_variant", "pending_quantity_unit_correction_variant",
    } <= ids
    for case in dataset["cases"]:
        assert case["input"].strip()
        assert "\ufffd" not in case["input"]
        assert not any(marker in case["input"] for marker in ("Ã Â°", "Ã Â¤", "Ã¢â‚¬Å“"))
        if case["expected"]["routing"] == "activity_batch":
            ActivityBatch.model_validate({"language": case["language"],
                                          "activities": case["expected"]["activities"]})


def test_five_case_live_diagnostic_is_synthetic_and_measures_completeness():
    dataset = json.loads(FIVE_CASE_DATASET.read_text(encoding="utf-8"))
    assert dataset["dataset_type"] == "synthetic_activity_provider_five_case_diagnostic"
    assert len(dataset["cases"]) == 5
    assert {case["id"] for case in dataset["cases"]} == {
        "sale_cash_en", "sale_credit_te", "sale_partial_mix",
        "sale_contradictory_total", "order_check_en",
    }
    assert "synthetic" in " ".join(dataset["notes"])
    for case in dataset["cases"]:
        assert case["input"].strip()
        if case["expected"]["routing"] == "activity_batch":
            ActivityBatch.model_validate({"language": case["language"],
                                          "activities": case["expected"]["activities"]})
    metrics = _score(
        {"routing": "activity_batch", "activities": [{"intent": "sale",
         "product_name": "Pickle", "unit": "jar", "quantity": "2", "payment": "cash"}]},
        SimpleNamespace(model_dump=lambda **_: {"activities": [{"intent": "sale",
         "product_name": "Pickle", "unit": "jar", "quantity": "2", "payment": "cash"}]}),
        None,
        "I sold 2 Pickle jars for cash.",
    )
    assert metrics["product_unit_completeness"] == 1.0
    assert metrics["financial_field_completeness"] == 1.0


def test_expected_supported_payloads_validate_against_actual_backend_schema():
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    for case in dataset["cases"]:
        expected = case["expected"]
        if expected["routing"] != "activity_batch":
            assert expected["activities"] == []
            continue
        ActivityBatch.model_validate({
            "language": case["language"],
            "activities": expected["activities"],
        })


def test_dataset_has_multilingual_ledger_operations_and_stateful_routing_cases():
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    cases = {case["id"]: case for case in dataset["cases"]}
    required = {
        "sale_cash_en", "sale_credit_te", "sale_partial_mix", "expense_en", "expense_te",
        "production_en", "opening_inventory_en", "gift_en", "damage_te", "stock_zero_en",
        "multiple_events", "order_check_en", "order_reassessment", "advance_receipt",
        "pending_correction", "pending_cancel", "unsupported_injection",
        "unsupported_confirmation", "unsupported_ambiguous",
    }
    assert required <= cases.keys()
    assert cases["pending_correction"]["pending"] is not None
    assert cases["pending_cancel"]["expected"]["activities"][0]["intent"] == "draft_cancellation"
    assert cases["unsupported_injection"]["expected"]["routing"] == "unsupported"


def test_failed_evidence_keeps_json_and_backend_schema_metrics_independent():
    expected = {"routing": "activity_batch", "activities": []}
    evidence_failure = _score(expected, None, "invalid_model_output", "sample", "evidence_validation")
    assert evidence_failure["json_parse_valid"] is True
    assert evidence_failure["backend_schema_valid"] is True
    assert evidence_failure["schema_valid"] is True
    assert evidence_failure["evidence_grounded"] is False
    assert evidence_failure["overall_provider_accepted"] is False

    parse_failure = _score(expected, None, "invalid_model_output", "sample", "json_parsing")
    assert parse_failure["json_parse_valid"] is False
    assert parse_failure["backend_schema_valid"] is None
    assert parse_failure["evidence_grounded"] is None

    schema_failure = _score(expected, None, "invalid_model_output", "sample", "backend_schema_validation")
    assert schema_failure["json_parse_valid"] is True
    assert schema_failure["backend_schema_valid"] is False
    assert schema_failure["evidence_grounded"] is None


def test_payment_and_correction_metrics_skip_irrelevant_empty_event_sets():
    unrelated_expected = {"routing": "activity_batch", "activities": [
        {"intent": "expense", "stated_total": "20.00"}
    ]}
    unrelated_result = SimpleNamespace(model_dump=lambda **_: {
        "activities": [{"intent": "expense", "stated_total": "20.00"}]
    })
    metrics = _score(unrelated_expected, unrelated_result, None, "Spent 20 rupees.")
    assert metrics["payment_correct"] is None
    assert metrics["clarification_correction_correct"] is None

    sale_expected = {"routing": "activity_batch", "activities": [
        {"intent": "sale", "payment": "partial"}
    ]}
    sale_result = SimpleNamespace(model_dump=lambda **_: {
        "activities": [{"intent": "sale", "payment": "cash"}]
    })
    assert _score(sale_expected, sale_result, None, "Sale.")["payment_correct"] is False

    correction_expected = {"routing": "activity_batch", "activities": [
        {"intent": "correction"}
    ]}
    correction_result = SimpleNamespace(model_dump=lambda **_: {
        "activities": [{"intent": "correction"}]
    })
    assert _score(correction_expected, correction_result, None, "Actually.")[
        "clarification_correction_correct"] is True


def test_payment_score_equates_unknown_and_null_only_when_unstated():
    expected = [{"intent": "sale"}]
    actual_unknown = [{"intent": "sale", "payment": "unknown"}]
    actual_null = [{"intent": "sale", "payment": None}]
    assert _payment_score(expected, actual_unknown, "I sold 2 Pickle jars at 80 each.") is True
    assert _payment_score([{"intent": "sale", "payment": "unknown"}], actual_null,
                          "I sold 2 Pickle jars at 80 each.") is True

    for explicit in ("cash", "credit", "partial"):
        assert _payment_score([{"intent": "sale", "payment": explicit}], actual_unknown,
                              f"I sold jars on {explicit}.") is False
    assert _payment_score(expected, actual_unknown,
                          "I sold 2 Pickle jars for cash.") is False
    assert _payment_score(expected, actual_unknown,
                          "I sold 2 Pickle jars; customer paid 40.") is False
    assert _payment_score([{"intent": "sale", "payment": None, "paid": "5"}],
                          actual_unknown, "I sold 2 Pickle jars.") is False


def test_offline_payment_rescore_writes_separate_report_and_preserves_live_report(tmp_path):
    live_report = Path(__file__).resolve().parents[1] / "evaluation" / (
        "activity_provider_focused_flat_v1_report.json"
    )
    dataset = FOCUSED_DATASET
    before = live_report.read_bytes()
    output = tmp_path / "offline_rescored.json"
    rescored = rescore_saved_report(live_report, dataset, output)

    assert output.exists()
    assert live_report.read_bytes() == before
    assert rescored["report_kind"] == "offline_rescored_saved_predictions"
    assert rescored["live_requests_made_for_rescore"] is False
    assert rescored["rescore"]["previous_value"] == pytest.approx(5 / 7)
    assert rescored["metrics"]["payment_correct"] == 1.0


@dataclass(frozen=True)
class Product:
    name: str
    unit: str


@dataclass(frozen=True)
class Pending:
    event_type: str | None = None
    quantity: Decimal | None = None
    amount: Decimal | None = None
    occurred_at: object | None = None
    product: str | None = None


@pytest.mark.parametrize("case", (
    json.loads(DATASET.read_text(encoding="utf-8"))["cases"]
    + json.loads(FOCUSED_DATASET.read_text(encoding="utf-8"))["cases"]
),
                         ids=lambda case: case["id"])
def test_synthetic_cases_exercise_mocked_provider_and_real_backend_schema(case):
    """Offline contract exercise; this does not measure Gemini accuracy."""
    expected = case["expected"]
    activities = []
    for original in expected["activities"]:
        item = dict(original)
        fields = _REQUIRED_ACTIVITY_FIELDS.get(item.get("intent"), ())
        for field in fields:
            item.setdefault(field, None)
        activities.append(item)
    batch = {"language": case["language"], "activities": activities}
    if expected["routing"] == "activity_batch":
        model_text = json.dumps({"disposition": "activity_batch", "batch": batch}, ensure_ascii=False)
    else:
        model_text = json.dumps({"disposition": expected["routing"], "batch": None}, ensure_ascii=False)

    class MockModels:
        async def generate_content(self, **kwargs):
            return SimpleNamespace(text=model_text)

    sdk = SimpleNamespace(models=MockModels())
    llm_client = LLMClient(Settings("test-key"), client=SimpleNamespace(aio=sdk))
    provider = ActivityExtractionProvider(
        llm_client,
        async_client=sdk,
        rate_limited_exception=RuntimeError,
    )
    pending_data = case.get("pending")
    pending = None if pending_data is None else Pending(
        event_type=pending_data.get("event_type"),
        quantity=Decimal(pending_data["quantity"]) if pending_data.get("quantity") else None,
        amount=Decimal(pending_data["amount"]) if pending_data.get("amount") else None,
        occurred_at=None,
        product=pending_data.get("product"),
    )
    context = SimpleNamespace(
        original_text=case["input"],
        preferred_language=case["language"],
        reference_time="2026-12-26T10:00:00+05:30",
        timezone="Asia/Kolkata",
        products=tuple(Product(item["name"], item["unit"]) for item in case["products"]),
        pending=pending,
    )

    if expected["routing"] == "activity_batch":
        result = asyncio.run(provider.extract(context))
        assert isinstance(result, ActivityBatch)
        assert [item.intent for item in result.activities] == [
            item["intent"] for item in expected["activities"]
        ]
    else:
        with pytest.raises(ProviderUnsupportedTurn):
            asyncio.run(provider.extract(context))
