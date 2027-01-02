"""Phase 7B. Reuse the opt-in sakhi_test schema and real session authentication."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.models import EventDraft, Order, StockObservation, Utterance
from app.schemas.business import UtteranceCreate
from app.schemas.events import ExtractionResult
from app.schemas.operations import ReconciliationResponse
from app.services.ledger import LedgerError
from app.services.orders import OrderService
from app.services.reconciliation import ReconciliationService
from app.services.transactions import LedgerService
from tests.test_auth_postgres import BASE, browser, cfg, login, phone, writers
from tests.test_integration_contracts import mock_extraction
from tests.test_ledger_postgres import post, prepare, setup_owner
from tests.test_orders_postgres import acceptance, profile, receipt, terms
from tests.test_reconciliation_postgres import count, request_for


@pytest.fixture
def founder(browser, writers):
    client, box = browser
    identity, _ = login(client, box, phone())
    headers = {"X-CSRF-Token": identity["csrf_token"]}
    assert client.post(BASE + "/businesses", headers=headers, json={"name": "Kitchen"}).status_code == 201
    assert client.get(BASE + "/products").json() == []
    product = client.post(BASE + "/products", headers=headers, json={"name": "Pickle", "unit": "jar"})
    assert product.status_code == 201
    assert client.get(BASE + "/products").json() == [product.json()]
    with writers() as db:
        yield client, headers, OrderService(db, UUID(identity["user_id"]))


def test_mock_batch_review_retry_cancel_and_confirm(founder):
    client, headers, service = founder
    product = service.get_product()
    utterance = service.save_utterance(UtteranceCreate(original_text="నేడు 5 jars", language="mixed"))
    assert service.submit_extraction(utterance.id, mock_extraction(utterance.id)) == []
    result = ExtractionResult(utterance_id=utterance.id, drafts=[{
        "product_name": "Unrecognized jar",
        "fields": {"event_type": "production", "quantity": "5", "product_id": None},
        "provenance": {"event_type": {"state": "estimated"}, "quantity": {
            "state": "estimated", "confidence": 0.7, "evidence": "5 jars"},
            "product_id": {"state": "unknown"}},
        "missing_fields": ["product_id"], "ambiguities": ["Which jar?"],
        "potential_duplicates": ["Similar input"],
    }, {"fields": {}, "provenance": {}, "contradictions": ["Check the count"]}])
    first, second = service.submit_extraction(utterance.id, result)
    assert first.fields.product_id is None and first.extracted_product_name == "Unrecognized jar"
    assert first.provenance["product_id"].state == "unknown"
    assert first.provenance["quantity"].state == "estimated"
    assert set(first.missing_fields) == {"product_id", "occurred_at"}
    assert first.ambiguities and second.contradictions and first.potential_duplicates
    first_url = f"{BASE}/drafts/{first.id}"
    correction = {"product_id": str(product.id), "quantity": "4",
                  "occurred_at": datetime.now(UTC).isoformat()}
    edited = client.patch(first_url, headers=headers, json=correction).json()
    assert edited["provenance"]["quantity"]["state"] == "confirmed"
    assert service.events() == [] and service.summary().recorded_inventory.value == 0
    cancel = f"{BASE}/drafts/{second.id}/cancel"
    # An unresolved contradiction cannot be cleared by a generic field patch.
    blocked = client.patch(f"{BASE}/drafts/{second.id}", headers=headers,
                           json={**correction, "event_type": "production"}).json()
    denied = client.post(f"{BASE}/drafts/{second.id}/confirm", headers=headers,
                         json={"fields": blocked["fields"], "idempotency_key": "blocked"})
    assert denied.status_code == 409 and denied.json()["error"]["code"] == "financial_review"
    assert client.post(cancel).status_code == 403
    assert client.post(cancel, headers=headers).json()["status"] == "rejected"
    assert client.post(cancel, headers=headers).json()["status"] == "rejected"
    assert client.patch(cancel.removesuffix("/cancel"), headers=headers, json=correction).status_code == 409
    assert service.events() == []
    confirmation = {"idempotency_key": "review-1", "fields": edited["fields"]}
    rejected_url = f"{BASE}/drafts/{second.id}/confirm"
    assert client.post(rejected_url, headers=headers, json=confirmation).status_code == 409
    stale = {**confirmation, "fields": {**edited["fields"], "quantity": "5"}}
    assert client.post(first_url + "/confirm", headers=headers, json=stale).status_code == 409
    event = client.post(first_url + "/confirm", headers=headers, json=confirmation)
    assert event.status_code == 201
    assert client.post(first_url + "/confirm", headers=headers, json=confirmation).json()["id"] == event.json()["id"]
    assert client.post(first_url + "/cancel", headers=headers).status_code == 409
    replay = service.submit_extraction(utterance.id, result)
    assert [(d.id, d.status) for d in replay] == [(first.id, "confirmed"), (second.id, "rejected")]
    assert replay[0].fields.quantity == 4 and len(service.events()) == 1
    with service.db.begin():
        saved = service.db.get(EventDraft, first.id)
        assert saved.provenance["original"] == result.drafts[0].model_dump(mode="json")
        source = service.db.get(Utterance, utterance.id)
        assert (source.original_text, source.language) == ("నేడు 5 jars", "mixed")
    with pytest.raises(LedgerError, match="existing drafts"):
        service.submit_extraction(utterance.id, mock_extraction(utterance.id, {}))


def test_foreign_batch_rolls_back_and_routes_isolate(founder):
    client, headers, service = founder
    other = setup_owner(service.db)
    foreign = other.get_product()
    source = service.save_utterance(UtteranceCreate(original_text="Two entries"))
    bad = mock_extraction(source.id, {"quantity": "1"}, {"product_id": foreign.id})
    with pytest.raises(LedgerError) as error:
        service.submit_extraction(source.id, bad)
    assert error.value.status == 404
    with service.db.begin():
        assert not service.db.scalar(select(EventDraft.id).filter_by(utterance_id=source.id))
    with pytest.raises(LedgerError, match="source utterance"):
        service.submit_extraction(source.id, mock_extraction(uuid4()))
    with pytest.raises(LedgerError):
        other.submit_extraction(source.id, mock_extraction(source.id, {}))
    result = mock_extraction(source.id, {"product_id": service.get_product().id})
    result.drafts[0].product_name = "Wrong name"
    with pytest.raises(LedgerError, match="name"):
        service.submit_extraction(source.id, result)
    assert service.events() == []
    assert [p["id"] for p in client.get(BASE + "/products", headers={
        "X-Business-Id": str(foreign.business_id)}).json()] == [str(service.get_product().id)]
    foreign_draft, foreign_confirm = prepare(other, "production", quantity=1)
    orders = OrderService(other.db, other.owner_id)
    order = orders.check(terms(orders))
    reviews = ReconciliationService(other.db, other.owner_id)
    row = reviews.observe(count(reviews, 0))
    assert client.post(f"{BASE}/drafts/{foreign_draft}/cancel", headers=headers).status_code == 404
    assert client.post(f"{BASE}/drafts/{foreign_draft}/confirm", headers=headers,
                       json=foreign_confirm.model_dump(mode="json")).status_code == 404
    assert other.get_draft(foreign_draft).status == "pending" and not other.events()
    assert client.get(f"{BASE}/orders/{order.order_id}/decision").status_code == 404
    path = f"{BASE}/reconciliations/{row.id}"
    assert client.get(path).status_code == 404
    assert client.put(path + "/explanations", headers=headers, json={"draft_ids": []}).status_code == 404
    assert client.post(path + "/cancel", headers=headers).status_code == 404


def test_concurrent_extraction(writers):
    with writers() as db:
        service = setup_owner(db)
        owner = service.owner_id
        source = service.save_utterance(UtteranceCreate(original_text="Two jars"))
    result = mock_extraction(source.id, {"quantity": "1"}, {"quantity": "1"})
    barrier = Barrier(2)

    def run(_):
        with writers() as db:
            barrier.wait(timeout=10)
            rows = LedgerService(db, owner).submit_extraction(source.id, result)
            return [row.id for row in rows]

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(run, range(2))
    assert first == second and len(set(first)) == 2
    with writers() as db:
        assert db.scalar(select(func.count()).select_from(EventDraft).filter_by(utterance_id=source.id)) == 2


def test_concurrent_count_creation(writers):
    with writers() as db:
        service = setup_owner(db)
        owner = service.owner_id
        business = service.get_business().id
        body = count(service, 0).model_copy(update={"idempotency_key": "same-count"})
    barrier = Barrier(2)

    def observe(_):
        with writers() as db:
            barrier.wait(timeout=10)
            return ReconciliationService(db, owner).observe(body).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(observe, range(2))
    assert first == second
    with writers() as db:
        assert db.scalar(select(func.count()).select_from(StockObservation).filter_by(
            business_id=business)) == 1


def test_reconciliation_retry_replace_release_and_stale(founder):
    client, headers, service = founder
    post(service, "production", quantity=6)
    body = count(service, 0).model_dump(mode="json")
    body["idempotency_key"] = "physical-count"
    url = BASE + "/reconciliations"
    first = client.post(url, headers=headers, json=body)
    assert first.status_code == 201
    row = first.json()
    path = url + "/" + row["id"]
    assert ReconciliationResponse.model_validate(client.get(path).json()) == ReconciliationResponse.model_validate(row)
    assert client.post(url, headers=headers, json=body).json()["id"] == row["id"]
    assert client.post(url, headers=headers, json={**body, "explanation": "Changed"}).status_code == 409
    business_id = service.get_business().id
    with service.db.begin():
        assert service.db.scalar(select(func.count()).select_from(StockObservation).filter_by(
            business_id=business_id)) == 1
    source = service.save_utterance(UtteranceCreate(original_text="Credit sale"))
    draft, = service.submit_extraction(source.id, mock_extraction(
        source.id, {"event_type": "credit_sale", "quantity": 2}))
    ids = {"draft_ids": [str(draft.id)]}
    update = path + "/explanations"
    assert client.put(update, json=ids).status_code == 403
    partial = client.put(update, headers=headers, json=ids).json()
    assert Decimal(partial["explained_discrepancy"]["value"]) == -2
    assert Decimal(partial["unresolved_discrepancy"]["value"]) == -4
    assert client.post(f"{BASE}/drafts/{draft.id}/cancel", headers=headers).status_code == 409
    assert client.post(path + "/confirm", headers=headers, json={**ids, "idempotency_key": "post"}).status_code == 422
    assert service.summary().recorded_inventory.value == 6
    assert service.summary().outstanding_receivables.value == 0
    replacement = prepare(service, "gift", quantity=6)[0]
    new_ids = {"draft_ids": [str(replacement)]}
    assert client.put(update, headers=headers, json=new_ids).status_code == 200
    assert service.reject(draft.id).status == "rejected"
    post(service, "production", quantity=1)
    stale = client.post(path + "/confirm", headers=headers, json={**new_ids, "idempotency_key": "post"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_reconciliation"
    assert client.post(path + "/cancel").status_code == 403
    for _ in range(2):
        assert client.post(path + "/cancel", headers=headers).json()["confirmation_status"] == "cancelled"
    assert service.reject(replacement).status == "rejected"
    assert service.summary().recorded_inventory.value == 7


def test_get_does_not_approve_changed_pending_decision(founder):
    client, headers, service = founder
    order = service.check(terms(service, 3))
    path = f"{BASE}/orders/{order.order_id}"
    assert client.get(path + "/decision").json()["feasibility_status"] == "unknown"
    service.put_profile(profile(service, 1))
    assert client.get(path + "/decision").json()["feasibility_status"] == "conditional"
    post(service, "production", quantity=3)
    assert client.get(path + "/decision").json()["feasibility_status"] == "feasible"
    result = client.post(path + "/accept", headers=headers, json=acceptance().model_dump(mode="json"))
    assert result.status_code == 409 and result.json()["error"]["code"] == "stale_order"
    assert len(service.events()) == 1


def test_golden_reassessment_is_read_only(founder):
    client, headers, service = founder
    assert client.put(BASE + "/businesses/me/opening-cash", headers=headers,
                      json={"opening_cash": "490.00"}).status_code == 200
    post(service, "opening_stock", quantity=10)
    post(service, "production", quantity=30)
    post(service, "cash_sale", quantity=22, amount=1000)
    reviews = ReconciliationService(service.db, service.owner_id)
    review = reviews.observe(count(service, 12))
    proposals = [prepare(service, "gift", quantity=3)[0],
                 prepare(service, "credit_sale", quantity=2, amount=300)[0],
                 prepare(service, "damage", quantity=1)[0]]
    path = f"{BASE}/reconciliations/{review.id}"
    ids = {"draft_ids": [str(key) for key in proposals]}
    assert client.put(path + "/explanations", headers=headers, json=ids).status_code == 200
    assert service.summary().recorded_inventory.value == 18
    reviews.confirm_review(review.id, request_for(proposals))
    assert client.get(path).json()["confirmation_status"] == "confirmed"
    assert client.post(path + "/cancel", headers=headers).status_code == 409
    service.put_profile(profile(service))
    order = service.check(terms(service))
    url = f"{BASE}/orders/{order.order_id}/decision"

    def decision():
        result = client.get(url)
        assert result.status_code == 200
        return result.json()

    def saved():
        with service.db.begin():
            row = service.db.get(Order, order.order_id)
            size = service.db.scalar(select(func.count()).select_from(Order).filter_by(
                business_id=row.business_id))
            return size, row.status, row.feasibility_snapshot

    initial = saved()
    before = service.events()
    first = decision()
    assert first["feasibility_status"] == "conditional"
    assert Decimal(first["additional_production_required"]["value"]) == 28
    assert Decimal(first["estimated_material_cost"]["value"]) == Decimal("1689.34")
    assert Decimal(first["cash_shortfall"]["value"]) == Decimal("199.34")
    assert Decimal(first["projected_revenue"]) == 5200
    assert Decimal(first["outstanding_receivables"]) == 300
    assert Decimal(first["available_cash"]["value"]) == 1490
    assert saved() == initial and service.events() == before
    service.accept(order.order_id, acceptance())
    service.advance(order.order_id, receipt(200))
    after = decision()
    assert Decimal(after["committed_quantity"]) == 0
    assert Decimal(after["available_cash"]["value"]) == 1690
    assert Decimal(after["cash_shortfall"]["value"]) == 0
    assert after["capacity_assessment"] == "unknown"
    assert after["feasibility_status"] == "conditional"
    service.put_profile(profile(service, 5))
    assert decision()["feasibility_status"] == "feasible"
    post(service, "production", quantity=2)
    post(service, "expense", amount=10)
    changed = decision()
    assert Decimal(changed["additional_production_required"]["value"]) == 26
    assert Decimal(changed["available_cash"]["value"]) == 1680
    competing = service.check(terms(service, 5))
    service.accept(competing.order_id, acceptance("second"))
    history = service.events()
    final = decision()
    assert Decimal(final["committed_quantity"]) == 5
    assert Decimal(final["available_stock"]["value"]) == 9
    assert Decimal(final["available_cash"]["value"]) == 1680
    assert saved() == (2, "accepted", initial[2])
    assert service.events() == history
