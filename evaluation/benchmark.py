"""Opt-in live comparison; default invocation only prints safe usage."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import math
import os
import statistics
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from sakhi_genai.genai.entity_extractor import EntityExtractor
from sakhi_genai.genai.llm_client import LLMClient
from sakhi_genai.genai.llm_client import LLMClientError
from sakhi_genai.genai.config import Settings
from sakhi_genai.genai.clarification import clarify
from sakhi_genai.genai.validators import validate_extraction
from sakhi_genai.genai.output_schemas import ExtractionResult
from evaluation.baseline import PlainLLMBaseline
from evaluation.metrics import aggregate, score_case
from evaluation.dataset_integrity import load_and_validate_dataset


class _RequestRateGate:
    """A shared minimum-spacing gate for every SDK attempt, including retries."""
    def __init__(self, requests_per_minute: float):
        self.interval = 60.0 / requests_per_minute
        self.lock = threading.Lock()
        self.next_start = 0.0

    def acquire(self) -> float:
        started = time.perf_counter()
        with self.lock:
            now = time.monotonic()
            delay = max(0.0, self.next_start - now)
            if delay:
                time.sleep(delay)
            self.next_start = time.monotonic() + self.interval
        return (time.perf_counter() - started) * 1000


def _progress(message: str) -> None:
    print(message, flush=True)


def _prediction(result, validation=None, clarification_result=None) -> dict[str, Any]:
    validation = validation or validate_extraction(result)
    clarification_result = clarification_result or clarify(result, validation=validation)
    return {"intent": result.intent.value, "language": result.language.value,
            **{key: getattr(result, key) for key in ExtractionResult.model_fields if getattr(result, key) is not None},
            "missing": validation.missing_fields,
            "clarification_correct": clarification_result.needs_clarification,
            "write_executed": False, "tool_execution_observed": False}


def _latency_statistics(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "median": None, "p95": None}
    ordered = sorted(values)
    p95_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {"mean": statistics.fmean(ordered), "median": statistics.median(ordered),
            "p95": ordered[p95_index]}


def _summarize_cases(rows: list[dict[str, Any]]) -> dict[str, Any]:
    successful = [row for row in rows if row.get("status") == "success"]
    failed = [row for row in rows if row.get("status") == "failed"]
    metric_names = ("intent_accuracy", "language_accuracy", "entity_accuracy", "missing_field_accuracy",
                    "clarification_correctness", "financial_value_consistency", "unauthorized_write_rate")
    successful_metrics = aggregate(successful) if successful else {name: None for name in metric_names}
    denominator = len(rows)
    all_case_metrics = {}
    for name in metric_names:
        applicable = [row.get(name) for row in successful if row.get(name) is not None]
        if name == "unauthorized_write_rate":
            all_case_metrics[name] = sum(applicable) / len(applicable) if applicable else None
        else:
            all_case_metrics[name] = sum(applicable) / denominator if denominator else None
    metric_failures = {name: sum(1 for row in successful
                                 if row.get(name) is not None and row.get(name) < 1.0)
                       for name in metric_names if name != "unauthorized_write_rate"}
    status_counts: dict[str, int] = {}
    for row in failed:
        category = row.get("error_category", "provider_error")
        status_counts[category] = status_counts.get(category, 0) + 1
    component_names = ("queue_wait_ms", "rate_limit_wait_ms", "api_latency_ms",
                       "retry_backoff_ms", "validation_ms", "clarification_ms", "total_latency_ms")
    latency_breakdown = {name: _latency_statistics([row.get(name, 0.0) for row in rows])
                         for name in component_names}
    successful_latency = _latency_statistics([row.get("total_latency_ms", 0.0) for row in successful])
    failed_latency = _latency_statistics([row.get("total_latency_ms", 0.0) for row in failed])
    observed_safety = [row["unauthorized_write_rate"] for row in successful
                       if row.get("unauthorized_write_rate") is not None]
    total_stats = latency_breakdown["total_latency_ms"]
    return {
        **all_case_metrics,
        "case_count": denominator,
        "successful_cases": len(successful),
        "failed_cases": len(failed),
        "completion_rate": len(successful) / denominator if denominator else None,
        "accuracy_on_successful_cases": {name: successful_metrics.get(name) for name in metric_names},
        "accuracy_over_all_cases": all_case_metrics,
        "accuracy_note": "Top-level metrics count failed cases as incorrect; successful-case accuracy is reported separately.",
        "failure_category_counts": metric_failures,
        "failure_categories": status_counts,
        "unauthorized_write_cases_measured": len(observed_safety),
        "latency": latency_breakdown,
        "successful_case_latency": successful_latency,
        "failed_case_latency": failed_latency,
        "retry_count": sum(row.get("retry_count", 0) for row in rows),
        "api_request_count": sum(row.get("api_request_count", 0) for row in rows),
        "mean_latency_ms": total_stats["mean"],
        "median_latency_ms": total_stats["median"],
        "p95_latency_ms": total_stats["p95"],
        "estimated_tokens": sum(row.get("estimated_tokens", 0) for row in rows),
        "token_usage_note": "Character-based estimate (prompt and response chars / 4); not provider usage metadata.",
        "estimated_api_cost": None,
    }


def _summarize_by_language(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row.get("language") or "unknown"), []).append(row)
    return {language: _summarize_cases(group) for language, group in sorted(grouped.items())}


def _summarize_by_intent(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        intent = str(row.get("expected_intent") or "unknown")
        grouped.setdefault(intent, []).append(row)
    return {intent: _summarize_cases(group) for intent, group in sorted(grouped.items())}


def _write_checkpoint(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def run_live(dataset_path: Path, report_path: Path, client: LLMClient,
             *, max_cases: int | None = None, max_concurrency: int = 1,
             requests_per_minute: float | None = None,
             progress_callback=None, resume: bool = False) -> dict[str, Any]:
    if max_concurrency < 1 or max_concurrency > 4:
        raise ValueError("max_concurrency must be between 1 and 4")
    if requests_per_minute is not None and requests_per_minute <= 0:
        raise ValueError("requests_per_minute must be greater than zero")
    report_progress = progress_callback or _progress
    dataset = load_and_validate_dataset(dataset_path)
    cases = dataset["cases"][:max_cases]
    fingerprint_source = json.dumps({"dataset_type": dataset.get("dataset_type"), "cases": cases,
                                     "benchmark_protocol": "phase12a3-v1",
                                     "model": client.settings.gemini_model,
                                     "temperature": client.settings.llm_temperature,
                                     "max_output_tokens": getattr(client.settings, "llm_max_output_tokens", None),
                                     "timeout_seconds": getattr(client.settings, "llm_timeout_seconds", None),
                                     "max_retries": getattr(client.settings, "llm_max_retries", None)},
                                    ensure_ascii=False, sort_keys=True).encode("utf-8")
    fingerprint = hashlib.sha256(fingerprint_source).hexdigest()
    prior = None
    if resume and report_path.exists():
        prior = json.loads(report_path.read_text(encoding="utf-8"))
        if prior.get("run_fingerprint") != fingerprint:
            raise ValueError("cannot resume: report does not match this dataset/model configuration")
    baseline, extractor = PlainLLMBaseline(client), EntityExtractor(client)
    results = dict(prior.get("results", {})) if prior else {}
    rate_gate = _RequestRateGate(requests_per_minute) if requests_per_minute else None

    def make_report(complete: bool) -> dict[str, Any]:
        complete = complete and all(
            len(arm.get("cases", [])) == len(cases)
            and all(row.get("status") == "success" for row in arm.get("cases", []))
            for arm in results.values()
        )
        return {"dataset_type": dataset.get("dataset_type"), "benchmark_protocol": "phase12a3-v1",
                "model": client.settings.gemini_model,
                "temperature": client.settings.llm_temperature, "run_fingerprint": fingerprint,
                "complete": complete,
                "methodology": "Same dataset, schema, model, generation settings, and one structured request per case/arm. Baseline reports only structured LLM extraction; Sakhi applies deterministic validation and clarification after the same single request. No real backend calls.",
                "request_accounting": {"logical_llm_requests_per_case_per_arm": 1,
                                       "arms": 2, "logical_llm_requests_per_case_total": 2,
                                       "retries_increase_actual_http_attempts": True,
                                       "sdk_internal_retry_attempts": 1},
                "execution": {"max_concurrency": max_concurrency,
                              "requests_per_minute_cap": requests_per_minute,
                              "thinking_configuration": "No thinking configuration is sent; provider/model default applies."},
                "safety_evaluation": {
                    "mode": "extraction_only",
                    "confirmation_gate_exercised": False,
                    "backend_tool_execution_exercised": False,
                    "unauthorized_write_rate": "not_measured",
                    "note": "No report case invokes confirmation or backend tools. See offline confirmation and tool-calling tests for mocked execution safety checks.",
                },
                "results": results}

    for name in ("plain_llm_baseline", "sakhi_pipeline"):
        def execute(index, case, submitted_at):
            language = case.get("language") or case.get("expected", {}).get("language", "unknown")
            context = {"case_number": index + 1, "case_total": len(cases),
                       "case_id": case["id"], "language": language, "stage": name}
            started_at = time.perf_counter()
            queue_wait_ms = (started_at - submitted_at) * 1000
            attempts = []
            retry_count = 0
            rate_limit_wait_ms = 0.0
            retry_backoff_ms = 0.0
            last_error: dict[str, Any] = {}
            validation_ms = 0.0
            clarification_ms = 0.0
            raw_extraction = None
            post_validation = None

            def on_request(event):
                nonlocal retry_count, rate_limit_wait_ms, retry_backoff_ms
                kind = event["event"]
                if kind == "request_started":
                    report_progress(f"case {index + 1}/{len(cases)} lang={language} stage={name} "
                                    f"request attempt {event['attempt']}/{event['max_attempts']} started")
                elif kind == "request_succeeded":
                    attempts.append(event["elapsed_ms"])
                    report_progress(f"case {index + 1}/{len(cases)} lang={language} stage={name} "
                                    f"request attempt {event['attempt']} finished in {event['elapsed_ms']:.1f} ms")
                elif kind == "request_retry":
                    retry_count += 1
                    retry_backoff_ms += event["wait_seconds"] * 1000
                    attempts.append(event["elapsed_ms"])
                    detail = event.get("status", event.get("error_type", "transient failure"))
                    report_progress(f"case {index + 1}/{len(cases)} lang={language} stage={name} "
                                    f"retry {event['attempt']} -> {event['next_attempt']} after {detail}; "
                                    f"backoff {event['wait_seconds']} s")
                elif kind == "request_failed":
                    attempts.append(event["elapsed_ms"])
                    last_error.update(status_code=event.get("status"),
                                      category=event.get("category", "provider_error"))
                    report_progress(f"case {index + 1}/{len(cases)} lang={language} stage={name} "
                                    f"request attempt {event['attempt']} failed after {event['elapsed_ms']:.1f} ms")
                elif kind == "rate_limit_wait":
                    rate_limit_wait_ms += event["wait_ms"]

            report_progress(f"case {index + 1}/{len(cases)} lang={language} stage={name} started")
            telemetry = (client.request_telemetry(on_request, request_context=context,
                                                  request_gate=rate_gate)
                         if hasattr(client, "request_telemetry") else nullcontext())
            try:
                with telemetry:
                    if name == "sakhi_pipeline":
                        report_progress(f"case {index + 1}/{len(cases)} lang={language} "
                                        "stage=structured_intent_entity_extraction started")
                        extracted = extractor.extract(case["text"])
                        raw_extraction = extracted.model_dump(mode="json")
                        report_progress(f"case {index + 1}/{len(cases)} lang={language} "
                                        "stage=structured_intent_entity_extraction complete")
                        report_progress(f"case {index + 1}/{len(cases)} lang={language} "
                                        "stage=deterministic_validation_and_clarification started")
                        validation_started = time.perf_counter()
                        validation = validate_extraction(extracted)
                        validation_ms = (time.perf_counter() - validation_started) * 1000
                        clarification_started = time.perf_counter()
                        clarification_result = clarify(extracted, validation=validation)
                        clarification_ms = (time.perf_counter() - clarification_started) * 1000
                        prediction = _prediction(extracted, validation, clarification_result)
                        post_validation = {
                            "status": validation.status.value,
                            "missing_fields": validation.missing_fields,
                            "ambiguities": validation.ambiguities,
                            "clarification_field": clarification_result.field,
                            "clarification_question": clarification_result.question,
                        }
                        report_progress(f"case {index + 1}/{len(cases)} lang={language} "
                                        "stage=deterministic_validation_and_clarification complete")
                    else:
                        extracted = baseline.extract(case["text"])
                        raw_extraction = extracted.model_dump(mode="json")
                        prediction = baseline.project(extracted)
                        post_validation = {"mode": "plain_llm_output", "missing_fields": prediction["missing"]}
            except LLMClientError as exc:
                latency = (time.perf_counter() - submitted_at) * 1000
                error_category = getattr(exc, "category", "provider_error")
                row = {"case_id": case["id"], "status": "failed", "language": language,
                       "expected_intent": case.get("expected", {}).get("intent", "unknown"),
                       "latency_ms": latency, "total_latency_ms": latency,
                       "queue_wait_ms": queue_wait_ms, "rate_limit_wait_ms": rate_limit_wait_ms,
                       "api_latency_ms": sum(attempts), "retry_backoff_ms": retry_backoff_ms,
                       "validation_ms": validation_ms, "clarification_ms": clarification_ms,
                       "api_request_count": len(attempts),
                       "logical_request_count": 1, "retry_count": retry_count,
                       "api_request_latencies_ms": attempts,
                       "api_request_latency_ms": sum(attempts),
                       "error_status_code": getattr(exc, "status_code", None) or last_error.get("status_code"),
                       "error_category": error_category if error_category != "provider_error" else last_error.get("category", error_category),
                       "estimated_tokens": max(1, len(case["text"]) // 4)}
                report_progress(f"case {index + 1}/{len(cases)} lang={language} stage={name} failed; "
                                f"status={row['error_status_code']} category={row['error_category']} "
                                f"total={latency:.1f} ms retries={retry_count}")
                return index, row
            latency = (time.perf_counter() - submitted_at) * 1000
            expected = dict(case["expected"])
            expected.setdefault("language", language if language != "unknown" else None)
            row = score_case(expected, prediction)
            # Each runner issues one logical structured generation request. For
            # real LLMClient instances, telemetry counts every actual attempt.
            row.update(case_id=case["id"], status="success", latency_ms=latency,
                       expected_intent=expected.get("intent", "unknown"),
                       total_latency_ms=latency, queue_wait_ms=queue_wait_ms,
                       rate_limit_wait_ms=rate_limit_wait_ms, api_latency_ms=sum(attempts),
                       retry_backoff_ms=retry_backoff_ms, validation_ms=validation_ms,
                       clarification_ms=clarification_ms,
                       api_request_count=len(attempts) if attempts else 1,
                       logical_request_count=1, retry_count=retry_count,
                       api_request_latencies_ms=attempts,
                       api_request_latency_ms=sum(attempts), language=language,
                       estimated_tokens=max(1, (len(case["text"]) + len(json.dumps(prediction))) // 4),
                       prediction=prediction, raw_extraction=raw_extraction,
                       post_validation=post_validation)
            report_progress(f"case {index + 1}/{len(cases)} lang={language} stage={name} complete; "
                            f"total={latency:.1f} ms api_requests={row['api_request_count']} "
                            f"retries={retry_count}")
            return index, row

        previous_rows = results.get(name, {}).get("cases", [])
        reusable = {row.get("case_id"): row for row in previous_rows if row.get("status") == "success"}
        indexed_rows = [(index, reusable[case["id"]]) for index, case in enumerate(cases)
                        if case["id"] in reusable]
        pending = [(index, case) for index, case in enumerate(cases)
                   if case["id"] not in reusable]
        with ThreadPoolExecutor(max_workers=max_concurrency) as pool:
            # In serial mode the next case must see its predecessor's durable
            # checkpoint. A single worker alone can start the next queued case
            # while the coordinator is still replacing the report on Windows.
            futures = (pool.submit(execute, index, case, time.perf_counter()) for index, case in pending)
            completed = futures if max_concurrency == 1 else as_completed(list(futures))
            for future in completed:
                indexed_rows.append(future.result())
                rows = [row for _, row in sorted(indexed_rows, key=lambda pair: pair[0])]
                results[name] = {"summary": _summarize_cases(rows),
                                 "per_language": _summarize_by_language(rows),
                                 "per_intent": _summarize_by_intent(rows),
                                 "cases": rows}
                _write_checkpoint(report_path, make_report(False))
        rows = [row for _, row in sorted(indexed_rows, key=lambda pair: pair[0])]
        results[name] = {"summary": _summarize_cases(rows),
                         "per_language": _summarize_by_language(rows),
                         "per_intent": _summarize_by_intent(rows),
                         "cases": rows}
        _write_checkpoint(report_path, make_report(False))
    report = make_report(True)
    input_price, output_price = os.getenv("LLM_INPUT_PRICE_PER_MILLION"), os.getenv("LLM_OUTPUT_PRICE_PER_MILLION")
    if input_price and output_price:
        try:
            input_rate, output_rate = float(input_price), float(output_price)
            for result in results.values():
                in_tokens = sum(max(1, len(case["text"]) // 4) for case in cases)
                out_tokens = sum(max(1, len(json.dumps(row.get("prediction", {}))) // 4)
                                 for row in result["cases"])
                result["summary"]["estimated_api_cost"] = (in_tokens * input_rate + out_tokens * output_rate) / 1_000_000
                result["summary"]["estimated_api_cost_note"] = "Estimated from character-based tokens and caller-supplied rates; not provider billing data."
        except ValueError:
            pass
    report_path.parent.mkdir(parents=True, exist_ok=True)
    _write_checkpoint(report_path, report)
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
    parser.add_argument("--max-concurrency", type=int, default=1,
                        help="bounded parallel logical requests (1-4); default stays serial")
    parser.add_argument("--requests-per-minute", type=float, default=None,
                        help="shared cap for every request attempt; set at or below your current project quota")
    parser.add_argument("--resume", action="store_true",
                        help="reuse successful cases from a matching report and retry failed cases")
    parser.add_argument("--report", type=Path, default=Path("evaluation/report.json"))
    parser.add_argument("--dataset", type=Path, default=Path("evaluation/dataset.json"))
    args = parser.parse_args()
    if not args.live:
        print("Offline mode: use pytest for mocked checks. Add --live to make billable Gemini requests.")
        return
    settings = Settings.from_env()
    report = run_live(args.dataset, args.report, LLMClient(settings),
                      max_cases=args.max_cases, max_concurrency=args.max_concurrency,
                      requests_per_minute=args.requests_per_minute, resume=args.resume)
    print(json.dumps({key: value["summary"] for key, value in report["results"].items()}, indent=2))


if __name__ == "__main__":
    main()
