from uuid import UUID

from collections.abc import Callable

from sqlalchemy import select

from app.core.temporal import DEFAULT_ZONE, device_zone, upper_bound, zone_for
from app.models import BusinessEvent, EventDraft, Order, Product, Utterance
from app.schemas.common import time_context
from app.schemas.events import DraftFields, DraftResponse, DraftUpdate, ExtractedDraft, ExtractionResult
from app.schemas.extraction import ActivityBatch, OperationProposal
from app.services.business import BusinessService, transactional
from app.services.extraction import compatible_count, normalize_product_name, prepare_batch, reviewed_sale
from app.services.ledger import LedgerError


def missing(fields: DraftFields) -> list[str]:
    required = ["event_type", "occurred_at"]
    if fields.event_type in {"production", "opening_stock", "stock_received", "cash_sale", "credit_sale", "gift", "damage"}:
        required.extend(["product_id", "quantity"])
    if fields.event_type in {"cash_sale", "credit_sale", "expense", "credit_repayment", "advance"}:
        required.append("amount")
    if fields.event_type == "order_acceptance":
        required.append("order_id")
    if fields.event_type == "reversal":
        required.append("reverses_id")
    return [name for name in required if getattr(fields, name) is None]


def checked_payload(row: EventDraft):
    if not {"fields", "corrections", "missing_fields"} <= row.payload.keys() or "review" not in row.provenance:
        raise LedgerError(409, "unsupported_draft", "Draft needs review in the current format")
    return row.payload


def activity_metadata(value, zone):
    if value is None:
        return None
    try:
        upper_bound(value, zone)
    except ValueError as exc:
        raise LedgerError(422, "invalid_activity_date", "Invalid local activity date") from exc
    return time_context(value, zone).model_dump(mode="json")


def draft_response(row: EventDraft) -> DraftResponse:
    data = checked_payload(row)
    missing_fields = list(data["missing_fields"])
    calculation = row.provenance.get("adapter", {}).get("calculation")
    if calculation and not calculation["unsupported_partial"] and not data["fields"].get("event_type"):
        for key in ("product_id", "quantity", "amount"):
            if data["fields"].get(key) is None and key not in missing_fields:
                missing_fields.append(key)
    return DraftResponse(
        id=row.id, business_id=row.business_id, created_at=row.created_at,
        utterance_id=row.utterance_id, status=row.status,
        extracted_product_name=row.provenance.get("original", {}).get("product_name"),
        activity_context=row.provenance.get("activity_context"),
        fields=data["fields"], corrections=data["corrections"],
        provenance=row.provenance["review"], missing_fields=missing_fields,
        ambiguities=data.get("ambiguities", []), contradictions=data.get("contradictions", []),
        potential_duplicates=data.get("potential_duplicates", []),
    )


