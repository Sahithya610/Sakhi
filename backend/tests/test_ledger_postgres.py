"""Run only against the opt-in test database, including independent writer sessions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.access import ledger_service, trusted_owner
from app.core.config import Settings
from app.main import app, settings
from app.models import Business, EventDraft, StockObservation, User
from app.schemas.business import BusinessCreate, ProductCreate, UtteranceCreate
from app.schemas.events import DraftConfirm, DraftUpdate, ExtractionResult, ReversalCreate
from app.services.ledger import LedgerError
from app.services.transactions import LedgerService
from tests.test_postgres import connection  # Reuse the existing rollback-only fixture.

WHEN = "2026-12-23T10:30:00+05:30"


def setup_owner(db):
    with db.begin():
        owner = User(display_name="Test")
        db.add(owner)
        db.flush()
        owner_id = owner.id
    service = LedgerService(db, owner_id)
    service.create_business(BusinessCreate(name="Bakery"))
    service.register_product(ProductCreate(name="Cake", unit="piece"))
    return service


@pytest.fixture
def service(connection):
    # Service commits release savepoints inside the existing fixture transaction.
    with Session(connection, join_transaction_mode="create_savepoint") as db:
        yield setup_owner(db)


def drafts(service, count=1):
    source = service.save_utterance(UtteranceCreate(original_text="ఈ రోజు 5 cakes"))
    return service.save_drafts(ExtractionResult(
        utterance_id=source.id,
        drafts=[{"fields": {}, "provenance": {}, "ambiguities": ["Check quantity"]}] * count,
    ))


def prepare(service, kind, key=None, **fields):
    draft = drafts(service)[0]
    if "quantity" in fields:
        fields["product_id"] = service.get_product().id
    values = dict(event_type=kind, occurred_at=WHEN, **fields)
    service.correct(draft.id, DraftUpdate(**values))
    return draft.id, DraftConfirm(idempotency_key=key or uuid4().hex, fields=values)


def post(service, kind, **fields):
    return service.confirm(*prepare(service, kind, **fields))


def reverse(key):
    return ReversalCreate(idempotency_key=key, occurred_at=WHEN)


def test_golden_with_observation(service):
    post(service, "opening_stock", quantity=10)
    post(service, "production", quantity=30)
    post(service, "cash_sale", quantity=22, amount="100.10")
    product = service.get_product()
    with service.db.begin():
        service.db.add(StockObservation(business_id=product.business_id, product_id=product.id,
                                        quantity=12, observed_at=datetime.now(UTC)))
    assert service.summary().recorded_inventory.value == 18
    pending = prepare(service, "gift", quantity=3)
    assert service.summary().recorded_inventory.value == 18
    service.confirm(*pending)
    post(service, "credit_sale", quantity=2, amount="15.20")
    post(service, "damage", quantity=1)
    summary = service.summary()
    assert summary.recorded_inventory.value == 12
    assert summary.available_cash.state == "unknown" and summary.available_cash.value is None
    assert summary.net_cash_movement.value == Decimal("100.10")
    assert summary.outstanding_receivables.value == Decimal("15.20")
    post(service, "credit_repayment", amount="15.20")
    assert service.summary().net_cash_movement.value == Decimal("115.30")
    with pytest.raises(LedgerError, match="credit"):
        post(service, "credit_repayment", amount="0.01")


def test_review_and_rejection(service):
    first, second = drafts(service, 2)
    assert first.utterance_id == second.utterance_id
    assert first.status == "pending" and "event_type" in first.missing_fields
    assert first.ambiguities == ["Check quantity"]
    service.reject(second.id)
    with pytest.raises(LedgerError):
        service.correct(second.id, DraftUpdate(amount=1))
    patch = DraftUpdate(event_type="expense", amount="2.50", occurred_at=WHEN)
    reviewed = service.correct(first.id, patch)
    assert not reviewed.missing_fields and reviewed.provenance["amount"].state == "confirmed"
    assert reviewed.corrections[0].amount == Decimal("2.50")
    stale = DraftConfirm(idempotency_key="a", fields={**patch.model_dump(), "amount": "3.50"})
    with pytest.raises(LedgerError, match="Review"):
        service.confirm(first.id, stale)
    assert service.get_draft(first.id).status == "pending"
    assert service.events() == []


def test_retries_and_reversal(service):
    key, request = prepare(service, "expense", amount="3.25")
    original = service.confirm(key, request)
    assert service.confirm(key, request).id == original.id
    assert service.summary().net_cash_movement.value == Decimal("-3.25")
    with pytest.raises(LedgerError, match="pending"):
        service.confirm(key, request.model_copy(update={"idempotency_key": "new"}))
    with pytest.raises(LedgerError, match="pending"):
        service.correct(key, DraftUpdate(amount=1))
    with pytest.raises(LedgerError, match="Key"):
        post(service, "expense", key=request.idempotency_key, amount=4)
    undo = service.reverse(original.id, reverse("undo"))
    assert service.reverse(original.id, reverse("undo")).id == undo.id
    assert service.summary().net_cash_movement.value == 0
    with pytest.raises(LedgerError, match="already reversed"):
        service.reverse(original.id, reverse("other"))
    with pytest.raises(LedgerError, match="reverse a reversal"):
        service.reverse(undo.id, reverse("nested"))
    assert original in service.events() and len(service.events()) == 2
    assert service.get_draft(undo.draft_id).status == "confirmed"


def test_rollback(service):
    original = post(service, "opening_stock", quantity=1)
    post(service, "gift", quantity=1)
    bad = prepare(service, "damage", quantity=1)
    with pytest.raises(LedgerError, match="inventory"):
        service.confirm(*bad)
    assert service.get_draft(bad[0]).status == "pending"
    count = select(func.count()).select_from(EventDraft)
    with service.db.begin():
        before = service.db.scalar(count)
    with pytest.raises(LedgerError, match="inventory"):
        service.reverse(original.id, reverse("undo"))
    with service.db.begin():
        assert service.db.scalar(count) == before
    assert len(service.events()) == 2


def test_scope_and_ownership(service):
    other = setup_owner(service.db)
    original = post(service, "expense", amount=1)
    with pytest.raises(LedgerError) as error:
        other.get_draft(original.draft_id)
    assert error.value.status == 404
    with pytest.raises(LedgerError):
        other.reverse(original.id, reverse("foreign"))
    with pytest.raises(LedgerError):
        other.correct(drafts(other)[0].id, DraftUpdate(product_id=service.get_product().id))
    with pytest.raises(LedgerError):
        service.register_product(ProductCreate(name="Other", unit="box"))
    with pytest.raises(LedgerError):
        service.create_business(BusinessCreate(name="Other"))
    with service.db.begin():
        service.db.add(Business(owner_id=service.owner_id, name="Legacy"))
    with pytest.raises(LedgerError, match="Multiple"):
        service.get_business()


def test_authenticated_routes(service):
    from fastapi import Depends

    def isolated(owner=Depends(trusted_owner)):
        return LedgerService(service.db, owner)

    app.dependency_overrides[trusted_owner] = lambda: service.owner_id
    app.dependency_overrides[ledger_service] = isolated
    prefix = settings.api_prefix
    try:
        with TestClient(app) as client:
            assert client.get(prefix + "/businesses/me").status_code == 200
            assert client.get(prefix + "/summary").json()["available_cash"]["value"] is None
            assert client.get(prefix + "/drafts/" + str(uuid4())).status_code == 404
            draft, request = prepare(service, "expense", amount="1.00")
            url = prefix + "/drafts/" + str(draft) + "/confirm"
            assert client.post(url, json=request.model_dump(mode="json")).status_code == 201
            assert client.patch(url.removesuffix("/confirm"), json={"amount": 2}).status_code == 409
            assert len(client.get(prefix + "/events").json()) == 1
    finally:
        del app.dependency_overrides[ledger_service]
        del app.dependency_overrides[trusted_owner]


@pytest.fixture(scope="module")
def writers():
    # Separate connections cannot see an uncommitted schema. Commit only a fresh
    # random namespace and remove only that namespace after all sessions close.
    config = Settings()
    if not config.test_db_name:
        pytest.skip("Set TEST_DB_NAME=sakhi_test for concurrent PostgreSQL tests")
    engine = create_engine(config.database_url(testing=True), hide_parameters=True)
    schema = "ledger_test_" + uuid4().hex
    try:
        with engine.begin() as conn:
            if conn.scalar(text("SELECT current_database()")) != "sakhi_test":
                pytest.fail("Unexpected database")
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
            conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
            cfg = Config("alembic.ini")
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
        sessions = sessionmaker(engine)

        @event.listens_for(sessions, "after_begin")
        def isolate(session, transaction, conn):
            if conn.scalar(text("SELECT current_database()")) != "sakhi_test":
                pytest.fail("Unexpected database")
            conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
            conn.exec_driver_sql("SET LOCAL lock_timeout = '10s'")

        try:
            yield sessions
        finally:
            with engine.begin() as conn:
                if conn.scalar(text("SELECT current_database()")) == "sakhi_test":
                    conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
    finally:
        engine.dispose()


@pytest.mark.parametrize("race", ["same_request", "same_draft", "last_item"])
def test_concurrent_writers(writers, race):
    with writers() as db:
        service = setup_owner(db)
        owner = service.owner_id
        post(service, "opening_stock", quantity=1)
        first = prepare(service, "gift", quantity=1)
        second = first
        if race == "same_draft":
            second = first[0], first[1].model_copy(update={"idempotency_key": "second"})
        elif race == "last_item":
            second = prepare(service, "damage", quantity=1)
    barrier = Barrier(2)

    def attempt(args):
        with writers() as db:
            barrier.wait(timeout=10)
            try:
                return LedgerService(db, owner).confirm(*args).id
            except LedgerError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [first, second]))
    with writers() as db:
        service = LedgerService(db, owner)
        assert len(service.events()) == 2
        assert service.summary().recorded_inventory.value == 0
    if race == "same_request":
        assert results[0] == results[1]
    else:
        assert ("draft_closed" if race == "same_draft" else "insufficient_stock") in results


def test_estimated_provenance_and_correction(service):
    source = service.save_utterance(UtteranceCreate(original_text="Paid 20"))
    draft, = service.save_drafts(ExtractionResult(
        utterance_id=source.id,
        drafts=[{
            "fields": {"event_type": "expense", "amount": "20.00"},
            "provenance": {
                "event_type": {"state": "estimated"},
                "amount": {"state": "estimated", "confidence": 0.99},
            },
        }],
    ))
    assert draft.status == "pending"
    assert draft.missing_fields == ["occurred_at"]
    assert draft.provenance["amount"].state == "estimated"
    assert service.summary().net_cash_movement.value == 0
    service.correct(draft.id, DraftUpdate(occurred_at=WHEN, amount="21.00"))
    request = DraftConfirm(idempotency_key="corrected", fields={
        "event_type": "expense", "occurred_at": WHEN, "amount": "21.00",
    })
    service.confirm(draft.id, request)
    with service.db.begin():
        row = service.db.get(EventDraft, draft.id)
        assert row.provenance["original"]["fields"]["amount"] == "20.00"
        assert row.provenance["review"]["amount"]["state"] == "confirmed"
    assert service.summary().net_cash_movement.value == Decimal("-21.00")


def test_repaid_credit_sale_cannot_be_reversed_first(service):
    post(service, "production", quantity=1)
    sale = post(service, "credit_sale", amount=10, quantity=1)
    repayment = post(service, "credit_repayment", amount=10, related_event_id=sale.id)
    with pytest.raises(LedgerError, match="credit"):
        service.reverse(sale.id, reverse("undo-sale"))
    service.reverse(repayment.id, reverse("undo-payment"))
    service.reverse(sale.id, reverse("undo-sale"))
    assert service.summary().recorded_inventory.value == 1
    assert service.summary().net_cash_movement.value == 0


def test_summary_can_exceed_individual_transaction_limit(service):
    from app.schemas.operations import AdvanceCreate, OrderAccept, OrderCheck
    from app.services.orders import OrderService

    orders = OrderService(service.db, service.owner_id)
    post(service, "production", quantity=2)
    result = orders.check(OrderCheck(
        product_id=service.get_product().id, quantity=2, unit_selling_price="9999999999999999.99",
        deadline="2099-01-01T00:00:00Z",
    ))
    orders.accept(result.order_id, OrderAccept(idempotency_key="accept", occurred_at=WHEN))
    for amount in ("9999999999999999.99", "0.01"):
        orders.advance(result.order_id, AdvanceCreate(
            idempotency_key=amount, occurred_at=WHEN, amount=amount,
        ))
    assert service.summary().net_cash_movement.value == Decimal("10000000000000000.00")
