from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.temporal import DEFAULT_ZONE, device_zone, end_of_day, reference_time, upper_bound, zone_for
from app.main import app, settings
from app.schemas.business import BusinessSummary
from app.schemas.events import DraftFields, EventFields, ReversalCreate
from app.schemas.operations import AdvanceCreate, CostProfilePut, OrderCheck, StockObservationCreate
from app.services.decision import production_days
from app.services.ledger import LedgerError
from app.services.reconciliation import before_count


def order(deadline):
    return OrderCheck(product_id=uuid4(), deadline=deadline, quantity="40", unit_selling_price="130")


@pytest.mark.parametrize("zone,day,utc", [
    ("Asia/Kolkata", "2027-01-07", "2027-01-07T18:29:59.999999Z"),
    ("America/New_York", "2025-03-09", "2025-03-10T03:59:59.999999Z"),
    ("America/New_York", "2025-11-02", "2025-11-03T04:59:59.999999Z"),
    ("Pacific/Kiritimati", "2028-02-29", "2028-02-29T09:59:59.999999Z"),
    ("UTC", "2026-12-31", "2026-12-31T23:59:59.999999Z"),
])
def test_local_end(zone, day, utc):
    bound = end_of_day(date.fromisoformat(day), zone)
    assert bound == datetime.fromisoformat(utc)
    assert bound.astimezone(zone_for(zone)).date().isoformat() == day


def test_calendar_boundaries():
    instant = datetime.fromisoformat("2026-12-31T18:30:00Z")
    deadline = end_of_day(date(2027, 1, 1), DEFAULT_ZONE)
    assert production_days(instant - timedelta(microseconds=1), deadline) == 1
    assert production_days(instant, deadline) == 0
    assert production_days(instant, deadline, "UTC") == 1
    # Twenty-three elapsed hours across the spring transition still span one local day.
    assert production_days(datetime.fromisoformat("2025-03-09T05:00:00Z"),
                           datetime.fromisoformat("2025-03-10T04:00:00Z"), "America/New_York") == 1
    with pytest.raises(ValueError):
        end_of_day(date(2011, 12, 30), "Pacific/Apia")


def test_header_and_trusted_reference():
    assert device_zone.get() == "Asia/Kolkata"
    token = device_zone.set("Pacific/Auckland")
    try:
        before = datetime.now(UTC)
        zone, now = reference_time()
        assert zone == "Pacific/Auckland" and before <= now <= datetime.now(UTC)
    finally:
        device_zone.reset(token)
    with TestClient(app) as client:
        for invalid in ("", "Bad/City", "../UTC", "UTC+25", "localtime"):
            response = client.get("/health", headers={"X-Timezone": invalid})
            assert response.status_code == 422
            assert response.json()["error"]["details"][0]["code"] == "invalid_timezone"
        assert client.get("/health", headers={"X-Timezone": "Asia/Kolkata"}).status_code == 200
        assert client.get(settings.api_prefix + "/summary", headers={"X-Timezone": "UTC"}).status_code == 401
        for origin in settings.cors_origins:
            result = client.options(settings.api_prefix + "/orders/check", headers={
                "Origin": str(origin).rstrip("/"), "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "X-Timezone, Content-Type, " + settings.csrf_header,
            })
            assert result.status_code == 200


def test_date_and_offset_inputs():
    assert order("2099-01-01").deadline == date(2099, 1, 1)
    exact = order("2099-01-01T00:30:00.123456+09:00").deadline
    assert exact.utcoffset() == timedelta(hours=9)
    assert upper_bound(exact, "America/New_York") == datetime.fromisoformat("2098-12-31T15:30:00.123456Z")
    assert DraftFields().occurred_at is None
    assert DraftFields(occurred_at="2024-02-29").model_dump(mode="json")["occurred_at"] == "2024-02-29"
    with pytest.raises(ValidationError):
        EventFields(event_type="expense", amount=1)
    with pytest.raises(ValidationError):
        StockObservationCreate(product_id=uuid4(), quantity=0, observed_at="2024-02-29")
    with pytest.raises(ValidationError):
        ReversalCreate(idempotency_key="bad", occurred_at=None)
    assert AdvanceCreate(idempotency_key="now", amount="1.00").occurred_at is None


@pytest.mark.parametrize("value", ["2099-02-29", "2099-01-01T00:00:00", "tomorrow", 1234, ""])
def test_invalid_dates(value):
    with pytest.raises(ValidationError):
        order(value)
    with pytest.raises(ValidationError):
        DraftFields(occurred_at=value)


def test_counts_never_guess_intraday_sequence():
    day = date(2026, 1, 1)
    count = datetime.fromisoformat("2026-01-01T18:30:00Z")
    assert before_count(day, "Asia/Kolkata", count)
    with pytest.raises(LedgerError, match="order of activity"):
        before_count(day, "America/New_York", count)
    assert not before_count(date(2026, 1, 3), "Asia/Kolkata", count)


@pytest.mark.parametrize("value,canonical", [("40", "40"), ("40.000", "40"), ("0.125", "0.125"),
                                               ("1.200", "1.2"), ("10.010", "10.01")])
def test_canonical_numbers(value, canonical):
    body = CostProfilePut(product_id=uuid4(), batch_quantity=value, batch_material_cost=130)
    assert body.model_dump(mode="json")["batch_quantity"] == canonical
    assert body.model_dump(mode="json")["batch_material_cost"] == "130.00"
    assert isinstance(body.model_dump()["batch_quantity"], Decimal)
    known = {"state": "confirmed", "value": 0}
    summary = BusinessSummary(product_id=uuid4(), recorded_inventory=known, available_cash=known,
                              outstanding_receivables={"state": "unknown", "value": None})
    data = summary.model_dump(mode="json")
    assert data["recorded_inventory"]["value"] == "0"
    assert data["available_cash"]["value"] == "0.00"
    assert data["outstanding_receivables"]["value"] is None
