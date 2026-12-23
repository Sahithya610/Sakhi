from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.business import BusinessCreate, BusinessSummary, ProductCreate, UtteranceCreate
from app.schemas.events import DraftConfirm, DraftResponse, DraftUpdate, ExtractionResult
from app.schemas.operations import (
    AdvanceCreate, CostProfilePut, OrderCheck, OrderFeasibility, StockObservationCreate,
)

ID = uuid4()
WHEN = "2026-01-01T12:30:00+05:30"
TERMS = dict(product_id=ID, quantity="1.125", unit_selling_price="12.50",
             deadline="2099-01-01T00:00:00Z")


@pytest.mark.parametrize("text", ["ఈ రోజు అమ్మాను", "Sold five boxes", "నేడు 5 boxes sold"])
def test_multilingual(text):
    assert UtteranceCreate(original_text=text).original_text == text


@pytest.mark.parametrize("text", ["", "  \n", "x" * 4001])
def test_invalid_text(text):
    with pytest.raises(ValidationError):
        UtteranceCreate(original_text=text)


@pytest.mark.parametrize("quantity", ["0", "-1", "1.1234", "1000000000000000", "NaN", True])
def test_invalid_quantity(quantity):
    with pytest.raises(ValidationError):
        OrderCheck(**{**TERMS, "quantity": quantity})


def test_zero_stock():
    assert StockObservationCreate(product_id=ID, quantity=0, observed_at=WHEN).quantity == 0
    with pytest.raises(ValidationError):
        StockObservationCreate(product_id=ID, quantity="-1", observed_at=WHEN)


@pytest.mark.parametrize("amount", ["0.001", "-1", "Infinity", "NaN", "10000000000000000", 0.1])
def test_invalid_money(amount):
    with pytest.raises(ValidationError):
        AdvanceCreate(idempotency_key="a", occurred_at=WHEN, amount=amount)


def test_decimal_limits_and_serialization():
    cost = CostProfilePut(product_id=ID, batch_quantity="999999999999999.999",
                          batch_material_cost="9999999999999999.99")
    assert cost.batch_material_cost == Decimal("9999999999999999.99")
    assert cost.model_dump(mode="json")["batch_material_cost"] == "9999999999999999.99"
    assert OrderCheck(**TERMS).model_dump(mode="json")["unit_selling_price"] == "12.50"


@pytest.mark.parametrize("deadline", ["2099-02-30T00:00:00Z", "2099-01-32", "2000-01-01T00:00:00Z",
                                     "2099-01-01T00:00:00", 9999999999])
def test_deadlines(deadline):
    with pytest.raises(ValidationError):
        OrderCheck(**{**TERMS, "deadline": deadline})


@pytest.mark.parametrize("schema,data", [
    (BusinessCreate, {}),
    (BusinessCreate, {"name": "Shop", "owner_id": ID}),
    (ProductCreate, {"name": "Box", "unit": "kg", "is_active": True}),
    (OrderCheck, {**TERMS, "feasibility_snapshot": {}}),
    (OrderCheck, {**TERMS, "product_id": "invalid"}),
    (DraftUpdate, {"status": "confirmed"}),
    (DraftUpdate, {"available_cash": 10}),
    (DraftUpdate, {}),
    (DraftUpdate, {"event_type": "other"}),
])
def test_invalid_requests(schema, data):
    with pytest.raises(ValidationError):
        schema.model_validate(data)


@pytest.mark.parametrize("event,required", [
    ("production", {"quantity": 1, "product_id": ID}),
    ("opening_stock", {"quantity": 1, "product_id": ID}),
    ("cash_sale", {"quantity": 1, "product_id": ID, "amount": "2.00"}),
    ("credit_sale", {"quantity": 1, "product_id": ID, "amount": "2.00"}),
    ("gift", {"quantity": 1, "product_id": ID}),
    ("damage", {"quantity": 1, "product_id": ID}),
    ("expense", {"amount": 10}),
    ("credit_repayment", {"amount": 10}),
    ("advance", {"amount": 10}),
    ("order_acceptance", {"order_id": ID}),
    ("reversal", {"reverses_id": ID}),
])
def test_confirmation(event, required):
    fields = {"event_type": event, "occurred_at": WHEN, **required}
    DraftConfirm(idempotency_key="ok", fields=fields)
    for key in required:
        with pytest.raises(ValidationError):
            DraftConfirm(idempotency_key="bad", fields={**fields, key: None})


def test_incomplete_drafts_and_corrections():
    draft = {"fields": {"event_type": "expense"}, "missing_fields": ["amount"],
             "provenance": {"event_type": {"state": "estimated", "confidence": 0.95}}}
    result = ExtractionResult(utterance_id=ID, drafts=[draft, draft])
    assert len(result.drafts) == 2
    with pytest.raises(ValidationError):
        DraftConfirm(idempotency_key="x", fields=result.drafts[0].fields.model_dump())
    assert DraftUpdate(amount=None).model_dump(exclude_unset=True) == {"amount": None}
    assert DraftUpdate(amount="0").amount == 0
    draft["provenance"]["event_type"]["state"] = "confirmed"
    with pytest.raises(ValidationError):
        ExtractionResult(utterance_id=ID, drafts=[draft])


def test_response_states():
    unknown = {"state": "unknown", "value": None}
    zero = {"state": "confirmed", "value": "0"}
    summary = BusinessSummary(product_id=ID, recorded_inventory=unknown, available_cash=zero,
                              outstanding_receivables={"state": "estimated", "value": "20.50"})
    assert summary.model_dump(mode="json")["available_cash"]["value"] == "0.00"
    assert summary.recorded_inventory.value is None
    with pytest.raises(ValidationError):
        BusinessSummary(product_id=ID, recorded_inventory=unknown, available_cash=zero,
                        outstanding_receivables={"state": "unknown", "value": "0"})
    OrderFeasibility(order_id=ID, requested_quantity=1, available_stock=zero,
                     additional_production_required=unknown, estimated_material_cost=unknown,
                     available_cash=zero, cash_shortfall=unknown, capacity_assessment="unknown",
                     feasibility_status="unknown", conditions=[], alternatives=[])


def test_invalid_lifecycle():
    with pytest.raises(ValidationError):
        DraftResponse(id=ID, business_id=ID, created_at=WHEN, utterance_id=None,
                      status="paid", fields={}, provenance={}, corrections=[])
