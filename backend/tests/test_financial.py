"""Offline arithmetic and review contract. No application or database fixture."""
from copy import deepcopy
from decimal import Decimal, localcontext
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.decision import order_value
from app.services.financial import SaleInput, calculate_sale


@pytest.mark.parametrize("quantity,expected", [(12, "1560.00"), (22, "2860.00")])
def test_canonical_cash_sales(quantity, expected):
    sale = SaleInput(quantity=quantity, unit_price="130", payment="cash")
    result = calculate_sale(sale)
    assert result.status == "ready_for_review"
    assert result.proposed_total == result.derived_total == Decimal(expected)
    assert result.model_dump(mode="json")["proposed_total"] == expected
    assert result.total_source == "quantity_times_unit_price" and not result.rounded
    assert result.supplied.stated_total is None
    assert result.supplied.paid is None and result.supplied.outstanding is None


def test_stated_credit_without_price():
    result = calculate_sale(dict(quantity=2, stated_total=300, payment="credit", paid=0, outstanding=300))
    assert result.status == "ready_for_review" and result.total_source == "stated"
    assert result.proposed_total == 300 and result.derived_total is None
    assert result.supplied.paid == 0 and result.supplied.outstanding == 300


def test_total_conflict_never_overwrites_explicit_zero():
    result = calculate_sale(dict(quantity=12, unit_price=130, stated_total=0, payment="cash"))
    assert result.status == "contradictory_information"
    assert result.supplied.stated_total == 0 and result.derived_total == 1560
    assert result.total_source == "stated" and result.contradictions
    assert result.proposed_total is None


@pytest.mark.parametrize("payload,missing", [
    ({}, ["quantity", "unit_price", "payment"]),
    ({"payment": "cash"}, ["quantity", "unit_price"]),
    ({"quantity": 1, "payment": "credit"}, ["unit_price"]),
    ({"stated_total": 10, "payment": "cash"}, ["quantity"]),
    ({"quantity": 1, "unit_price": 10, "payment": "partial"}, ["received"]),
    ({"quantity": 1, "unit_price": 10, "outstanding": 10}, ["payment"]),
])
def test_missing_facts(payload, missing):
    result = calculate_sale(payload)
    assert result.status == "missing_information" and result.missing_fields == missing
    assert result.proposed_total is None


def test_omission_null_unknown_and_zero():
    data = dict(quantity=1, stated_total=0)
    assert "payment" not in calculate_sale(data).supplied_fields
    null = calculate_sale({**data, "payment": None})
    assert "payment" in null.supplied_fields and null.supplied.payment is None
    assert calculate_sale({**data, "payment": "unknown"}).supplied.payment == "unknown"
    zero = calculate_sale({**data, "unit_price": 0, "payment": "cash", "paid": 0, "outstanding": 0})
    assert zero.status == "ready_for_review" and zero.proposed_total == zero.derived_total == 0
    assert zero.model_dump(mode="json")["proposed_total"] == "0.00"


@pytest.mark.parametrize("quantity,price,expected,rounded", [
    ("1.125", "12.50", "14.06", True),
    ("0.001", "4.99", "0.00", True),
    ("0.001", "5", "0.01", True),
    ("0.001", "5.01", "0.01", True),
    ("0.5", "2.01", "1.01", True),
    ("1.250", "2.40", "3.00", False),
    ("999999999999999.999", "10", "9999999999999999.99", False),
    ("1", "9999999999999999.99", "9999999999999999.99", False),
])
def test_paise_and_order_consistency(quantity, price, expected, rounded):
    with localcontext() as ctx:
        ctx.prec = 6
        result = calculate_sale(dict(quantity=quantity, unit_price=price, payment="cash",
                                     stated_total=expected, paid=expected, outstanding=0))
        assert ctx.prec == 6
    assert result.status == "ready_for_review" and result.total_source == "stated"
    assert result.rounded is rounded
    assert result.exact_product == Decimal(quantity) * Decimal(price)
    assert result.derived_total == result.proposed_total == Decimal(expected)
    terms = SimpleNamespace(quantity=Decimal(quantity), unit_selling_price=Decimal(price))
    assert order_value(terms) == Decimal(expected)


