"""Preflight checks for UTF-8 multilingual evaluation datasets."""

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from sakhi_genai.genai.language_registry import LANGUAGES


class DatasetIntegrityError(ValueError):
    pass


_QUESTION_RUN = re.compile(r"\?{4,}")
_MOJIBAKE_MARKERS = ("Ã", "Â", "à°", "à¤", "à®", "à²", "à´", "à¦", "àª", "à¬", "à¨")
_SCRIPT_RANGES = {
    "te": ((0x0C00, 0x0C7F),), "hi": ((0x0900, 0x097F),),
    "ta": ((0x0B80, 0x0BFF),), "kn": ((0x0C80, 0x0CFF),),
    "ml": ((0x0D00, 0x0D7F),), "mr": ((0x0900, 0x097F),),
    "bn": ((0x0980, 0x09FF),), "gu": ((0x0A80, 0x0AFF),),
    "or": ((0x0B00, 0x0B7F),), "pa": ((0x0A00, 0x0A7F),),
}


def _strings(value: Any, path: str = ""):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _strings(child, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _strings(child, f"{path}[{index}]")


def _contains_script(text: str, language: str) -> bool:
    ranges = _SCRIPT_RANGES.get(language, ())
    return any(low <= ord(char) <= high for char in text for low, high in ranges)


def validate_dataset(dataset: dict[str, Any]) -> None:
    errors: list[str] = []
    cases = dataset.get("cases")
    if not isinstance(cases, list):
        raise DatasetIntegrityError("dataset must contain a cases array")
    seen: set[str] = set()
    for index, case in enumerate(cases):
        prefix = f"case[{index}]"
        if not isinstance(case, dict):
            errors.append(f"{prefix}: expected object")
            continue
        case_id = str(case.get("id", prefix))
        if case_id in seen:
            errors.append(f"{case_id}: duplicate id")
        seen.add(case_id)
        expected = case.get("expected")
        language = case.get("language") or (expected.get("language") if isinstance(expected, dict) else None)
        if language is not None and language not in {*LANGUAGES, "code_mixed", "unknown"}:
            errors.append(f"{case_id}: unsupported language label {language!r}")
        if not isinstance(expected, dict):
            errors.append(f"{case_id}: expected labels must be an object")
            continue
        if case.get("language") is not None and expected.get("language") is not None and expected["language"] != case["language"]:
            errors.append(f"{case_id}: language label differs from expected.language")
        for field, text in _strings({"text": case.get("text"), "expected": expected}):
            if "\ufffd" in text:
                errors.append(f"{case_id}.{field}: Unicode replacement character")
            if any(marker in text for marker in _MOJIBAKE_MARKERS):
                errors.append(f"{case_id}.{field}: likely UTF-8 mojibake")
            # A run of four+ ASCII question marks is not ordinary punctuation.
            # Any two-character run inside an expected named entity is also
            # rejected because it usually means the name was irreversibly lost.
            if _QUESTION_RUN.search(text) or (field.startswith("expected.") and _QUESTION_RUN.search(text)):
                errors.append(f"{case_id}.{field}: unexpected ASCII question-mark run")
            if (field.startswith("expected.") and language in _SCRIPT_RANGES
                    and re.search(r"\?{2,}", text)):
                errors.append(f"{case_id}.{field}: corrupted expected regional-language value")
        utterance = case.get("text")
        if not isinstance(utterance, str) or not utterance.strip():
            errors.append(f"{case_id}: missing utterance")
        elif language in _SCRIPT_RANGES and _contains_script(utterance, language):
            # Script check only detects a clear conflict; Latin transliteration
            # and code mixing are intentionally left valid.
            for other in _SCRIPT_RANGES:
                same_script = {language, other} <= {"hi", "mr"}
                if other != language and not same_script and _contains_script(utterance, other):
                    errors.append(f"{case_id}: script conflicts with language label {language!r}")
                    break
    if errors:
        raise DatasetIntegrityError("Dataset integrity check failed: " + "; ".join(errors))


def load_and_validate_dataset(path: Path) -> dict[str, Any]:
    try:
        dataset = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetIntegrityError(f"cannot read UTF-8 JSON dataset: {path}") from exc
    validate_dataset(dataset)
    return dataset
