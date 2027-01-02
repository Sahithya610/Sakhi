"""Pure effects. Callers supply validated events and resolve reversal targets."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
from uuid import UUID

from app.schemas.events import EventFields, EventResponse


class LedgerError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Movement:
    inventory: Decimal = Decimal(0)
    cash: Decimal = Decimal(0)
    receivables: Decimal = Decimal(0)

    def inverse(self):
        return Movement(self.inventory.copy_negate(), self.cash.copy_negate(),
                        self.receivables.copy_negate())


def inventory_effect(kind: str, quantity: Decimal) -> Decimal:
    if kind in {"stock_received", "opening_stock", "production", "stock_adjustment"}:
        return quantity
    if kind in {"cash_sale", "credit_sale", "gift", "damage"}:
        return quantity.copy_negate()
    return Decimal(0)


def effect(event: EventFields, original: EventResponse | None = None) -> Movement:
    q, amount = event.quantity, event.amount
    match event.event_type:
        case "stock_received" | "opening_stock" | "production" | "stock_adjustment":
            return Movement(inventory=inventory_effect(event.event_type, q))
        case "cash_sale":
            return Movement(inventory=inventory_effect(event.event_type, q), cash=amount)
        case "credit_sale":
            return Movement(inventory=inventory_effect(event.event_type, q), receivables=amount)
        case "gift" | "damage":
            return Movement(inventory=inventory_effect(event.event_type, q))
        case "expense":
            return Movement(cash=amount.copy_negate())
        case "credit_repayment":
            return Movement(cash=amount, receivables=amount.copy_negate())
        case "advance":
            return Movement(cash=amount)
        case "order_acceptance":
            return Movement()
        case "reversal":
            if original is None or original.id != event.reverses_id:
                raise LedgerError(404, "missing_original", "Original event not found")
            if original.event_type == "reversal":
                raise LedgerError(409, "nested_reversal", "Cannot reverse a reversal")
            return effect(original).inverse()
        case _:
            raise LedgerError(422, "invalid_event", "Unsupported event type")


def movements(events: list[EventResponse], candidate: EventFields | None = None):
    """Resolve the effective product and validate reversal links once per ledger scan."""
    originals = {event.id: event for event in events}
    reversed_ids = set()
    for event in (events if candidate is None else [*events, candidate]):
        target = originals.get(event.reverses_id)
        delta = effect(event, target)
        if target:
            if target.id in reversed_ids:
                raise LedgerError(409, "already_reversed", "Event already reversed")
            reversed_ids.add(target.id)
        yield event, (target or event).product_id, delta


def balances(
    events: list[EventResponse], product_id: UUID | None, candidate: EventFields | None = None,
) -> Movement:
    """Stock is product-specific. Cash and receivables are business-wide."""
    stock = cash = credit = Decimal(0)
    with localcontext() as context:
        context.prec = 50
        if candidate and candidate.event_type == "credit_repayment" and candidate.related_event_id:
            # Business-wide credit cannot cover an overpayment on this sale.
            target = candidate.related_event_id
            reversed_ids = {e.reverses_id for e in events if e.reverses_id}
            sale = next((e for e in events if e.id == target and e.event_type == "credit_sale"), None)
            if not sale or target in reversed_ids:
                raise LedgerError(409, "invalid_credit_sale", "Select an active credit sale")
            paid = sum((e.amount for e in events if e.event_type == "credit_repayment"
                        and e.related_event_id == target and e.id not in reversed_ids), Decimal(0))
            if paid + candidate.amount > sale.amount:
                raise LedgerError(409, "excess_repayment", "Payment exceeds this sale's outstanding credit")
        for _, product, delta in movements(events, candidate):
            if product == product_id:
                stock += delta.inventory
            cash += delta.cash
            credit += delta.receivables
    if stock < 0:
        raise LedgerError(409, "insufficient_stock", "Insufficient recorded inventory")
    if credit < 0:
        raise LedgerError(409, "excess_repayment", "Outstanding credit would become negative")
    return Movement(stock, cash, credit)
