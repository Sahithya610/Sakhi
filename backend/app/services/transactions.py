from uuid import UUID

from datetime import UTC, datetime

from sqlalchemy import select

from app.core.temporal import DEFAULT_ZONE, device_zone, upper_bound, zone_for
from app.models import BusinessEvent, EventDraft, Reconciliation
from app.schemas.common import time_context
from app.schemas.business import BusinessSummary
from app.schemas.events import DraftConfirm, DraftFields, EventFields, EventResponse, ReversalCreate
from app.services.business import transactional
from app.services.drafts import DraftService, draft_response
from app.services.extraction import check_posting
from app.services.ledger import LedgerError, balances
from app.services.records import build_records


def response(row, draft):
    return event_response(row, draft.provenance.get("activity_context"))


def event_response(row, context):
    # The indexed timestamp is only an upper bound for calendar dates.
    context = context or {
        "precision": "legacy", "timezone": DEFAULT_ZONE,
    }
    fields = {name: getattr(row, name) for name in EventFields.model_fields}
    fields["occurred_at"] = context.get("original") or row.occurred_at.astimezone(UTC)
    return EventResponse(
        id=row.id, created_at=row.created_at, business_id=row.business_id, draft_id=row.draft_id,
        reconciliation_id=row.reconciliation_id, activity_context=context, **fields,
    )


def action_context(body):
    if body.occurred_at is None:
        return {"precision": "system", "timezone": "UTC", "original": None}
    return time_context(body.occurred_at, device_zone.get()).model_dump(mode="json")


def confirmed(value):
    return {"state": "confirmed", "value": value}


def available_cash(business, totals):
    if business.opening_cash is None:
        return None
    return business.opening_cash + totals.cash


class LedgerService(DraftService):
    def _events(self, business_id, *, confirmed_only=False):
        # Avoid loading extraction evidence and correction history for ledger reads.
        query = select(BusinessEvent, EventDraft.provenance["activity_context"]).join_from(
            BusinessEvent, EventDraft, EventDraft.id == BusinessEvent.draft_id
        ).where(BusinessEvent.business_id == business_id).order_by(
            BusinessEvent.occurred_at, BusinessEvent.id
        )
        if confirmed_only:
            query = query.outerjoin(
                Reconciliation, Reconciliation.id == BusinessEvent.reconciliation_id
            ).where(
                EventDraft.status == "confirmed",
                BusinessEvent.reconciliation_id.is_(None) | (Reconciliation.status == "confirmed"),
            )
        return [event_response(row, context) for row, context in self.db.execute(query)]

    @transactional
    def records(self, query):
        # Serialize the multi-query report with existing business writers.
        business = self._business(lock=True)
        return build_records(self.db, business, self._events(business.id, confirmed_only=True), query)

    @transactional
    def events(self):
        events = self._events(self._business().id)
        # Do not interleave a day-only activity with clock times using its SQL bound.
        timed = [item for item in events if isinstance(item.occurred_at, datetime)]
        days = [item for item in events if not isinstance(item.occurred_at, datetime)]
        return timed + sorted(days, key=lambda item: (item.occurred_at, item.id))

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

    def _action_time(self, business_id, body):
        if body.occurred_at is not None:
            return body.occurred_at
        # Under the business lock, reuse the original server clock on a retry.
        prior_time = self.db.scalar(select(BusinessEvent.occurred_at).filter_by(
            business_id=business_id, idempotency_key=body.idempotency_key
        ))
        return prior_time or datetime.now(UTC)

    def _retry(self, business_id, key, fields, draft_id=None, *, source_name="authorized_reversal",
               action=None, automatic=False):
        prior = self.db.scalar(select(BusinessEvent).filter_by(
            business_id=business_id, idempotency_key=key
        ))
        if prior is None:
            return None
        same_action = (prior.draft_id == draft_id and prior.event_type != "reversal"
                       and prior.reconciliation_id is None)
        source = self._owned(EventDraft, business_id, prior.draft_id)
        if draft_id is None:
            same_action = source.provenance.get("source") == source_name
            precision = (source.provenance.get("activity_context") or {}).get("precision")
            same_action = same_action and (precision == "system") == automatic
            if action is not None:
                same_action = same_action and source.provenance.get("action") == action
        event = response(prior, source)
        if not same_action or event.model_dump(include=set(EventFields.model_fields)) != fields.model_dump():
            raise LedgerError(409, "key_conflict", "Key already used for a different request")
        return event

    def _post(self, draft, key, fields, *, reconciliation_id=None):
        check_posting(draft, fields)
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

        context = draft.provenance.get("activity_context") or {}
        zone = context.get("timezone", DEFAULT_ZONE)
        if not isinstance(fields.occurred_at, datetime):
            if context.get("precision") != "date":
                raise LedgerError(409, "missing_time_context", "Review the activity date first")
            if fields.occurred_at > datetime.now(zone_for(zone)).date():
                raise LedgerError(422, "future_activity", "Activity date cannot be in the future")
        balances(self._events(business_id), product_id, fields)
        row = self._insert(BusinessEvent(
            business_id=business_id, draft_id=draft.id, idempotency_key=key,
            reconciliation_id=reconciliation_id,
            occurred_at=upper_bound(fields.occurred_at, zone),
            **fields.model_dump(exclude={"occurred_at"}),
        ))
        event = response(row, draft)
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
            original = self._owned(EventDraft, business.id, draft_id)
            requested = str(body.stock_review_id) if body.stock_review_id else None
            if original.provenance.get("approved_stock_review") != requested:
                raise LedgerError(409, "key_conflict", "Different inventory approval")
            return prior
        draft = self._pending(business.id, draft_id)
        if draft.provenance.get("pending_reconciliation"):
            raise LedgerError(409, "reserved_draft", "Confirm through the reconciliation")
        stored = DraftFields.model_validate(draft.payload["fields"])
        if stored.model_dump() != fields.model_dump():
            raise LedgerError(409, "stale_draft", "Review and correct the current draft first")
        if fields.event_type == "reversal":
            raise LedgerError(422, "use_reversal", "Use the original event reversal endpoint")
        if body.stock_review_id:
            from app.services.sale_stock import post_stock
            check_posting(draft, fields)
            post_stock(self, draft, draft_response(draft), body)
        return self._post(draft, body.idempotency_key, fields)

    @transactional
    def reverse(self, event_id: UUID, body: ReversalCreate):
        business = self._business(lock=True)
        fields = EventFields(event_type="reversal", occurred_at=self._action_time(business.id, body),
                             reverses_id=event_id)
        prior = self._retry(business.id, body.idempotency_key, fields, automatic=body.occurred_at is None)
        if prior:
            return prior
        self._owned(BusinessEvent, business.id, event_id, lock=True)
        draft = self._insert(EventDraft(
            business_id=business.id,
            payload={"fields": fields.model_dump(mode="json"), "corrections": [],
                     "missing_fields": []},
            provenance={"source": "authorized_reversal", "authorized_by": str(self.owner_id),
                        "activity_context": action_context(body),
                        "review": {}},
        ))
        return self._post(draft, body.idempotency_key, fields)
