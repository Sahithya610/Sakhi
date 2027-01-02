"""Inventory review uses the same owner lock and transaction as ordinary ledger posts."""
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select

from app.core.temporal import DEFAULT_ZONE, device_zone, zone_for
from app.models import BusinessEvent, EventDraft, Product, Reconciliation, StockObservation, Utterance
from app.schemas.events import DraftFields, EventFields
from app.schemas.extraction import ActivityBatch
from app.schemas.operations import (
    ReconciliationConfirm, ReconciliationCreate, ReconciliationResponse, StockObservationResponse,
    StockReport,
)
from app.services.business import transactional
from app.services.ledger import LedgerError, inventory_effect, movements
from app.services.transactions import LedgerService, confirmed

SALES = {"cash_sale", "credit_sale"}
ALLOWED = SALES | {"gift", "damage", "production", "stock_received"}


def explanation_totals(discrepancy: Decimal, fields: list[DraftFields]):
    """Known quantities can be previewed before required financial details arrive."""
    explained = Decimal(0)
    for item in fields:
        kind = item.event_type
        if kind is not None and kind not in ALLOWED:
            raise LedgerError(422, "invalid_explanation", "Unsupported stock explanation")
        if kind is not None and kind not in SALES and item.amount is not None:
            raise LedgerError(422, "unexpected_amount", "Only sales take an amount")
        if kind is None:
            continue
        direction = inventory_effect(kind, Decimal(1))
        if direction * discrepancy <= 0:
            raise LedgerError(422, "wrong_direction", "Explanation conflicts with the stock gap")
        if item.quantity is not None:
            explained += inventory_effect(kind, item.quantity)
            if abs(explained) > abs(discrepancy):
                raise LedgerError(422, "overshoot", "Explanations exceed the stock gap")
    return explained, discrepancy - explained


def before_count(when, zone, observed_at):
    if observed_at is None:
        return True
    if isinstance(when, datetime):
        return when <= observed_at
    count_date = observed_at.astimezone(zone_for(zone)).date()
    if when == count_date:
        raise LedgerError(409, "ambiguous_activity_time",
                          "A date alone cannot establish the order of activity and count")
    return when < count_date


def stock_snapshot(events, product_id, observed_at, *, counted_after_version=None):
    """Count stock movements as an append-only version, including offsetting changes."""
    count = 0
    expected = Decimal(0)
    for event, product, delta in movements(events):
        zone = event.activity_context.timezone if event.activity_context else DEFAULT_ZONE
        if product != product_id or not delta.inventory:
            continue
        when = event.occurred_at
        attested = (counted_after_version is not None and observed_at is not None
                    and not isinstance(when, datetime)
                    and when == observed_at.astimezone(zone_for(zone)).date()
                    and when == datetime.now(zone_for(zone)).date()
                    and event.created_at <= observed_at)
        if attested or before_count(when, zone, observed_at):
            count += 1
            expected += delta.inventory
    if counted_after_version is not None and count != counted_after_version:
        raise LedgerError(409, "stale_reconciliation", "Refresh stock before counting")
    return expected, count


