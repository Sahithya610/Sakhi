"""Use only the existing authenticated browser and isolated sakhi_test writers."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.core.temporal import end_of_day, zone_for
from app.models import BusinessEvent, EventDraft, Order
from app.schemas.business import OpeningCashConfirm, UtteranceCreate
from app.schemas.operations import ReconciliationCreate
from app.services.ledger import LedgerError
from app.services.reconciliation import ReconciliationService
from tests.test_auth_postgres import BASE, browser, cfg, writers
from tests.test_integration_contracts import mock_extraction
from tests.test_integration_postgres import founder
from tests.test_ledger_postgres import post
from tests.test_orders_postgres import profile


def test_date_only_golden_travel_and_immediate_actions(founder):
    client, csrf, service = founder
    service.initialize_cash(OpeningCashConfirm(opening_cash=1490))
    post(service, "production", quantity=14)
    post(service, "credit_sale", quantity=2, amount=300)
    service.put_profile(profile(service))
    zone = "America/New_York"
    day = datetime.now(zone_for(zone)).date() + timedelta(days=15)
    home = {**csrf, "X-Timezone": zone}
    away = {**csrf, "X-Timezone": "Pacific/Auckland"}
    body = {"product_id": str(service.get_product().id), "quantity": "40",
            "unit_selling_price": "130", "deadline": day.isoformat()}
    first = client.post(BASE + "/orders/check", headers=home, json=body)
    assert first.status_code == 200
    result = first.json()
    order_id = UUID(result["order_id"])
    url = f"{BASE}/orders/{order_id}"
    assert result["production_days"] == 15
    assert result["inputs"]["deadline_context"] == {
        "precision": "date", "timezone": zone, "original": day.isoformat(),
    }
    assert result["requested_quantity"] == "40"
    assert result["inputs"]["terms"]["unit_selling_price"] == "130.00"
    assert result["estimated_material_cost"]["value"] == "1689.34"
    assert result["cash_shortfall"]["value"] == "199.34"
    assert result["projected_revenue"] == "5200.00"
    assert result["outstanding_receivables"] == "300.00"
    assert result["feasibility_status"] == "conditional"
    before = service.events()
    with service.db.begin():
        order = service.db.get(Order, order_id)
        assert order.deadline == end_of_day(day, zone)
        stored = order.feasibility_snapshot
    current = client.get(url + "/decision", headers=away).json()
    for key in ("production_days", "requested_quantity", "cash_shortfall", "additional_production_required"):
        assert current[key] == result[key]
    assert current["inputs"]["deadline_context"] == result["inputs"]["deadline_context"]
    assert service.events() == before
    with service.db.begin():
        assert service.db.get(Order, order_id).feasibility_snapshot == stored
    action = {"idempotency_key": "accept", "acknowledge_conditions": True}
    assert client.post(url + "/accept", headers={"X-Timezone": zone}, json=action).status_code == 403
    for _ in range(2):
        accepted = client.post(url + "/accept", headers=away, json=action)
        assert accepted.status_code == 200
        assert accepted.json()["quantity"] == "40"
    receipt = {"idempotency_key": "advance", "amount": "200"}
    paid = client.post(url + "/advance", headers=away, json=receipt).json()
    assert paid["amount"] == "200.00" and paid["activity_context"]["precision"] == "system"
    retry = client.post(url + "/advance", headers=home, json={**receipt, "amount": "200.00"})
    assert retry.json()["id"] == paid["id"]
    after = client.get(url + "/decision", headers=away).json()
    assert after["available_cash"]["value"] == "1690.00"
    assert after["cash_shortfall"]["value"] == "0.00"
    assert after["capacity_assessment"] == "unknown" and after["committed_quantity"] == "0"
    reverse = f"{BASE}/events/{paid['id']}/reverse"
    ids = [client.post(reverse, headers=away, json={"idempotency_key": "undo"}).json()["id"]
           for _ in range(2)]
    assert ids[0] == ids[1] and service.summary().available_cash.value == Decimal("1490")


def test_default_exact_offset_and_bad_zone(founder):
    client, csrf, service = founder
    url = BASE + "/orders/check"
    data = {"product_id": str(service.get_product().id), "quantity": "2.100",
            "unit_selling_price": "0.50", "deadline": "2099-01-07"}
    fallback = client.post(url, json=data, headers=csrf).json()
    assert fallback["inputs"]["deadline_context"]["timezone"] == "Asia/Kolkata"
    assert fallback["requested_quantity"] == "2.1"
    invalid = client.post(url, json=data, headers={**csrf, "X-Timezone": "No/Such_Zone"})
    assert invalid.status_code == 422
    data["deadline"] = "2099-01-07T02:00:00+09:00"
    result = client.post(url, json=data, headers={**csrf, "X-Timezone": "America/Chicago"}).json()
    context = result["inputs"]["deadline_context"]
    assert context["precision"] == "instant" and context["original"] == data["deadline"]
    assert datetime.fromisoformat(result["inputs"]["terms"]["deadline"]) == datetime.fromisoformat(data["deadline"])
    revisit = client.get(f"{BASE}/orders/{result['order_id']}/decision").json()
    assert revisit["inputs"]["deadline_context"] == context
    assert client.post(url, headers=csrf, json={**data, "deadline": "2099-01-07T02:00:00"}).status_code == 422


def test_historical_day_keeps_provenance_and_rejects_ambiguous_count(founder):
    client, csrf, service = founder
    source = service.save_utterance(UtteranceCreate(original_text="Yesterday 2 jars"))
    product = service.get_product().id
    data = {"event_type": "production", "product_id": str(product),
            "quantity": "2.000", "occurred_at": "2025-11-02"}
    extraction = mock_extraction(source.id, data)
    draft, = service.submit_extraction(source.id, extraction, timezone_name="America/New_York")
    assert draft.fields.occurred_at == date(2025, 11, 2)
    assert draft.activity_context.precision == "date"
    assert service.events() == []
    away = {**csrf, "X-Timezone": "Asia/Kolkata"}
    path = f"{BASE}/drafts/{draft.id}"
    edited = client.patch(path, headers=away, json={"quantity": "2.50"}).json()
    assert edited["activity_context"]["timezone"] == "America/New_York"
    assert edited["fields"]["occurred_at"] == "2025-11-02"
    confirm = {"idempotency_key": "historical", "fields": edited["fields"]}
    result = client.post(path + "/confirm", headers=away, json=confirm)
    assert result.status_code == 201
    event = result.json()
    assert event["occurred_at"] == "2025-11-02" and event["quantity"] == "2.5"
    confirm["fields"]["quantity"] = "2.500"
    assert client.post(path + "/confirm", headers=csrf, json=confirm).json()["id"] == event["id"]
    listed = client.get(BASE + "/events", headers=away).json()
    assert len(listed) == 1 and listed[0]["occurred_at"] == "2025-11-02"
    with service.db.begin():
        row = service.db.get(BusinessEvent, UUID(event["id"]))
        assert row.occurred_at == datetime.fromisoformat("2025-11-03T04:59:59.999999Z")
        saved = service.db.get(EventDraft, draft.id)
        assert saved.provenance["original"]["fields"]["occurred_at"] == "2025-11-02"
    review = ReconciliationService(service.db, service.owner_id)
    count = {"product_id": product, "quantity": "2.5", "observed_at": "2025-11-02T14:00:00Z"}
    with pytest.raises(LedgerError) as error:
        review.observe(ReconciliationCreate(observation=count))
    assert error.value.code == "ambiguous_activity_time"
    count["observed_at"] = "2025-11-03T05:00:00Z"
    assert review.observe(ReconciliationCreate(observation=count)).discrepancy.value == 0
    assert service.summary().recorded_inventory.value == Decimal("2.5")
