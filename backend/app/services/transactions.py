from uuid import UUID

from datetime import UTC, datetime

from sqlalchemy import select

from app.core.temporal import DEFAULT_ZONE, device_zone, upper_bound, zone_for
from app.models import BusinessEvent, EventDraft, Order, Reconciliation, StockObservation
from app.schemas.common import ImmediateAction, time_context
from app.schemas.operations import StockConfirmation
from app.schemas.business import BusinessSummary
from app.schemas.events import DraftConfirm, DraftFields, EventFields, EventResponse, ReversalCreate
from app.services.business import transactional
from app.services.drafts import DraftService, draft_response
from app.services.extraction import check_posting
from app.services.ledger import LedgerError, balances
from app.services.records import build_records


def response(row, draft):
    return event_response(row, draft.provenance.get("activity_context"), draft.payload["fields"].get("received"))


def event_response(row, context, received=None):
    # The indexed timestamp is only an upper bound for calendar dates.
    context = context or {
        "precision": "legacy", "timezone": DEFAULT_ZONE,
    }
    fields = {name: getattr(row, name) for name in EventFields.model_fields if name != "received"}
    fields["received"] = received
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
        query = select(BusinessEvent, EventDraft.provenance["activity_context"],
                       EventDraft.payload["fields"]["received"].as_string()).join_from(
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
        return [event_response(row, context, received) for row, context, received in self.db.execute(query)]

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
        if fields.event_type == "stock_received":
            origin = draft.provenance.get("adapter", {}).get("activity", {})
            if (draft.provenance.get("source") != "stock_entry" and origin.get("intent") != "stock_received"
                    or any(value is not None for value in (fields.amount, fields.received, fields.related_event_id,
                                                           fields.order_id, fields.reverses_id))):
                raise LedgerError(422, "stock_workflow", "Use the reviewed stock entry")
        check_posting(draft, fields)
        business_id = draft.business_id
        self._references(business_id, fields)
        product_id = fields.product_id
        if fields.event_type == "reversal":
            original = self._owned(BusinessEvent, business_id, fields.reverses_id, lock=True)
            source = self._owned(EventDraft, business_id, original.draft_id)
            if source.provenance.get("immediate_payment") or source.provenance.get("source") == "sale_receipt":
                raise LedgerError(409, "linked_payment", "The sale and payment cannot be reversed separately")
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
        history = self._events(business_id)
        if fields.event_type == "opening_stock":
            from app.services.reconciliation import stock_snapshot

            if stock_snapshot(history, product_id, None)[1]:
                raise LedgerError(409, "opening_exists", "Stock history exists. Reconcile the count instead.")
        balances(history, product_id, fields)
        row = self._insert(BusinessEvent(
            business_id=business_id, draft_id=draft.id, idempotency_key=key,
            reconciliation_id=reconciliation_id,
            occurred_at=upper_bound(fields.occurred_at, zone),
            **fields.model_dump(exclude={"occurred_at", "received"}),
        ))
        event = response(row, draft)
        draft.status = "confirmed"
        draft.provenance = {
            **draft.provenance, "confirmed_by": str(self.owner_id),
            "review": {name: {"state": "confirmed"} for name, value in
                       fields.model_dump().items() if value is not None},
        }
        # The business lock and outer transaction span stock, sale and receipt.
        # Only the child event moves cash. Its sale link never comes from the client.
        if fields.event_type == "credit_sale" and fields.received:
            receipt = EventFields(event_type="credit_repayment", related_event_id=event.id,
                                  amount=fields.received, occurred_at=fields.occurred_at)
            payment = self._insert(EventDraft(
                business_id=business_id,
                payload={"fields": receipt.model_dump(mode="json"), "missing_fields": [], "corrections": []},
                provenance={"source": "sale_receipt", "sale_draft_id": str(draft.id),
                            "activity_context": context, "review": {}},
            ))
            linked = self._post(payment, f"sale-receipt:{draft.id}", receipt, reconciliation_id=reconciliation_id)
            draft.provenance = {**draft.provenance, "immediate_payment": str(linked.id)}
        return event

    @transactional
    def confirm(self, draft_id: UUID, body: DraftConfirm):
        business = self._business(lock=True)
        fields = body.fields
        if fields.received is not None:
            reviewed = self._owned(EventDraft, business.id, draft_id)
            if body.revision != len(reviewed.payload["corrections"]):
                raise LedgerError(409, "stale_draft", "Review the current payment first")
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
    def confirm_stock(self, body: StockConfirmation):
        return self._confirm_stock(self._business(lock=True), body)

    def _confirm_stock(self, business, body: StockConfirmation, utterance_id=None):
        action = ImmediateAction(idempotency_key=body.idempotency_key)
        fields = EventFields(event_type=body.kind, product_id=body.product_id,
                             quantity=body.quantity, occurred_at=self._action_time(business.id, action))
        prior = self._retry(business.id, body.idempotency_key, fields,
                            source_name="stock_entry", automatic=True,
                            action=str(utterance_id) if utterance_id else None)
        if prior:
            return prior
        draft = self._insert(EventDraft(
            business_id=business.id,
            payload={"fields": fields.model_dump(mode="json"), "corrections": [], "missing_fields": []},
            utterance_id=utterance_id,
            provenance={"source": "stock_entry", "activity_context": action_context(action),
                        "action": str(utterance_id) if utterance_id else None, "review": {}},
        ))
        return self._post(draft, body.idempotency_key, fields)

    def _check_stock_dependencies(self, original):
        # A later replenishment could mask a shortage at an intervening sale.
        scope = dict(business_id=original.business_id, product_id=original.product_id)
        outflow = select(BusinessEvent.id).filter_by(**scope).where(
            BusinessEvent.created_at >= original.created_at,
            BusinessEvent.event_type.in_(("cash_sale", "credit_sale", "gift", "damage", "stock_adjustment")))
        count = select(StockObservation.id).filter_by(**scope).join(
            Reconciliation, Reconciliation.observation_id == StockObservation.id
        ).where(StockObservation.created_at >= original.created_at, Reconciliation.status != "cancelled")
        order = select(Order.id).filter_by(**scope, status="accepted")
        if any(self.db.scalar(query.limit(1)) for query in (outflow, count, order)):
            raise LedgerError(409, "stock_dependency", "Check later stock activity or accepted orders before undoing")

    @transactional
    def reverse(self, event_id: UUID, body: ReversalCreate):
        business = self._business(lock=True)
        fields = EventFields(event_type="reversal", occurred_at=self._action_time(business.id, body),
                             reverses_id=event_id)
        prior = self._retry(business.id, body.idempotency_key, fields, automatic=body.occurred_at is None)
        if prior:
            return prior
        original = self._owned(BusinessEvent, business.id, event_id, lock=True)
        source = self._owned(EventDraft, business.id, original.draft_id)
        increase = (original.event_type in {"stock_received", "production", "opening_stock"}
                    and (source.provenance.get("source") == "stock_entry" or source.provenance.get("stock_command")))
        if body.stock_only and not increase:
            raise LedgerError(409, "not_stock_entry", "Only a stock addition can be undone here")
        if increase:
            self._check_stock_dependencies(original)
        draft = self._insert(EventDraft(
            business_id=business.id,
            payload={"fields": fields.model_dump(mode="json"), "corrections": [],
                     "missing_fields": []},
            provenance={"source": "authorized_reversal", "authorized_by": str(self.owner_id),
                        "activity_context": action_context(body),
                        "review": {}},
        ))
        return self._post(draft, body.idempotency_key, fields)
