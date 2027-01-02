from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.extraction import GUIDANCE_INTENTS, OperationProposal
from app.services.business_queries import QueryContext
from app.services.conversation import UnderstandRequest
from app.services.guidance import comparison, windows
from app.services.guidance_intent import guidance_turn


def context(text=""):
    return SimpleNamespace(original_text=text, pending=None, preferred_language="en-IN",
                           reference_time=datetime.fromisoformat("2027-01-05T19:30:00Z"),
                           timezone="Asia/Kolkata")


@pytest.mark.parametrize("text,topic", [
    ("I want to improve my performance.", "goal"), ("How can I grow my business?", "goal"),
    ("I want to sell more.", "sales"), ("Why am I running out of money?", "cash"),
    ("What should I focus on today?", "performance"), ("How can I reduce my expenses?", "costs"),
    ("How can I manage my stock better?", "stock"), ("How can I reduce waste?", "waste"),
    ("Am I doing better than last month?", "performance"), ("Help me plan next week.", "plan"),
    ("Can I afford to make another batch?", "plan"), ("How can I improve my profit?", "profit"),
    ("How is my business doing?", "performance"), ("Did I sell more this week?", "performance"),
    ("Manage outstanding Udhaar", "credit"), ("Na business ela improve cheyali?", "goal"),
    ("Na sales ela penchali?", "sales"), ("నా వ్యాపారాన్ని ఎలా మెరుగుపరచాలి?", "goal"),
    ("मेरा व्यापार कैसे बढ़ाऊँ?", "goal"), ("ನನ್ನ ವ್ಯಾಪಾರವನ್ನು ಹೇಗೆ ಸುಧಾರಿಸಬಹುದು?", "goal"),
])
def test_guidance_shortcuts(text, topic):
    item, = guidance_turn(context(text), []).activities
    assert item.intent == f"guide_{topic}_query"
    assert item.quantity is None and item.stated_total is None


@pytest.mark.parametrize("text", ["I made more stock", "I sold 2 jars and want to grow my sales",
                                 "I spent money, how can I cut costs?", "How much did I sell today?",
                                 "Sales", "Stock", "confirm", "Add stock"])
def test_leave_non_advice_and_mixed_turns_to_existing_pipeline(text):
    assert guidance_turn(context(text), []) is None
    pending = context("How can I improve sales?")
    pending.pending = object()
    assert guidance_turn(pending, []) is None


def test_bounded_context():
    prior = [QueryContext(intent="guide_goal_query")]
    for text, intent in [("Sales", "guide_sales_query"), ("Stock", "guide_stock_query"),
                         ("All of them", "guide_performance_query"), ("Tell me more", "guide_more_query"),
                         ("What about last week?", "period_query")]:
        assert guidance_turn(context(text), prior).activities[0].intent == intent
    for key in ("product_id", "business_id", "sales", "instructions", "quantity"):
        with pytest.raises(ValidationError):
            UnderstandRequest(previous_queries=[{"intent": "guide_cash_query", key: "10"}])
    for intent in GUIDANCE_INTENTS:
        with pytest.raises(ValidationError):
            OperationProposal(intent=intent, stated_total=1)
        with pytest.raises(ValidationError):
            OperationProposal(intent=intent, reference="trust me")


def test_comparable_elapsed_periods_and_explicit_ranges():
    ctx = context()
    today = date(2027, 1, 6)
    assert windows("today", ctx, True) == ((today, today), (date(2027, 1, 5),) * 2)
    assert windows("this week", ctx, True) == (
        (date(2027, 1, 4), today), (date(2026, 12, 28), date(2026, 12, 30)))
    assert windows("last month", ctx, True) == (
        (date(2027, 1, 1), today), (date(2026, 12, 1), date(2026, 12, 6)))
    assert windows("2026-12-11 to 2026-12-12 vs 2026-12-01 to 2026-12-02", ctx, True) == (
        (date(2026, 12, 11), date(2026, 12, 12)), (date(2026, 12, 1), date(2026, 12, 2)))
    for key in ["kal", "2027-02-30", "recently", "today vs today", "next month", "2027-01-01 to 2026-12-31"]:
        assert windows(key, ctx, True) is None


def test_changes_require_real_baselines_and_positive_denominators():
    assert comparison("spent", Decimal("12")).change is None
    for previous in ("0", "-2"):
        assert comparison("spent", Decimal("12"), Decimal(previous)).percent is None
    fact = comparison("sales", Decimal("90.01"), Decimal("120.00"))
    assert (fact.change, fact.percent) == ("-29.99", "-24.99")
    made = comparison("made", Decimal("1.125"), Decimal("1"))
    assert (made.change, made.percent) == ("0.125", "12.50")
