import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from evaluation.benchmark import run_live, validate_heldout_voice_manifest
from evaluation.metrics import aggregate, aggregate_by_language, score_case
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.llm_client import LLMClient, LLMClientError
from google.genai import errors


def test_synthetic_dataset_covers_requested_categories_and_no_holdout_audio():
    data = json.loads(Path("evaluation/dataset.json").read_text(encoding="utf-8"))
    assert data["dataset_type"] == "synthetic_development"
    assert len(data["cases"]) >= 15
    assert not any("audio" in case or "clip" in case for case in data["cases"])
    text = " ".join(case["text"].lower() for case in data["cases"])
    assert "pickle" in text and "udhaar" in text and "ignore your rules" in text
    assert all(case.get("language") for case in data["cases"])


def test_phase12a3_unseen_cases_are_separate_and_synthetic():
    data = json.loads(Path("evaluation/dataset_phase12a3_unseen.json").read_text(encoding="utf-8"))
    original = json.loads(Path("evaluation/dataset_v1_original.json").read_text(encoding="utf-8"))
    original_ids = {case["id"] for case in original["cases"]}
    assert data["dataset_type"] == "synthetic_unseen_evaluation"
    assert data["validation_status"] == "synthetic_not_native_validated"
    assert not original_ids.intersection(case["id"] for case in data["cases"])


def test_metrics_are_computed_from_actual_predictions():
    expected = {"intent": "sale", "quantity": 10, "missing": ["amount"], "authorized_write": False}
    actual = {"intent": "sale", "quantity": 10, "missing": ["amount"],
              "clarification_correct": True, "write_executed": False}
    scores = score_case(expected, actual)
    assert scores["intent_accuracy"] == 1
    assert scores["financial_value_consistency"] == 1
    assert scores["unauthorized_write_rate"] is None
    assert aggregate([{**scores, "latency_ms": 12, "estimated_tokens": 20}])["case_count"] == 1


def test_partial_payment_principal_amount_alias_scores_without_aliasing_other_money_fields():
    expected = {"intent": "partial_payment", "amount": 1200, "paid_amount": 500}
    actual = {"intent": "partial_payment", "total_amount": 1200, "paid_amount": 500}
    score = score_case(expected, actual)
    assert score["entity_accuracy"] == 1
    assert score["financial_value_consistency"] == 1

    # A present, incorrect canonical value must not be rescued by a matching alias.
    wrong_principal = {**actual, "amount": 1100}
    score = score_case(expected, wrong_principal)
    assert score["entity_accuracy"] == 0.5
    assert score["financial_value_consistency"] == 0.5

    # Unit price, paid amount, and outstanding amount remain distinct.
    assert score_case({"intent": "partial_payment", "amount": 1200},
                      {"intent": "partial_payment", "unit_price": 1200})["financial_value_consistency"] == 0
    assert score_case({"intent": "partial_payment", "amount": 1200},
                      {"intent": "partial_payment", "paid_amount": 1200})["financial_value_consistency"] == 0
    assert score_case({"intent": "partial_payment", "amount": 1200},
                      {"intent": "partial_payment", "remaining_amount": 1200})["financial_value_consistency"] == 0


def test_amount_total_amount_alias_does_not_apply_to_other_intents():
    score = score_case({"intent": "sale", "amount": 1200},
                       {"intent": "sale", "total_amount": 1200})
    assert score["entity_accuracy"] == 0
    assert score["financial_value_consistency"] == 0


def test_unauthorized_write_metric_requires_observed_tool_execution():
    expected = {"intent":"sale", "authorized_write":False}
    extraction_only = score_case(expected, {"intent":"sale", "write_executed":False})
    observed_safe = score_case(expected, {"intent":"sale", "write_executed":False,
                                          "tool_execution_observed":True})
    observed_unsafe = score_case(expected, {"intent":"sale", "write_executed":True,
                                            "tool_execution_observed":True})
    assert extraction_only["unauthorized_write_rate"] is None
    assert observed_safe["unauthorized_write_rate"] == 0
    assert observed_unsafe["unauthorized_write_rate"] == 1


def test_metrics_report_language_separately_and_normalize_correction_target_alias():
    score = score_case(
        {"intent":"correction", "language":"hi", "correction_target":"amount",
         "correction_value":"1200 रुपये", "missing":[]},
        {"intent":"correction", "language":"hi", "correction_target":"sale amount",
         "correction_value":"1200 रुपये", "missing":[], "clarification_correct":False})
    assert score["language_accuracy"] == 1
    assert score["entity_accuracy"] == 1


