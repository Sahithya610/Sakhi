"""Provider-neutral fixtures. No application, credentials or database required."""
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.extraction import ActivityBatch, OperationProposal
from app.services.extraction import normalize_product_name, prepare_batch, resolve_product, resolve_time

STAMP = datetime.fromisoformat("2026-01-01T00:30:00+00:00")
SOURCE = SimpleNamespace(id=uuid4(), created_at=STAMP)
PRODUCT = SimpleNamespace(id=uuid4(), name="Pickle", unit="jar", is_active=True)
JARS = dict(product_name="Pickle", unit="jar", date_reference="yesterday")
SALE = dict(**JARS, intent="sale", quantity=12, unit_price=130, payment="cash")


@pytest.mark.parametrize("reference,expected", [
    ("कल", None), ("Kal", None), ("ನಾಳೆ", None), ("naale", None),
    ("Eeroju", date(2026, 1, 1)), ("Ninna", date(2025, 12, 31)),
    ("बीता कल", date(2025, 12, 31)), ("आज", date(2026, 1, 1)),
    ("ಇಂದು", date(2026, 1, 1)), ("Ivattu", date(2026, 1, 1)),
    ("ನಿನ್ನೆ", date(2025, 12, 31)), ("Ninne", date(2025, 12, 31)),
    ("ಮೊನ್ನೆ", date(2025, 12, 30)), ("Monne", date(2025, 12, 30)),
])
def test_regional_dates(reference, expected):
    assert resolve_time(reference, STAMP, "Asia/Kolkata") == expected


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
    assert draft.fields.product_id is None
    assert draft.fields.quantity == (12 if "product_name" in changes else None)
    assert draft.product_name == changes.get("product_name", "Pickle") and draft.ambiguities


def test_inactive_and_ambiguous_products():
    archived = SimpleNamespace(id=uuid4(), name="Pickle", unit="jar", is_active=False)
    for options in ([], [archived], [PRODUCT, PRODUCT]):
        result, _ = prepare(SALE, products=options)
        assert result.drafts[0].fields.product_id is None


@pytest.mark.parametrize(("registered", "extracted"), [
    ("jar", "jars"), ("jar", " JARS "), ("bottle", "bottles"), ("bottle", "BoTtLeS"),
    ("packet", "packets"),
    ("piece", "pieces"), ("kg", "kilograms"), ("g", "grams"),
    ("litre", "liters"), ("liter", "litres"),
])
def test_explicit_english_unit_aliases_resolve_without_quantity_conversion(registered, extracted):
    product = SimpleNamespace(id=uuid4(), name="Pickle", unit=registered, is_active=True)
    activity = {"intent": "production", "product_name": "Pickle", "unit": extracted,
                "quantity": "2", "date_reference": "yesterday", "evidence": f"2 {extracted}"}
    result, _ = prepare(activity, products=[product])
    draft = result.drafts[0]
    assert draft.fields.product_id == product.id
    assert draft.fields.quantity == Decimal("2")
    assert draft.provenance["quantity"].evidence == f"2 {extracted}"


@pytest.mark.parametrize(("registered", "extracted"), [
    ("jar", "జార్"), ("jar", "జార్లు"), ("jar", "జార్లను"),
    ("bottle", "సీసా"), ("bottle", "సీసాలు"),
])
def test_explicit_telugu_unit_aliases_resolve_and_keep_original_evidence(registered, extracted):
    product = SimpleNamespace(id=uuid4(), name="Pickle", unit=registered, is_active=True)
    source = f"2 Pickle {extracted}"
    activity = {"intent": "production", "product_name": "Pickle", "unit": extracted,
                "quantity": 2, "date_reference": "yesterday", "evidence": source}
    result, origins = prepare(activity, products=[product])
    draft = result.drafts[0]
    assert draft.fields.product_id == product.id
    assert draft.fields.quantity == Decimal("2")
    assert origins[0]["activity"]["unit"] == extracted
    assert draft.provenance["quantity"].evidence == source


