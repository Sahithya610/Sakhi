"""Detached extraction context, bounded provider boundary and review-only orchestration."""
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal
import logging
from types import SimpleNamespace
from typing import Literal, Protocol
from uuid import UUID

import anyio
from pydantic import Field, ValidationError, model_validator
from sqlalchemy import select

from app.core.temporal import zone_for
from app.models import EventDraft, Product, User, Utterance
from app.schemas.common import Contract, Note, Quantity, Stock
from app.schemas.business import StockTotal
from app.services.stock_commands import past_count_language, stock_command
from app.services.reconciliation import stock_snapshot
from app.schemas.events import DraftResponse, DraftUpdate
from app.schemas.extraction import QUERY_INTENTS, ActivityBatch, OperationProposal, ProductMention, SaleActivity
from app.services.business_queries import QueryAnswer, QueryContext, answer_queries
from app.services.guidance import Guidance
from app.services.guidance_intent import guidance_turn
from app.services.auth import AuthService
from app.services.drafts import draft_response
from app.services.extraction import (
    SALES, compatible_unit, normalize_product_name, normalize_unit, original_sale, resolve_product,
    resolve_time, submit_activities,
)
from app.services.financial import SaleCalculation
from app.services.ledger import LedgerError
from app.services.transactions import LedgerService
from app.services.sale_stock import StockReference, StockReview, propose, shortage, stale
from sakhi_genai.genai.activity_provider import ProviderUnsupportedTurn, stated_count
from sakhi_genai.genai.language_registry import canonical_language
from sakhi_genai.genai.confirmation import regional_read_back

TIMEOUT_SECONDS = 15
MAX_BYTES = 65536
logger = logging.getLogger(__name__)
_SAFE_EXTRACTION_FIELDS = frozenset({
    "disposition", "batch", "language", "activities", "intent", "product_name", "unit",
    "quantity", "unit_price", "stated_total", "payment", "paid", "outstanding",
    "date_reference", "apparently_current", "reference", "unresolved", "evidence",
})


def _safe_validation_fields(exc: ValidationError) -> str:
    fields = set()
    try:
        for issue in exc.errors(include_input=False):
            fields.update(part for part in issue.get("loc", ())
                          if isinstance(part, str) and part in _SAFE_EXTRACTION_FIELDS)
    except (TypeError, ValueError):
        pass
    return ",".join(sorted(fields))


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
    answer_intent: str | None = None
    missing_fields: tuple[str, ...] = ()
    unit: str | None = None
    received: Decimal | None = None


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
        logger.warning("sakhi_conversation_extraction stage=initialization category=provider_unavailable http_status=503")
        raise unavailable()
    try:
        with anyio.fail_after(TIMEOUT_SECONDS):
            result = await provider.extract(context)
    except TimeoutError:
        logger.warning("sakhi_conversation_extraction stage=provider_deadline category=timeout http_status=504")
        raise LedgerError(504, "extraction_timeout", "Understanding timed out") from None
    except ProviderRateLimited:
        logger.warning("sakhi_conversation_extraction stage=api_execution category=rate_limited http_status=429")
        raise LedgerError(429, "rate_limited", "Please retry later") from None
    except ProviderUnsupportedTurn:
        logger.warning("sakhi_conversation_extraction stage=provider_fallback category=unsupported_utterance "
                       "pending=%s http_status=422", context.pending is not None)
        raise LedgerError(
            422, "unsupported_utterance",
            "I could not safely understand this request. Please clarify or rephrase it.",
        ) from None
    except ValidationError as exc:
        logger.warning("sakhi_conversation_extraction stage=%s category=invalid_model_output "
                       "validation_fields=%s http_status=502",
                       getattr(exc, "stage", "backend_schema_validation"), _safe_validation_fields(exc))
        raise malformed() from None
    except Exception as exc:
        category = getattr(exc, "category", "provider_error")
        stage = getattr(exc, "stage", "provider")
        if not isinstance(category, str) or len(category) > 48 or not category.replace("_", "").isalnum():
            category = "provider_error"
        if not isinstance(stage, str) or len(stage) > 48 or not stage.replace("_", "").isalnum():
            stage = "provider"
        status = getattr(exc, "status_code", None)
        if not isinstance(status, int) or not 100 <= status <= 599:
            status = 503
        logger.warning("sakhi_conversation_extraction stage=%s category=%s http_status=%d",
                       stage, category, status)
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
    except Exception as exc:
        logger.warning("sakhi_conversation_extraction stage=backend_schema_validation "
                       "category=invalid_model_output validation_fields=%s http_status=502",
                       _safe_validation_fields(exc) if isinstance(exc, ValidationError) else "")
        raise malformed() from None


