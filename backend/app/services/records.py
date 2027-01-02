"""Owner-scoped self-reports. Use the ledger's reversal and stock semantics."""
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal, localcontext

from sqlalchemy import func, select

from app.core.temporal import device_zone, zone_for
from app.models import EventDraft, Order, Product
from app.schemas.events import BusinessRecords
from app.services.ledger import movements


def reading(value):
    return {"state": "unknown" if value is None else "confirmed", "value": value}


def build_records(db, business, events, query):
    return summarize_records(db, business, events, query, device_zone.get())[0]


def verified_receipts(db, business_id, originals):
    """Only the paired, server-generated drafts identify an at-sale receipt."""
    sales = {e.id: e for e in originals.values() if e.event_type == "credit_sale" and e.received}
    if not sales:
        return {}
    provenance = EventDraft.provenance
    links = db.execute(
        select(EventDraft.id, provenance["immediate_payment"].as_string(),
               provenance["source"].as_string(), provenance["sale_draft_id"].as_string())
        .where(EventDraft.business_id == business_id, EventDraft.status == "confirmed",
               provenance["immediate_payment"].as_string().is_not(None)
               | (provenance["source"].as_string() == "sale_receipt"))
    )
    immediate_ids = {}
    receipt_parents = {}
    for draft_id, payment, source, parent in links:
        if payment:
            immediate_ids[draft_id] = payment
        if source == "sale_receipt":
            receipt_parents[draft_id] = parent
    paired = {}
    for receipt in originals.values():
        if receipt.event_type != "credit_repayment":
            continue
        sale = sales.get(receipt.related_event_id)
        if (sale and sale.business_id == receipt.business_id == business_id
                and immediate_ids.get(sale.draft_id) == str(receipt.id)
                and receipt_parents.get(receipt.draft_id) == str(sale.draft_id)
                and receipt.amount == sale.received < sale.amount
                and receipt.occurred_at == sale.occurred_at):
            paired[sale.id] = receipt
    return paired


def summarize_records(db, business, events, query, timezone, *, observed=None):
    """Return the public report and the partial subset of its credit sales."""
    zone = zone_for(timezone)
    products = db.scalars(select(Product).filter_by(business_id=business.id)
                          .order_by(Product.name, Product.id)).all()
    counts = dict(db.execute(select(Order.status, func.count()).where(
        Order.business_id == business.id).group_by(Order.status)).all())
    originals = {event.id: event for event in events}
    paired = verified_receipts(db, business.id, originals)
    immediate = {receipt.id for receipt in paired.values()}
    stock = defaultdict(Decimal)
    production = defaultdict(Decimal)
    amounts = defaultdict(Decimal)
    cash = credit = net = Decimal(0)
    accepted = 0
    rows = []
    with localcontext() as ctx:
        ctx.prec = 50
        for event, product, delta in movements(events):
            cash += delta.cash
            credit += delta.receivables
            stock[product] += delta.inventory
            when = event.occurred_at
            timed = isinstance(when, datetime)
            day = when.astimezone(zone).date() if timed else when
            if (query.start_date and day < query.start_date) or (query.end_date and day > query.end_date):
                continue
            # Group date-only entries separately within each calendar day.
            if query.view != "diary" or event.id not in immediate:
                rows.append(((day, timed, when, event.id), event))
            net += delta.cash
            source = originals[event.reverses_id] if event.reverses_id else event
            if observed is not None:
                # Presence distinguishes missing history from a net zero after reversals.
                observed[source.event_type, product] += delta.inventory
            sign = -1 if event.reverses_id else 1
            if source.event_type == "production":
                production[product] += delta.inventory
            elif source.event_type == "order_acceptance":
                accepted += sign
            elif source.event_type in {"cash_sale", "credit_sale", "advance", "expense", "credit_repayment"}:
                amounts[source.event_type] += sign * source.amount
                if source.id in immediate:
                    amounts["immediate"] += sign * source.amount
                if source.event_type == "credit_sale" and source.received:
                    amounts["partial"] += sign * source.amount
        available = None if business.opening_cash is None else business.opening_cash + cash
        receipts = dict(
            total_sales=amounts["cash_sale"] + amounts["credit_sale"],
            received_at_sale=amounts["cash_sale"] + amounts["immediate"],
            immediate_partial_payments=amounts["immediate"],
            later_repayments=amounts["credit_repayment"] - amounts["immediate"],
        )

    rows.sort(key=lambda item: item[0])
    page = [event for _, event in rows[query.offset:query.offset + query.limit]]
    page_ids = {event.id for event in page}
    report = BusinessRecords(
        business_id=business.id, business_name=business.name, generated_at=datetime.now(UTC),
        timezone=zone.key, start_date=query.start_date, end_date=query.end_date,
        confirmed_activity=dict(
            cash_sales=amounts["cash_sale"], credit_sales=amounts["credit_sale"],
            advances=amounts["advance"], expenses=amounts["expense"],
            repayments=amounts["credit_repayment"], net_cash_movement=net, orders_accepted=accepted,
        ),
        current=dict(
            available_cash=reading(available), outstanding_receivables=reading(credit),
            pending_checks=counts.get("pending", 0), accepted_orders=counts.get("accepted", 0),
            fulfilled_orders=counts.get("fulfilled", 0), cancelled_orders=counts.get("cancelled", 0),
        ),
        products=[dict(product_id=p.id, name=p.name, unit=p.unit,
                       period_production=production[p.id], current_recorded_inventory=reading(stock[p.id]))
                  for p in products],
        total_events=len(rows), offset=query.offset, limit=query.limit,
        events=page, drafts=[], sale_receipts=receipts,
        immediate_receipts=[receipt for sale_id, receipt in paired.items()
                            if sale_id in page_ids or receipt.id in page_ids],
    )
    return report, amounts["partial"]
