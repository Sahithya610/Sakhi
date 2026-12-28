"""Offline rescoring of saved provider predictions; makes no model requests."""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

from evaluation.activity_provider_benchmark import _mean, _payment_score


def rescore_saved_report(source_report: Path, dataset_path: Path,
                         output_path: Path) -> dict[str, Any]:
    source_report = source_report.resolve()
    output_path = output_path.resolve()
    if source_report == output_path:
        raise ValueError("offline rescoring must write a separate report")
    report = json.loads(source_report.read_text(encoding="utf-8"))
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    expected_by_id = {case["id"]: case for case in dataset["cases"]}
    rescored = copy.deepcopy(report)
    previous = report.get("metrics", {}).get("payment_correct")
    scored: list[float] = []

    for row in rescored.get("cases", []):
        case = expected_by_id.get(row.get("case_id"))
        if case is None:
            raise ValueError("saved report and dataset case IDs do not match")
        expected = case["expected"].get("activities", [])
        actual = (row.get("actual") or {}).get("activities", [])
        old_case_value = row.get("metrics", {}).get("payment_correct")
        value = _payment_score(expected, actual, case["input"]) if row.get("actual") else None
        row["offline_rescore_previous_payment_correct"] = old_case_value
        row.setdefault("metrics", {})["payment_correct"] = value
        if value is not None:
            scored.append(float(value))

    rescored.setdefault("metrics", {})["payment_correct"] = _mean(scored)
    rescored["report_kind"] = "offline_rescored_saved_predictions"
    rescored["live_requests_made_for_rescore"] = False
    rescored["rescore"] = {
        "source_report": str(source_report),
        "dataset": str(dataset_path.resolve()),
        "metric": "payment_correct",
        "previous_value": previous,
        "rescored_value": rescored["metrics"]["payment_correct"],
        "reason": (
            "Backend calculate_sale treats payment null and payment='unknown' as missing "
            "only when the utterance and expected fields contain no settlement information."
        ),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(rescored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return rescored


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-report", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = rescore_saved_report(args.source_report, args.dataset, args.output)
    print(json.dumps({"report_kind": report["report_kind"],
                      "live_requests_made_for_rescore": False,
                      "metrics": report["metrics"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
