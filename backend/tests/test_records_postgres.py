"""Phase 8 reports use real cookies and the isolated PostgreSQL fixture."""
from datetime import date, datetime

from app.schemas.business import OpeningCashConfirm
from app.schemas.events import DraftUpdate, ReversalCreate
from app.services.reconciliation import ReconciliationService
from tests.test_auth_postgres import BASE, browser, cfg, writers
from tests.test_integration_postgres import founder
from tests.test_ledger_postgres import post, prepare, setup_owner
from tests.test_orders_postgres import acceptance, profile, receipt, terms
from tests.test_reconciliation_postgres import count, request_for

URL = BASE + "/records"


def test_empty_and_other_business(founder, writers):
    client, _, service = founder
    with writers() as db:
        other = setup_owner(db)
        post(other, "expense", amount=999)
        result = client.get(URL, headers={"X-User-Id": str(other.owner_id)})
        diary = client.get(URL, params={"view": "diary"}, headers={"X-User-Id": str(other.owner_id)})
        assert diary.status_code == 200
        assert diary.json()["events"] == diary.json()["immediate_receipts"] == []
        assert diary.json()["confirmed_activity"]["expenses"] == "0.00"
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    report = result.json()
    assert report["business_id"] == str(service.get_business().id)
    assert report["designation"] == "Self-reported business records"
    assert report["events"] == report["drafts"] == []
    assert report["confirmed_activity"]["expenses"] == "0.00"
    assert report["current"]["available_cash"] == {"state": "unknown", "value": None}
    assert report["current"]["outstanding_receivables"] == {"state": "confirmed", "value": "0.00"}
    assert report["products"][0]["current_recorded_inventory"] == {"state": "confirmed", "value": "0"}
    service.initialize_cash(OpeningCashConfirm(opening_cash=0))
    assert client.get(URL).json()["current"]["available_cash"] == {"state": "confirmed", "value": "0.00"}
    for params in ({"limit": 101}, {"limit": 0}, {"offset": -1}, {"start_date": "2025-02-29"},
                   {"start_date": "2026-02-02", "end_date": "2026-02-01"},
                   {"business_id": str(service.get_business().id)}):
        assert client.get(URL, params=params).status_code == 422


def test_nonzero_opening_cash_is_not_period_income(founder):
    client, _, service = founder
    service.initialize_cash(OpeningCashConfirm(opening_cash=490))
    post(service, "opening_stock", quantity=22)
    post(service, "cash_sale", quantity=22, amount=1000)
    report = client.get(URL).json()
    assert report["confirmed_activity"]["cash_sales"] == "1000.00"
    assert report["confirmed_activity"]["net_cash_movement"] == "1000.00"
    assert report["current"]["available_cash"]["value"] == "1490.00"


