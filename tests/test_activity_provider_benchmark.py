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
import evaluation.activity_provider_benchmark as live_benchmark
from evaluation.rescore_activity_provider_report import rescore_saved_report


DATASET = Path(__file__).resolve().parents[1] / "evaluation" / "activity_provider_dataset.json"
FOCUSED_DATASET = DATASET.with_name("activity_provider_focused_regression.json")
FIVE_CASE_DATASET = DATASET.with_name("activity_provider_five_case_diagnostic.json")
NINE_CASE_DATASET = DATASET.with_name("activity_provider_nine_case_demo.json")
SIX_CASE_DATASET = DATASET.with_name("activity_provider_six_case_financial.json")
SINGLE_CASE_DATASET = DATASET.with_name("activity_provider_telugu_credit_sale_single.json")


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


def test_nine_case_demo_diagnostic_is_multilingual_and_schema_valid():
    dataset = json.loads(NINE_CASE_DATASET.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    assert dataset["dataset_type"] == "synthetic_activity_provider_nine_case_demo_diagnostic"
    assert len(cases) == 9
    assert [sum(case["language"] == language for case in cases)
            for language in ("en-IN", "te-IN", "mixed")] == [3, 3, 3]
    for case in cases:
        assert case["input"].strip()
        assert "\ufffd" not in case["input"]
        assert "??" not in case["input"]
        assert case["expected"]["routing"] == "activity_batch"
        ActivityBatch.model_validate({"language": case["language"],
                                      "activities": case["expected"]["activities"]})


def test_six_case_financial_rerun_preserves_original_expected_labels():
    original = json.loads(NINE_CASE_DATASET.read_text(encoding="utf-8"))
    targeted = json.loads(SIX_CASE_DATASET.read_text(encoding="utf-8"))
    original_by_id = {case["id"]: case for case in original["cases"]}
    targeted_by_id = {case["id"]: case for case in targeted["cases"]}
    assert targeted["dataset_type"] == "synthetic_activity_provider_six_case_financial_regression"
    assert set(targeted_by_id) == {
        "demo_sale_en_words_full_yesterday", "demo_expense_en_words_yesterday",
        "demo_credit_sale_te_yesterday", "demo_expense_te_number_words",
        "demo_partial_sale_mixed", "demo_sale_mixed_missing_payment",
    }
    for case_id, case in targeted_by_id.items():
        assert case["expected"] == original_by_id[case_id]["expected"]
        ActivityBatch.model_validate({"language": case["language"],
                                      "activities": case["expected"]["activities"]})


def test_single_telugu_credit_diagnostic_is_an_exact_utf8_case_copy():
    six_case = json.loads(SIX_CASE_DATASET.read_text(encoding="utf-8"))
    single = json.loads(SINGLE_CASE_DATASET.read_text(encoding="utf-8"))
    source_case = next(case for case in six_case["cases"]
                       if case["id"] == "demo_credit_sale_te_yesterday")
    assert single["dataset_type"] == "synthetic_activity_provider_single_case_diagnostic"
    assert len(single["cases"]) == 1
    case = single["cases"][0]
    assert case == source_case
    assert "నిన్న" in case["input"] and "అప్పుగా" in case["input"]
    assert case["expected"] == {
        "routing": "activity_batch", "clarification_required": False,
        "activities": [{
            "intent": "sale", "product_name": "చికెన్ పికిల్", "unit": "జార్ల",
            "quantity": "5", "stated_total": "500", "payment": "credit",
            "date_reference": "నిన్న",
        }],
    }
    ActivityBatch.model_validate({"language": case["language"],
                                  "activities": case["expected"]["activities"]})


@pytest.mark.parametrize("dataset_path", [NINE_CASE_DATASET, SINGLE_CASE_DATASET,
                                         DATASET.with_name("activity_provider_hi_kn.json"),
                                         DATASET.with_name("activity_provider_hi_kn_five.json")],
                         ids=["nine_case", "single_case", "hi_kn", "hi_kn_five"])
def test_safe_live_report_omits_utterances_and_model_output(tmp_path, monkeypatch, dataset_path):
    class FakeClient:
        def __init__(self, settings):
            self.settings = settings
            self.client = SimpleNamespace(aio=SimpleNamespace(models=object()), close=lambda: None)

    class UnsupportedProvider:
        def __init__(self, *args, **kwargs):
            pass

        async def extract(self, context):
            raise ProviderUnsupportedTurn("private text must not be serialized")

    monkeypatch.setattr(live_benchmark, "Settings", SimpleNamespace(from_env=lambda: SimpleNamespace(
        gemini_model="gemini-3.5-flash-lite", llm_temperature=0.1)))
    monkeypatch.setattr(live_benchmark, "LLMClient", FakeClient)
    monkeypatch.setattr(live_benchmark, "FlatActivityExtractionProvider", UnsupportedProvider)
    report_path = tmp_path / "safe-report.json"
    report = asyncio.run(live_benchmark.run(
        dataset_path, report_path, requests_per_minute=1000,
        provider_path="flat", safe_report="hi_kn" not in dataset_path.name,
    ))
    saved_text = report_path.read_text(encoding="utf-8")
    assert report["safe_report"] is True
    assert len(report["cases"]) == len(json.loads(dataset_path.read_text(encoding="utf-8"))["cases"])
    assert all("actual" not in case for case in report["cases"])
    assert "Yesterday, I sold five jars" not in saved_text
    assert "पाँच जार" not in saved_text and "ಐದು ಜಾರ್" not in saved_text
    assert "private text must not be serialized" not in saved_text
    assert "gemini-3.5-flash-lite" in saved_text


def test_attempt_timing_flags_suspension_scale_overrun(monkeypatch):
    async def cancelled(**kwargs):
        raise asyncio.CancelledError()

    ticks = iter([0.0, 1822.049])
    monkeypatch.setattr(live_benchmark, "time", SimpleNamespace(perf_counter=lambda: next(ticks)))
    client = live_benchmark.TimedAsyncClient(SimpleNamespace(models=SimpleNamespace(generate_content=cancelled)))
    config = SimpleNamespace(http_options=SimpleNamespace(timeout=12998))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(client.generate_content(config=config, contents="private"))
    event, = client.request_events
    assert event["category"] == "cancelled"
    assert event["sdk_timeout_ms"] == 12998 and event["elapsed_over_budget"]
    assert "private" not in json.dumps(event)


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


def test_clarification_need_metric_uses_backend_sale_validation():
    expected = {"routing": "activity_batch", "clarification_required": True,
                "activities": [{"intent": "sale", "quantity": "2", "stated_total": "200",
                                "payment": "unknown"}]}
    unknown = SimpleNamespace(model_dump=lambda **_: {"activities": [{
        "intent": "sale", "quantity": "2", "stated_total": "200", "payment": "unknown",
    }]})
    cash = SimpleNamespace(model_dump=lambda **_: {"activities": [{
        "intent": "sale", "quantity": "2", "stated_total": "200", "payment": "cash",
    }]})
    assert _score(expected, unknown, None, "I sold 2 jars for 200.")["clarification_need_correct"] == 1.0
    assert _score(expected, cash, None, "I sold 2 jars for 200.")["clarification_need_correct"] == 0.0


@pytest.mark.parametrize("expected_value,actual_value,correct,category", [
    ("300", "300.00", 1.0, "decimal_scale_only"),
    ("0", "0.00", 1.0, "decimal_scale_only"),
    ("300", "300.01", 0.0, "decimal_value_mismatch"),
    (None, "0.00", 0.0, "value_presence_mismatch"),
])
def test_financial_metric_compares_decimal_values_and_reports_presence_only(
        expected_value, actual_value, correct, category):
    expected = {"routing": "activity_batch", "activities": [
        {"intent": "expense", "stated_total": expected_value}
    ]}
    result = SimpleNamespace(model_dump=lambda **_: {"activities": [
        {"intent": "expense", "stated_total": actual_value}
    ]})
    metrics = _score(expected, result, None, "private utterance", case_id="safe_case")
    assert metrics["financial_correct"] == correct
    diagnostic = next(item for item in metrics["financial_field_diagnostics"]
                      if item["financial_field"] == "stated_total")
    assert diagnostic == {
        "case_id": "safe_case",
        "financial_field": "stated_total",
        "expected_presence": "null" if expected_value is None else "value",
        "actual_presence": "null" if actual_value is None else "value",
        "match_or_mismatch_category": category,
    }
    assert set(diagnostic) == {
        "case_id", "financial_field", "expected_presence", "actual_presence",
        "match_or_mismatch_category",
    }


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
