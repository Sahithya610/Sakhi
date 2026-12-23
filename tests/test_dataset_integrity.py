import json
from pathlib import Path

import pytest

from evaluation.dataset_integrity import DatasetIntegrityError, load_and_validate_dataset, validate_dataset

DATA = Path("evaluation/dataset_phase12a3_unseen.json")

def test_repaired_unseen_dataset_is_valid_utf8_and_expected_entities_are_readable():
    dataset = load_and_validate_dataset(DATA)
    assert len(dataset["cases"]) == 13
    repaired = [case for case in dataset["cases"] if case.get("repair_note")]
    assert len(repaired) == 10
    assert all("????" not in case["text"] for case in repaired)
    assert all("?" not in str(case["expected"].get("item", "")) for case in repaired)

def test_integrity_rejects_replacement_mojibake_and_corrupt_entity():
    base = {"cases": [{"id": "x", "language": "ta", "text": "hello?", "expected": {"language": "ta", "item": "??"}}]}
    with pytest.raises(DatasetIntegrityError, match="corrupted expected"):
        validate_dataset(base)
    base["cases"][0]["text"] = "� text"
    base["cases"][0]["expected"]["item"] = "jars"
    with pytest.raises(DatasetIntegrityError, match="replacement"):
        validate_dataset(base)
    base["cases"][0]["text"] = "à°broken"
    with pytest.raises(DatasetIntegrityError, match="mojibake"):
        validate_dataset(base)

def test_integrity_rejects_question_runs_and_language_mismatch_but_accepts_punctuation_and_transliteration():
    with pytest.raises(DatasetIntegrityError, match="question-mark run"):
        validate_dataset({"cases": [{"id":"x", "language":"hi", "text":"?????", "expected":{"language":"hi"}}]})
    with pytest.raises(DatasetIntegrityError, match="differs"):
        validate_dataset({"cases": [{"id":"x", "language":"te", "text":"Ninna jars ammanu?", "expected":{"language":"en"}}]})
    validate_dataset({"cases": [{"id":"x", "language":"code_mixed", "text":"Ninna 10 pickle jars ammanu?", "expected":{"language":"code_mixed"}}]})

def test_existing_evaluation_datasets_are_readable_when_they_are_dataset_files():
    for path in Path("evaluation").glob("dataset*.json"):
        if "report" in path.name:
            continue
        load_and_validate_dataset(path)