class StockChoice(Contract):
    product_id: UUID
    quantity: Quantity
    kind: Literal["production", "stock_received"]


class StockIntent(Contract):
    kind: Literal["ambiguous", "more", "count", "historical"]
    product_id: UUID
    product: str
    unit: str
    quantity: Stock | None
    recorded: StockTotal
    version: int


class UnderstandRequest(Contract):
    quick_stock: bool = Field(default=False, strict=True)
    stock_choice: StockChoice | None = None
    previous_queries: list[QueryContext] = Field(default_factory=list, max_length=12)
    pending_draft_id: UUID | None = None
    answer: Note | None = None
    stock: StockReference | None = None
    revision: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode="after")
    def validate_answer(self):
        if self.stock_choice and not self.quick_stock:
            raise ValueError("Stock clarification requires stock review")
        if self.quick_stock and self.pending_draft_id is not None:
            raise ValueError("Stock commands require a standalone message")
        if self.previous_queries and self.pending_draft_id is not None:
            raise ValueError("Query context cannot accompany a draft answer")
        if self.answer is not None or self.revision is not None or self.stock is not None:
            if self.pending_draft_id is None or self.answer is None or self.revision is None:
                raise ValueError("An answer requires a pending draft and its revision")
        return self


class ReviewHelp(Contract):
    draft_id: UUID
    resolved_product_name: str | None = None
    suggested_product_id: UUID | None = None
    suggested_product_name: str | None = None
    suggested_unit: str | None = None
    suggested_date: date | None = None
    questions: list[str]
    action: Literal["edit", "cancel_and_replace", "review_payment"]


class StockResult(Contract):
    event_id: UUID
    product: str
    unit: str
    quantity: Quantity
    recorded: StockTotal
    reversed: bool


class Understanding(Contract):
    stock_intent: StockIntent | None = None
    stock_result: StockResult | None = None
    answers: list[QueryAnswer | Guidance] = Field(default_factory=list)
    query_context: list[QueryContext] = Field(default_factory=list)
    utterance_id: UUID
    status: Literal["review_required", "clarification_required", "operations_proposed", "closed"]
    language: str
    drafts: list[DraftResponse]
    read_backs: dict[UUID, str] = Field(default_factory=dict)
    count_product_id: UUID | None = None
    inventory: dict[UUID, StockReview] = Field(default_factory=dict)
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
    stock: StockReference | None = None


@dataclass(frozen=True)
class GuidanceTurn:
    snapshot: Snapshot
    batch: ActivityBatch


