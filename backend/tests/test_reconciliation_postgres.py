"""Use only the Phase 4 guarded sakhi_test fixtures."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.api.access import ledger_service, trusted_owner
from app.main import app, settings
from app.schemas.business import UtteranceCreate
from app.schemas.events import DraftUpdate, EventFields
from app.schemas.operations import ReconciliationConfirm, ReconciliationCreate
from app.services.ledger import LedgerError
from app.services.reconciliation import ReconciliationService
from tests.test_ledger_postgres import (
    WHEN, connection, drafts, post, prepare, service, setup_owner, writers,
)


@pytest.fixture
def review(service):
    return ReconciliationService(service.db, service.owner_id)


def count(review, quantity, ids=()):
    return ReconciliationCreate(observation={
        "product_id": review.get_product().id, "quantity": quantity,
        "observed_at": datetime.now(UTC),
    }, draft_ids=list(ids))


def request_for(ids=(), key="confirm"):
    return ReconciliationConfirm(idempotency_key=key, draft_ids=list(ids))


def test_golden(review):
    post(review, "opening_stock", quantity=10)
    post(review, "production", quantity=30)
    post(review, "cash_sale", quantity=22, amount="2200.00")
    original = review.events()
    row = review.observe(count(review, 12))
    assert row.expected_stock.value == 18
    assert row.observation.quantity == 12
    assert row.discrepancy.value == row.unresolved_discrepancy.value == -6
    assert row.confirmation_status == "pending" and row.event_ids == []
    ids = [
        prepare(review, "gift", quantity=3)[0],
        prepare(review, "credit_sale", quantity=2, amount=300)[0],
        prepare(review, "damage", quantity=1)[0],
    ]
    partial = review.propose(row.id, ids[:1])
    assert partial.explained_discrepancy.value == -3
    assert partial.unresolved_discrepancy.value == -3
    with pytest.raises(LedgerError, match="entire"):
        review.confirm_review(row.id, request_for(ids[:1]))
    review.propose(row.id, ids)
    before = review.summary()
    assert before.recorded_inventory.value == 18
    assert before.outstanding_receivables.value == 0
    assert review.events() == original
    result = review.confirm_review(row.id, request_for(ids))
    assert result.confirmation_status == "confirmed" and result.confirmed_at is not None
    assert result.unresolved_discrepancy.value == 0 and result.explained_discrepancy.value == -6
    assert len(result.event_ids) == 3
    after = review.summary()
    assert after.recorded_inventory.value == 12
    assert after.outstanding_receivables.value == Decimal("300.00")
    assert after.net_cash_movement == before.net_cash_movement
    assert all(review.get_draft(key).status == "confirmed" for key in ids)
    assert review.confirm_review(row.id, request_for(reversed(ids))) == result
    events = review.events()
    assert len(events) == 6 and all(item in events for item in original)
    assert {item.id for item in events if item.reconciliation_id == row.id} == set(result.event_ids)
    with pytest.raises(LedgerError):
        review.confirm_review(row.id, request_for(ids, "another"))
    with pytest.raises(LedgerError):
        review.confirm_review(row.id, request_for(ids[:1]))


def test_no_movement_and_key_scope(review):
    first = review.observe(count(review, 0))
    result = review.confirm_review(first.id, request_for())
    assert result.confirmation_status == "confirmed" and result.event_ids == []
    assert review.confirm_review(first.id, request_for()) == result
    second = review.observe(count(review, 0))
    with pytest.raises(LedgerError, match="key"):
        review.confirm_review(second.id, request_for())
    assert review.events() == []


def test_production_then_incomplete_cash_sale(review):
    ids = [prepare(review, "production", quantity=3)[0]]
    row = review.observe(count(review, 3, ids))
    assert row.discrepancy.value == 3
    review.confirm_review(row.id, request_for(ids))
    draft = drafts(review)[0]
    review.correct(draft.id, DraftUpdate(event_type="cash_sale", occurred_at=WHEN,
                                         product_id=review.get_product().id, quantity=3))
    sale = review.observe(count(review, 0, [draft.id]))
    body = request_for([draft.id], "sale")
    with pytest.raises(LedgerError, match="Complete"):
        review.confirm_review(sale.id, body)
    assert review.summary().recorded_inventory.value == 3
    review.correct(draft.id, DraftUpdate(amount="12.45"))
    with pytest.raises(LedgerError, match="changed"):
        review.confirm_review(sale.id, body)
    review.propose(sale.id, [draft.id])
    review.confirm_review(sale.id, body)
    summary = review.summary()
    assert summary.net_cash_movement.value == Decimal("12.45")
    assert summary.outstanding_receivables.value == summary.recorded_inventory.value == 0


def test_batch_rolls_back_after_first_insert(review, monkeypatch):
    post(review, "production", quantity=2)
    row = review.observe(count(review, 0))
    ids = [prepare(review, "gift", quantity=1)[0], prepare(review, "damage", quantity=1)[0]]
    original = review._post
    posted = []

    def fail_second(*args, **kwargs):
        if posted:
            raise RuntimeError("injected second failure")
        posted.append(original(*args, **kwargs))
        return posted[0]

    monkeypatch.setattr(review, "_post", fail_second)
    with pytest.raises(RuntimeError, match="second"):
        review.confirm_review(row.id, request_for(ids))
    assert len(posted) == 1 and len(review.events()) == 1
    assert all(review.get_draft(key).status == "pending" for key in ids)
    assert review.get_review(row.id).confirmation_status == "pending"
    assert review.summary().recorded_inventory.value == 2


def test_owner_scope_and_cancellation(review):
    other = setup_owner(review.db)
    foreign = ReconciliationService(other.db, other.owner_id)
    with pytest.raises(LedgerError) as exc:
        foreign.observe(count(review, 1))
    assert exc.value.status == 404
    row = review.observe(count(review, 1))
    with pytest.raises(LedgerError):
        foreign.confirm_review(row.id, request_for())
    with pytest.raises(LedgerError):
        review.propose(row.id, [drafts(other)[0].id])
    key, body = prepare(review, "production", quantity=1)
    review.propose(row.id, [key])
    with pytest.raises(LedgerError, match="reconciliation"):
        review.confirm(key, body)
    assert review.cancel(row.id).confirmation_status == "cancelled"
    with pytest.raises(LedgerError):
        review.confirm_review(row.id, request_for([key]))
    review.confirm(key, body)


@pytest.mark.parametrize("kind", ["production", "stock_received", "damage", "gift", "cash_sale", "credit_sale"])
def test_guided_review_replays_one_pending_draft_until_confirmation(review, kind):
    post(review, "opening_stock", quantity=10)
    row = review.observe(count(review, 12 if kind in ("production", "stock_received") else 8))
    source = review.save_utterance(UtteranceCreate(original_text="Stock explanation", language="hi-IN"))
    fields = EventFields(event_type=kind, product_id=row.observation.product_id, quantity=2,
                         occurred_at=WHEN, amount=100 if kind.endswith("_sale") else None,
                         received=40 if kind == "credit_sale" else None)
    before = review.events()
    draft = review.guided_explanation(row.id, source.id, fields)
    assert draft.status == "pending" and draft.utterance_id == source.id
    assert review.guided_explanation(row.id, source.id, fields).id == draft.id
    with pytest.raises(LedgerError) as conflict:
        review.guided_explanation(row.id, source.id, fields.model_copy(update={"quantity": Decimal(1)}))
    assert conflict.value.code == "extraction_conflict"
    review.propose(row.id, [draft.id])
    assert review.events() == before
    body = request_for([draft.id])
    result = review.confirm_review(row.id, body)
    assert result.confirmation_status == "confirmed"
    assert review.confirm_review(row.id, body).event_ids == result.event_ids
    assert len(review.events()) == len(before) + (2 if kind == "credit_sale" else 1)


def test_overshoot_duplicates_and_stale(review):
    post(review, "production", quantity=3)
    row = review.observe(count(review, 2))
    with pytest.raises(LedgerError, match="exceed"):
        review.propose(row.id, [prepare(review, "gift", quantity=2)[0]])
    key = prepare(review, "gift", quantity=1)[0]
    with pytest.raises(LedgerError, match="only once"):
        review.propose(row.id, [key, key])
    post(review, "production", quantity=1)
    post(review, "damage", quantity=1)
    assert review.get_review(row.id).stale
    history = review.events()
    with pytest.raises(LedgerError) as error:
        review.confirm_review(row.id, request_for([key]))
    assert error.value.code == "stale_reconciliation"
    assert review.get_draft(key).status == "pending"
    assert review.cancel(row.id).observation == row.observation
    assert review.events() == history


def test_protected_api(review):
    prefix = settings.api_prefix + "/reconciliations"

    def isolated(owner=Depends(trusted_owner)):
        return ReconciliationService(review.db, owner)

    app.dependency_overrides[trusted_owner] = lambda: review.owner_id
    app.dependency_overrides[ledger_service] = isolated
    try:
        with TestClient(app) as client:
            result = client.post(prefix, json=count(review, 0).model_dump(mode="json"))
            assert result.status_code == 201
            path = prefix + "/" + result.json()["id"] + "/confirm"
            assert client.post(path, json=request_for().model_dump(mode="json")).json()[
                "confirmation_status"
            ] == "confirmed"
    finally:
        del app.dependency_overrides[ledger_service]
        del app.dependency_overrides[trusted_owner]


def test_concurrent_stock_deduction(writers):
    with writers() as db:
        owner = setup_owner(db).owner_id
        review = ReconciliationService(db, owner)
        post(review, "production", quantity=1)
        row = review.observe(count(review, 0))
        proposal = prepare(review, "gift", quantity=1)[0]
        competing = prepare(review, "damage", quantity=1)
    barrier = Barrier(2)

    def attempt(reconcile):
        with writers() as db:
            worker = ReconciliationService(db, owner)
            barrier.wait(timeout=10)
            try:
                if reconcile:
                    worker.confirm_review(row.id, request_for([proposal]))
                else:
                    worker.confirm(*competing)
                return "ok"
            except LedgerError as error:
                return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [True, False]))
    assert results in [["ok", "insufficient_stock"], ["stale_reconciliation", "ok"]]
    with writers() as db:
        review = ReconciliationService(db, owner)
        assert review.summary().recorded_inventory.value == 0
        assert len(review.events()) == 2
