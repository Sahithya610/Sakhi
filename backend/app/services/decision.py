"""Pure order calculations. The caller supplies the clock and immutable business inputs."""
from datetime import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, localcontext
from uuid import UUID

from app.core.temporal import DEFAULT_ZONE, zone_for
from app.schemas.operations import DecisionInputs, OrderFeasibility

ZERO = Decimal("0")
PAISA = Decimal("0.01")
UNIT = Decimal("0.001")


def production_days(now: datetime, deadline: datetime, timezone_name: str = DEFAULT_ZONE) -> int:
    zone = zone_for(timezone_name)
    return max(0, (deadline.astimezone(zone).date() - now.astimezone(zone).date()).days)


def line_totals(quantity: Decimal, unit_price: Decimal) -> tuple[Decimal, Decimal]:
    """Return the exact product and its half-up value in paise."""
    with localcontext() as ctx:
        ctx.prec = 64
        product = quantity * unit_price
        return product, product.quantize(PAISA, ROUND_HALF_UP)


def order_value(terms) -> Decimal:
    return line_totals(terms.quantity, terms.unit_selling_price)[1]


def material_cost(quantity, profile):
    if not quantity:
        return Decimal("0.00")
    if profile is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 64
        return (quantity * profile.batch_material_cost / profile.batch_quantity).quantize(
            PAISA, ROUND_CEILING
        )


def reading(value, estimated=False):
    state = "unknown" if value is None else ("estimated" if estimated else "confirmed")
    return {"state": state, "value": value}


def assess(order_id: UUID, inputs: DecisionInputs, now: datetime) -> OrderFeasibility:
    with localcontext() as ctx:
        ctx.prec = 64
        return _calculate(order_id, inputs, now)


def _calculate(order_id, inputs, now):
    terms, profile = inputs.terms, inputs.profile
    capacity = profile.daily_capacity if profile else None
    zone = inputs.deadline_context.timezone if inputs.deadline_context else DEFAULT_ZONE
    days = production_days(now, terms.deadline, zone)
    expired = terms.deadline <= now
    committed = sum((item.quantity for item in inputs.commitments), ZERO)
    stock = max(ZERO, inputs.inventory - committed)
    backlog = max(ZERO, committed - inputs.inventory)
    needed = max(ZERO, terms.quantity - stock)
    cost = material_cost(needed, profile)
    reserve = material_cost(backlog, profile)
    revenue = order_value(terms)
    reasons, conditions, options = [], [], []

    def warn(code, message):
        reasons.append(code)
        conditions.append(message)

    if expired:
        warn("expired", "Delivery deadline has passed.")
    if inputs.unresolved_stock:
        warn("unresolved_stock", "Resolve the physical stock discrepancy before relying on inventory.")
    if inputs.other_product_commitments:
        warn("other_commitments", "Other product commitments need a separate resource review.")
    if committed:
        reasons.append("existing_commitments")

    # Earliest deadline first. Each cumulative demand must fit by its own deadline.
    cumulative = ZERO
    room = capacity * days if capacity is not None else None
    blocked = False
    for item in sorted(inputs.commitments, key=lambda item: item.deadline):
        cumulative += item.quantity
        if item.deadline <= now:
            warn("overdue_commitment", "Resolve overdue accepted orders.")
        if capacity is not None:
            limit = capacity * production_days(now, item.deadline, item.deadline_timezone)
            if cumulative > inputs.inventory + limit:
                blocked = True
            if item.deadline >= terms.deadline:
                room = min(room, max(ZERO, inputs.inventory + limit - cumulative - stock))
            else:
                room = min(room, max(ZERO, capacity * days - max(ZERO, cumulative - inputs.inventory)))

    minimum_days = None
    if capacity is not None:
        minimum_days = int(((backlog + needed) / capacity).to_integral_value(ROUND_CEILING))
    if blocked or (room is not None and needed > room) or (needed and not days):
        assessment = "insufficient"
        warn("insufficient_capacity", "Production cannot fit the recorded schedule.")
        if not blocked and minimum_days:
            options.append(f"Allow at least {minimum_days} production days including prior commitments.")
    elif capacity is None and (needed or backlog):
        assessment = "unknown"
        warn("unknown_capacity", "Confirm daily production capacity and the delivery schedule.")
    else:
        assessment = "sufficient"
    if capacity is not None and profile.capacity_estimated and (needed or backlog):
        warn("estimated_capacity", "Verify the estimated daily capacity.")

    if cost is None or reserve is None:
        warn("unknown_cost", "Supply the missing batch cost profile.")
    elif profile and profile.cost_estimated and (needed or backlog):
        warn("estimated_cost", "Verify the estimated batch cost.")
    cash = inputs.cash
    if cash is None and (cost is None or cost or reserve is None or reserve):
        warn("unknown_cash", "Confirm opening cash to determine available funding.")
    spendable = cash - reserve if cash is not None and reserve is not None else None
    shortfall = None
    if cost is not None and spendable is not None:
        shortfall = max(ZERO, cost - spendable)
    elif cost == 0 and reserve == 0:
        shortfall = ZERO

    suggested = None
    if shortfall:
        warn("funding_gap", f"Additional material funding required: {shortfall:.2f}.")
        options.append(f"Secure at least {shortfall:.2f} in additional funds.")
        unpaid = max(ZERO, revenue - inputs.advances_received)
        if unpaid:
            suggested = min(unpaid, shortfall)
            options.append(f"Consider asking for an advance of {suggested:.2f}.")
        if inputs.receivables > 0:
            options.append("Collection of outstanding credit might help. Receipt is uncertain.")

    # Bound the alternative by this request, funding, and every capacity deadline.
    affordable = None
    if not expired and not blocked and not inputs.unresolved_stock and not inputs.other_product_commitments:
        extra = needed
        if room is not None:
            extra = min(extra, room)
        elif needed:
            extra = ZERO
        if profile is None or not days:
            extra = ZERO
        elif profile.batch_material_cost:
            budget = max(ZERO, spendable) if spendable is not None else ZERO
            extra = min(extra, budget * profile.batch_quantity / profile.batch_material_cost)
        affordable = min(terms.quantity, stock + extra).quantize(UNIT, ROUND_FLOOR)
        if ZERO < affordable < terms.quantity:
            options.append(f"Consider reducing the order to {affordable} units under these assumptions.")

    if expired or assessment == "insufficient":
        status = "infeasible"
    elif inputs.other_product_commitments or (needed and cost is None and capacity is None):
        status = "unknown"
    elif conditions:
        status = "conditional"
    else:
        status = "feasible"
    return OrderFeasibility(
        order_id=order_id, requested_quantity=terms.quantity, inputs=inputs, checked_at=now,
        available_stock=reading(stock), additional_production_required=reading(needed),
        estimated_material_cost=reading(cost, bool(needed)), available_cash=reading(cash),
        cash_shortfall=reading(shortfall, bool(needed or backlog)), projected_revenue=revenue,
        outstanding_receivables=inputs.receivables, production_days=days,
        suggested_advance=suggested, maximum_affordable_quantity=affordable,
        minimum_production_days=minimum_days, committed_quantity=committed,
        reserved_material_funding=reserve, reason_codes=reasons,
        capacity_assessment=assessment, feasibility_status=status,
        conditions=conditions, alternatives=options,
    )
