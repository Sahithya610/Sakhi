"""Only the existing guarded sakhi_test fixtures supply sessions here."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.access import ledger_service, trusted_owner
from app.main import app, settings
from app.models import EventDraft, Order
from app.schemas.business import OpeningCashConfirm
from app.schemas.operations import AdvanceCreate, CostProfilePut, OrderAccept, OrderCheck
from app.services.ledger import LedgerError
from app.services.orders import OrderService
from app.services.reconciliation import ReconciliationService
from tests.test_ledger_postgres import (
    connection, post, prepare, reverse, service, setup_owner, writers,
)
from tests.test_reconciliation_postgres import count, request_for


@pytest.fixture
def orders(service):
    return OrderService(service.db, service.owner_id)


def terms(service, quantity=40):
    return OrderCheck(product_id=service.get_product().id, quantity=quantity, unit_selling_price=130,
                      deadline=datetime.now(UTC) + timedelta(days=15))


def profile(service, capacity=None):
    return CostProfilePut(product_id=service.get_product().id, batch_quantity=30,
                          batch_material_cost=1810, daily_capacity=capacity)


def acceptance(key="accept", acknowledge=True):
    return OrderAccept(idempotency_key=key, occurred_at=datetime.now(UTC),
                       acknowledge_conditions=acknowledge)


def receipt(amount, key="paid"):
    return AdvanceCreate(idempotency_key=key, amount=amount, occurred_at=datetime.now(UTC))


def test_cash_baseline(orders):
    post(orders, "expense", amount="3.25")
    assert orders.summary().available_cash.value is None
    result = orders.initialize_cash(OpeningCashConfirm(opening_cash=0))
    assert result.opening_cash == 0 and result.opening_cash_confirmed_at
    assert orders.summary().available_cash.value == Decimal("-3.25")
    assert orders.summary().net_cash_movement.value == Decimal("-3.25")
    assert len(orders.events()) == 1
    with pytest.raises(LedgerError, match="already"):
        orders.initialize_cash(OpeningCashConfirm(opening_cash=12))


def test_golden_after_reconciliation(orders):
    orders.initialize_cash(OpeningCashConfirm(opening_cash=490))
    post(orders, "opening_stock", quantity=10)
    post(orders, "production", quantity=30)
    post(orders, "cash_sale", quantity=22, amount=1000)
    review = ReconciliationService(orders.db, orders.owner_id)
    row = review.observe(count(review, 12))
    assert "unresolved_stock" in orders.check(terms(orders)).reason_codes
    ids = [prepare(orders, "gift", quantity=3)[0],
           prepare(orders, "credit_sale", quantity=2, amount=300)[0],
           prepare(orders, "damage", quantity=1)[0]]
    review.confirm_review(row.id, request_for(ids))
    saved = orders.put_profile(profile(orders))
    assert orders.get_profile(saved.product_id) == saved
    before = orders.summary()
    history = orders.events()
    result = orders.check(terms(orders))
    assert orders.events() == history and orders.summary() == before
    assert result.available_stock.value == 12 and result.additional_production_required.value == 28
    assert result.estimated_material_cost.value == Decimal("1689.34")
    assert result.cash_shortfall.value == Decimal("199.34")
    assert result.projected_revenue == 5200 and result.outstanding_receivables == 300
    assert result.available_cash.value == 1490 and result.feasibility_status == "conditional"
    assert {"unknown_capacity", "funding_gap"} <= set(result.reason_codes)
    with pytest.raises(LedgerError, match="Acknowledge"):
        orders.accept(result.order_id, acceptance(acknowledge=False))
    action = acceptance()
    accepted = orders.accept(result.order_id, action)
    assert accepted.status == "accepted"
    assert orders.summary() == before
    assert orders.accept(result.order_id, action).id == result.order_id
    with pytest.raises(LedgerError):
        orders.accept(result.order_id, acceptance("again"))
    paid = receipt(200)
    event = orders.advance(result.order_id, paid)
    assert orders.advance(result.order_id, paid).id == event.id
    assert orders.summary().available_cash.value == 1690
    updated = orders.reassess(result.order_id)
    assert updated.cash_shortfall.value == 0 and updated.capacity_assessment == "unknown"
    assert updated.feasibility_status == "conditional"
    orders.put_profile(profile(orders, 3))
    assert orders.reassess(result.order_id).feasibility_status == "feasible"
    with orders.db.begin():
        original = orders.db.get(Order, result.order_id).feasibility_snapshot
        assert original["inputs"]["profile"]["daily_capacity"] is None
        assert original["available_cash"]["value"] == result.model_dump(mode="json")["available_cash"]["value"]


def test_stale_and_infeasible(orders):
    orders.put_profile(profile(orders, 1))
    first = orders.check(terms(orders))
    with pytest.raises(LedgerError, match="Resolve"):
        orders.accept(first.order_id, acceptance())
    orders.put_profile(profile(orders, 10))
    with pytest.raises(LedgerError, match="Inputs changed"):
        orders.accept(first.order_id, acceptance())
    second = orders.check(terms(orders))
    post(orders, "production", quantity=40)
    with pytest.raises(LedgerError, match="Inputs changed"):
        orders.accept(second.order_id, acceptance())


def test_advance_limits_reversal_and_bypasses(orders):
    post(orders, "production", quantity=1)
    order_id = orders.check(terms(orders, 1)).order_id
    with pytest.raises(LedgerError):
        orders.advance(order_id, receipt(1))
    orders.accept(order_id, acceptance())
    first = receipt(100)
    advance = orders.advance(order_id, first)
    with pytest.raises(LedgerError, match="Key"):
        orders.advance(order_id, receipt(90))
    with pytest.raises(LedgerError, match="unpaid"):
        orders.advance(order_id, receipt(31, "too-much"))
    orders.reverse(advance.id, reverse("undo"))
    assert orders.summary().net_cash_movement.value == 0
    assert orders.advance(order_id, first).id == advance.id
    orders.advance(order_id, receipt(130, "replacement"))
    assert orders.summary().net_cash_movement.value == 130
    accepted = next(item for item in orders.events() if item.event_type == "order_acceptance")
    with pytest.raises(LedgerError):
        orders.reverse(accepted.id, reverse("no-cancellation"))
    with pytest.raises(LedgerError):
        post(orders, "advance", amount=1)
    with pytest.raises(LedgerError):
        post(orders, "cash_sale", quantity=1, amount=130, order_id=order_id)


def test_foreign_access(orders):
    foreign = OrderService(orders.db, setup_owner(orders.db).owner_id)
    order = orders.check(terms(orders))
    for operation in [
        lambda: foreign.put_profile(profile(orders)), lambda: foreign.check(terms(orders)),
        lambda: foreign.accept(order.order_id, acceptance()),
        lambda: foreign.advance(order.order_id, receipt(10)),
    ]:
        with pytest.raises(LedgerError) as exc:
            operation()
        assert exc.value.status == 404


def test_rollback(orders, monkeypatch):
    post(orders, "production", quantity=40)
    order = orders.check(terms(orders))
    original = orders._post

    def fail_after_insert(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("injected failure")

    monkeypatch.setattr(orders, "_post", fail_after_insert)
    with pytest.raises(RuntimeError):
        orders.accept(order.order_id, acceptance())
    assert len(orders.events()) == 1
    with orders.db.begin():
        assert orders.db.get(Order, order.order_id).status == "pending"
        assert len(orders.db.scalars(select(EventDraft).filter_by(
            business_id=orders.db.get(Order, order.order_id).business_id
        )).all()) == 1


def test_authenticated_routes(orders):
    def isolated(owner=Depends(trusted_owner)):
        return OrderService(orders.db, owner)

    app.dependency_overrides[trusted_owner] = lambda: orders.owner_id
    app.dependency_overrides[ledger_service] = isolated
    base = settings.api_prefix
    try:
        with TestClient(app) as client:
            assert client.put(base + "/businesses/me/opening-cash", json={"opening_cash": "10000"}).status_code == 200
            assert client.put(base + "/cost-profile", json=profile(orders, 5).model_dump(mode="json")).status_code == 200
            result = client.post(base + "/orders/check", json=terms(orders).model_dump(mode="json"))
            assert result.status_code == 200
            url = base + "/orders/" + result.json()["order_id"]
            assert client.post(url + "/accept", json=acceptance().model_dump(mode="json")).status_code == 200
            assert client.post(url + "/advance", json=receipt(10).model_dump(mode="json")).status_code == 201
    finally:
        del app.dependency_overrides[ledger_service]
        del app.dependency_overrides[trusted_owner]


def test_concurrent_acceptance(writers):
    with writers() as db:
        owner = setup_owner(db).owner_id
        orders = OrderService(db, owner)
        post(orders, "production", quantity=40)
        ids = [orders.check(terms(orders)).order_id for _ in range(2)]
    barrier = Barrier(2)

    def attempt(order_id):
        with writers() as db:
            worker = OrderService(db, owner)
            barrier.wait(timeout=10)
            try:
                worker.accept(order_id, acceptance(uuid4().hex))
                return "accepted"
            except LedgerError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, ids)) == ["accepted", "stale_order"]
    with writers() as db:
        orders = OrderService(db, owner)
        result = orders.check(terms(orders))
        assert result.available_stock.value == 0 and result.committed_quantity == 40
        assert orders.summary().recorded_inventory.value == 40


def test_concurrent_receipts_cannot_exceed_order_value(writers):
    with writers() as db:
        owner = setup_owner(db).owner_id
        orders = OrderService(db, owner)
        post(orders, "production", quantity=1)
        order_id = orders.check(terms(orders, 1)).order_id
        orders.accept(order_id, acceptance())
    barrier = Barrier(2)

    def attempt(key):
        with writers() as db:
            worker = OrderService(db, owner)
            barrier.wait(timeout=10)
            try:
                worker.advance(order_id, receipt(80, key))
                return "received"
            except LedgerError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, ["first", "second"])) == ["excess_advance", "received"]
    with writers() as db:
        orders = OrderService(db, owner)
        assert orders.summary().net_cash_movement.value == 80
        assert orders.reassess(order_id).inputs.advances_received == 80
