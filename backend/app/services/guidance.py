"""Read-only business guidance. No generated prose or provider values enter a fact."""
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Literal
from uuid import UUID

from app.core.temporal import zone_for
from app.schemas.common import Contract, quantity_text
from app.schemas.events import RecordQuery
from app.schemas.extraction import GuidanceIntent
from app.schemas.operations import CostProfilePut
from app.services.decision import material_cost
from app.services.extraction import RELATIVE_DAYS
from app.services.ledger import movements
from app.services.orders import OrderService
from app.services.reconciliation import ReconciliationService
from app.services.records import summarize_records


class Fact(Contract):
    key: str
    value: str
    previous: str | None = None
    change: str | None = None
    percent: str | None = None


class Guidance(Contract):
    state: Literal["guidance"] = "guidance"
    metric: GuidanceIntent
    timezone: str
    period: Literal["unspecified"] = "unspecified"
    dates: tuple[date, date] | None = None
    baseline: tuple[date, date] | None = None
    product_name: str | None = None
    product_id: UUID | None = None
    unit: str | None = None
    profile: CostProfilePut | None = None
    facts: list[Fact] = []
    notes: list[str] = []
    tips: list[str] = []
    choices: list[str] = []


def windows(ref, context, compare):
    from app.services.business_queries import LAST_MONTH, LAST_WEEK, THIS_MONTH, THIS_WEEK, period

    today = context.reference_time.astimezone(zone_for(context.timezone)).date()
    key = " ".join((ref or "this week").casefold().split())
    parts = re.split(r" (?:vs\.?|versus|compared (?:with|to)|than) ", key)
    if len(parts) == 2:
        if (any(part in THIS_WEEK for part in parts) and any(part in LAST_WEEK for part in parts)):
            return windows("this week", context, True)
        if (any(part in THIS_MONTH for part in parts) and any(part in LAST_MONTH for part in parts)):
            return windows("this month", context, True)
        spans = [period(part, context) for part in parts]
        if any(not span or not span[0] for span in spans):
            return None
        earlier, later = sorted(spans)
        return (later, earlier) if earlier[1] < later[0] else None
    bounds = period(key, context)
    if not bounds:
        return None
    if not compare:
        return bounds, None
    if not bounds[0]:
        return None
    if key in THIS_WEEK | LAST_WEEK:
        start = today - timedelta(days=today.weekday())
        baseline = start - timedelta(days=7)
        return (start, today), (baseline, baseline + (today - start))
    if key in THIS_MONTH | LAST_MONTH:
        start = today.replace(day=1)
        last = start - timedelta(days=1)
        end = min(today.day, last.day)
        return (start, today.replace(day=end)), (last.replace(day=1), last.replace(day=end))
    start, end = bounds
    if RELATIVE_DAYS.get(key) == 1:
        return (today, today), bounds
    try:
        return bounds, (start - (end - start) - timedelta(days=1), start - timedelta(days=1))
    except OverflowError:
        return None