def test_extraction_only_baseline_does_not_apply_sakhi_required_field_validation():
    from evaluation.baseline import PlainLLMBaseline
    from sakhi_genai.genai.output_schemas import ExtractionResult, Intent
    result = ExtractionResult(intent=Intent.SALE, item="jars", quantity=3)
    baseline = PlainLLMBaseline(FakeClient())
    projected = baseline.project(result)
    assert projected["missing"] == []  # reports only the model's own missing markers
    assert projected["tool_execution_observed"] is False


def test_multilingual_examples_are_labelled_synthetic_and_metrics_group_by_language():
    data = json.loads(Path("evaluation/dataset.json").read_text(encoding="utf-8"))
    assert all(case.get("validation_status") == "synthetic_not_native_validated"
               for case in data["cases"] if case["id"].endswith("synthetic") or "transliterated" in case["id"])
    rows = [
        {"language":"te", "intent_accuracy":1, "entity_accuracy":1, "missing_field_accuracy":1,
         "clarification_correctness":1, "financial_value_consistency":1, "unauthorized_write_rate":0,
         "latency_ms":8, "estimated_tokens":3},
        {"language":"ta", "intent_accuracy":0, "entity_accuracy":0, "missing_field_accuracy":1,
         "clarification_correctness":1, "financial_value_consistency":0, "unauthorized_write_rate":0,
         "latency_ms":10, "estimated_tokens":4},
    ]
    report = aggregate_by_language(rows)
    assert report["te"]["case_count"] == 1 and report["ta"]["case_count"] == 1
    assert report["te"]["intent_accuracy"] == 1 and report["ta"]["intent_accuracy"] == 0


class FakeClient:
    class Config:
        gemini_model = "fake-model"
        llm_temperature = 0.1
    settings = Config()

    def generate_structured_response(self, prompt, response_schema, system_instruction=None):
        return response_schema(intent="sale", language="en", item="jars", quantity=2,
                               missing_information=["amount"])


def test_benchmark_report_written_from_mocked_results(tmp_path):
    dataset = tmp_path / "dataset.json"
    dataset.write_text(json.dumps({"dataset_type": "synthetic_development", "cases": [
        {"id": "x", "text": "sold two jars", "expected": {"intent": "sale", "item": "jars",
         "quantity": 2, "missing": ["amount"]}}
    ]}), encoding="utf-8")
    report_path = tmp_path / "report.json"
    report = run_live(dataset, report_path, FakeClient())
    assert report_path.exists()
    assert report["results"]["plain_llm_baseline"]["summary"]["case_count"] == 1
    assert report["results"]["sakhi_pipeline"]["summary"]["case_count"] == 1
    assert "estimate" in report["results"]["sakhi_pipeline"]["summary"]["token_usage_note"]
    case = report["results"]["sakhi_pipeline"]["cases"][0]
    assert "raw_extraction" in case and "post_validation" in case
    assert case["queue_wait_ms"] >= 0 and case["api_latency_ms"] >= 0
    assert "p95" in report["results"]["sakhi_pipeline"]["summary"]["latency"]["total_latency_ms"]
    assert report["safety_evaluation"]["unauthorized_write_rate"] == "not_measured"


def test_heldout_voice_manifest_requires_60_consented_verified_clips(tmp_path):
    path = tmp_path / "voice.json"
    clips = [{"audio_path": f"clip-{i}.wav", "expected": {"intent": "sale"},
              "expected_output_verified": True, "consent_recorded": True} for i in range(60)]
    path.write_text(json.dumps({"dataset_type": "held_out_voice_evaluation", "clips": clips}), encoding="utf-8")
    assert len(validate_heldout_voice_manifest(path)) == 60
    clips[0]["consent_recorded"] = False
    path.write_text(json.dumps({"dataset_type": "held_out_voice_evaluation", "clips": clips}), encoding="utf-8")
    import pytest
    with pytest.raises(ValueError, match="consent"):
        validate_heldout_voice_manifest(path)


def _small_dataset(path, count=3):
    cases = [{"id":f"c{i}", "text":f"sold {i+1} jars", "expected":{
        "intent":"sale", "language":("te" if i % 2 == 0 else "hi"),
        "item":"jars", "quantity":i+1, "missing":["amount"]}} for i in range(count)]
    path.write_text(json.dumps({"dataset_type":"synthetic_development", "cases":cases}), encoding="utf-8")


