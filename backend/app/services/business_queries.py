"""Read-only projections over the same confirmed ledger used by My Business."""
import re
from datetime import date, datetime, timedelta
from decimal import localcontext
from typing import Literal

from pydantic import Field

from app.core.temporal import zone_for
from app.schemas.common import Contract, Name, quantity_text
from app.schemas.events import RecordQuery
from app.schemas.extraction import GUIDANCE_INTENTS, QUERY_INTENTS, QueryIntent
from app.services.extraction import compatible_unit, normalize_product_name, resolve_time
from app.services.guidance import advise
from app.services.records import summarize_records


class QueryContext(Contract):
    intent: QueryIntent
    guidance_period: Name | None = Field(default=None, exclude_if=lambda value: value is None)
    product_name: Name | None = None
    unit: Name | None = None


class QueryAnswer(Contract):
    metric: Literal[QueryIntent, "pending_checks", "accepted_orders", "fulfilled_orders",
                    "cancelled_orders", "orders_accepted"]
    state: Literal["confirmed", "unknown", "clarify_period", "clarify_metric",
                   "clarify_product", "current_only", "no_products"]
    period: Literal["current", "range", "all", "unspecified"] = "unspecified"
    timezone: str
    start_date: date | None = None
    end_date: date | None = None
    product_name: str | None = None
    unit: str | None = None
    value: str | None = None


CURRENT = {"cash_query", "inventory_query", "receivables_query", "balance_query"}
THIS_WEEK = {"this week", "ఈ వారం", "ee varam", "इस हफ्ते", "इस सप्ताह", "is hafte", "ಈ ವಾರ", "ee vaara"}
LAST_WEEK = {"last week", "గత వారం", "gata varam", "पिछले हफ्ते", "पिछले सप्ताह", "pichle hafte",
             "ಕಳೆದ ವಾರ", "ಹಿಂದಿನ ವಾರ", "kaleda vaara"}
THIS_MONTH = {"this month", "ఈ నెల", "ee nela", "इस महीने", "is mahine", "ಈ ತಿಂಗಳು", "ee tingalu"}
LAST_MONTH = {"last month", "గత నెల", "gata nela", "पिछले महीने", "pichle mahine",
              "ಕಳೆದ ತಿಂಗಳು", "ಹಿಂದಿನ ತಿಂಗಳು", "kaleda tingalu"}
ALL = {"all time", "all-time", "ever", "since the beginning", "so far", "ఇప్పటివరకు",
       "మొత్తం కాలం", "अब तक", "अबतक", "ab tak", "ಇಲ್ಲಿಯವರೆಗೆ", "ಇದುವರೆಗೆ"}
NOW = {"now", "right now", "currently", "ఇప్పుడు", "अभी", "ಈಗ"}


def calendar_day(text, context):
    day = resolve_time(text, context.reference_time, context.timezone)
    if type(day) is date:
        return day
    for pattern in ("%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y"):
        try:
            parsed = datetime.strptime(text.replace(",", ""), pattern).date()
        except ValueError:
            continue
        return resolve_time(parsed.isoformat(), context.reference_time, context.timezone)
    return None


def period(reference, context):
    """Inclusive local calendar bounds. None means the founder must clarify."""
    today = context.reference_time.astimezone(zone_for(context.timezone)).date()
    key = " ".join((reference or "").casefold().split())
    if not key:
        return None
    if key in ALL:
        return None, None
    if key in THIS_WEEK | LAST_WEEK:
        monday = today - timedelta(days=today.weekday())
        return (monday, today) if key in THIS_WEEK else (monday - timedelta(days=7), monday - timedelta(days=1))
    if key in THIS_MONTH | LAST_MONTH:
        first = today.replace(day=1)
        last = first - timedelta(days=1)
        return (first, today) if key in THIS_MONTH else (last.replace(day=1), last)
    between = key.startswith("between ")
    separator = r" and " if between else r" (?:to|through|until|-|నుంచి|నుండి|से|ರಿಂದ) |[–—]"
    parts = re.split(separator, key)
    if len(parts) > 2 or (len(parts) == 1 and (between or key.startswith("from "))):
        return None
    parts[0] = re.sub(r"^(?:from|between|on) ", "", parts[0])
    if len(parts) == 2:
        parts[1] = re.sub(r" (?:వరకు|तक|ವರೆಗೆ)$", "", parts[1])
    start = calendar_day(parts[0].strip(), context)
    end = start if len(parts) == 1 else calendar_day(parts[1].strip(), context)
    return (start, end) if start and end and start <= end else None


