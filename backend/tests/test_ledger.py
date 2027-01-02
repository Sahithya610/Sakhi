from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app, settings
from app.schemas.events import EventFields, EventResponse
from app.services.ledger import LedgerError, Movement, balances, effect

WHEN = "2026-12-23T10:30:00+05:30"
PRODUCT = uuid4()
BUSINESS = uuid4()


def event(kind, **fields):
    return EventResponse(
        id=uuid4(), draft_id=uuid4(), business_id=BUSINESS, reconciliation_id=None,
        occurred_at=WHEN, created_at=WHEN, event_type=kind, **fields,
    )


@pytest.mark.parametrize("kind,fields,expected", [
    ("opening_stock", {"quantity": "1.250"}, ("1.25", "0", "0")),
    ("production", {"quantity": 3, "amount": 5}, ("3", "0", "0")),
    ("cash_sale", {"quantity": 2, "amount": "0.10"}, ("-2", "0.10", "0")),
    ("credit_sale", {"quantity": 2, "amount": "0.20"}, ("-2", "0", "0.20")),
    ("damage", {"quantity": 1}, ("-1", "0", "0")),
    ("gift", {"quantity": 1}, ("-1", "0", "0")),
    ("expense", {"amount": 10}, ("0", "-10", "0")),
    ("credit_repayment", {"amount": 5}, ("0", "5", "-5")),
    ("advance", {"amount": 7}, ("0", "7", "0")),
    ("order_acceptance", {"order_id": uuid4()}, ("0", "0", "0")),
])
def test_effect_and_exact_inverse(kind, fields, expected):
    original = event(kind, product_id=PRODUCT, **fields)
    inverse = event("reversal", reverses_id=original.id)
    movement = Movement(*map(Decimal, expected))
    assert effect(original) == movement
    assert effect(inverse, original) == movement.inverse()
    assert balances([inverse, original], PRODUCT) == Movement()


def test_golden_scenario():
    history = [
        event("opening_stock", product_id=PRODUCT, quantity=10),
        event("production", product_id=PRODUCT, quantity=30),
        event("cash_sale", product_id=PRODUCT, quantity=22, amount="0.10"),
    ]
    assert balances(history, PRODUCT).inventory == 18
    history.extend([
        event("gift", product_id=PRODUCT, quantity=3),
        event("credit_sale", product_id=PRODUCT, quantity=2, amount="0.20"),
        event("damage", product_id=PRODUCT, quantity=1),
    ])
    assert balances(history, PRODUCT) == Movement(Decimal(12), Decimal("0.1"), Decimal("0.2"))
    history.append(event("credit_repayment", amount="0.20"))
    assert balances(history, PRODUCT) == Movement(Decimal(12), Decimal("0.30"), Decimal(0))
    assert balances(history, uuid4()).inventory == 0


def test_invalid_events():
    with pytest.raises(ValidationError):
        EventFields(event_type="expense", occurred_at=WHEN)
    with pytest.raises(LedgerError, match="inventory"):
        balances([event("gift", product_id=PRODUCT, quantity=1)], PRODUCT)
    with pytest.raises(LedgerError, match="credit"):
        balances([event("credit_repayment", amount=1)], PRODUCT)
    with pytest.raises(LedgerError, match="Original"):
        effect(event("reversal", reverses_id=uuid4()))


def test_linked_repayment_cannot_draw_on_unrelated_credit():
    sale = event("credit_sale", product_id=PRODUCT, quantity=1, amount=650)
    other = event("credit_sale", product_id=PRODUCT, quantity=1, amount=900)
    paid = event("credit_repayment", related_event_id=sale.id, amount=400)
    history = [event("production", product_id=PRODUCT, quantity=3), sale, other, paid]
    candidate = EventFields(event_type="credit_repayment", related_event_id=sale.id,
                            amount="250.01", occurred_at=WHEN)
    with pytest.raises(LedgerError) as error:
        balances(history, PRODUCT, candidate)
    assert error.value.code == "excess_repayment"
    assert balances(history, PRODUCT, candidate.model_copy(update={"amount": Decimal(250)})).receivables == 900


def test_identity_headers_are_ignored():
    with TestClient(app) as client:
        result = client.get(settings.api_prefix + "/summary", headers={
            "X-User-Id": str(uuid4()), "X-Business-Id": str(BUSINESS),
        })
        assert result.status_code == 401