@pytest.mark.parametrize(("registered", "extracted"), [
    ("jar", "bottles"), ("bottle", "jar"), ("kg", "g"), ("kilogram", "grams"),
    ("jar", "జాడీలు"),
])
def test_incompatible_or_unapproved_units_withhold_product_and_quantity(registered, extracted):
    product = SimpleNamespace(id=uuid4(), name="Pickle", unit=registered, is_active=True)
    source = f"2 Pickle {extracted}"
    activity = {"intent": "production", "product_name": "Pickle", "unit": extracted,
                "quantity": 2, "date_reference": "yesterday", "evidence": source}
    result, origins = prepare(activity, products=[product])
    draft = result.drafts[0]
    assert draft.fields.product_id is None
    assert draft.fields.quantity is None
    assert draft.product_name == "Pickle"
    assert draft.ambiguities
    assert origins[0]["activity"]["unit"] == extracted
    assert draft.provenance["quantity"].evidence == source


def test_product_name_normalization_is_unicode_case_and_whitespace_exact():
    product = SimpleNamespace(id=uuid4(), name="  Pickle  Jar  ", unit="jar", is_active=True)
    activity = SimpleNamespace(product_name="pickle\u00a0jar", unit="jar")
    issues = []
    assert normalize_product_name("PICKLE  Jar") == normalize_product_name("pickle jar")
    assert resolve_product(activity, [product], issues) == product.id
    assert issues == []

    composed = SimpleNamespace(id=uuid4(), name="Café", unit="piece", is_active=True)
    decomposed = SimpleNamespace(product_name="Cafe\u0301", unit="piece")
    assert resolve_product(decomposed, [composed], []) == composed.id


def test_product_matching_does_not_fuzzy_match_or_choose_single_product_when_missing():
    product = SimpleNamespace(id=uuid4(), name="Pickle", unit="jar", is_active=True)
    issues = []
    assert resolve_product(SimpleNamespace(product_name="Pickles", unit="jar"), [product], issues) is None
    assert resolve_product(SimpleNamespace(product_name=None, unit="jar"), [product], issues) is None
    assert len(issues) == 2


def test_normalized_ambiguous_product_names_require_clarification():
    first = SimpleNamespace(id=uuid4(), name="Pickle", unit="jar", is_active=True)
    second = SimpleNamespace(id=uuid4(), name=" pickle ", unit="jar", is_active=True)
    issues = []
    assert resolve_product(SimpleNamespace(product_name="PICKLE", unit="jar"),
                           [first, second], issues) is None
    assert issues


def test_registered_unit_alias_keeps_backend_financial_calculation_and_no_execution():
    source = "I sold 12 Pickle jars at 130 rupees each in cash today."
    result, origins = prepare({
        "intent": "sale", "product_name": "Pickle", "unit": "jars", "quantity": 12,
        "unit_price": 130, "payment": "cash", "date_reference": "today", "evidence": source,
    })
    draft = result.drafts[0]
    assert draft.fields.product_id == PRODUCT.id
    assert draft.fields.quantity == Decimal("12")
    assert draft.fields.amount == Decimal("1560.00")
    assert origins[0]["activity"]["unit"] == "jars"
    assert origins[0]["activity"]["evidence"] == source
    # prepare_batch returns a draft proposal only; it has no ledger/execution dependency.


def test_multiple_activities_resolve_each_registered_unit_independently():
    bottle = SimpleNamespace(id=uuid4(), name="Chutney", unit="bottle", is_active=True)
    data = ActivityBatch.model_validate(batch(
        {"intent": "production", "product_name": "Pickle", "unit": "jars", "quantity": 3,
         "date_reference": "yesterday", "evidence": "3 Pickle jars"},
        {"intent": "production", "product_name": "Chutney", "unit": "bottles", "quantity": 4,
         "date_reference": "yesterday", "evidence": "4 Chutney bottles"},
    ))

    result, origins = prepare_batch(data, SOURCE, [PRODUCT, bottle], "Asia/Kolkata")

    assert [draft.fields.product_id for draft in result.drafts] == [PRODUCT.id, bottle.id]
    assert [draft.fields.quantity for draft in result.drafts] == [Decimal("3"), Decimal("4")]
    assert [origin["activity"]["unit"] for origin in origins] == ["jars", "bottles"]