def answer_queries(service, context, proposals, previous=()):
    requests = [p for p in proposals if p.intent in QUERY_INTENTS]
    if not requests:
        return [], []
    business = service._business(lock=True)
    events = service._events(business.id, confirmed_only=True)
    reports = {}
    answers, followup = [], []
    today = context.reference_time.astimezone(zone_for(context.timezone)).date()

    def answer(target, request):
        intent, name = target.intent, target.product_name
        ref = request.date_reference
        meta = dict(timezone=context.timezone)

        def emit(metric, value=None, unit=None, state="confirmed", product=None):
            answers.append(QueryAnswer(metric=metric, state=state, value=value, unit=unit,
                                       product_name=product, **meta))

        if intent in GUIDANCE_INTENTS:
            product_topic = intent in {"guide_plan_query", "guide_stock_query", "guide_waste_query"}
            matches = product_topic and len(context.products) == 1 and (
                not name or normalize_product_name(context.products[0].name) == normalize_product_name(name)
            ) and (not target.unit or compatible_unit(context.products[0], name, target.unit))
            if request.unresolved or ((name or target.unit) and not matches) or request.reference:
                emit(intent, state="clarify_product" if name or target.unit else "clarify_metric")
                return
            more = intent == "guide_more_query"
            if more:
                last = previous[0] if len(previous) == 1 else None
                intent = last.intent if last and last.intent in GUIDANCE_INTENTS else {
                    "sales_query": "guide_sales_query", "cash_query": "guide_cash_query",
                    "inventory_query": "guide_stock_query", "expenses_query": "guide_costs_query",
                    "receivables_query": "guide_credit_query",
                }.get(last.intent if last else None, "guide_goal_query")
                ref = ref or (last.guidance_period if last else None)
            if request.intent == "period_query" and intent == "guide_goal_query":
                intent = "guide_performance_query"
            if request.intent == "period_query" and not ref:
                emit(intent, state="clarify_period")
                return
            # One bounded advice response per turn, even for a repeated model proposal.
            if any(item.state == "guidance" for item in answers):
                return
            advice = advise(service, business, events, context, intent, ref, more=more)
            answers.append(advice)
            followup.append(QueryContext(intent=intent, guidance_period=ref))
            return
        if intent == "period_query" or request.unresolved:
            emit(intent, state="clarify_metric")
            return
        if (name or target.unit) and intent not in {"inventory_query", "production_query"}:
            emit(intent, state="clarify_product")
            return
        if target not in followup:
            followup.append(target)
        if request.intent == "period_query" and not ref:
            emit(intent, state="clarify_period")
            return
        current = intent in CURRENT or (intent == "orders_query" and (not ref or ref.casefold() in NOW))
        bounds = period(ref, context)
        if current:
            if ref and ref.strip().casefold() not in NOW and bounds != (today, today):
                emit(intent, state="current_only")
                return
            meta.update(period="current")
            bounds = (None, None)
        else:
            if not ref and intent == "records":
                bounds = today, today
            if bounds is None:
                emit(intent, state="clarify_period")
                return
            meta.update(period="range" if bounds[0] else "all", start_date=bounds[0], end_date=bounds[1])
        if bounds not in reports:
            query = RecordQuery(start_date=bounds[0], end_date=bounds[1], limit=1)
            reports[bounds] = summarize_records(service.db, business, events, query, context.timezone)
        report, partial = reports[bounds]
        balances, activity = report.current, report.confirmed_activity

        if intent in {"inventory_query", "production_query"}:
            products = [p for p in report.products
                        if (not name or normalize_product_name(name) == normalize_product_name(p.name))
                        and (not target.unit or compatible_unit(p, name, target.unit))]
            if (name and len(products) != 1) or (target.unit and not products):
                followup.remove(target)
                emit(intent, state="clarify_product")
                return
            if not products:
                emit(intent, state="no_products")
            for product in products:
                amount = product.current_recorded_inventory.value if current else product.period_production
                emit(intent, quantity_text(amount) if amount is not None else None, product.unit,
                     "confirmed" if amount is not None else "unknown", product.name)
            return
        if intent == "orders_query":
            counts = ("pending_checks", "accepted_orders", "fulfilled_orders", "cancelled_orders")
            if current:
                for key in counts:
                    emit(key, str(getattr(balances, key)), "count")
            else:
                emit("orders_accepted", str(activity.orders_accepted), "count")
            return

        values = {
            "cash_query": balances.available_cash.value,
            "receivables_query": balances.outstanding_receivables.value,
            "sales_query": report.sale_receipts.total_sales,
            "received_at_sale_query": report.sale_receipts.received_at_sale,
            "partial_receipts_query": report.sale_receipts.immediate_partial_payments,
            "cash_sales_query": activity.cash_sales,
            "credit_sales_query": activity.credit_sales,
            "partial_sales_query": partial,
            "expenses_query": activity.expenses,
            "advances_query": activity.advances,
            "repayments_query": report.sale_receipts.later_repayments,
            "collections_query": activity.cash_sales + activity.repayments,
            "net_cash_query": activity.net_cash_movement,
        }
        metrics = {
            "records": ("sales_query", "expenses_query", "net_cash_query"),
            "balance_query": ("cash_query", "receivables_query"),
        }.get(intent, (intent,))
        for metric in metrics:
            value = values[metric]
            emit(metric, format(value, ".2f") if value is not None else None,
                 "INR", "confirmed" if value is not None else "unknown")

    with localcontext() as ctx:
        ctx.prec = 50
        for request in requests:
            if request.intent == "period_query" and previous and len(requests) == 1:
                for target in previous:
                    answer(target, request)
            else:
                answer(QueryContext(intent=request.intent, product_name=request.product_name,
                                    unit=request.unit), request)
    # Never silently narrow a large combined follow-up to a subset of metrics.
    return answers, followup if len(followup) <= 12 else []
