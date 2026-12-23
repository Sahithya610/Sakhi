from uuid import UUID

from sqlalchemy import select

from app.models import BusinessEvent, EventDraft
from app.schemas.business import BusinessSummary
from app.schemas.events import DraftConfirm, DraftFields, EventFields, EventResponse, ReversalCreate
from app.services.business import transactional
from app.services.drafts import DraftService
from app.services.ledger import LedgerError, balances


def response(row):
    return EventResponse.model_validate(row, from_attributes=True)


def confirmed(value):
    return {"state": "confirmed", "value": value}


def available_cash(business, totals):
    if business.opening_cash is None:
        return None
    return business.opening_cash + totals.cash


class LedgerService(DraftService):
    def _events(self, business_id):
        query = select(BusinessEvent).filter_by(business_id=business_id).order_by(
            BusinessEvent.occurred_at, BusinessEvent.id
        )
        return [response(row) for row in self.db.scalars(query)]

    @transactional
    def events(self):
        return self._events(self._business().id)

    @transactional
    def summary(self):
        business = self._business()
        product = self._active(business.id)
        totals = balances(self._events(business.id), product.id)
        cash = available_cash(business, totals)
        return BusinessSummary(
            product_id=product.id, recorded_inventory=confirmed(totals.inventory),
            available_cash=confirmed(cash) if cash is not None else {"state": "unknown", "value": None},
            net_cash_movement=confirmed(totals.cash),
            outstanding_receivables=confirmed(totals.receivables),
        )

    def _retry(self, business_id, key, fields, draft_id=None, *, source_name="authorized_reversal", action=None):
        prior = self.db.scalar(select(BusinessEvent).filter_by(
            business_id=business_id, idempotency_key=key
        ))
        if prior is None:
            return None
        same_action = (prior.draft_id == draft_id and prior.event_type != "reversal"
                       and prior.reconciliation_id is None)
        if draft_id is None:
            source = self._owned(EventDraft, business_id, prior.draft_id)
            same_action = source.provenance.get("source") == source_name
            if action is not None:
                same_action = same_action and source.provenance.get("action") == action
        if not same_action or EventFields.model_validate(prior, from_attributes=True) != fields:
            raise LedgerError(409, "key_conflict", "Key already used for a different request")
        return response(prior)

    def _post(self, draft, key, fields, *, reconciliation_id=None):
        business_id = draft.business_id
        self._references(business_id, fields)
        product_id = fields.product_id
        if fields.event_type == "reversal":
            original = self._owned(BusinessEvent, business_id, fields.reverses_id, lock=True)
            if original.event_type == "order_acceptance":
                raise LedgerError(409, "unsupported_cancellation", "Order cancellation is not supported")
            if original.event_type == "reversal":
                raise LedgerError(409, "nested_reversal", "Cannot reverse a reversal")
            if self.db.scalar(select(BusinessEvent.id).filter_by(
                business_id=business_id, reverses_id=original.id
            )):
                raise LedgerError(409, "already_reversed", "Event already reversed")
            product_id = original.product_id
        elif product_id is not None and product_id != self._active(business_id).id:
            raise LedgerError(409, "inactive_product", "Product is not active")

        balances(self._events(business_id), product_id, fields)
        row = self._insert(BusinessEvent(
            business_id=business_id, draft_id=draft.id, idempotency_key=key,
            reconciliation_id=reconciliation_id,
            **fields.model_dump(),
        ))
        event = response(row)
        draft.status = "confirmed"
        draft.provenance = {
            **draft.provenance, "confirmed_by": str(self.owner_id),
            "review": {name: {"state": "confirmed"} for name, value in
                       fields.model_dump().items() if value is not None},
        }
        return event

    @transactional
    def confirm(self, draft_id: UUID, body: DraftConfirm):
        business = self._business(lock=True)
        fields = body.fields
        if fields.order_id or fields.event_type in {"advance", "order_acceptance"}:
            raise LedgerError(422, "order_workflow", "Use the order endpoints for order actions")
        if fields.related_event_id:
            related = self._owned(BusinessEvent, business.id, fields.related_event_id)
            if related.order_id:
                raise LedgerError(422, "unsupported_settlement", "Order settlement is not supported")
        prior = self._retry(business.id, body.idempotency_key, fields, draft_id)
        if prior:
            return prior
        draft = self._pending(business.id, draft_id)
        if draft.provenance.get("pending_reconciliation"):
            raise LedgerError(409, "reserved_draft", "Confirm through the reconciliation")
        stored = DraftFields.model_validate(draft.payload["fields"])
        if stored.model_dump() != fields.model_dump():
            raise LedgerError(409, "stale_draft", "Review and correct the current draft first")
        if fields.event_type == "reversal":
            raise LedgerError(422, "use_reversal", "Use the original event reversal endpoint")
        return self._post(draft, body.idempotency_key, fields)

    @transactional
    def reverse(self, event_id: UUID, body: ReversalCreate):
        business = self._business(lock=True)
        fields = EventFields(event_type="reversal", occurred_at=body.occurred_at,
                             reverses_id=event_id)
        prior = self._retry(business.id, body.idempotency_key, fields)
        if prior:
            return prior
        self._owned(BusinessEvent, business.id, event_id, lock=True)
        draft = self._insert(EventDraft(
            business_id=business.id,
            payload={"fields": fields.model_dump(mode="json"), "corrections": [],
                     "missing_fields": []},
            provenance={"source": "authorized_reversal", "authorized_by": str(self.owner_id),
                        "review": {}},
        ))
        return self._post(draft, body.idempotency_key, fields)