def test_multiple_activity_dates_are_not_inherited_across_separate_clauses():
    source = "I made 10 Pickle jars today and spent 200 rupees."
    data = ActivityBatch.model_validate(batch(
        {
            "intent": "production", "product_name": "Pickle", "unit": "jars",
            "quantity": "10", "date_reference": "today",
            "evidence": "I made 10 Pickle jars today",
        },
        {
            "intent": "expense", "stated_total": "200",
            "evidence": "spent 200 rupees",
        },
    ))

    result, _ = prepare_batch(data, SOURCE, [PRODUCT], "Asia/Kolkata")

    production, expense = result.drafts
    assert production.fields.occurred_at == date(2026, 1, 1)
    assert expense.fields.occurred_at is None
    assert "Clarify the activity date or supply an exact time with offset" in expense.ambiguities


def test_glass_bottle_correction_is_not_resolved_to_registered_product():
    source = "Correction: 12 glass bottles, not 10 jars."
    data = ActivityBatch.model_validate(batch({
        "intent": "correction", "product_name": "glass bottles", "unit": "bottles",
        "quantity": 12, "reference": source, "evidence": source,
    }))
    result, origins = prepare_batch(data, SOURCE, [PRODUCT], "Asia/Kolkata")
    assert result.drafts == []
    assert result.utterance_id == SOURCE.id
    assert data.activities[0].product_name == "glass bottles"
    assert data.activities[0].unit == "bottles"
    assert origins == []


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
    assert unknown.fields.event_type is None and unknown.fields.amount == 1560
    assert conflict.contradictions and conflict.fields.amount is None
    assert origins[1]["activity"]["stated_total"] == "1000.00"
    assert origins[1]["calculation"]["derived_total"] == "1560.00"
    assert partial.fields.event_type == "credit_sale" and partial.fields.amount == 1560
    assert partial.fields.received == 100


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


@pytest.mark.parametrize("name,unit", [
    ("sarees", None), ("sarees", "sarees"), (None, "sarees"), ("saree", "pieces"),
    ("చీరలు", None), ("cheeralu", None), ("साड़ियाँ", None), ("saadiyan", None),
    ("ಸೀರೆಗಳು", None), ("seeregalu", None),
])
def test_counted_saree_variants_only_match_scoped_piece_product(name, unit):
    product = SimpleNamespace(id=uuid4(), name="Saree", unit="Pieces", is_active=True)
    activity = dict(intent="sale", quantity=5, product_name=name, unit=unit)
    prepared, _ = prepare(activity, products=[product])
    draft, = prepared.drafts
    assert draft.fields.product_id == product.id and draft.fields.quantity == 5
    other = SimpleNamespace(id=uuid4(), name="Sarees", unit="piece", is_active=True)
    ambiguous, _ = prepare(activity, products=[product, other])
    fields = ambiguous.drafts[0].fields
    assert fields.product_id is None and fields.quantity == 5


def test_preserve_count_without_guessing_a_saree_variant():
    products = [SimpleNamespace(id=uuid4(), name=f"{variant} Saree", unit="pieces", is_active=True)
                for variant in ("Cotton", "Pattu")]
    result, _ = prepare(dict(intent="sale", product_name="sarees", quantity=5), products=products)
    assert result.drafts[0].fields.product_id is None and result.drafts[0].fields.quantity == 5
    result, _ = prepare(dict(intent="sale", product_name="Pattu sarees", quantity=5), products=products)
    assert result.drafts[0].fields.product_id == products[1].id
