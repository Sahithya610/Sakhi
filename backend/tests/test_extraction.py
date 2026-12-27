"""Provider-neutral fixtures. No application, credentials or database required."""
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.extraction import ActivityBatch, OperationProposal
from app.services.extraction import prepare_batch, resolve_time

STAMP = datetime.fromisoformat("2026-01-01T00:30:00+00:00")
SOURCE = SimpleNamespace(id=uuid4(), created_at=STAMP)
PRODUCT = SimpleNamespace(id=uuid4(), name="Pickle", unit="jar", is_active=True)
JARS = dict(product_name="Pickle", unit="jar", date_reference="yesterday")
SALE = dict(**JARS, intent="sale", quantity=12, unit_price=130, payment="cash")


def batch(*activities):
    return {"language": "te-IN", "activities": list(activities)}


def prepare(*activities, products=None):
    return prepare_batch(ActivityBatch.model_validate(batch(*activities)), SOURCE,
                         [PRODUCT] if products is None else products, "Asia/Kolkata")


@pytest.mark.parametrize("activity,kind", [
    ({**JARS, "intent": "opening_inventory", "quantity": 10}, "opening_stock"),
    ({**JARS, "intent": "production", "quantity": 30}, "production"),
    (SALE, "cash_sale"),
    ({**SALE, "payment": "credit"}, "credit_sale"),
    ({**JARS, "intent": "gift", "quantity": 3}, "gift"),
    ({**JARS, "intent": "damage", "quantity": 1}, "damage"),
    (dict(intent="expense", stated_total=1370), "expense"),
    (dict(intent="credit_repayment", stated_total=100), "credit_repayment"),
])
def test_intent_mapping(activity, kind):
    result, origins = prepare(activity)
    draft, = result.drafts
    assert result.utterance_id == SOURCE.id and draft.fields.event_type == kind
    assert origins[0]["language"] == "te-IN"
    assert all(source.state in {"estimated", "unknown"} for source in draft.provenance.values())
    if "product_name" in activity:
        assert draft.fields.product_id == PRODUCT.id and draft.product_name == "Pickle"
    else:
        assert draft.fields.amount == activity["stated_total"] and draft.fields.product_id is None


def test_separate_operations_preserve_order_without_drafts():
    operations = ["stock_observation", "order_check", "order_acceptance", "order_reassessment",
                  "advance", "balance_query", "correction", "reversal"]
    data = ActivityBatch.model_validate(batch(*(dict(intent=k) for k in operations)))
    assert all(isinstance(item, OperationProposal) for item in data.activities)
    result, origins = prepare_batch(data, SOURCE, [PRODUCT], "Asia/Kolkata")
    assert not result.drafts and not origins


@pytest.mark.parametrize("changes", [
    {"intent": "invented"}, {"product_id": str(uuid4())}, {"user_id": str(uuid4())},
    {"product_name": str(uuid4())},
    {"utterance_id": str(uuid4())}, {"state": "confirmed"}, {"quantity": 0},
    {"unit_price": 1.25}, {"quantity": "1.0001"}, {"payment": "barter"},
    {"stated_total": "-1"}, {"intent": "damage"}, {"evidence": " "},
])
def test_untrusted_fields_and_malformed_values(changes):
    with pytest.raises(ValidationError):
        prepare({**SALE, **changes})


def test_batch_limits_and_identity():
    for payload in (batch(), batch(*([SALE] * 51)), {**batch(SALE), "owner_id": str(uuid4())}):
        with pytest.raises(ValidationError):
            ActivityBatch.model_validate(payload)


@pytest.mark.parametrize("changes", [
    {"product_name": None}, {"product_name": "Other"}, {"unit": "kg"}, {"unit": None},
])
def test_no_substitution_or_unit_conversion(changes):
    result, _ = prepare({**SALE, **changes})
    draft, = result.drafts
    assert draft.fields.product_id is None and draft.fields.quantity is None
    assert draft.product_name == changes.get("product_name", "Pickle") and draft.ambiguities


def test_inactive_and_ambiguous_products():
    archived = SimpleNamespace(id=uuid4(), name="Pickle", unit="jar", is_active=False)
    for options in ([], [archived], [PRODUCT, PRODUCT]):
        result, _ = prepare(SALE, products=options)
        assert result.drafts[0].fields.product_id is None


def test_sale_provenance_and_rounding():
    result, origins = prepare(SALE, {**SALE, "quantity": "0.5", "unit_price": "2.01"})
    assert result.drafts[0].fields.amount == Decimal("1560.00")
    assert result.drafts[1].fields.amount == Decimal("1.01")
    assert origins[1]["calculation"]["rounded"] is True
    assert origins[1]["activity"]["unit_price"] == "2.01"
    assert "stated_total" not in origins[1]["activity"]
    assert result.drafts[1].provenance["amount"].state == "estimated"


def test_nonready_sales():
    result, origins = prepare({**SALE, "payment": "unknown"}, {**SALE, "stated_total": 1000},
                              {**SALE, "payment": "partial", "paid": 100, "outstanding": 1460})
    unknown, conflict, partial = result.drafts
    assert unknown.fields.event_type is None and unknown.fields.amount is None
    assert conflict.contradictions and conflict.fields.amount is None
    assert origins[1]["activity"]["stated_total"] == "1000.00"
    assert origins[1]["calculation"]["derived_total"] == "1560.00"
    assert partial.fields.event_type is None and partial.fields.amount is None


def test_calendar_and_instant_precision():
    assert resolve_time("yesterday", STAMP, "Asia/Kolkata") == date(2025, 12, 31)
    assert resolve_time("నిన్న", STAMP, "Asia/Kolkata") == date(2025, 12, 31)
    assert resolve_time("yesterday", STAMP, "America/New_York") == date(2025, 12, 30)
    assert resolve_time("today", STAMP, "America/New_York") == date(2025, 12, 31)
    assert resolve_time("day before yesterday", STAMP, "Asia/Kolkata") == date(2025, 12, 30)
    assert resolve_time("2024-02-29", STAMP, "Asia/Kolkata") == date(2024, 2, 29)
    instant = "2025-12-31T10:30:00.123456+05:30"
    assert resolve_time(instant, STAMP, "Asia/Kolkata").isoformat() == instant
    with pytest.raises(ValueError):
        resolve_time("today", STAMP.replace(tzinfo=None), "Asia/Kolkata")


@pytest.mark.parametrize("when", [None, "last Friday", "03/04/25", "2025-02-29",
                                   "2025-12-31T10:30:00", "2099-01-01", "2026-01-01T00:31:00Z"])
def test_date_clarification(when):
    result, _ = prepare({**SALE, "date_reference": when})
    draft, = result.drafts
    assert draft.fields.occurred_at is None and draft.ambiguities
