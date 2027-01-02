"""Exercise the same guarded PostgreSQL fixtures and authenticated routes as Reconcile."""
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.models import Reconciliation, StockObservation
from app.schemas.operations import ReconciliationResponse
from app.schemas.events import DraftConfirm, DraftUpdate, ReversalCreate
from tests.test_integration_postgres import BASE, browser, cfg, founder, writers
from tests.test_ledger_postgres import prepare, setup_owner


def test_stock_entries_counts_and_history(founder):
    client, headers, service = founder
    product = service.get_product()
    path = BASE + "/stock/confirm"

    def report(query=""):
        result = client.get(BASE + "/records/stock" + query)
        assert result.status_code == 200
        return result.json()

    def submit(body):
        return client.post(path, headers=headers, json=body)

    assert report()["history"] == []
    body = dict(kind="stock_received", quantity="10.125", product_id=str(product.id),
                confirmed=True, idempotency_key="receipt")
    assert client.post(path, json=body).status_code == 403
    for change in ({"quantity": "0"}, {"quantity": "1.1234"}, {"confirmed": False},
                   {"confirmed": 1}, {"kind": "stock_adjustment"}, {"amount": "15"}):
        assert submit({**body, **change}).status_code == 422
    other = setup_owner(service.db)
    assert submit({**body, "product_id": str(other.get_product().id)}).status_code == 404
    receipt = submit(body)
    assert receipt.status_code == 201
    assert submit(body).json()["id"] == receipt.json()["id"]
    assert submit({**body, "quantity": "11"}).status_code == 409
    assert submit({**body, "kind": "gift", "quantity": "12", "idempotency_key": "over"}).status_code == 409
    for kind, quantity in [("production", "5"), ("damage", "1"), ("gift", "2")]:
        assert submit({**body, "kind": kind, "quantity": quantity, "idempotency_key": kind}).status_code == 201
    draft, sale = prepare(service, "cash_sale", quantity=4, amount="100")
    now = datetime.now(UTC)
    service.correct(draft, DraftUpdate(occurred_at=now))
    sale = DraftConfirm(idempotency_key=sale.idempotency_key, fields={**sale.fields.model_dump(), "occurred_at": now})
    service.confirm(draft, sale)
    data = report()
    assert Decimal(data["recorded"]["value"]) == Decimal("8.125")
    assert Decimal(data["produced"]) == 5 and Decimal(data["sold"]) == 4
    assert data["total"] == 5 and data["pending"] == []
    assert report("?offset=1&limit=2")["history"] == data["history"][1:3]
    assert other.events() == []
    assert service.summary().net_cash_movement.value == 100
    assert client.get(BASE + "/records").json()["total_events"] == 5

    count = dict(require_new_check=True, idempotency_key="count", observation=dict(
        product_id=str(product.id), quantity="7.125", observed_at=datetime.now(UTC).isoformat()))
    path = BASE + "/reconciliations"
    review = submit(count).json()
    assert submit(count).json()["id"] == review["id"]
    assert submit({**count, "idempotency_key": "another"}).status_code == 409
    pending = report()
    assert pending["latest_count"] == pending["pending"][0]["observation"]
    assert [ReconciliationResponse.model_validate(item) for item in pending["pending"]] == [
        ReconciliationResponse.model_validate(review)]
    assert pending["recorded"] == data["recorded"]
    assert Decimal(review["unresolved_discrepancy"]["value"]) == -1
    damage = prepare(service, "damage", quantity=1)[0]
    path += "/" + review["id"]
    ids = {"draft_ids": [str(damage)]}
    assert client.put(path + "/explanations", headers=headers, json=ids).status_code == 200
    assert report()["recorded"] == data["recorded"]
    path += "/confirm"
    assert submit({**ids, "idempotency_key": "approve"}).status_code == 200
    after = report()
    assert not after["pending"] and Decimal(after["recorded"]["value"]) == Decimal("7.125")
    correction = next(row for row in after["history"] if row["reconciliation_id"] == review["id"])
    service.reverse(UUID(correction["id"]),
                    ReversalCreate(idempotency_key="undo"))
    final = report()
    assert final["recorded"] == data["recorded"]
    assert final["history"][0]["reverses_id"] == correction["id"]
    assert any(row["id"] == correction["id"] and row["reversed"] for row in final["history"])



def test_legacy_count_cannot_block_a_new_review(founder):
    client, headers, service = founder
    product = service.get_product()
    with service.db.begin():
        observation = StockObservation(business_id=product.business_id, product_id=product.id,
                                       quantity=2, observed_at=datetime.now(UTC))
        service.db.add(observation)
        service.db.flush()
        service.db.add(Reconciliation(business_id=product.business_id,
                                      observation_id=observation.id, discrepancy=2))
    before = client.get(BASE + "/records/stock").json()
    assert before["pending"] == [] and Decimal(before["latest_count"]["quantity"]) == 2
    body = {"require_new_check": True, "observation": {
        "product_id": str(product.id), "quantity": "3", "observed_at": datetime.now(UTC).isoformat()}}
    fresh = client.post(BASE + "/reconciliations", headers=headers, json=body)
    assert fresh.status_code == 201
    assert client.post(BASE + "/reconciliations", headers=headers, json=body).status_code == 409
    after = client.get(BASE + "/records/stock").json()
    assert [row["id"] for row in after["pending"]] == [fresh.json()["id"]]
    assert Decimal(after["recorded"]["value"]) == 0
