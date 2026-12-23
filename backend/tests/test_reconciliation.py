from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.events import DraftFields
from app.schemas.operations import StockObservationCreate
from app.services.ledger import LedgerError
from app.services.reconciliation import explanation_totals, stock_snapshot
from tests.test_ledger import PRODUCT, event


@pytest.mark.parametrize("count", ["-1", "0.0001", "NaN"])
def test_invalid_count(count):
    with pytest.raises(ValidationError):
        StockObservationCreate(product_id=uuid4(), quantity=count, observed_at=datetime.now(UTC))


def test_observation_time_and_zero():
    assert StockObservationCreate(product_id=uuid4(), quantity=0, observed_at=datetime.now(UTC)).quantity == 0
    with pytest.raises(ValidationError):
        StockObservationCreate(product_id=uuid4(), quantity=0,
                               observed_at=datetime.now(UTC) + timedelta(days=1))


@pytest.mark.parametrize("amount", ["-1", "10.123", "Infinity"])
def test_invalid_sale_money(amount):
    with pytest.raises(ValidationError):
        DraftFields(event_type="cash_sale", amount=amount)


def test_precise_partial_and_full():
    gift = DraftFields(event_type="gift", quantity="0.125")
    sale = DraftFields(event_type="credit_sale", quantity="0.250")
    assert explanation_totals(Decimal("-0.5"), [gift, sale]) == (
        Decimal("-0.375"), Decimal("-0.125")
    )
    assert explanation_totals(Decimal("-0.5"), [gift, sale, gift]) == (Decimal("-0.5"), 0)
    assert explanation_totals(Decimal(2), [DraftFields(event_type="production", quantity=2)]) == (2, 0)
    assert explanation_totals(Decimal(0), []) == (0, 0)


@pytest.mark.parametrize("kind,quantity,amount", [
    ("production", 1, None), ("gift", 3, None), ("damage", 1, 10),
    ("expense", None, 2), ("opening_stock", 2, None),
])
def test_conflicts(kind, quantity, amount):
    with pytest.raises(LedgerError):
        explanation_totals(Decimal(-2), [DraftFields(event_type=kind, quantity=quantity, amount=amount)])


def test_as_of_snapshot_and_reversals():
    original = event("opening_stock", product_id=PRODUCT, quantity=4)
    reversal = event("reversal", reverses_id=original.id)
    reversal.occurred_at += timedelta(hours=1)
    history = [original, reversal, event("expense", amount=1)]
    assert stock_snapshot(history, PRODUCT, original.occurred_at) == (4, 1)
    assert stock_snapshot(history, PRODUCT, reversal.occurred_at) == (0, 2)
