"""Detached extraction context, bounded provider boundary and review-only orchestration."""
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

import anyio
from pydantic import ValidationError
from sqlalchemy import select

from app.core.temporal import zone_for
from app.models import EventDraft, Product, User, Utterance
from app.schemas.common import Contract
from app.schemas.events import DraftResponse
from app.schemas.extraction import ActivityBatch, OperationProposal, ProductMention, SaleActivity
from app.services.auth import AuthService
from app.services.drafts import draft_response
from app.services.extraction import (
    normalize_product_name, normalize_unit, original_sale, submit_activities,
)
from app.services.financial import SaleCalculation
from app.services.ledger import LedgerError
from app.services.transactions import LedgerService
from sakhi_genai.genai.activity_provider import ProviderUnsupportedTurn

TIMEOUT_SECONDS = 15
MAX_BYTES = 65536


@dataclass(frozen=True)
class ProductInfo:
    name: str
    unit: str


@dataclass(frozen=True)
class PendingInfo:
    event_type: str | None
    quantity: Decimal | None
    amount: Decimal | None
    occurred_at: date | datetime | None
    product: str | None


@dataclass(frozen=True)
class ExtractionContext:
    original_text: str
    preferred_language: str
    reference_time: datetime
    timezone: str
    products: tuple[ProductInfo, ...]
    pending: PendingInfo | None


class ExtractionProvider(Protocol):
    async def extract(self, context: ExtractionContext) -> ActivityBatch:
        """Use activity.unresolved for clarification questions."""
        ...


class ProviderRateLimited(Exception):
    pass


def unavailable():
    return LedgerError(503, "extraction_unavailable", "Understanding is unavailable")


def malformed():
    return LedgerError(502, "invalid_extraction", "Unable to interpret extraction result")


async def extract(provider: ExtractionProvider | None, context: ExtractionContext) -> ActivityBatch:
    if provider is None:
        raise unavailable()
    try:
        with anyio.fail_after(TIMEOUT_SECONDS):
            result = await provider.extract(context)
    except TimeoutError:
        raise LedgerError(504, "extraction_timeout", "Understanding timed out") from None
    except ProviderRateLimited:
        raise LedgerError(429, "rate_limited", "Please retry later") from None
    except ProviderUnsupportedTurn:
        raise LedgerError(
            422, "unsupported_utterance",
            "I could not safely understand this request. Please clarify or rephrase it.",
        ) from None
    except ValidationError:
        raise malformed() from None
    except Exception:
        raise unavailable() from None
    try:
        if not isinstance(result, ActivityBatch):
            raise ValueError
        batch = ActivityBatch.model_validate(result.model_dump(exclude_unset=True, warnings="error"))
        data = batch.model_dump_json(exclude_unset=True).encode()
        if len(data) > MAX_BYTES or b"\\u0000" in data:
            raise ValueError
        # Use the same Decimal scale and supplied-field set as the JSONB retry path.
        return ActivityBatch.model_validate_json(data)
    except Exception:
        raise malformed() from None


class UnderstandRequest(Contract):
    pending_draft_id: UUID | None = None


class ReviewHelp(Contract):
    draft_id: UUID
    suggested_product_id: UUID | None = None
    suggested_product_name: str | None = None
    suggested_unit: str | None = None
    suggested_date: date | None = None
    questions: list[str]
    action: Literal["edit", "cancel_and_replace", "review_payment"]


class Understanding(Contract):
    utterance_id: UUID
    status: Literal["review_required", "clarification_required", "operations_proposed", "closed"]
    language: str
    drafts: list[DraftResponse]
    original_sales: dict[UUID, SaleCalculation]
    clarifications: list[ReviewHelp]
    proposals: list[OperationProposal]


@dataclass(frozen=True)
class Snapshot:
    business_id: UUID
    source_id: UUID
    product_ids: tuple[UUID, ...]
    pending_id: UUID | None
    revision: int
    context: ExtractionContext


