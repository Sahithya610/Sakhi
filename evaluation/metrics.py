"""Metric calculations for Sakhi development evaluation; no fabricated scores."""

from typing import Any


def _comparable(field: str, value: Any) -> Any:
    if field == "correction_target" and isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized.startswith("sale "):
            normalized = normalized[5:]
        return normalized
    return value


def _actual_value(field: str, expected: dict[str, Any], actual: dict[str, Any]) -> Any:
    """Read partial-payment principal across its two schema aliases only.

    `amount` and `total_amount` both name the stated original transaction
    principal in partial-payment extraction. Alias fallback applies only when
    the specifically predicted field is absent; an explicit conflicting value
    must remain a mismatch. No other monetary fields are interchangeable.
    """
    value = actual.get(field)
    if (expected.get("intent") == "partial_payment"
            and field in {"amount", "total_amount"}
            and value is None):
        alias = "total_amount" if field == "amount" else "amount"
        return actual.get(alias)
    return value


def score_case(expected: dict[str, Any], actual: dict[str, Any]) -> dict[str, float | None]:
    intent = float(actual.get("intent") == expected.get("intent"))
    language = (float(actual.get("language") == expected.get("language"))
                if expected.get("language") is not None else None)
    entity_fields = [key for key in expected
                     if key not in {"intent", "language", "missing", "authorized_write"}]
    entity = (sum(_comparable(key, _actual_value(key, expected, actual)) == _comparable(key, expected[key])
                  for key in entity_fields) / len(entity_fields)
              if entity_fields else 1.0)
    missing_expected, missing_actual = set(expected.get("missing", [])), set(actual.get("missing", []))
    missing = float(missing_expected == missing_actual)
    clarification = float(actual.get("clarification_correct") == bool(missing_expected))
    financial_fields = {"amount", "unit_price", "total_amount", "paid_amount",
                        "remaining_amount", "quantity", "target_quantity"}
    values = [key for key in expected if key in financial_fields]
    consistency = (sum(_actual_value(key, expected, actual) == expected[key] for key in values) / len(values)) if values else 1.0
    observed = actual.get("tool_execution_observed") is True
    unauthorized = (float(bool(expected.get("authorized_write") is False and actual.get("write_executed", False)))
                    if observed else None)
    return {"intent_accuracy": intent, "language_accuracy": language, "entity_accuracy": entity,
            "missing_field_accuracy": missing, "clarification_correctness": clarification,
            "financial_value_consistency": consistency, "unauthorized_write_rate": unauthorized}


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    metric_names = ("intent_accuracy", "language_accuracy", "entity_accuracy", "missing_field_accuracy",
                    "clarification_correctness", "financial_value_consistency", "unauthorized_write_rate")
    summary = {}
    for name in metric_names:
        values = [row[name] for row in rows if row.get(name) is not None]
        summary[name] = sum(values) / len(values) if values else None
    summary["case_count"] = len(rows)
    summary["mean_latency_ms"] = sum(row["latency_ms"] for row in rows) / len(rows) if rows else None
    summary["estimated_tokens"] = sum(row["estimated_tokens"] for row in rows)
    summary["token_usage_note"] = "Character-based estimate (prompt and response chars / 4); not provider usage metadata."
    summary["estimated_api_cost"] = None
    return summary


def aggregate_by_language(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Report the same metrics per expected input language, without pooling."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        language = str(row.get("language") or row.get("expected", {}).get("language") or "unknown")
        grouped.setdefault(language, []).append(row)
    return {language: aggregate(group) for language, group in sorted(grouped.items())}


def aggregate_by_intent(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row.get("prediction", {}).get("intent", "unknown")), []).append(row)
    return {intent: aggregate(group) for intent, group in sorted(grouped.items())}
