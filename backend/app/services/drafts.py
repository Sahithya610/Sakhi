from uuid import UUID

from app.models import BusinessEvent, EventDraft, Order, Product, Utterance
from app.schemas.events import DraftFields, DraftResponse, DraftUpdate, ExtractionResult
from app.services.business import BusinessService, transactional
from app.services.ledger import LedgerError


def missing(fields: DraftFields) -> list[str]:
    required = ["event_type", "occurred_at"]
    if fields.event_type in {"production", "opening_stock", "cash_sale", "credit_sale", "gift", "damage"}:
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


def draft_response(row: EventDraft) -> DraftResponse:
    data = checked_payload(row)
    return DraftResponse(
        id=row.id, business_id=row.business_id, created_at=row.created_at,
        utterance_id=row.utterance_id, status=row.status,
        fields=data["fields"], corrections=data["corrections"],
        provenance=row.provenance["review"], missing_fields=data["missing_fields"],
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

    @transactional
    def save_drafts(self, extraction: ExtractionResult):
        business = self._business(lock=True)
        self._owned(Utterance, business.id, extraction.utterance_id)
        responses = []
        for draft in extraction.drafts:
            self._references(business.id, draft.fields)
            data = draft.model_dump(mode="json")
            sources = data.pop("provenance")
            data["missing_fields"] = missing(draft.fields)
            data["corrections"] = []
            row = self._insert(EventDraft(
                business_id=business.id, utterance_id=extraction.utterance_id,
                payload=data, provenance={"source": "extraction", "review": sources,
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
        patch = body.model_dump(mode="json", exclude_unset=True)
        fields = DraftFields.model_validate({**row.payload["fields"], **patch})
        self._references(business.id, fields)
        review = dict(row.provenance["review"])
        for key, value in patch.items():
            review[key] = {"state": "unknown" if value is None else "confirmed"}
        row.provenance = {**row.provenance, "review": review}
        row.payload = {
            **row.payload, "fields": fields.model_dump(mode="json"),
            "missing_fields": missing(fields),
            "corrections": [*row.payload["corrections"], patch],
        }
        return draft_response(row)

    @transactional
    def reject(self, draft_id: UUID):
        row = self._pending(self._business(lock=True).id, draft_id)
        row.status = "rejected"
        return draft_response(row)
