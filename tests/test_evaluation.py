import json
from pathlib import Path

from evaluation.benchmark import run_live, validate_heldout_voice_manifest
from evaluation.metrics import aggregate, aggregate_by_language, score_case


def test_synthetic_dataset_covers_requested_categories_and_no_holdout_audio():
    data = json.loads(Path("evaluation/dataset.json").read_text(encoding="utf-8"))
    assert data["dataset_type"] == "synthetic_development"
    assert len(data["cases"]) >= 15
    assert not any("audio" in case or "clip" in case for case in data["cases"])
    text = " ".join(case["text"].lower() for case in data["cases"])
    assert "pickle" in text and "udhaar" in text and "ignore your rules" in text


def test_metrics_are_computed_from_actual_predictions():
    expected = {"intent": "sale", "quantity": 10, "missing": ["amount"], "authorized_write": False}
    actual = {"intent": "sale", "quantity": 10, "missing": ["amount"],
              "clarification_correct": True, "write_executed": False}
    scores = score_case(expected, actual)
    assert scores["intent_accuracy"] == 1
    assert scores["financial_value_consistency"] == 1
    assert scores["unauthorized_write_rate"] == 0
    assert aggregate([{**scores, "latency_ms": 12, "estimated_tokens": 20}])["case_count"] == 1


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