REVIEW_QUESTIONS = {
    "hi": {
        "occurred_at": "लेनदेन किस तारीख को हुआ?", "product_id": "कौन सा उत्पाद और पंजीकृत इकाई सही है?",
        "quantity": "मात्रा कितनी थी?", "amount": "कुल राशि कितनी थी?",
        "payment": "पूरी रकम मिली, पूरी उधार है या कुछ रकम मिली?",
        "received": "आपको वास्तव में कितने रुपये मिले?",
        "conflict": "राशियाँ मेल नहीं खातीं। प्रति इकाई कीमत गलत हो तो रद्द करके फिर से दर्ज करें।",
        "correction": "सुधार के लिए कौन सा पंजीकृत उत्पाद और इकाई चुनें?",
    },
    "kn": {
        "occurred_at": "ವಹಿವಾಟು ಯಾವ ದಿನಾಂಕದಂದು ನಡೆಯಿತು?", "product_id": "ಯಾವ ಉತ್ಪನ್ನ ಮತ್ತು ನೋಂದಾಯಿತ ಘಟಕ ಸರಿಯಾಗಿದೆ?",
        "quantity": "ಪ್ರಮಾಣ ಎಷ್ಟು?", "amount": "ಒಟ್ಟು ಮೊತ್ತ ಎಷ್ಟು?",
        "payment": "ಪೂರ್ಣ ಹಣ ಸಿಕ್ಕಿದೆಯೇ, ಸಂಪೂರ್ಣ ಸಾಲವೇ ಅಥವಾ ಭಾಗಶಃ ಪಾವತಿಯೇ?",
        "received": "ನಿಮಗೆ ನಿಜವಾಗಿ ಎಷ್ಟು ಹಣ ಸಿಕ್ಕಿತು?",
        "conflict": "ಮೊತ್ತಗಳು ಹೊಂದಿಕೆಯಾಗುತ್ತಿಲ್ಲ. ಘಟಕದ ಬೆಲೆ ತಪ್ಪಿದ್ದರೆ ರದ್ದು ಮಾಡಿ ಮತ್ತೆ ನಮೂದಿಸಿ.",
        "correction": "ತಿದ್ದುಪಡಿಗೆ ಯಾವ ನೋಂದಾಯಿತ ಉತ್ಪನ್ನ ಮತ್ತು ಘಟಕವನ್ನು ಆಯ್ಕೆ ಮಾಡಬೇಕು?",
    },
}