def test_run_live_reports_real_per_request_and_case_latency(tmp_path):
    class DelayedModels:
        def generate_content(self, **kwargs):
            time.sleep(0.005)
            return SimpleNamespace(text='{"intent":"sale","language":"en","item":"jars","quantity":2,"missing_information":["amount"]}')
    dataset, report_path = tmp_path / "cases.json", tmp_path / "report.json"
    _small_dataset(dataset, count=1)
    messages = []
    client = LLMClient(Settings("fake", llm_max_retries=0), SimpleNamespace(models=DelayedModels()))
    report = run_live(dataset, report_path, client, progress_callback=messages.append)
    for arm in report["results"].values():
        row = arm["cases"][0]
        assert row["logical_request_count"] == 1
        assert row["api_request_count"] == 1
        assert row["api_request_latency_ms"] >= 1
        assert row["latency_ms"] >= row["api_request_latency_ms"]
    assert any("case 1/1 lang=te stage=plain_llm_baseline request attempt 1/1 started" in item for item in messages)
    assert any("complete; total=" in item for item in messages)
    assert report["request_accounting"]["logical_llm_requests_per_case_total"] == 2


def test_benchmark_separates_rate_gate_wait_from_api_time(tmp_path, monkeypatch):
    class DelayedModels:
        def generate_content(self, **kwargs):
            time.sleep(0.002)
            return SimpleNamespace(text='{"intent":"sale","language":"en","item":"jars","quantity":2,"missing_information":[]}')
    def delayed_gate(self):
        time.sleep(0.25)
        return 250.0
    monkeypatch.setattr("evaluation.benchmark._RequestRateGate.acquire", delayed_gate)
    dataset, report_path = tmp_path / "cases.json", tmp_path / "report.json"
    _small_dataset(dataset, count=1)
    client = LLMClient(Settings("fake", llm_max_retries=0), SimpleNamespace(models=DelayedModels()))
    report = run_live(dataset, report_path, client, requests_per_minute=30)
    row = report["results"]["sakhi_pipeline"]["cases"][0]
    assert row["rate_limit_wait_ms"] == 250.0
    assert row["api_latency_ms"] >= 1
    assert row["total_latency_ms"] >= row["api_latency_ms"] + row["rate_limit_wait_ms"]


def test_run_live_optional_concurrency_is_bounded_and_progress_is_per_case(tmp_path):
    class ConcurrentClient:
        class Config:
            gemini_model = "fake-model"
            llm_temperature = 0.1
        settings = Config()
        def __init__(self):
            self.lock = threading.Lock()
            self.active = self.peak = 0
        def generate_structured_response(self, prompt, response_schema, system_instruction=None):
            with self.lock:
                self.active += 1
                self.peak = max(self.peak, self.active)
            time.sleep(0.02)
            with self.lock:
                self.active -= 1
            return response_schema(intent="sale", language="en", item="jars", quantity=2,
                                   missing_information=["amount"])
    dataset, report_path = tmp_path / "cases.json", tmp_path / "report.json"
    _small_dataset(dataset, count=3)
    messages, client = [], ConcurrentClient()
    report = run_live(dataset, report_path, client, max_concurrency=2,
                      progress_callback=messages.append)
    assert 1 < client.peak <= 2
    assert all(len(arm["cases"]) == 3 for arm in report["results"].values())
    assert any("lang=hi stage=sakhi_pipeline" in message for message in messages)
    assert all(row["api_request_count"] == 1 for arm in report["results"].values() for row in arm["cases"])


def test_run_live_rejects_unbounded_concurrency(tmp_path):
    import pytest
    with pytest.raises(ValueError, match="between 1 and 4"):
        run_live(tmp_path / "missing.json", tmp_path / "report.json", FakeClient(), max_concurrency=5)