class ReconciliationService(LedgerService):
    def _counts(self, business_id, product_id):
        return (select(Reconciliation, StockObservation)
                .join(StockObservation, StockObservation.id == Reconciliation.observation_id)
                .where(Reconciliation.business_id == business_id,
                       StockObservation.business_id == business_id,
                       StockObservation.product_id == product_id,
                       Reconciliation.status != "cancelled")
                .order_by(StockObservation.observed_at.desc(), StockObservation.id.desc()))

    @staticmethod
    def _resumable(counts):
        # Legacy observations still inform the latest count, but cannot be
        # opened by _load. The owner must be able to take a fresh count.
        return counts.where(Reconciliation.status == "pending",
                            Reconciliation.review_context["proposals"].is_not(None))

    @transactional
    def stock_report(self, offset, limit):
        business = self._business(lock=True)
        return self._stock_report(business, offset, limit)

    def _stock_report(self, business, offset, limit, *, events=None):
        product = self._active(business.id)
        zone = zone_for(device_zone.get())
        today = datetime.now(UTC).astimezone(zone).date()
        if events is None:
            events = self._events(business.id, confirmed_only=True)
        originals = {event.id: event for event in events}
        reversed_ids = {event.reverses_id for event in events if event.reverses_id}
        rows = []
        needs_order_check = False
        recorded = produced = sold = Decimal(0)
        with localcontext() as ctx:
            ctx.prec = 50
            for event, product_id, delta in movements(events):
                if product_id != product.id or not delta.inventory:
                    continue
                recorded += delta.inventory
                source = originals[event.reverses_id] if event.reverses_id else event
                when = event.occurred_at
                timed = isinstance(when, datetime)
                day = when.astimezone(zone).date() if timed else when
                if not timed and when == datetime.now(zone_for(
                        event.activity_context.timezone if event.activity_context else DEFAULT_ZONE)).date():
                    needs_order_check = True
                if day == today:
                    if source.event_type == "production":
                        produced += delta.inventory
                    elif source.event_type in SALES:
                        sold -= delta.inventory
                rows.append(((day, timed, when, event.id), dict(
                    id=event.id, occurred_at=when, change=delta.inventory, kind=source.event_type,
                    partial=source.event_type == "credit_sale" and bool(source.received),
                    reverses_id=event.reverses_id, reversed=event.id in reversed_ids,
                    reconciliation_id=source.reconciliation_id)))
        rows.sort(key=lambda row: row[0], reverse=True)
        counts = self._counts(business.id, product.id)
        latest = self.db.execute(counts.limit(1)).first()
        pending = self.db.execute(self._resumable(counts))
        return StockReport(
            product_id=product.id, name=product.name, unit=product.unit, timezone=zone.key, today=today,
            recorded=confirmed(recorded), produced=produced, sold=sold,
            needs_order_check=needs_order_check,
            latest_count=StockObservationResponse.model_validate(latest[1], from_attributes=True) if latest else None,
            pending=[self._result(row, count, snapshot=(recorded, len(rows))) for row, count in pending],
            total=len(rows), offset=offset, history=[item for _, item in rows[offset:offset + limit]])

    def _load(self, row_id):
        business = self._business(lock=True)
        row = self._owned(Reconciliation, business.id, row_id, lock=True)
        if row.review_context is None:
            raise LedgerError(409, "legacy_review", "Record a new count for this legacy review")
        observation = self._owned(StockObservation, business.id, row.observation_id)
        return row, observation

    def _check_pending(self, row):
        if row.status != "pending":
            raise LedgerError(409, "review_closed", "Reconciliation is already closed")

    def _release(self, row):
        for key in row.review_context["proposals"]:
            draft = self._owned(EventDraft, row.business_id, UUID(key), lock=True)
            provenance = dict(draft.provenance)
            if provenance.pop("pending_reconciliation", None) == str(row.id):
                draft.provenance = provenance

    def _review(self, row, observation, ids, *, final=False):
        if len(set(ids)) != len(ids):
            raise LedgerError(422, "duplicate_draft", "Each draft may appear only once")
        drafts = []
        snapshots = {}
        fields = []
        for key in sorted(ids):
            draft = self._pending(row.business_id, key)
            reserved = draft.provenance.get("pending_reconciliation")
            if reserved and reserved != str(row.id):
                raise LedgerError(409, "reserved_draft", "Draft belongs to another review")
            try:
                model = EventFields if final else DraftFields
                item = model.model_validate(draft.payload["fields"])
            except ValidationError as exc:
                raise LedgerError(422, "incomplete_draft", "Complete each explanation first") from exc
            self._references(row.business_id, item)
            if item.product_id is not None and item.product_id != observation.product_id:
                raise LedgerError(422, "wrong_product", "Explanation must match the counted product")
            context = draft.provenance.get("activity_context") or {}
            if item.occurred_at and not before_count(
                item.occurred_at, context.get("timezone", DEFAULT_ZONE), observation.observed_at
            ):
                raise LedgerError(422, "late_event", "Explanation occurred after the count")
            if item.reverses_id or item.order_id or item.related_event_id:
                raise LedgerError(422, "invalid_link", "Linked transactions need separate review")
            if "received" in draft.payload.get("missing_fields", []):
                raise LedgerError(422, "incomplete_draft", "Review the amount received first")
            snapshots[str(key)] = item.model_dump(mode="json")
            drafts.append(draft)
            fields.append(item)
        _, remaining = explanation_totals(row.discrepancy, fields)
        receipt_revisions = {str(draft.id): len(draft.payload["corrections"])
                             for draft, item in zip(drafts, fields) if item.received is not None}
        if final:
            if receipt_revisions != row.review_context.get("receipt_revisions", {}):
                raise LedgerError(409, "changed_proposal", "Review the sale and payment together")
            if remaining:
                raise LedgerError(409, "unresolved", "Explain the entire stock gap first")
            prior = row.review_context["proposals"]
            if prior and ({key: DraftFields.model_validate(value) for key, value in prior.items()} !=
                          {key: DraftFields.model_validate(value) for key, value in snapshots.items()}):
                raise LedgerError(409, "changed_proposal", "Review the changed explanations")
        else:
            self._release(row)
            for draft in drafts:
                draft.provenance = {**draft.provenance, "pending_reconciliation": str(row.id)}
        row.review_context = {**row.review_context, "proposals": snapshots, "receipt_revisions": receipt_revisions}
        return list(zip(drafts, fields))

    def _result(self, row, observation, *, snapshot=None):
        proposals = row.review_context["proposals"]
        keys = sorted(proposals)
        fields = [DraftFields.model_validate(proposals[key]) for key in keys]
        if row.status == "confirmed" and row.review_context.get("sale_draft_id"):
            explained, remaining = row.discrepancy, Decimal(0)
        else:
            explained, remaining = explanation_totals(row.discrepancy, fields)
        labels = [item.event_type or "incomplete" for item in fields]
        if row.explanation:
            labels.insert(0, row.explanation)
        events = self.db.scalars(select(BusinessEvent.id).filter_by(
            business_id=row.business_id, reconciliation_id=row.id
        ).order_by(BusinessEvent.draft_id)).all()
        state = "estimated" if keys and row.status != "confirmed" else "confirmed"
        return ReconciliationResponse(
            stale=self._pending_stale(row, observation, snapshot),
            id=row.id, created_at=row.created_at,
            observation=StockObservationResponse.model_validate(observation, from_attributes=True),
            expected_stock=confirmed(observation.quantity - row.discrepancy),
            discrepancy=confirmed(row.discrepancy), proposed_explanations=labels,
            explained_discrepancy={"state": state, "value": explained},
            unresolved_discrepancy={"state": state, "value": remaining},
            confirmation_status=row.status, confirmed_at=row.confirmed_at,
            draft_ids=keys, event_ids=events,
        )

    @transactional
    def observe(self, body: ReconciliationCreate):
        business = self._business(lock=True)
        data = body.observation
        # Scope creation keys separately from confirmation keys. The common
        # business lock makes the lookup and both inserts a single operation.
        creation = body.model_dump(mode="json", exclude={"require_new_check"})
        if body.counted_after_version is None:
            creation.pop("counted_after_version")
        creation["draft_ids"].sort()
        creation["observation"]["quantity"] = format(data.quantity, ".3f")
        creation["observation"]["observed_at"] = data.observed_at.astimezone(UTC).isoformat()
        if body.idempotency_key is not None:
            existing = self.db.scalar(select(Reconciliation).where(
                Reconciliation.business_id == business.id,
                Reconciliation.review_context.contains({
                    "creation": {"idempotency_key": body.idempotency_key}
                }),
            ))
            if existing is not None:
                if existing.review_context["creation"] != creation:
                    raise LedgerError(409, "key_conflict", "Count key already used for another request")
                observation = self._owned(StockObservation, business.id, existing.observation_id)
                return self._result(existing, observation)
        product = self._owned(Product, business.id, data.product_id)
        if not product.is_active:
            raise LedgerError(409, "inactive_product", "Count the active product")
        if body.require_new_check:
            pending = self._resumable(self._counts(business.id, product.id))
            if self.db.execute(pending.limit(1)).first():
                raise LedgerError(409, "pending_check", "Resume the existing stock check")
        expected, version = stock_snapshot(self._events(business.id), product.id, data.observed_at,
                                           counted_after_version=body.counted_after_version)
        gap = data.quantity - expected
        if max(abs(gap), abs(expected)) >= Decimal("1e15"):
            raise LedgerError(422, "stock_range", "Stock exceeds reconciliation precision")
        observation = self._insert(StockObservation(business_id=business.id, **data.model_dump()))
        row = self._insert(Reconciliation(
            business_id=business.id, observation_id=observation.id, discrepancy=gap,
            explanation=body.explanation,
            review_context={"version": version, "proposals": {}, "creation": creation},
        ))
        self._review(row, observation, body.draft_ids)
        return self._result(row, observation)

    def _pending_stale(self, row, observation, snapshot=None):
        if row.status != "pending":
            return False
        if snapshot is None:
            product = self._owned(Product, row.business_id, observation.product_id)
            if not product.is_active:
                return True
            snapshot = stock_snapshot(self._events(row.business_id), product.id, None)
        return snapshot != (observation.quantity - row.discrepancy, row.review_context["version"])

    @transactional
    def get_review(self, row_id: UUID):
        return self._result(*self._load(row_id))

    @transactional
    def guided_explanation(self, row_id: UUID, utterance_id: UUID, body: EventFields):
        row, observation = self._load(row_id)
        self._check_pending(row)
        if self._pending_stale(row, observation):
            raise LedgerError(409, "stale_reconciliation", "Stock changed. Review a new count")
        if body.product_id != observation.product_id or body.order_id or body.related_event_id or body.reverses_id:
            raise LedgerError(422, "wrong_product", "Use the counted product without linked transactions")
        explanation_totals(row.discrepancy, [body])
        if body.received is not None and (body.event_type != "credit_sale"
                                          or not 0 < body.received < body.amount):
            raise LedgerError(422, "invalid_receipt", "Check the partial payment")
        if not before_count(body.occurred_at, device_zone.get(), observation.observed_at):
            raise LedgerError(422, "late_event", "Explanation occurred after the count")
        # Use the ordinary extraction adapter for immutable evidence, sale arithmetic
        # and replay under the utterance lock. Never ask a provider to infer answers.
        product = self._owned(Product, row.business_id, observation.product_id)
        source = self._owned(Utterance, row.business_id, utterance_id, lock=True)
        activity = dict(intent=body.event_type, product_name=product.name, unit=product.unit,
                        quantity=body.quantity, date_reference=body.occurred_at.isoformat())
        if body.event_type in SALES:
            payment = "cash" if body.event_type == "cash_sale" else "credit"
            activity.update(intent="sale", stated_total=body.amount, payment=payment)
            if body.received is not None:
                activity.update(payment="partial", paid=body.received)
        try:
            batch = ActivityBatch(language=source.language or "en-IN", activities=[activity])
        except ValidationError as exc:
            raise LedgerError(422, "invalid_explanation", "Check the activity details") from exc
        draft = self._submit_extraction(utterance_id, batch, device_zone.get())[0]
        if not draft.corrections and draft.fields.model_dump() != body.model_dump():
            raise LedgerError(422, "invalid_explanation", "Check the activity details")
        return draft

    @transactional
    def propose(self, row_id: UUID, draft_ids: list[UUID]):
        row, observation = self._load(row_id)
        self._check_pending(row)
        self._review(row, observation, draft_ids)
        return self._result(row, observation)

    @transactional
    def cancel(self, row_id: UUID):
        row, observation = self._load(row_id)
        if row.status == "cancelled":
            return self._result(row, observation)
        self._check_pending(row)
        self._release(row)
        row.status = "cancelled"
        return self._result(row, observation)

    @transactional
    def confirm_review(self, row_id: UUID, body: ReconciliationConfirm):
        row, observation = self._load(row_id)
        request = body.model_dump(mode="json")
        request["draft_ids"].sort()
        if row.status == "confirmed" and row.review_context.get("request") == request:
            return self._result(row, observation)
        self._check_pending(row)
        if self.db.scalar(select(Reconciliation.id).filter_by(
            business_id=row.business_id, confirmation_key=body.idempotency_key
        )):
            raise LedgerError(409, "key_conflict", "Confirmation key already used")
        if self._pending_stale(row, observation):
            raise LedgerError(409, "stale_reconciliation", "Stock changed. Review a new count")
        batch = self._review(row, observation, body.draft_ids, final=True)
        for draft, fields in batch:
            provenance = dict(draft.provenance)
            provenance.pop("pending_reconciliation", None)
            draft.provenance = {**provenance, "reconciliation_id": str(row.id)}
            self._post(draft, f"reconcile:{row.id}:{draft.id}", fields, reconciliation_id=row.id)
        row.status = "confirmed"
        row.confirmed_at = datetime.now(UTC)
        row.confirmation_key = body.idempotency_key
        row.review_context = {**row.review_context, "request": request,
                              "confirmed_by": str(self.owner_id)}
        return self._result(row, observation)