@pytest.mark.parametrize("field,value", [
    ("quantity", 0), ("quantity", "-1"), ("quantity", "0.0001"),
    ("quantity", "1000000000000000"), ("quantity", Decimal("NaN")), ("quantity", True),
    ("unit_price", -1), ("unit_price", "1.001"), ("unit_price", "Infinity"),
    ("unit_price", "10000000000000000"), ("unit_price", 1.5), ("unit_price", False),
    ("stated_total", "0.000"), ("stated_total", "-1"), ("stated_total", "NaN"),
    ("paid", "-0.01"), ("paid", Decimal("-Infinity")), ("outstanding", "1.001"),
    ("outstanding", "10000000000000000"), ("payment", "barter"), ("order_id", "unsupported"),
])
def test_invalid_input(field, value):
    result = calculate_sale({"quantity": 1, "unit_price": 10, "payment": "cash", field: value})
    assert result.status == "invalid_values" and field in result.invalid_fields
    assert result.proposed_total is None


def test_bad_price_keeps_stated_total_but_blocks_review():
    result = calculate_sale(dict(quantity=2, unit_price="1.001", stated_total="2.00", payment="cash"))
    assert result.invalid_fields == ["unit_price"] and result.supplied.stated_total == Decimal("2.00")
    assert result.status == "invalid_values" and result.proposed_total is None


def test_derived_overflow_despite_valid_operands():
    result = calculate_sale(dict(quantity=2, unit_price="9999999999999999.99",
                                 stated_total=1, payment="cash"))
    assert result.status == "invalid_values" and result.invalid_fields == ["derived_total"]
    assert result.supplied.stated_total == 1 and result.exact_product == Decimal("19999999999999999.98")
    assert result.derived_total is result.proposed_total is None


@pytest.mark.parametrize("payment,paid,due", [
    ("cash", 60, 40), ("cash", 100, 1), ("credit", 1, 99), ("credit", 0, 50),
    ("unknown", 101, None), ("unknown", None, 101), ("unknown", 20, 60),
    ("partial", 101, None), ("partial", 40, 61),
])
def test_payment_contradictions(payment, paid, due):
    result = calculate_sale(dict(quantity=1, stated_total=100, payment=payment,
                                 paid=paid, outstanding=due))
    assert result.status == "contradictory_information" and result.contradictions
    assert result.proposed_total is None
    assert result.supplied.paid == paid and result.supplied.outstanding == due


@pytest.mark.parametrize("payment,paid,due", [
    ("partial", 40, 60), ("partial", None, None), ("unknown", 40, None),
    (None, None, 60), ("unknown", 40, 60),
])
def test_split_requires_an_explicit_receipt(payment, paid, due):
    result = calculate_sale(dict(quantity=2, unit_price=50, payment=payment, paid=paid, outstanding=due))
    if paid is None:
        assert result.status == "missing_information" and result.missing_fields == ["received"]
        assert result.proposed_total is None
    else:
        assert result.status == "ready_for_review" and result.settlement == "partial"
        assert result.proposed_total == 100 and result.balance_due == 60
    assert result.supplied.payment == payment


@pytest.mark.parametrize("paid,kind,due", [
    ("0", "credit", "650.00"), ("400.01", "partial", "249.99"), ("650", "cash", "0"),
])
def test_exact_settlement_boundaries(paid, kind, due):
    result = calculate_sale(dict(quantity=5, stated_total=650, paid=paid, payment="partial"))
    assert result.status == "ready_for_review" and result.settlement == kind
    assert result.received == Decimal(paid) and result.balance_due == Decimal(due)


def test_total_from_both_explicit_parts_only():
    result = calculate_sale(dict(quantity=5, paid=400, outstanding=250))
    assert result.total_source == "paid_plus_outstanding" and result.proposed_total == 650
    assert result.balance_due == 250
    assert calculate_sale(dict(quantity=5, paid=400)).proposed_total is None


def test_equivalent_representations_and_no_writes():
    payload = dict(quantity="12.000", unit_price="130.00", payment="credit")
    before = deepcopy(payload)
    with (
        patch("app.services.transactions.LedgerService._post", side_effect=AssertionError),
        patch("sqlalchemy.orm.Session.execute", side_effect=AssertionError),
        patch("sqlalchemy.orm.Session.add", side_effect=AssertionError),
    ):
        result = calculate_sale(payload)
        other = calculate_sale(dict(quantity=12, unit_price=Decimal("130"), payment="credit"))
    assert payload == before and result == other
    assert "event_type" not in result.model_dump()
    assert result.model_dump(mode="json")["supplied"]["quantity"] == "12"
