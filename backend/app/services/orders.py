from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select

from app.models import CostProfile, EventDraft, Order, Product, Reconciliation, StockObservation
from app.schemas.events import EventFields
from app.schemas.operations import (
    AdvanceCreate, Commitment, CostProfilePut, CostProfileResponse, DecisionInputs,
    OrderAccept, OrderCheck, OrderFeasibility, OrderResponse, OrderTerms,
)
from app.services.business import transactional
from app.services.decision import assess, order_value
from app.services.ledger import LedgerError, balances
from app.services.transactions import LedgerService, available_cash


def received(events, order_id):
    reversed_ids = {event.reverses_id for event in events if event.reverses_id}
    return sum((event.amount for event in events if event.order_id == order_id
                and event.event_type == "advance" and event.id not in reversed_ids), Decimal(0))


class OrderService(LedgerService):
    def _product(self, business_id, product_id):
        product = self._owned(Product, business_id, product_id)
        if not product.is_active:
            raise LedgerError(409, "inactive_product", "Select the active product")
        return product

    def _profile(self, business_id, product_id):
        row = self.db.scalar(select(CostProfile).filter_by(
            business_id=business_id, product_id=product_id
        ).order_by(CostProfile.created_at.desc(), CostProfile.id.desc()).limit(1))
        return CostProfileResponse.model_validate(row, from_attributes=True) if row else None

    @transactional
    def put_profile(self, body: CostProfilePut):
        business = self._business(lock=True)
        self._product(business.id, body.product_id)
        latest = self._profile(business.id, body.product_id)
        values = body.model_dump()
        if latest and latest.model_dump(include=set(values)) == values:
            return latest
        row = self._insert(CostProfile(
            business_id=business.id, created_at=datetime.now(UTC), **values
        ))
        return CostProfileResponse.model_validate(row, from_attributes=True)

    @transactional
    def get_profile(self, product_id: UUID):
        business = self._business()
        self._product(business.id, product_id)
        return self._profile(business.id, product_id)

    def _assessment(self, business, order):
        self._product(business.id, order.product_id)
        history = self._events(business.id)
        totals = balances(history, order.product_id)
        orders = self.db.scalars(select(Order).filter_by(
            business_id=business.id, status="accepted"
        ).where(Order.id != order.id).order_by(Order.deadline, Order.id)).all()
        commitments = [
            Commitment(order_id=item.id, quantity=item.quantity, deadline=item.deadline)
            for item in orders if item.product_id == order.product_id
        ]
        unresolved = self.db.scalar(
            select(Reconciliation.id).join(
                StockObservation, StockObservation.id == Reconciliation.observation_id
            ).where(
                Reconciliation.business_id == business.id, Reconciliation.status == "pending",
                Reconciliation.discrepancy != 0, StockObservation.product_id == order.product_id,
            ).limit(1)
        )
        inputs = DecisionInputs(
            terms=OrderTerms.model_validate(order, from_attributes=True),
            inventory=totals.inventory, cash=available_cash(business, totals),
            receivables=totals.receivables, profile=self._profile(business.id, order.product_id),
            commitments=commitments, unresolved_stock=unresolved is not None,
            other_product_commitments=len(orders) != len(commitments),
            advances_received=received(history, order.id),
        )
        return assess(order.id, inputs, datetime.now(UTC))

    @transactional
    def check(self, body: OrderCheck):
        business = self._business(lock=True)
        self._product(business.id, body.product_id)
        order = self._insert(Order(business_id=business.id, **body.model_dump()))
        result = self._assessment(business, order)
        order.feasibility_snapshot = result.model_dump(mode="json")
        return result

    @transactional
    def reassess(self, order_id: UUID):
        """Read today's decision without reserving twice or rewriting the reviewed snapshot."""
        business = self._business(lock=True)
        order = self._owned(Order, business.id, order_id)
        return self._assessment(business, order)

    def _authorized_post(self, order, body, fields, action):
        draft = self._insert(EventDraft(
            business_id=order.business_id,
            payload={"fields": fields.model_dump(mode="json"), "corrections": [],
                     "missing_fields": []},
            provenance={"source": fields.event_type, "authorized_by": str(self.owner_id),
                        "action": action, "review": {}},
        ))
        return self._post(draft, body.idempotency_key, fields)

    @transactional
    def accept(self, order_id: UUID, body: OrderAccept):
        business = self._business(lock=True)
        order = self._owned(Order, business.id, order_id, lock=True)
        fields = EventFields(event_type="order_acceptance", order_id=order.id,
                             occurred_at=body.occurred_at)
        action = {"acknowledge_conditions": body.acknowledge_conditions}
        prior = self._retry(business.id, body.idempotency_key, fields,
                            source_name=fields.event_type, action=action)
        if prior:
            return OrderResponse.model_validate(order, from_attributes=True)
        if order.status != "pending" or not order.feasibility_snapshot:
            raise LedgerError(409, "order_closed", "A checked pending order is required")
        if body.occurred_at > datetime.now(UTC):
            raise LedgerError(422, "future_action", "Acceptance cannot be future dated")
        try:
            saved = OrderFeasibility.model_validate(order.feasibility_snapshot)
        except ValidationError as exc:
            raise LedgerError(409, "stale_order", "Check this legacy order again") from exc
        current = self._assessment(business, order)
        if saved.model_dump(exclude={"checked_at"}) != current.model_dump(exclude={"checked_at"}):
            raise LedgerError(409, "stale_order", "Inputs changed. Check the order again")
        if current.feasibility_status in {"infeasible", "unknown"}:
            raise LedgerError(409, "cannot_accept", "Resolve feasibility before accepting")
        if current.feasibility_status == "conditional" and not body.acknowledge_conditions:
            raise LedgerError(409, "acknowledgement_required", "Acknowledge the outstanding conditions")
        self._authorized_post(order, body, fields, action)
        order.status = "accepted"
        return OrderResponse.model_validate(order, from_attributes=True)

    @transactional
    def advance(self, order_id: UUID, body: AdvanceCreate):
        business = self._business(lock=True)
        order = self._owned(Order, business.id, order_id, lock=True)
        fields = EventFields(event_type="advance", order_id=order.id,
                             occurred_at=body.occurred_at, amount=body.amount)
        prior = self._retry(business.id, body.idempotency_key, fields, source_name="advance")
        if prior:
            return prior
        if order.status != "accepted":
            raise LedgerError(409, "order_not_accepted", "Only accepted orders can receive advances")
        if body.occurred_at > datetime.now(UTC):
            raise LedgerError(422, "future_action", "Only record money already received")
        history = self._events(business.id)
        if any(item.order_id == order.id and item.event_type in {"cash_sale", "credit_sale"}
               for item in history):
            raise LedgerError(409, "unsupported_settlement", "Review existing linked sales first")
        if body.amount > order_value(order) - received(history, order.id):
            raise LedgerError(409, "excess_advance", "Advance exceeds the unpaid order value")
        return self._authorized_post(order, body, fields, {"receipt_confirmed": True})