class DraftService(BusinessService):
    def _references(self, business_id, fields):
        for model, key in (
            (Product, fields.product_id), (Order, fields.order_id),
            (BusinessEvent, fields.related_event_id), (BusinessEvent, fields.reverses_id),
        ):
            if key is not None:
                self._owned(model, business_id, key)

    def save_drafts(self, extraction: ExtractionResult):
        """Compatibility entry point for existing trusted callers."""
        return self.submit_extraction(extraction.utterance_id, extraction)

    @transactional
    def submit_extraction(self, utterance_id: UUID, extraction: ExtractionResult | ActivityBatch, *,
                          timezone_name: str | None = None,
                          reauthorize: Callable[[], None] | None = None) -> list[DraftResponse]:
        """The adapter supplies the original job ID separately from the model output."""
        return self._submit_extraction(utterance_id, extraction, timezone_name, reauthorize)

    def _submit_extraction(self, utterance_id, extraction, timezone_name=None, reauthorize=None):
        """Persist within the caller's transaction, including guided stock reviews."""
        batch = None
        if isinstance(extraction, ActivityBatch):
            if timezone_name is None:
                raise LedgerError(422, "missing_timezone", "Supply the captured timezone")
            batch = ActivityBatch.model_validate(extraction.model_dump(exclude_unset=True))
        else:
            extraction = ExtractionResult.model_validate(extraction.model_dump(mode="python"))
        zone = zone_for(device_zone.get() if timezone_name is None else timezone_name).key
        if batch is None and extraction.utterance_id != utterance_id:
            raise LedgerError(422, "utterance_mismatch", "Extraction does not match the source utterance")
        if reauthorize is not None:
            reauthorize()
        business = self._business(lock=True)
        source = self._owned(Utterance, business.id, utterance_id, lock=True)
        # The business and utterance locks serialize concurrent submissions even
        # before any draft exists. Compare the immutable extraction, never edits.
        existing = self.db.scalars(select(EventDraft).filter_by(
            business_id=business.id, utterance_id=utterance_id
        )).all()
        if existing:
            existing.sort(key=lambda row: row.provenance.get("batch_position", -1))
            if batch is not None or "adapter" in existing[0].provenance:
                # Check the immutable input before resolving products again. An
                # intervening founder correction or product change cannot rewrite it.
                saved = existing[0].provenance.get("activity_batch")
                if (batch is None or saved != batch.model_dump(mode="json", exclude_unset=True)
                        or len(existing) != sum(not isinstance(a, OperationProposal) for a in batch.activities)
                        or any(row.provenance.get("batch_position") != index
                               or row.provenance.get("extraction_timezone") != zone
                               for index, row in enumerate(existing))):
                    raise LedgerError(409, "extraction_conflict", "Review the existing drafts for this utterance")
                return [draft_response(row) for row in existing]
            if len(existing) != len(extraction.drafts) or any(
                row.provenance.get("batch_position") != index
                or ExtractedDraft.model_validate(row.provenance["original"]) != draft
                or (timezone_name is not None and
                    row.provenance.get("extraction_timezone", DEFAULT_ZONE) != zone)
                for index, (row, draft) in enumerate(zip(existing, extraction.drafts))
            ):
                raise LedgerError(409, "extraction_conflict", "Review the existing drafts for this utterance")
            return [draft_response(row) for row in existing]

        if batch is not None:
            products = self.db.scalars(select(Product).filter_by(
                business_id=business.id, is_active=True)).all()
            extraction, origins = prepare_batch(batch, source, products, zone)

        responses = []
        for index, draft in enumerate(extraction.drafts):
            self._references(business.id, draft.fields)
            if draft.fields.product_id is not None and draft.product_name:
                product = self._owned(Product, business.id, draft.fields.product_id)
                if normalize_product_name(product.name) != normalize_product_name(draft.product_name):
                    raise LedgerError(422, "product_mismatch", "Extracted name does not match the product")
            data = draft.model_dump(mode="json", exclude={"product_name"})
            sources = data.pop("provenance")
            data["missing_fields"] = list(dict.fromkeys(missing(draft.fields) + draft.missing_fields))
            data["corrections"] = []
            metadata = {}
            if batch is not None:
                metadata["adapter"] = origins[index]
                if index == 0:
                    metadata["activity_batch"] = batch.model_dump(mode="json", exclude_unset=True)
            row = self._insert(EventDraft(
                business_id=business.id, utterance_id=extraction.utterance_id,
                payload=data, provenance={**metadata, "source": "extraction", "review": sources,
                                          "batch_position": index,
                                          "extraction_timezone": zone,
                                          "activity_context": activity_metadata(draft.fields.occurred_at, zone),
                                          "original": draft.model_dump(mode="json")},
            ))
            responses.append(draft_response(row))
        return responses

    @transactional
    def get_draft(self, draft_id: UUID):
        return draft_response(self._owned(EventDraft, self._business().id, draft_id))

    def _pending(self, business_id, draft_id):
        row = self._owned(EventDraft, business_id, draft_id, lock=True)
        if row.status != "pending":
            raise LedgerError(409, "draft_closed", "Draft is no longer pending")
        checked_payload(row)
        return row

    @transactional
    def correct(self, draft_id: UUID, body: DraftUpdate):
        business = self._business(lock=True)
        row = self._pending(business.id, draft_id)
        return self._apply_correction(business, row, body)

    def _apply_correction(self, business, row, body, *, estimated=False):
        patch = body.model_dump(mode="json", exclude_unset=True)
        prior = DraftFields.model_validate(row.payload["fields"])
        fields = DraftFields.model_validate({**row.payload["fields"], **patch})
        self._references(business.id, fields)
        if prior.event_type == "stock_received" and not set(patch) <= {"quantity", "product_id", "occurred_at"}:
            raise LedgerError(422, "stock_workflow", "Review the stock receipt separately")
        if fields.event_type == "stock_adjustment":
            raise LedgerError(422, "invalid_adjustment", "Use a reviewed stock count")
        origin = row.provenance.get("adapter", {})
        waiting = "received" in row.payload.get("missing_fields", [])
        if "received" in patch:
            if ("calculation" not in origin or fields.related_event_id or fields.order_id
                    or fields.reverses_id or fields.event_type not in (None, "cash_sale", "credit_sale")):
                raise LedgerError(422, "invalid_receipt", "Only a sale can receive payment")
            if fields.received is not None and fields.amount is not None and fields.received > fields.amount:
                raise LedgerError(422, "invalid_receipt", "Payment exceeds sale total")
            # Keep original evidence immutable. Only an explicit replacement
            # of an existing receipt supersedes its prior payment split.
            if prior.received is not None or origin["activity"].get("payment") in ("cash", "credit"):
                origin = {**origin, "receipt_corrected": True}
                row.provenance = {**row.provenance, "adapter": origin}
            waiting = fields.received is None
        if waiting or fields.received is not None:
            if "event_type" in patch and "received" not in patch and fields.event_type != prior.event_type:
                raise LedgerError(422, "invalid_receipt", "Edit the receipt to change payment")
            if fields.event_type is None:
                fields.event_type = patch["event_type"] = "credit_sale"
        if (origin and fields.product_id and not prior.product_id and prior.quantity is not None
                and "quantity" not in patch):
            product = self._owned(Product, business.id, fields.product_id)
            unit = origin["activity"].get("unit")
            if not compatible_count(product, unit):
                patch["quantity"] = None
                fields.quantity = None
        # Fill a previously unknown line total only from the immutable unit price.
        # A changed count with an existing total must still pass conflict review.
        derived = False
        if ("calculation" in origin and fields.amount is None and "amount" not in patch
                and prior.quantity is None and fields.quantity is not None
                and origin["activity"].get("stated_total") is None):
            result = reviewed_sale(origin, fields)
            if result.derived_total is not None and (
                fields.received is not None or result.status in ("missing_information", "ready_for_review")
            ):
                fields.amount = result.derived_total
                patch["amount"] = str(fields.amount)
                derived = True
        if fields.received is not None:
            expected = "cash_sale" if fields.received == fields.amount else "credit_sale"
            if fields.event_type != expected:
                fields.event_type = patch["event_type"] = expected
        review = dict(row.provenance["review"])
        for key, value in patch.items():
            proposed = estimated or (key == "amount" and derived)
            review[key] = {"state": "unknown" if value is None else ("estimated" if proposed else "confirmed")}
        row.provenance = {**row.provenance, "review": review}
        if "occurred_at" in patch and fields.occurred_at != prior.occurred_at:
            row.provenance = {
                **row.provenance,
                "activity_context": activity_metadata(fields.occurred_at, device_zone.get()),
            }
        reported = row.provenance.get("original", {}).get("missing_fields", [])
        unresolved = [name for name in reported if getattr(fields, name) is None]
        if waiting:
            unresolved.append("received")
        if "calculation" in origin and fields.amount is not None:
            result = reviewed_sale(origin, fields)
            row.payload = {**row.payload, "contradictions": result.contradictions}
        row.payload = {
            **row.payload, "fields": fields.model_dump(mode="json"),
            "missing_fields": list(dict.fromkeys(missing(fields) + unresolved)),
            "corrections": [*row.payload["corrections"], patch],
        }
        return draft_response(row)

    @transactional
    def reject(self, draft_id: UUID):
        row = self._owned(EventDraft, self._business(lock=True).id, draft_id, lock=True)
        checked_payload(row)
        if row.status == "rejected":
            return draft_response(row)
        if row.status != "pending":
            raise LedgerError(409, "draft_closed", "Confirmed events require a reversal")
        if row.provenance.get("pending_reconciliation"):
            raise LedgerError(409, "reserved_draft", "Release the draft through its reconciliation first")
        row.status = "rejected"
        return draft_response(row)
