"""A pre-sale count is a proposal until the founder confirms both entries."""
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field

from app.core.temporal import upper_bound
from app.models import EventDraft, Reconciliation, StockObservation
from app.schemas.common import Contract, Quantity, Stock
from app.schemas.events import EventFields
from app.services.ledger import LedgerError, movements
from app.services.reconciliation import stock_snapshot


class StockReference(Contract):
    version: int = Field(ge=0, strict=True)
    review_id: UUID | None = None


class StockReview(StockReference):
    product: str
    unit: str
    recorded: Stock
    kind: Literal["opening_stock", "stock_adjustment"]
    counted: Quantity | None = None
    increase: Quantity | None = None
    remaining: Stock | None = None


class Adjustment(EventFields):
    event_type: Literal["stock_adjustment"]


def stale():
    return LedgerError(409, "stale_stock", "Inventory changed. Review the current balances.")


def shortage(events, draft, product, proposal=None):
    f = draft.fields
    if (draft.status != "pending" or draft.contradictions or draft.missing_fields
            or f.event_type not in {"cash_sale", "credit_sale"} or not f.quantity
            or not product or f.product_id != product.id):
        return None
    recorded, version = stock_snapshot(events, product.id, None)
    if recorded >= f.quantity:
        return None
    check = StockReview(version=version, product=product.name, unit=product.unit,
                        recorded=recorded, kind="stock_adjustment" if version else "opening_stock")
    if proposal and proposal["version"] == version and proposal["revision"] == len(draft.corrections):
        return proposed(check, f, proposal["counted"], UUID(proposal["id"]))
    return check


def proposed(check, fields, count, review_id):
    total = StockReview.model_validate({**check.model_dump(), "counted": count}).counted
    if total is None or total < fields.quantity or total <= check.recorded:
        raise LedgerError(422, "short_count", "The reported stock cannot cover the sale")
    return check.model_copy(update=dict(review_id=review_id, counted=total,
                                        increase=total - check.recorded, remaining=total - fields.quantity))


def propose(row, draft, check, count):
    review = proposed(check, draft.fields, count, uuid4())
    row.provenance = {**row.provenance, "sale_stock": {
        "id": str(review.review_id), "version": check.version, "revision": len(draft.corrections),
        "counted": str(review.counted), "reported_at": datetime.now(UTC).isoformat(),
    }}


def post_stock(service, row, draft, body):
    """Runs inside LedgerService.confirm's business lock and transaction."""
    history = service._events(row.business_id)
    proposal = row.provenance.get("sale_stock")
    check = shortage(history, draft, service._active(row.business_id), proposal)
    if not check or check.review_id != body.stock_review_id:
        raise stale()
    sale = body.fields
    # A later ledger movement makes a historical pre-sale count unsafe to apply.
    zone = (row.provenance.get("activity_context") or {}).get("timezone", "Asia/Kolkata")
    if any(product_id == sale.product_id and delta.inventory and
           upper_bound(e.occurred_at, e.activity_context.timezone) > upper_bound(sale.occurred_at, zone)
           for e, product_id, delta in movements(history)):
        raise LedgerError(409, "historical_stock", "Review later inventory movements first")
    model = Adjustment if check.version else EventFields
    fields = model(event_type=check.kind, product_id=sale.product_id,
                   quantity=check.increase, occurred_at=sale.occurred_at)
    payload = fields.model_dump(mode="json")
    stock = service._insert(EventDraft(
        business_id=row.business_id,
        payload={"fields": payload, "missing_fields": [], "corrections": []},
        provenance={"source": "sale_stock", "sale_draft_id": str(row.id),
                    "activity_context": row.provenance["activity_context"], "review": {}},
    ))
    key = f"sale-stock:{row.id}"
    reconciliation_id = None
    if check.version:
        # Preserve the founder's reported total separately from the derived difference.
        observation = service._insert(StockObservation(
            business_id=row.business_id, product_id=sale.product_id, quantity=check.counted,
            observed_at=datetime.fromisoformat(proposal["reported_at"]),
        ))
        reconciliation = service._insert(Reconciliation(
            business_id=row.business_id, observation_id=observation.id, discrepancy=check.increase,
            status="confirmed", confirmed_at=datetime.now(UTC), confirmation_key=key,
            review_context={"version": check.version, "sale_draft_id": str(row.id),
                            "proposals": {str(stock.id): payload}, "confirmed_by": str(service.owner_id)},
        ))
        reconciliation_id = reconciliation.id
    service._post(stock, key, fields, reconciliation_id=reconciliation_id)
    row.provenance = {**row.provenance, "approved_stock_review": str(check.review_id)}
