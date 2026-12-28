"""Explicit launcher for the 8-case authenticated Gemini smoke test.

No live API request is possible unless the caller supplies ``--live``. Normal
pytest does not call this script and the test itself is skipped by default.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
RUNNER_TOKEN = "sakhi-phase12d6-explicit-live-runner"
DEFAULT_REPORT = ROOT / "evaluation" / "phase12d6_live_gemini_smoke.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true",
        help="explicitly enable actual Gemini requests through the authenticated backend",
    )
    parser.add_argument("--max-cases", type=int, default=8)
    parser.add_argument("--rpm", type=int, default=5)
    parser.add_argument(
        "--case-ids",
        help="comma-separated selected dataset IDs; limits live requests to these cases",
    )
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args(argv)
    if not args.live:
        parser.error("actual Gemini requests require the explicit --live flag")
    if not 1 <= args.max_cases <= 8:
        parser.error("--max-cases must be between 1 and 8")
    if not 1 <= args.rpm <= 5:
        parser.error("--rpm must be between 1 and 5")
    case_ids = None
    if args.case_ids:
        dataset = ROOT / "evaluation" / "dataset_phase12d6_live_smoke.json"
        allowed = [case["id"] for case in json.loads(dataset.read_text(encoding="utf-8"))["cases"]]
        case_ids = [value.strip() for value in args.case_ids.split(",") if value.strip()]
        if (
            not case_ids
            or len(case_ids) > args.max_cases
            or len(set(case_ids)) != len(case_ids)
            or any(value not in allowed for value in case_ids)
        ):
            parser.error("--case-ids must be unique known case IDs and fit within --max-cases")

    report = args.report if args.report.is_absolute() else ROOT / args.report
    if report.exists():
        parser.error("refusing to overwrite an existing report; choose a new --report path")

    environment = os.environ.copy()
    environment["SAKHI_LIVE_GEMINI_RUNNER"] = RUNNER_TOKEN
    environment["SAKHI_LIVE_GEMINI_MAX_CASES"] = str(args.max_cases)
    environment["SAKHI_LIVE_GEMINI_RPM"] = str(args.rpm)
    if case_ids:
        environment["SAKHI_LIVE_GEMINI_CASE_IDS"] = ",".join(case_ids)
    else:
        environment.pop("SAKHI_LIVE_GEMINI_CASE_IDS", None)
    environment["SAKHI_LIVE_GEMINI_REPORT_PATH"] = str(report.resolve())
    environment["TEST_DB_NAME"] = "sakhi_test"
    existing_pythonpath = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(
        value for value in (str(ROOT), str(BACKEND), existing_pythonpath) if value
    )

    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-s",
        "tests/test_live_gemini_conversation.py::test_controlled_authenticated_live_smoke",
    ]
    print("Running the explicitly requested synthetic Gemini smoke test.", flush=True)
    print(f"Model and credential values will not be printed. Report: {report}", flush=True)
    completed = subprocess.run(command, cwd=BACKEND, env=environment, check=False)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
