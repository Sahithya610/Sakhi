from datetime import date, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.extraction import OperationProposal
from app.services.business_queries import period
from app.services.conversation import UnderstandRequest


@pytest.mark.parametrize("phrase,start,end", [
    ("today", "2027-01-01", "2027-01-01"),
    ("నిన్న", "2026-12-31", "2026-12-31"),
    ("ಈ ವಾರ", "2026-12-28", "2027-01-01"),
    ("last week", "2026-12-21", "2026-12-27"),
    ("इस महीने", "2027-01-01", "2027-01-01"),
    ("last month", "2026-12-01", "2026-12-31"),
    ("December 5, 2026", "2026-12-05", "2026-12-05"),
    ("from 2026-12-01 to 2026-12-15", "2026-12-01", "2026-12-15"),
])
def test_founder_calendar(phrase, start, end):
    context = SimpleNamespace(reference_time=datetime.fromisoformat("2026-12-31T18:30:00Z"),
                              timezone="Asia/Kolkata")
    assert period(phrase, context) == (date.fromisoformat(start), date.fromisoformat(end))
    context.timezone = "UTC"
    assert period("today", context) == (date(2026, 12, 31),) * 2
    assert period("all time", context) == (None, None)


@pytest.mark.parametrize("phrase", [None, "कल", "recently", "03/04/2026", "from 2026-01-01",
                                    "2026-02-30", "2027-01-02", "2026-12-31 to 2026-01-01"])
def test_no_guessed_period(phrase):
    context = SimpleNamespace(reference_time=datetime.fromisoformat("2027-01-01T05:00:00Z"), timezone="UTC")
    assert period(phrase, context) is None


@pytest.mark.parametrize("field", ["owner_id", "business_id", "value", "stated_total", "quantity"])
def test_queries_reject_supplied_identity_and_values(field):
    data = {"intent": "sales_query", field: "123"}
    with pytest.raises(ValidationError):
        OperationProposal.model_validate(data)
    with pytest.raises(ValidationError):
        UnderstandRequest(previous_queries=[data])