def review(snapshot: Snapshot, drafts: list[DraftResponse], batch: ActivityBatch | None,
           zone: str) -> Understanding:
    activities = batch.activities if batch else []
    proposals = []
    for activity in activities:
        if not isinstance(activity, OperationProposal):
            continue
        if activity.intent != "correction" or not (activity.product_name or activity.unit):
            proposals.append(activity)
            continue
        product_key = normalize_product_name(activity.product_name or "")
        matches = [p for p in snapshot.context.products
                   if normalize_product_name(p.name) == product_key and product_key]
        unresolved = list(activity.unresolved)
        if len(matches) != 1:
            unresolved.append("Clarify which registered product this correction refers to")
        elif (not activity.unit
              or normalize_unit(activity.unit) != normalize_unit(matches[0].unit)):
            unresolved.append("Clarify the correction unit using the registered product unit")
        proposals.append(activity.model_copy(update={"unresolved": unresolved})
                         if unresolved != activity.unresolved else activity)
    facts = [a for a in activities if not isinstance(a, OperationProposal)]
    help_items = []
    sales = {}
    for index, draft in enumerate(drafts):
        fact = facts[index] if index < len(facts) else None
        if isinstance(fact, SaleActivity):
            sales[draft.id] = original_sale(fact)
        if draft.status != "pending":
            continue
        questions = list(fact.unresolved) if fact else []
        action = "cancel_and_replace" if questions else "edit"
        if isinstance(fact, SaleActivity):
            if sales[draft.id].unsupported_partial:
                questions.append("Partial settlement is unsupported. Cancel and replace only if incorrect")
                action = "cancel_and_replace"
            elif "event_type" in draft.missing_fields:
                questions.append("Check whether payment was full cash, full credit or partial")
                if not fact.unresolved:
                    action = "review_payment"
            if fact.unit_price is not None and draft.contradictions:
                questions.append("If the unit price is wrong, cancel and replace this draft")
        if not (questions or draft.missing_fields or draft.contradictions):
            continue
        item = ReviewHelp(draft_id=draft.id, questions=questions, action=action)
        edited = {key for patch in draft.corrections for key in patch.model_fields_set}
        if (isinstance(fact, ProductMention) and not fact.product_name
                and len(snapshot.product_ids) == 1 and "product_id" in draft.missing_fields
                and "product_id" not in edited):
            product = snapshot.context.products[0]
            item.suggested_product_id = snapshot.product_ids[0]
            item.suggested_product_name = product.name
            item.suggested_unit = product.unit
        if (fact and fact.apparently_current and not fact.unresolved
                and "date_reference" not in fact.model_fields_set
                and "occurred_at" in draft.missing_fields and "occurred_at" not in edited):
            item.suggested_date = snapshot.context.reference_time.astimezone(zone_for(zone)).date()
        help_items.append(item)
    if help_items or any(p.unresolved for p in proposals):
        status = "clarification_required"
    elif any(d.status == "pending" for d in drafts):
        status = "review_required"
    else:
        status = "operations_proposed" if proposals else "closed"
    return Understanding(utterance_id=snapshot.source_id, status=status,
                         language=batch.language if batch else snapshot.context.preferred_language,
                         drafts=drafts, original_sales=sales, clarifications=help_items, proposals=proposals)


class ConversationService(LedgerService):
    def snapshot(self, source_id, pending_id, zone, *, lock=False) -> Snapshot:
        business = self._business(lock=lock)
        source = self._owned(Utterance, business.id, source_id, lock=lock)
        query = select(Product).filter_by(business_id=business.id, is_active=True).order_by(Product.id)
        products = self.db.scalars(query.with_for_update() if lock else query).all()
        pending, revision = None, 0
        if pending_id is not None:
            row = self._pending(business.id, pending_id)
            fields = draft_response(row).fields
            name = next((p.name for p in products if p.id == fields.product_id), None)
            pending = PendingInfo(fields.event_type, fields.quantity, fields.amount, fields.occurred_at, name)
            revision = len(row.payload["corrections"])
        context = ExtractionContext(source.original_text, source.language or "en-IN", source.created_at,
                                    zone, tuple(ProductInfo(p.name, p.unit) for p in products), pending)
        return Snapshot(business.id, source.id, tuple(p.id for p in products), pending_id, revision, context)

    def capture(self, source_id, pending_id, zone) -> Snapshot | Understanding:
        with self.db.begin():
            snapshot = self.snapshot(source_id, pending_id, zone, lock=True)
            rows = self.db.scalars(select(EventDraft).filter_by(
                business_id=snapshot.business_id, utterance_id=source_id)).all()
            if not rows:
                return snapshot
            rows.sort(key=lambda row: row.provenance.get("batch_position", -1))
            metadata = rows[0].provenance
            batch = (ActivityBatch.model_validate(metadata["activity_batch"])
                     if "activity_batch" in metadata else None)
            return review(snapshot, [draft_response(row) for row in rows], batch,
                          metadata.get("extraction_timezone", zone))

    def persist(self, snapshot: Snapshot, batch: ActivityBatch, auth: AuthService, token: str):
        zone = snapshot.context.timezone

        def reauthorize():
            # Same transaction as submit_extraction. Match account deletion lock order.
            session = auth._session(token, lock=True)
            user = self.db.get(User, self.owner_id, with_for_update=True)
            if session.user_id != self.owner_id or not user or not user.phone_verified_at:
                raise LedgerError(401, "unauthorized", "Authentication required")
            if self.snapshot(snapshot.source_id, snapshot.pending_id, zone, lock=True) != snapshot:
                raise LedgerError(409, "context_changed", "Review the changed context and retry")
            if session.expires_at <= datetime.now(UTC):
                raise LedgerError(401, "unauthorized", "Authentication required")

        try:
            result = submit_activities(self, snapshot.source_id, batch, timezone_name=zone,
                                       reauthorize=reauthorize)
        except ValidationError:
            raise malformed() from None
        return review(snapshot, result.drafts, batch, zone)