def test_golden_records_and_pages(founder):
    client, _, service = founder
    service.initialize_cash(OpeningCashConfirm(opening_cash=0))
    post(service, "opening_stock", quantity=10)
    post(service, "production", quantity=30)
    post(service, "cash_sale", quantity=22, amount=2860)
    post(service, "expense", amount=1370)
    prepare(service, "expense", amount=999)
    review = ReconciliationService(service.db, service.owner_id)
    cancelled = review.observe(count(review, 12))
    review.cancel(cancelled.id)
    row = review.observe(count(review, 12))
    ids = [prepare(service, "gift", quantity=3)[0],
           prepare(service, "credit_sale", quantity=2, amount=300)[0],
           prepare(service, "damage", quantity=1)[0]]
    review.propose(row.id, ids)
    before = client.get(URL).json()
    assert before["total_events"] == 4 and before["drafts"] == []
    assert before["confirmed_activity"]["expenses"] == "1370.00"
    assert before["products"][0]["current_recorded_inventory"]["value"] == "18"
    assert before["confirmed_activity"]["credit_sales"] == "0.00"
    review.confirm_review(row.id, request_for(ids))
    service.put_profile(profile(service))
    decision = service.check(terms(service))
    report = client.get(URL).json()
    assert report["confirmed_activity"] == {
        "cash_sales": "2860.00", "expenses": "1370.00", "credit_sales": "300.00",
        "advances": "0.00", "repayments": "0.00", "net_cash_movement": "1490.00",
        "orders_accepted": 0,
    }
    assert report["current"]["available_cash"] == {"state": "confirmed", "value": "1490.00"}
    assert report["current"]["pending_checks"] == 1
    assert report["current"]["outstanding_receivables"]["value"] == "300.00"
    assert report["products"][0]["current_recorded_inventory"]["value"] == "12"
    assert report["products"][0]["period_production"] == "30"
    service.accept(decision.order_id, acceptance())
    service.advance(decision.order_id, receipt(200))
    advanced = client.get(URL).json()
    assert advanced["confirmed_activity"] == {
        **report["confirmed_activity"], "advances": "200.00",
        "net_cash_movement": "1690.00", "orders_accepted": 1,
    }
    assert advanced["current"]["available_cash"] == {"state": "confirmed", "value": "1690.00"}
    assert advanced["current"]["outstanding_receivables"]["value"] == "300.00"
    assert advanced["products"][0]["current_recorded_inventory"]["value"] == "12"

    # Additional movements exercise repayment classification and pagination.
    post(service, "credit_repayment", amount="25.50")
    post(service, "expense", amount=5)
    result = client.get(URL).json()
    assert result["confirmed_activity"] == {
        "cash_sales": "2860.00", "credit_sales": "300.00", "advances": "200.00",
        "repayments": "25.50", "expenses": "1375.00", "net_cash_movement": "1710.50",
        "orders_accepted": 1,
    }
    assert result["current"]["available_cash"]["value"] == "1710.50"
    assert result["current"]["outstanding_receivables"]["value"] == "274.50"
    assert result["current"]["accepted_orders"] == 1
    pages = []
    for offset in range(0, 12, 3):
        page = client.get(URL, params={"offset": offset, "limit": 3}).json()
        assert page["total_events"] == 11 and page["confirmed_activity"] == result["confirmed_activity"]
        pages.extend(page["events"])
    assert pages == result["events"]
    assert len({item["id"] for item in pages}) == 11


def test_calendar_bounds_and_reversal_across_periods(founder):
    client, _, service = founder

    def expense(when, amount):
        draft_id, body = prepare(service, "expense", amount=amount)
        service.correct(draft_id, DraftUpdate(occurred_at=when))
        body.fields.occurred_at = when
        return service.confirm(draft_id, body)

    expense(datetime.fromisoformat("2025-03-09T04:59:59+00:00"), 7)
    original = expense(datetime.fromisoformat("2025-03-09T05:00:00+00:00"), 8)
    expense(date(2025, 3, 9), "0.25")
    expense(datetime.fromisoformat("2025-03-10T03:59:59.999999+00:00"), 9)
    service.reverse(original.id, ReversalCreate(idempotency_key="undo", occurred_at="2025-03-10T04:00:00Z"))

    def day(value):
        return client.get(URL, headers={"X-Timezone": "America/New_York"},
                          params={"start_date": value, "end_date": value}).json()

    result = day("2025-03-09")
    assert result["timezone"] == "America/New_York" and result["total_events"] == 3
    assert result["confirmed_activity"]["expenses"] == "17.25"
    assert result["events"][0]["occurred_at"] == "2025-03-09"
    assert result["events"][0]["activity_context"]["timezone"] == "Asia/Kolkata"
    assert result["events"][0]["activity_context"]["precision"] == "date"
    later = day("2025-03-10")
    assert later["confirmed_activity"]["expenses"] == "-8.00"
    assert later["confirmed_activity"]["net_cash_movement"] == "8.00"
    assert later["current"] == result["current"]
    assert client.get(URL).json()["confirmed_activity"]["expenses"] == "16.25"
