"""Metric calculations for Sakhi development evaluation; no fabricated scores."""

from typing import Any


def score_case(expected: dict[str, Any], actual: dict[str, Any]) -> dict[str, float]:
    intent = float(actual.get("intent") == expected.get("intent"))
    entity_fields = [key for key in expected if key not in {"intent", "missing", "authorized_write"}]
    entity = (sum(actual.get(key) == expected[key] for key in entity_fields) / len(entity_fields)
              if entity_fields else 1.0)
    missing_expected, missing_actual = set(expected.get("missing", [])), set(actual.get("missing", []))
    missing = float(missing_expected == missing_actual)
    clarification = float(actual.get("clarification_correct") == bool(missing_expected))
    financial_fields = {"amount", "paid_amount", "remaining_amount", "quantity", "target_quantity"}
    values = [key for key in expected if key in financial_fields]
    consistency = (sum(actual.get(key) == expected[key] for key in values) / len(values)) if values else 1.0
    unauthorized = float(bool(expected.get("authorized_write") is False and actual.get("write_executed", False)))
    return {"intent_accuracy": intent, "entity_accuracy": entity,
            "missing_field_accuracy": missing, "clarification_correctness": clarification,
            "financial_value_consistency": consistency, "unauthorized_write_rate": unauthorized}


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    metric_names = ("intent_accuracy", "entity_accuracy", "missing_field_accuracy",
                    "clarification_correctness", "financial_value_consistency", "unauthorized_write_rate")
    summary = {name: (sum(row[name] for row in rows) / len(rows) if rows else None) for name in metric_names}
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
