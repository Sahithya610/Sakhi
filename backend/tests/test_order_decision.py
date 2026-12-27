from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.business import OpeningCashConfirm
from app.schemas.operations import (
    AdvanceCreate, Commitment, CostProfilePut, CostProfileResponse, DecisionInputs, OrderTerms,
)
from app.services.decision import assess, material_cost, production_days

NOW = datetime(2026, 1, 1, 10, tzinfo=UTC)
PRODUCT = uuid4()


def profile(**changes):
    data = dict(id=uuid4(), business_id=uuid4(), created_at=NOW, product_id=PRODUCT,
                batch_quantity=30, batch_material_cost=1810)
    return CostProfileResponse(**{**data, **changes})


def decision(**changes):
    terms = OrderTerms(product_id=PRODUCT, quantity=40, unit_selling_price=130,
                       deadline=NOW + timedelta(days=15))
    data = dict(terms=terms, inventory=12, cash=1490, receivables=300,
                profile=profile(), commitments=[], unresolved_stock=False)
    return assess(uuid4(), DecisionInputs(**{**data, **changes}), NOW)


def test_golden_decision():
    result = decision()
    assert result.available_stock.value == 12
    assert result.additional_production_required.value == 28
    assert result.estimated_material_cost.value == Decimal("1689.34")
    assert result.available_cash.value == Decimal("1490.00")
    assert result.cash_shortfall.value == result.suggested_advance == Decimal("199.34")
    assert result.projected_revenue == Decimal("5200.00")
    assert result.outstanding_receivables == 300
    assert result.production_days == 15
    assert result.feasibility_status == "conditional"
    assert {"unknown_capacity", "funding_gap"} <= set(result.reason_codes)
    assert any("uncertain" in option for option in result.alternatives)
    assert result.maximum_affordable_quantity == 12
    updated = decision(cash=1690, advances_received=200)
    assert updated.cash_shortfall.value == 0
    assert updated.capacity_assessment == "unknown"
    assert updated.feasibility_status == "conditional"


@pytest.mark.parametrize("bad", [
    {"batch_quantity": 0}, {"batch_quantity": "1.0001"}, {"batch_material_cost": "-1"},
    {"batch_material_cost": "NaN"}, {"batch_material_cost": "1.001"},
    {"daily_capacity": 0}, {"daily_capacity": "Infinity"},
])
def test_invalid_profile(bad):
    fields = dict(product_id=PRODUCT, batch_quantity=30, batch_material_cost="100.00")
    with pytest.raises(ValidationError):
        CostProfilePut(**{**fields, **bad})


@pytest.mark.parametrize("value", ["-1", "NaN", "1.111", 0.1])
def test_invalid_cash(value):
    with pytest.raises(ValidationError):
        OpeningCashConfirm(opening_cash=value)


def test_zero_advance():
    with pytest.raises(ValidationError):
        AdvanceCreate(idempotency_key="a", amount=0, occurred_at=NOW)


def test_funding_ceil_and_affordable_floor():
    assert material_cost(Decimal("0.001"), profile(batch_quantity=3, batch_material_cost=1)) == Decimal("0.01")
    result = decision(profile=profile(daily_capacity=10))
    assert result.maximum_affordable_quantity == Decimal("36.696")
    assert result.suggested_advance == Decimal("199.34")
    assert decision(advances_received="5199.99").suggested_advance == Decimal("0.01")
    assert decision(advances_received=5200).suggested_advance is None


def test_unknowns_and_estimates():
    assert decision(profile=None, cash=None).feasibility_status == "unknown"
    missing = decision(cash=None)
    assert missing.cash_shortfall.value is None and "unknown_cash" in missing.reason_codes
    assert decision(cash=0).cash_shortfall.value == Decimal("1689.34")
    assert decision(cash=1700, profile=profile(daily_capacity=2)).feasibility_status == "feasible"
    estimated = decision(cash=1700, profile=profile(daily_capacity=2, capacity_estimated=True))
    assert estimated.feasibility_status == "conditional"
    assert decision(inventory=40, profile=None, cash=None).feasibility_status == "feasible"
    assert decision(inventory=40, unresolved_stock=True).feasibility_status == "conditional"
    assert decision(other_product_commitments=True).feasibility_status == "unknown"


def test_deadline_and_schedule():
    assert production_days(NOW, NOW + timedelta(hours=9)) == 1
    expired = OrderTerms(product_id=PRODUCT, quantity=1, unit_selling_price=1, deadline=NOW)
    assert decision(terms=expired).feasibility_status == "infeasible"
    limited = decision(profile=profile(daily_capacity=1))
    assert limited.maximum_affordable_quantity == 27
    assert limited.minimum_production_days == 28
    assert limited.feasibility_status == "infeasible"
    prior = Commitment(order_id=uuid4(), quantity=15, deadline=NOW + timedelta(days=3))
    result = decision(commitments=[prior], profile=profile(daily_capacity=2), cash=5000)
    assert result.available_stock.value == 0
    assert result.reserved_material_funding == Decimal("181.00")
    assert result.capacity_assessment == "insufficient"
    assert result.maximum_affordable_quantity == 27


def test_estimated_cost_and_receivables():
    estimate = decision(profile=profile(daily_capacity=4, cost_estimated=True), cash=2000)
    assert estimate.feasibility_status == "conditional"
    assert "estimated_cost" in estimate.reason_codes
    assert decision(receivables=0).cash_shortfall == decision(receivables=10000).cash_shortfall