def review(snapshot: Snapshot, drafts: list[DraftResponse], batch: ActivityBatch | None,
           zone: str) -> Understanding:
    activities = batch.activities if batch else []
    language = canonical_language(snapshot.context.preferred_language)
    prompts = REVIEW_QUESTIONS.get(language, {})
    read_backs = {}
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
            unresolved.append(prompts.get("correction", "Clarify which registered product this correction refers to"))
        elif (not activity.unit
              or normalize_unit(activity.unit) != normalize_unit(matches[0].unit)):
            unresolved.append(prompts.get("correction", "Clarify the correction unit using the registered product unit"))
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
        questions.extend(prompts[key] for key in draft.missing_fields if key in prompts)
        if isinstance(fact, SaleActivity):
            if "received" in draft.missing_fields and "received" not in prompts:
                questions.append("మీకు నిజంగా ఎంత డబ్బు వచ్చింది?" if language == "te" else "How much did you receive?")
            elif "event_type" in draft.missing_fields:
                questions.append(prompts.get("payment", "Check whether payment was full cash, full credit or partial"))
                if not fact.unresolved:
                    action = "review_payment"
            if (prompts or fact.unit_price is not None) and draft.contradictions:
                questions.append(prompts.get("conflict", "If the unit price is wrong, cancel and replace this draft"))
        if not (questions or draft.missing_fields or draft.contradictions):
            fields = draft.fields
            if prompts and fields.received is None and fields.event_type in {
                "cash_sale", "credit_sale", "expense", "production", "credit_repayment",
                "opening_stock", "gift", "damage",
            }:
                product = next((p for key, p in zip(snapshot.product_ids, snapshot.context.products)
                                if key == fields.product_id), None)
                if fields.product_id is None or product:
                    read_backs[draft.id] = regional_read_back(
                        language, fields.event_type, when=fields.occurred_at, quantity=fields.quantity,
                        item=product.name if product else None, unit=product.unit if product else None,
                        amount=fields.amount, each=fact.unit_price if isinstance(fact, SaleActivity) else None,
                    )
            continue
        item = ReviewHelp(draft_id=draft.id, questions=questions, action=action)
        item.resolved_product_name = next(
            (p.name for key, p in zip(snapshot.product_ids, snapshot.context.products)
             if key == draft.fields.product_id), None)
        edited = {key for patch in draft.corrections for key in patch.model_fields_set}
        if (isinstance(fact, ProductMention)
                and len(snapshot.product_ids) == 1 and "product_id" in draft.missing_fields
                and (not fact.product_name or normalize_product_name(fact.product_name)
                     == normalize_product_name(snapshot.context.products[0].name))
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
    count_product_id = None
    if len(proposals) == 1 and not drafts:
        count = proposals[0]
        if (count.intent == "stock_observation" and count.quantity is not None and not count.unresolved
                and not count.date_reference and not count.reference and count.stated_total is None
                and count.unit_price is None):
            products = [SimpleNamespace(id=key, name=p.name, unit=p.unit, is_active=True)
                        for key, p in zip(snapshot.product_ids, snapshot.context.products)]
            count_product_id = resolve_product(count, products, [])
    return Understanding(utterance_id=snapshot.source_id, status=status, read_backs=read_backs,
                         count_product_id=count_product_id,
                         language=batch.language if batch else snapshot.context.preferred_language,
                         drafts=drafts, original_sales=sales, clarifications=help_items, proposals=proposals)


def invalid_answer():
    return LedgerError(422, "invalid_answer", "Please clarify this answer before continuing")


def answer_update(batch, context, products, prior, original_name=None):
    """Map a single contextual reply to editable fields. Never submit it as a new activity."""
    pending = context.pending
    if len(batch.activities) != 1:
        raise invalid_answer()
    fact = batch.activities[0]
    intent = pending.answer_intent
    if fact.intent not in (intent, "correction") or fact.unresolved:
        raise invalid_answer()
    if getattr(fact, "unit_price", None) is not None:
        raise invalid_answer()
    changes = {}
    if fact.date_reference:
        when = resolve_time(fact.date_reference, context.reference_time, context.timezone)
        if when is None:
            raise invalid_answer()
        changes["occurred_at"] = when
    if isinstance(fact, SaleActivity):
        if ("received" in pending.missing_fields and fact.paid is None and fact.stated_total is not None
                and prior.amount is not None):
            raise invalid_answer()
        if fact.paid is not None or fact.payment == "partial" or fact.outstanding is not None:
            if intent != "sale":
                raise invalid_answer()
            total = fact.stated_total if fact.stated_total is not None else prior.amount
            if fact.outstanding is not None:
                if fact.paid is None:
                    raise invalid_answer()
                if total is None:
                    total = changes["amount"] = fact.paid + fact.outstanding
                if fact.paid + fact.outstanding != total:
                    raise invalid_answer()
            if ((fact.payment == "cash" and fact.paid != total)
                    or (fact.payment == "credit" and fact.paid != 0)):
                raise invalid_answer()
            if fact.paid is None and prior.received is not None:
                raise invalid_answer()
            changes["received"] = fact.paid
        elif fact.payment in SALES:
            changes["event_type"] = SALES[fact.payment]
    if getattr(fact, "stated_total", None) is not None:
        if intent not in ("sale", "expense", "credit_repayment"):
            raise invalid_answer()
        changes["amount"] = fact.stated_total
    if isinstance(fact, ProductMention) and (fact.product_name or fact.unit or fact.quantity is not None):
        if intent in ("expense", "credit_repayment"):
            raise invalid_answer()
        if fact.quantity is not None:
            changes["quantity"] = fact.quantity
        if fact.product_name or fact.unit:
            mention = fact
            if not fact.product_name and not prior.product_id and original_name and fact.unit:
                mention = fact.model_copy(update={"product_name": original_name})
            if fact.product_name and not fact.unit and pending.unit and not prior.product_id:
                mention = fact.model_copy(update={"unit": pending.unit})
            product_id = resolve_product(mention, products, [])
            if not product_id and mention is not fact and fact.product_name:
                product_id = resolve_product(fact, products, [])
            if product_id:
                changes["product_id"] = product_id
            elif (fact.product_name and not fact.unit and not prior.product_id
                  and prior.quantity is None and fact.quantity is None):
                # An explicit name can resolve the product alone. The founder
                # must still supply a fresh quantity in the registered unit.
                matches = [p for p in products if p.is_active and
                           normalize_product_name(p.name) == normalize_product_name(fact.product_name)]
                if len(matches) != 1:
                    raise invalid_answer()
                changes["product_id"] = matches[0].id
            elif not fact.product_name and prior.product_id:
                product = next((p for p in products if p.id == prior.product_id), None)
                if not product or not compatible_unit(product, product.name, fact.unit):
                    raise invalid_answer()
            else:
                raise invalid_answer()
    changes = {k: v for k, v in changes.items() if k == "received" or getattr(prior, k) != v}
    if not changes:
        raise invalid_answer()
    try:
        return DraftUpdate.model_validate(changes)
    except ValidationError:
        raise invalid_answer() from None


def count_answer(batch, context, product, check):
    if len(batch.activities) != 1:
        raise invalid_answer()
    fact = batch.activities[0]
    allowed = {"stock_observation"} if check.version else {"stock_observation", "opening_inventory"}
    if (fact.intent not in allowed or fact.unresolved or not fact.quantity
            or fact.date_reference or fact.apparently_current
            or any(getattr(fact, key, None) is not None for key in ("unit_price", "stated_total", "reference"))
            or not stated_count(context.original_text, fact.quantity, context.preferred_language)):
        raise invalid_answer()
    if fact.product_name:
        mention = fact.model_copy(update={"unit": fact.unit or product.unit})
        if resolve_product(mention, [product], []) != product.id:
            raise invalid_answer()
    elif fact.unit and not compatible_unit(product, product.name, fact.unit):
        raise invalid_answer()
    return fact.quantity


class ConversationService(LedgerService):
    def snapshot(self, source_id, pending_id, zone, *, lock=False, answering=False, stock=None) -> Snapshot:
        business = self._business(lock=lock)
        source = self._owned(Utterance, business.id, source_id, lock=lock)
        query = select(Product).filter_by(business_id=business.id, is_active=True).order_by(Product.id)
        products = self.db.scalars(query.with_for_update() if lock else query).all()
        pending, revision = None, 0
        if pending_id is not None:
            row = self._pending(business.id, pending_id)
            draft = draft_response(row)
            fields = draft.fields
            name = next((p.name for p in products if p.id == fields.product_id), None)
            pending = PendingInfo(fields.event_type, fields.quantity, fields.amount, fields.occurred_at, name)
            revision = len(row.payload["corrections"])
            if answering:
                origin = row.provenance.get("adapter", {})
                activity = origin.get("activity", {})
                if (row.utterance_id != source_id or not activity or activity.get("unresolved")
                        or row.provenance.get("pending_reconciliation")):
                    raise invalid_answer()
                unit = next((p.unit for p in products if p.id == fields.product_id), None)
                pending = replace(pending, answer_intent=activity["intent"], unit=unit or activity.get("unit"),
                                  missing_fields=tuple(draft.missing_fields), received=fields.received)
                if stock is not None:
                    product = next((p for p in products if p.id == fields.product_id), None)
                    check = shortage(self._events(business.id), draft, product, row.provenance.get("sale_stock"))
                    if not check or (check.version, check.review_id) != (stock.version, stock.review_id):
                        raise stale()
                    pending = replace(pending, answer_intent="stock_observation", missing_fields=("quantity",))
        context = ExtractionContext(source.original_text, source.language or "en-IN", source.created_at,
                                    zone, tuple(ProductInfo(p.name, p.unit) for p in products), pending)
        return Snapshot(business.id, source.id, tuple(p.id for p in products), pending_id, revision, context, stock)

    def _reauthorize(self, auth, token):
        session = auth._session(token, lock=True)
        user = self.db.get(User, self.owner_id, with_for_update=True)
        if session.user_id != self.owner_id or not auth.eligible(user) or session.expires_at <= datetime.now(UTC):
            raise LedgerError(401, "unauthorized", "Authentication required")

        return session

    def capture(self, source_id, pending_id, zone, revision=None, stock=None, *, quick_auth=None,
                stock_choice=None, previous_queries=()) -> Snapshot | GuidanceTurn | Understanding:
        with self.db.begin():
            if quick_auth:
                self._reauthorize(*quick_auth)
            snapshot = self.snapshot(source_id, pending_id, zone, lock=True, answering=revision is not None, stock=stock)
            if revision is not None:
                if snapshot.revision != revision:
                    raise LedgerError(409, "context_changed", "Review the changed context and retry")
                return snapshot
            result = self._existing(snapshot, zone)
            if stock_choice and (not quick_auth or snapshot.product_ids != (stock_choice.product_id,)):
                raise LedgerError(409, "context_changed", "Review the active product")
            if not isinstance(result, Snapshot) or pending_id is not None:
                return result
            # Understand enables quick stock for every new message, including guidance buttons.
            # Preserve explicit stock answers and route read-only turns before stock recognition.
            if stock_choice is None:
                batch = guidance_turn(snapshot.context, previous_queries)
                if batch is not None:
                    return GuidanceTurn(snapshot, batch)
            if quick_auth and len(snapshot.product_ids) == 1:
                if stock_choice:
                    ctx = snapshot.context
                    command = stock_command(ctx.original_text, ctx.preferred_language, ctx.products[0])
                    if command and (command.kind not in ("opening_stock", "more", stock_choice.kind)
                                    or command.quantity not in (None, stock_choice.quantity)):
                        raise LedgerError(409, "context_changed", "Review the original stock statement")
                    return self._movement(snapshot, zone, stock_choice.kind, stock_choice.quantity)
                return self._stock_turn(snapshot, zone)
            return result

    def _inventory(self, snapshot):
        return stock_snapshot(self._events(snapshot.business_id, confirmed_only=True),
                              snapshot.product_ids[0], None)

    def _stock_prompt(self, snapshot, kind, quantity, inventory, result=None):
        product, = snapshot.context.products
        recorded, version = inventory
        if result is None:
            result = review(snapshot, [], None, snapshot.context.timezone)
        result.status = "clarification_required" if kind != "count" else "operations_proposed"
        result.stock_intent = StockIntent(kind=kind, product_id=snapshot.product_ids[0],
                                          product=product.name, unit=product.unit, quantity=quantity,
                                          recorded=recorded, version=version)
        if kind == "count":
            result.count_product_id = snapshot.product_ids[0]
        return result

    def _movement(self, snapshot, zone, kind, quantity, today=False):
        ctx = snapshot.context
        product, = ctx.products
        fact = dict(intent="opening_inventory" if kind == "opening_stock" else kind,
                    product_name=product.name, unit=product.unit, quantity=quantity)
        if today:
            fact["date_reference"] = ctx.reference_time.astimezone(zone_for(zone)).date().isoformat()
        batch = ActivityBatch(language=ctx.preferred_language, activities=[fact])
        draft, = self._submit_extraction(snapshot.source_id, batch, zone)
        row = self._pending(snapshot.business_id, draft.id)
        row.provenance = {**row.provenance, "stock_command": True}
        return self._existing(snapshot, zone)

    def _stock_turn(self, snapshot, zone):
        ctx = snapshot.context
        product, = ctx.products
        command = stock_command(ctx.original_text, ctx.preferred_language, product)
        if not command:
            return snapshot
        if command.kind == "query":
            proposal = OperationProposal(intent="inventory_query", product_name=product.name, unit=product.unit)
            batch = ActivityBatch(language=ctx.preferred_language, activities=[proposal])
            result = review(snapshot, [], batch, zone)
            result.answers, result.query_context = answer_queries(self, ctx, result.proposals)
            return result
        inventory = self._inventory(snapshot)
        kind = command.kind
        if kind in ("count", "opening_stock") and (datetime.now(UTC) - ctx.reference_time).total_seconds() > 300:
            kind = "historical"
        if kind == "opening_stock" and inventory[1]:
            kind = "ambiguous"
        if kind in ("count", "historical", "ambiguous", "more"):
            return self._stock_prompt(snapshot, kind, command.quantity, inventory)
        return self._movement(snapshot, zone, kind, command.quantity, command.today)

    def _existing(self, snapshot, zone):
        source_id = snapshot.source_id
        rows = self.db.scalars(select(EventDraft).filter_by(
            business_id=snapshot.business_id, utterance_id=source_id)).all()
        if not rows:
            return snapshot
        rows.sort(key=lambda row: row.provenance.get("batch_position", -1))
        metadata = rows[0].provenance
        batch = (ActivityBatch.model_validate(metadata["activity_batch"])
                 if "activity_batch" in metadata else None)
        result = review(snapshot, [draft_response(row) for row in rows], batch,
                        metadata.get("extraction_timezone", zone))
        history = None
        openings = [draft for draft in result.drafts if draft.status == "pending"
                    and draft.fields.event_type == "opening_stock"]
        if openings and len(snapshot.product_ids) == 1:
            inventory = self._inventory(snapshot)
            if inventory[1] and len(rows) == 1 and not result.proposals:
                fields = openings[0].fields
                historical = (past_count_language(snapshot.context.original_text)
                              or (fields.occurred_at and fields.occurred_at != datetime.now(zone_for(zone)).date())
                              or (datetime.now(UTC) - snapshot.context.reference_time).total_seconds() > 300)
                quantity = fields.quantity if fields.product_id == snapshot.product_ids[0] else None
                return self._stock_prompt(snapshot, "historical" if historical else "ambiguous",
                                          quantity, inventory, result)
            if inventory[1]:
                # Keep sibling sales and their review context intact in mixed batches.
                for draft in openings:
                    result.read_backs.pop(draft.id, None)
                    result.clarifications = [help for help in result.clarifications if help.draft_id != draft.id]
                    result.clarifications.append(ReviewHelp(draft_id=draft.id, action="cancel_and_replace",
                        questions=["Stock is already recorded. Describe the stock separately."]))
                result.status = "clarification_required"
        if (rows[0].status == "confirmed" and (metadata.get("source") == "stock_entry" or metadata.get("stock_command"))
                and result.drafts[0].fields.event_type in ("opening_stock", "production", "stock_received")):
            history = self._events(snapshot.business_id)
            event = next(e for e in history if e.draft_id == rows[0].id)
            product = self._owned(Product, snapshot.business_id, event.product_id)
            result.stock_result = StockResult(
                event_id=event.id, quantity=event.quantity, product=product.name, unit=product.unit,
                recorded=stock_snapshot(history, product.id, None)[0],
                reversed=any(e.reverses_id == event.id for e in history))
        for row, draft in zip(rows, result.drafts):
            if (draft.status != "pending" or draft.fields.event_type not in SALES.values()
                    or row.provenance.get("pending_reconciliation")
                    or any(item.draft_id == draft.id for item in result.clarifications)):
                continue
            if history is None:
                history = self._events(snapshot.business_id)
            product = self._owned(Product, snapshot.business_id, draft.fields.product_id)
            check = shortage(history, draft, product if product.is_active else None,
                             row.provenance.get("sale_stock"))
            if check:
                result.inventory[draft.id] = check
                result.read_backs.pop(draft.id, None)
        if any(p.intent in QUERY_INTENTS for p in result.proposals):
            context = replace(snapshot.context, timezone=metadata.get("extraction_timezone", zone))
            result.answers, _ = answer_queries(self, context, result.proposals)
        return result

    def _review_stock_batch(self, snapshot, batch):
        """Resolve a provider's opening/count suggestion under the same lock as draft creation."""
        ctx = snapshot.context
        zone = ctx.timezone
        existing = self._existing(snapshot, zone)
        if isinstance(existing, Understanding):
            return existing
        inventory = self._inventory(snapshot)
        fact, = batch.activities
        product, = ctx.products
        when = resolve_time(fact.date_reference, ctx.reference_time, zone)
        past_count = past_count_language(ctx.original_text)
        # A dated opening balance can legitimately precede today. Keep its
        # original date, never turn it into a physical count taken now.
        if fact.intent == "opening_inventory" and not inventory[1] and not past_count:
            self._submit_extraction(snapshot.source_id, batch, zone)
            return self._existing(snapshot, zone)
        if (past_count or (fact.date_reference and when != datetime.now(zone_for(zone)).date())
                or (datetime.now(UTC) - ctx.reference_time).total_seconds() > 300):
            return self._stock_prompt(snapshot, "historical", fact.quantity, inventory)
        model = SimpleNamespace(id=snapshot.product_ids[0], name=product.name, unit=product.unit, is_active=True)
        linked = (resolve_product(fact, [model], []) if fact.product_name else
                  not fact.unit or normalize_unit(fact.unit) == normalize_unit(product.unit))
        if (not linked or fact.unresolved or getattr(fact, "reference", None)
                or getattr(fact, "unit_price", None) is not None or getattr(fact, "stated_total", None) is not None):
            return self._stock_prompt(snapshot, "ambiguous", None, inventory)
        if fact.intent == "opening_inventory":
            return self._stock_prompt(snapshot, "ambiguous", fact.quantity, inventory)
        return self._stock_prompt(snapshot, "count", fact.quantity, inventory, review(snapshot, [], batch, zone))

    def persist(self, snapshot: Snapshot, batch: ActivityBatch, auth: AuthService, token: str,
                answer_context=None, previous_queries=()):
        zone = snapshot.context.timezone

        def reauthorize():
            # Same transaction as submit_extraction. Match account deletion lock order.
            session = self._reauthorize(auth, token)
            if self.snapshot(snapshot.source_id, snapshot.pending_id, zone, lock=True,
                             answering=answer_context is not None, stock=snapshot.stock) != snapshot:
                raise LedgerError(409, "context_changed", "Review the changed context and retry")
            if session.expires_at <= datetime.now(UTC):
                raise LedgerError(401, "unauthorized", "Authentication required")

        try:
            if answer_context is not None:
                with self.db.begin():
                    reauthorize()
                    business = self._business(lock=True)
                    row = self._pending(business.id, snapshot.pending_id)
                    products = self.db.scalars(select(Product).filter_by(
                        business_id=business.id, is_active=True)).all()
                    if snapshot.stock is not None:
                        draft = draft_response(row)
                        product = next(p for p in products if p.id == draft.fields.product_id)
                        check = shortage(self._events(business.id), draft, product, row.provenance.get("sale_stock"))
                        count = count_answer(batch, answer_context, product, check)
                        propose(row, draft, check, count)
                        return self._existing(snapshot, zone)
                    original = row.provenance["adapter"]["activity"]
                    update = answer_update(batch, answer_context, products, draft_response(row).fields,
                                           original.get("product_name"))
                    self._apply_correction(business, row, update, estimated=True)
                    return self._existing(snapshot, zone)
            if (all(isinstance(a, OperationProposal) for a in batch.activities)
                    and any(a.intent in QUERY_INTENTS for a in batch.activities)):
                with self.db.begin():
                    reauthorize()
                    response = review(snapshot, [], batch, zone)
                    response.answers, response.query_context = answer_queries(
                        self, snapshot.context, response.proposals, previous_queries)
                    return response
            if (len(snapshot.product_ids) == 1 and len(batch.activities) == 1 and
                    batch.activities[0].intent in ("opening_inventory", "stock_observation")):
                with self.db.begin():
                    reauthorize()
                    return self._review_stock_batch(snapshot, batch)
            result = submit_activities(self, snapshot.source_id, batch, timezone_name=zone,
                                       reauthorize=reauthorize)
        except LedgerError as exc:
            code = exc.code if isinstance(exc.code, str) and exc.code.replace("_", "").isalnum() else "ledger_error"
            status = exc.status if isinstance(exc.status, int) and 100 <= exc.status <= 599 else 500
            logger.warning("sakhi_conversation_persist stage=persistence category=%s http_status=%d",
                           code, status)
            raise
        except ValidationError as exc:
            logger.warning("sakhi_conversation_persist stage=persistence_validation "
                           "category=invalid_backend_payload validation_fields=%s http_status=502",
                           _safe_validation_fields(exc))
            raise malformed() from None
        if (any(d.fields.event_type in SALES.values() or d.fields.event_type == "opening_stock" for d in result.drafts)
                or any(p.intent in QUERY_INTENTS for p in result.proposals)):
            with self.db.begin():
                if any(p.intent in QUERY_INTENTS for p in result.proposals):
                    reauthorize()
                return self._existing(snapshot, zone)
        return review(snapshot, result.drafts, batch, zone)