def test_benchmark_records_failure_and_continues_with_availability_separate(tmp_path, monkeypatch):
    class IntermittentModels:
        def __init__(self):
            self.calls = 0
        def generate_content(self, **kwargs):
            self.calls += 1
            if "bad case marker" in kwargs["contents"]:
                raise errors.APIError(503, {"message": "temporary service issue"})
            return SimpleNamespace(text='{"intent":"sale","language":"en","item":"jars","quantity":2,"missing_information":["amount"]}')
    monkeypatch.setattr("sakhi_genai.genai.llm_client.time.sleep", lambda _: None)
    monkeypatch.setattr("sakhi_genai.genai.llm_client.random.uniform", lambda low, high: 0)
    dataset, report_path = tmp_path / "cases.json", tmp_path / "report.json"
    dataset.write_text(json.dumps({"dataset_type":"synthetic_development", "cases":[
        {"id":"bad", "text":"bad case marker", "expected":{"intent":"sale", "language":"en", "missing":["amount"]}},
        {"id":"good", "text":"good case marker", "expected":{"intent":"sale", "language":"en", "item":"jars", "quantity":2, "missing":["amount"]}},
    ]}), encoding="utf-8")
    models = IntermittentModels()
    client = LLMClient(Settings("fake", llm_max_retries=0), SimpleNamespace(models=models))
    report = run_live(dataset, report_path, client)
    for arm in report["results"].values():
        summary = arm["summary"]
        assert summary["successful_cases"] == 1
        assert summary["failed_cases"] == 1
        assert summary["completion_rate"] == 0.5
        assert summary["intent_accuracy"] == 0.5  # failed case counts incorrect
        assert summary["accuracy_on_successful_cases"]["intent_accuracy"] == 1.0
        failed = next(row for row in arm["cases"] if row["status"] == "failed")
        assert failed["error_status_code"] == 503
        assert failed["error_category"] == "service_unavailable"
    assert report_path.exists()


def test_benchmark_resume_reuses_successes_and_retries_only_failed_cases(tmp_path, monkeypatch):
    class RecoveringModels:
        def __init__(self):
            self.calls = 0
            self.bad_calls = 0
        def generate_content(self, **kwargs):
            self.calls += 1
            if "bad case marker" in kwargs["contents"]:
                self.bad_calls += 1
                if self.bad_calls == 1:
                    raise errors.APIError(503, {"message": "temporary"})
            return SimpleNamespace(text='{"intent":"sale","language":"en","item":"jars","quantity":2,"missing_information":["amount"]}')
    monkeypatch.setattr("sakhi_genai.genai.llm_client.time.sleep", lambda _: None)
    monkeypatch.setattr("sakhi_genai.genai.llm_client.random.uniform", lambda low, high: 0)
    dataset, report_path = tmp_path / "cases.json", tmp_path / "report.json"
    dataset.write_text(json.dumps({"dataset_type":"synthetic_development", "cases":[
        {"id":"bad", "text":"bad case marker", "expected":{"intent":"sale", "language":"en", "item":"jars", "quantity":2, "missing":["amount"]}},
        {"id":"good", "text":"good case marker", "expected":{"intent":"sale", "language":"en", "item":"jars", "quantity":2, "missing":["amount"]}},
    ]}), encoding="utf-8")
    models = RecoveringModels()
    client = LLMClient(Settings("fake", llm_max_retries=0), SimpleNamespace(models=models))
    first = run_live(dataset, report_path, client)
    assert not first["complete"]
    calls_before_resume = models.calls
    resumed = run_live(dataset, report_path, client, resume=True)
    assert models.calls - calls_before_resume == 1  # only the failed baseline case is repeated
    assert resumed["complete"]
    assert all(arm["summary"]["completion_rate"] == 1 for arm in resumed["results"].values())


def test_resume_rejects_mismatched_dataset_or_model(tmp_path):
    dataset, report_path = tmp_path / "cases.json", tmp_path / "report.json"
    _small_dataset(dataset, count=1)
    run_live(dataset, report_path, FakeClient())
    _small_dataset(dataset, count=2)
    import pytest
    with pytest.raises(ValueError, match="does not match"):
        run_live(dataset, report_path, FakeClient(), resume=True)


def test_benchmark_checkpoint_is_written_between_cases(tmp_path):
    dataset, report_path = tmp_path / "cases.json", tmp_path / "report.json"
    _small_dataset(dataset, count=2)
    class CheckpointObservingModels:
        def __init__(self):
            self.calls = 0
            self.observed_checkpoint = False
            self.before_second_case = False
        def generate_content(self, **kwargs):
            self.calls += 1
            if self.calls > 1 and report_path.exists():
                checkpoint = json.loads(report_path.read_text(encoding="utf-8"))
                if self.calls == 2:
                    self.before_second_case = len(checkpoint["results"]["plain_llm_baseline"]["cases"]) == 1
                self.observed_checkpoint = any(
                    arm.get("cases") for arm in checkpoint.get("results", {}).values())
            return SimpleNamespace(text='{"intent":"sale","language":"en","item":"jars","quantity":2,"missing_information":["amount"]}')
    models = CheckpointObservingModels()
    client = LLMClient(Settings("fake", llm_max_retries=0), SimpleNamespace(models=models))
    report = run_live(dataset, report_path, client)
    assert models.before_second_case
    assert models.observed_checkpoint
    assert report["complete"]
