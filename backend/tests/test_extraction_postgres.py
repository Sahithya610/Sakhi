"""Use the existing opt-in isolated sakhi_test fixture and verified founder context."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app.core.temporal import zone_for
from app.models import EventDraft
from app.schemas.business import OpeningCashConfirm, UtteranceCreate
from app.schemas.events import DraftConfirm, DraftUpdate
from app.services.extraction import submit_activities
from app.services.ledger import LedgerError
from app.services.reconciliation import ReconciliationService
from app.services.transactions import LedgerService
from tests.test_auth_postgres import browser, cfg, writers
from tests.test_extraction import JARS, SALE, batch
from tests.test_integration_postgres import founder
from tests.test_ledger_postgres import post, setup_owner
from tests.test_reconciliation_postgres import count, request_for


def source(ledger):
    return ledger.save_utterance(UtteranceCreate(original_text="నిన్న 12 jars", language="te-IN"))


def submit(ledger, item, *activities):
    return submit_activities(ledger, item.id, batch(*activities), timezone_name="America/New_York")


def confirm(ledger, draft):
    return ledger.confirm(draft.id, DraftConfirm(idempotency_key="explicit-review",
                                                fields=draft.fields.model_dump()))


def test_pending_sale_and_retry_after_review(founder):
    _, _, ledger = founder
    item = source(ledger)
    before = ledger.summary()
    sale = {**SALE, "evidence": "12 jars at 130"}
    result = submit(ledger, item, sale, {"intent": "balance_query"})
    draft, = result.drafts
    assert result.utterance_id == item.id and result.proposals[0].intent == "balance_query"
    assert draft.fields.amount == 1560 and draft.status == "pending"
    assert draft.fields.product_id == ledger.get_product().id
    assert draft.activity_context.precision == "date"
    assert draft.activity_context.timezone == "America/New_York"
    assert draft.fields.occurred_at == item.created_at.astimezone(zone_for("America/New_York")).date() - timedelta(days=1)
    assert all(v.state != "confirmed" for v in draft.provenance.values())
    edited = ledger.correct(draft.id, DraftUpdate(quantity=11, amount=1430))
    retry = submit(ledger, item, {**sale, "quantity": "12.000"}, {"intent": "balance_query"})
    assert retry.drafts == [edited]
    for changed in ([sale], [{**sale, "unit_price": 150}, {"intent": "balance_query"}]):
        with pytest.raises(LedgerError) as error:
            submit(ledger, item, *changed)
        assert error.value.code == "extraction_conflict"
    with pytest.raises(LedgerError) as error:
        submit_activities(ledger, item.id, batch(sale, {"intent": "balance_query"}), timezone_name="UTC")
    assert error.value.status == 409
    with ledger.db.begin():
        saved = ledger.db.get(EventDraft, draft.id).provenance["adapter"]
        assert saved["activity"]["evidence"] == sale["evidence"]
        assert saved["calculation"]["derived_total"] == "1560.00"
    assert ledger.events() == [] and ledger.summary() == before


def test_three_pending_explanations_and_no_balance_changes(founder):
    _, _, ledger = founder
    ledger.initialize_cash(OpeningCashConfirm(opening_cash=0))
    post(ledger, "opening_stock", quantity=18)
    before = ledger.summary()
    events = ledger.events()
    item = source(ledger)
    activities = [
        {**JARS, "intent": "gift", "quantity": 3},
        {**JARS, "intent": "sale", "payment": "credit", "quantity": 2, "stated_total": 300},
        {**JARS, "intent": "damage", "quantity": 1},
    ]
    result = submit(ledger, item, *activities)
    assert len({d.id for d in result.drafts}) == 3
    assert [(d.fields.event_type, d.fields.quantity, d.fields.amount) for d in result.drafts] == [
        ("gift", 3, None), ("credit_sale", 2, 300), ("damage", 1, None)]
    assert all(d.status == "pending" and d.utterance_id == item.id for d in result.drafts)
    assert submit(ledger, item, *activities) == result
    assert ledger.summary() == before and ledger.events() == events
    assert before.recorded_inventory.value == 18
    assert before.available_cash.value == before.outstanding_receivables.value == 0


def test_foreign_source_and_foreign_mention(founder, writers):
    _, _, ledger = founder
    item = source(ledger)
    with writers() as db:
        other = setup_owner(db)
        with pytest.raises(LedgerError) as error:
            submit(other, item, SALE)
        assert error.value.status == 404
        foreign = other.get_product()
        result = submit(ledger, item, {**SALE, "product_name": foreign.name, "unit": foreign.unit})
        draft, = result.drafts
        assert draft.fields.product_id is None and draft.extracted_product_name == foreign.name
        with pytest.raises(LedgerError) as error:
            ledger.correct(draft.id, DraftUpdate(product_id=foreign.id))
        assert error.value.status == 404
        with pytest.raises(LedgerError) as error:
            other.get_draft(draft.id)
        assert error.value.status == 404


def test_contradiction_direct_and_reconciliation_guard(founder):
    _, _, ledger = founder
    post(ledger, "opening_stock", quantity=20)
    item = source(ledger)
    draft, = submit(ledger, item, {**SALE, "stated_total": 1000}).drafts
    assert draft.contradictions and "amount" in draft.missing_fields
    bad = ledger.correct(draft.id, DraftUpdate(amount=1000))
    assert bad.contradictions
    with pytest.raises(LedgerError) as error:
        confirm(ledger, bad)
    assert error.value.code == "financial_review"
    review = ReconciliationService(ledger.db, ledger.owner_id)
    row = review.observe(count(review, 8))
    with pytest.raises(LedgerError) as error:
        review.confirm_review(row.id, request_for([draft.id]))
    assert error.value.code == "financial_review"
    assert len(ledger.events()) == 1 and ledger.get_draft(draft.id).status == "pending"
    review.cancel(row.id)
    resolved = ledger.correct(draft.id, DraftUpdate(amount=1560))
    assert not resolved.contradictions
    event = confirm(ledger, resolved)
    assert event.amount == 1560 and confirm(ledger, resolved).id == event.id
    assert ledger.summary().recorded_inventory.value == 8


def test_changed_quantity_requires_matching_total(founder):
    _, _, ledger = founder
    post(ledger, "opening_stock", quantity=20)
    draft, = submit(ledger, source(ledger), SALE).drafts
    changed = ledger.correct(draft.id, DraftUpdate(quantity=10))
    assert changed.contradictions and changed.fields.amount == 1560
    with pytest.raises(LedgerError) as error:
        confirm(ledger, changed)
    assert error.value.code == "financial_review"
    corrected = ledger.correct(draft.id, DraftUpdate(amount=1300))
    assert not corrected.contradictions and confirm(ledger, corrected).amount == 1300


def test_unknown_payment_and_unresolved_input(founder):
    _, _, ledger = founder
    post(ledger, "opening_stock", quantity=20)
    unknown, ambiguous = submit(ledger, source(ledger), {**SALE, "payment": "unknown"},
                                {**SALE, "unresolved": ["Was this a return?"]}).drafts
    assert "event_type" in unknown.missing_fields and unknown.fields.amount == 1560
    with pytest.raises(LedgerError) as error:
        confirm(ledger, ambiguous)
    assert error.value.code == "unresolved_activity"
    corrected = ledger.correct(unknown.id, DraftUpdate(event_type="credit_sale"))
    assert confirm(ledger, corrected).event_type == "credit_sale"


def test_partial_cannot_be_relabelled(founder):
    _, _, ledger = founder
    post(ledger, "opening_stock", quantity=20)
    draft, = submit(ledger, source(ledger), {**SALE, "payment": "partial", "paid": 100}).drafts
    assert draft.fields.event_type == "credit_sale" and draft.fields.received == 100
    with pytest.raises(LedgerError) as error:
        ledger.correct(draft.id, DraftUpdate(event_type="cash_sale", amount=1560))
    assert error.value.code == "invalid_receipt" and len(ledger.events()) == 1


def test_proposals_only_and_atomic_rollback(founder):
    _, _, ledger = founder
    item = source(ledger)
    result = submit(ledger, item, {"intent": "stock_observation", "quantity": 0},
                    {"intent": "advance", "stated_total": 100})
    assert not result.drafts and len(result.proposals) == 2
    original = ledger._insert

    def fail_second(row):
        if row.provenance["batch_position"] == 1:
            raise RuntimeError("injected failure")
        return original(row)

    with patch.object(ledger, "_insert", side_effect=fail_second), pytest.raises(RuntimeError):
        submit(ledger, item, SALE, {**JARS, "intent": "gift", "quantity": 1})
    with ledger.db.begin():
        assert ledger.db.scalar(select(func.count()).select_from(EventDraft).filter_by(utterance_id=item.id)) == 0
    assert not ledger.events()


@pytest.mark.parametrize("paid,kind,cash,due", [(0, "credit_sale", 0, 650), (650, "cash_sale", 650, 0)])
def test_receipt_boundaries_post_one_event(founder, paid, kind, cash, due):
    _, _, ledger = founder
    post(ledger, "production", quantity=10)
    sale = dict(JARS, intent="sale", payment="partial", quantity=5, stated_total=650, paid=paid)
    draft, = submit(ledger, source(ledger), sale).drafts
    body = DraftConfirm(idempotency_key="boundary", revision=0, fields=draft.fields.model_dump())
    assert ledger.confirm(draft.id, body).event_type == kind
    assert len(ledger.events()) == 2
    summary = ledger.summary()
    assert summary.net_cash_movement.value == cash and summary.outstanding_receivables.value == due
    assert summary.recorded_inventory.value == 5


def test_partial_reconciliation_requires_saved_current_receipt(founder):
    _, _, ledger = founder
    post(ledger, "production", quantity=10)
    sale = dict(JARS, intent="sale", payment="partial", quantity=5, stated_total=650, paid=400)
    draft, = submit(ledger, source(ledger), sale).drafts
    review = ReconciliationService(ledger.db, ledger.owner_id)
    row = review.observe(count(review, 5))
    ids = [draft.id]
    review.propose(row.id, ids)
    ledger.correct(draft.id, DraftUpdate(received=425))
    with pytest.raises(LedgerError) as error:
        review.confirm_review(row.id, request_for(ids))
    assert error.value.code == "changed_proposal"
    review.propose(row.id, ids)
    result = review.confirm_review(row.id, request_for(ids))
    assert len(result.event_ids) == 2
    assert review.confirm_review(row.id, request_for(ids)).event_ids == result.event_ids
    assert ledger.summary().outstanding_receivables.value == 225


def test_concurrent_partial_confirmation_is_idempotent(founder, writers):
    _, _, ledger = founder
    post(ledger, "production", quantity=10)
    sale = dict(JARS, intent="sale", quantity=5, paid=400, outstanding=250)
    draft, = submit(ledger, source(ledger), sale).drafts
    approval = DraftConfirm(idempotency_key="same-payment", revision=0, fields=draft.fields.model_dump())
    barrier = Barrier(2, timeout=10)

    def worker():
        with writers() as db:
            barrier.wait()
            return LedgerService(db, ledger.owner_id).confirm(draft.id, approval).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        assert futures[0].result() == futures[1].result()
    assert len(ledger.events()) == 3
    assert ledger.summary().net_cash_movement.value == 400


def test_parallel_retries(founder, writers):
    _, _, ledger = founder
    owner, item = ledger.owner_id, source(ledger)
    barrier = Barrier(2, timeout=10)

    def worker():
        with writers() as db:
            barrier.wait()
            return submit(LedgerService(db, owner), item, SALE).drafts[0].id

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        assert futures[0].result() == futures[1].result()
    with ledger.db.begin():
        assert ledger.db.scalar(select(func.count()).select_from(EventDraft).filter_by(utterance_id=item.id)) == 1
