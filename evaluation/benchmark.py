"""Opt-in live comparison; default invocation only prints safe usage."""

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from app.genai.entity_extractor import EntityExtractor
from app.genai.llm_client import LLMClient
from app.genai.config import Settings
from app.genai.clarification import clarify
from app.genai.validators import validate_extraction
from app.genai.output_schemas import ExtractionResult
from evaluation.baseline import PlainLLMBaseline
from evaluation.metrics import aggregate, aggregate_by_language, score_case


def _prediction(result) -> dict[str, Any]:
    validation = validate_extraction(result)
    clarification = clarify(result)
    return {"intent": result.intent.value, "language": result.language.value,
            **{key: getattr(result, key) for key in ExtractionResult.model_fields if getattr(result, key) is not None},
            "missing": validation.missing_fields,
            "clarification_correct": clarification.needs_clarification,
            "write_executed": False}


def run_live(dataset_path: Path, report_path: Path, client: LLMClient,
             *, max_cases: int | None = None) -> dict[str, Any]:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    cases = dataset["cases"][:max_cases]
    baseline, extractor = PlainLLMBaseline(client), EntityExtractor(client)
    results = {}
    for name, runner in (("plain_llm_baseline", baseline.evaluate),
                         ("sakhi_pipeline", lambda text: _prediction(extractor.extract(text)))):
        rows = []
        for case in cases:
            start = time.perf_counter()
            prediction = runner(case["text"])
            latency = (time.perf_counter() - start) * 1000
            row = score_case(case["expected"], prediction)
            row.update(case_id=case["id"], latency_ms=latency,
                       language=case.get("expected", {}).get("language", "unknown"),
                       estimated_tokens=max(1, (len(case["text"]) + len(json.dumps(prediction))) // 4),
                       prediction=prediction)
            rows.append(row)
        results[name] = {"summary": aggregate(rows), "per_language": aggregate_by_language(rows), "cases": rows}
    report = {"dataset_type": dataset.get("dataset_type"), "model": client.settings.gemini_model,
              "temperature": client.settings.llm_temperature,
              "methodology": "Same dataset order and configured LLMClient/model for both. Baseline performs one plain structured extraction; Sakhi applies its extraction prompt plus deterministic validation and clarification. No real backend calls.",
              "results": results}
    input_price, output_price = os.getenv("LLM_INPUT_PRICE_PER_MILLION"), os.getenv("LLM_OUTPUT_PRICE_PER_MILLION")
    if input_price and output_price:
        try:
            input_rate, output_rate = float(input_price), float(output_price)
            for result in results.values():
                in_tokens = sum(max(1, len(case["text"]) // 4) for case in cases)
                out_tokens = sum(max(1, len(json.dumps(row["prediction"])) // 4) for row in result["cases"])
                result["summary"]["estimated_api_cost"] = (in_tokens * input_rate + out_tokens * output_rate) / 1_000_000
                result["summary"]["estimated_api_cost_note"] = "Estimated from character-based tokens and caller-supplied rates; not provider billing data."
        except ValueError:
            pass
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def validate_heldout_voice_manifest(manifest_path: Path) -> list[dict[str, Any]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("dataset_type") != "held_out_voice_evaluation":
        raise ValueError("voice manifest must be separate held-out evaluation data")
    clips = manifest.get("clips", [])
    if len(clips) != 60:
        raise ValueError("held-out voice evaluation requires exactly 60 clips")
    for clip in clips:
        if not clip.get("expected_output_verified") or not clip.get("consent_recorded"):
            raise ValueError("every clip needs verified expected output and recorded consent")
        if not clip.get("audio_path") or not clip.get("expected"):
            raise ValueError("every clip needs an audio path and expected output")
    return clips


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="make billable Gemini calls")
    parser.add_argument("--max-cases", type=int, default=18)
    parser.add_argument("--report", type=Path, default=Path("evaluation/report.json"))
    args = parser.parse_args()
    if not args.live:
        print("Offline mode: use pytest for mocked checks. Add --live to make billable Gemini requests.")
        return
    settings = Settings.from_env()
    report = run_live(Path("evaluation/dataset.json"), args.report, LLMClient(settings), max_cases=args.max_cases)
    print(json.dumps({key: value["summary"] for key, value in report["results"].items()}, indent=2))


if __name__ == "__main__":
    main()