def comparison(key, value, previous=None):
    def display(number):
        return quantity_text(number) if key in {"made", "sold", "damaged"} else format(number, ".2f")

    fact = Fact(key=key, value=display(value))
    if previous is not None:
        with localcontext() as ctx:
            ctx.prec = 64
            delta = value - previous
            fact.previous = display(previous)
            fact.change = display(delta)
            if previous > 0:
                fact.percent = str((delta * 100 / previous).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return fact


def measures(report, observed, product):
    activity = report.confirmed_activity
    receipts = report.sale_receipts
    kinds = {kind for kind, _ in observed}
    values = {}
    if kinds & {"cash_sale", "credit_sale"}:
        values["sales"] = receipts.total_sales
        values["upfront"] = receipts.received_at_sale
    if "credit_repayment" in kinds:
        values["later"] = receipts.later_repayments
    if "expense" in kinds:
        values["spent"] = activity.expenses
    if kinds & {"cash_sale", "credit_repayment", "expense", "advance"}:
        values["net"] = activity.net_cash_movement
    if product and ("production", product.product_id) in observed:
        values["made"] = product.period_production
    if product:
        sales = [(kind, product.product_id) for kind in ("cash_sale", "credit_sale")]
        if any(key in observed for key in sales):
            with localcontext() as ctx:
                ctx.prec = 50
                values["sold"] = -sum((observed.get(key, Decimal(0)) for key in sales), Decimal(0))
        if ("damage", product.product_id) in observed:
            values["damaged"] = observed["damage", product.product_id].copy_negate()
    return values


def advise(service, business, events, context, intent, ref, *, more=False):
    topic = intent[6:-6]
    result = Guidance(metric=intent, timezone=context.timezone)
    if topic in {"goal", "more"}:
        result.choices = ["sales", "cash", "costs", "stock", "credit", "performance"]
        return result
    spans = windows(ref, context, topic == "performance")
    if spans is None:
        result.notes = ["dates"]
        return result
    (start, end), baseline = spans
    if start:
        result.dates = start, end
    else:
        result.notes.append("all")
    result.baseline = baseline

    def read(bounds):
        observed = defaultdict(Decimal)
        query = RecordQuery(start_date=bounds[0], end_date=bounds[1], limit=1)
        report, _ = summarize_records(service.db, business, events, query, context.timezone, observed=observed)
        return report, observed

    report, observed = read((start, end))
    product = service._active(business.id) if len(context.products) == 1 else None

    def metrics(data, seen):
        item = next((p for p in data.products if product and p.product_id == product.id), None)
        return measures(data, seen, item)

    values = metrics(report, observed)
    before = metrics(*read(baseline)) if baseline else {}
    keys = {
        "sales": ["sales", "sold", "upfront"], "cash": ["upfront", "later", "spent", "net"],
        "credit": ["later"], "costs": ["spent", "sales"], "profit": ["sales", "spent"],
        "performance": ["sales", "spent", "upfront", "later", "made", "sold"],
        "stock": ["made", "sold"], "waste": ["damaged", "made"], "plan": ["made"],
    }[topic]
    for key in keys:
        if key in values:
            result.facts.append(comparison(key, values[key], before.get(key)))
    if not result.facts and topic not in {"stock", "plan"}:
        result.notes.append("missing")
    if baseline:
        if not any(f.change is not None for f in result.facts):
            result.notes.append("history")
        else:
            result.notes.append("coverage")
        result.notes.append("profit")
    if topic == "profit":
        result.notes.append("profit")

    def add(key, value):
        result.facts.append(Fact(key=key, value=str(value)))

    cash = report.current.available_cash.value
    due = report.current.outstanding_receivables.value
    if topic in {"cash", "plan", "performance"}:
        if cash is None:
            result.notes.append("unknownCash")
        else:
            add("cash", format(cash, ".2f"))
    if topic in {"cash", "credit"} or (topic == "performance" and due):
        add("due", format(due, ".2f"))
    if product and topic in {"sales", "stock", "plan", "waste", "performance"}:
        result.product_name, result.unit = product.name, product.unit
        reviews = ReconciliationService(service.db, service.owner_id)
        stock = reviews._stock_report(business, 0, 1, events=events)
        stale = any(r.stale for r in stock.pending)
        uncertain = any(r.discrepancy.value for r in stock.pending)
        if topic != "performance" or stale or uncertain:
            result.product_id = product.id
            add("recorded", quantity_text(stock.recorded.value))
            if stock.latest_count:
                count = stock.latest_count
                day = count.observed_at.astimezone(zone_for(context.timezone)).date()
                add("count", f"{day} · {quantity_text(count.quantity)}")
                if any(delta.inventory and pid == product.id and
                       (event.occurred_at > count.observed_at if isinstance(event.occurred_at, datetime)
                        else event.occurred_at >= day)
                       for event, pid, delta in movements(events)):
                    result.notes.append("oldCount")
            if stale:
                result.notes.append("stale")
            elif uncertain:
                result.notes.append("uncertain")
            if topic == "plan":
                add("orders", report.current.accepted_orders)
                profile = OrderService(service.db, service.owner_id)._profile(business.id, product.id)
                if profile:
                    result.profile = CostProfilePut.model_validate(profile, from_attributes=True)
                    cost = material_cost(profile.batch_quantity, profile)
                    add("batch", quantity_text(profile.batch_quantity))
                    add("materials", format(cost, ".2f"))
                    if profile.daily_capacity:
                        add("capacity", quantity_text(profile.daily_capacity))
                    if profile.capacity_estimated or profile.cost_estimated:
                        result.notes.append("estimate")
                    if cash is not None and (cash < cost or not report.current.accepted_orders):
                        result.notes.append("short" if cash < cost else "cover")
                else:
                    result.notes.append("costMissing")
                if not profile or not profile.daily_capacity:
                    result.notes.append("capacityMissing")
    elif not product and topic in {"stock", "waste", "plan"}:
        result.notes.append("product")

    tips = {
        "sales": ["repeat", "preorder"], "cash": ["collect" if due else "calendar", "calendar" if due else "list"],
        "credit": ["collect" if due else "terms", "terms" if due else "calendar"],
        "costs": ["list", "compare"], "profit": ["costLog", "compare"],
        "stock": ["countStock", "preorder"], "waste": ["wasteLog", "small"],
        "plan": ["commitments", "preorder"], "performance": ["review", "costLog"],
    }[topic]
    if topic == "performance" and "spent" in values and "spent" in before and values["spent"] > before["spent"]:
        tips.insert(0, "list")
    if topic == "performance" and due and (cash is None or cash <= 0):
        tips.insert(0, "collect")
    if more:
        tips = {
            "sales": ["salesLog"], "cash": ["list", "terms"], "costs": ["costLog"],
            "stock": ["small", "wasteLog"], "waste": ["costLog", "countStock"],
            "credit": ["creditLog"], "performance": ["calendar", "salesLog"],
            "profit": ["list", "wasteLog"], "plan": ["small", "calendar"],
        }[topic]
    if any(note in result.notes for note in ("stale", "uncertain", "oldCount")):
        tips = ["countStock", *[tip for tip in tips if tip != "countStock"]]
    result.tips = tips[:2]
    result.choices = {
        "sales": ["plan", "performance"], "cash": ["credit", "costs"], "credit": ["cash"],
        "stock": ["plan", "waste"], "costs": ["waste", "profit"], "waste": ["stock", "costs"],
        "plan": ["cash"], "performance": ["sales", "cash", "costs"], "profit": ["costs"],
    }[topic]
    return result
