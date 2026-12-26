"""Internal, non-persisting extraction interface for trusted backend callers.

This module deliberately depends only on the existing extractor and pure
validation/clarification logic. It has no backend client, tool registry,
conversation store, database, or speech provider dependency.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic import ValidationError

from sakhi_genai.genai.clarification import clarify
from sakhi_genai.genai.ledger_extraction import (
    LedgerEventExtraction,
    LedgerEventType,
    LedgerExtractionEnvelope,
    OrderOperation,
    PaymentStatus,
)
from sakhi_genai.genai.language_registry import canonical_language
from sakhi_genai.genai.llm_client import LLMClientError
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent, Language
from sakhi_genai.genai.validators import ValidationResult, ValidationStatus, validate_extraction


class ProductReference(BaseModel):
    """Trusted catalogue reference; IDs are never supplied by the model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reference_id: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=200)
    aliases: tuple[str, ...] = ()
    unit_name: str | None = Field(default=None, max_length=80)


class TrustedOrderReference(BaseModel):
    """Backend-selected order candidate; its identifier never goes to Gemini."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reference_id: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=160)
    aliases: tuple[str, ...] = ()
    status: Literal["pending", "accepted", "fulfilled", "cancelled"]


class PendingDraftContext(BaseModel):
    """Limited backend-owned pending draft snapshot for future context use."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    draft_id: str = Field(min_length=1, max_length=128)
    state: Literal["draft", "awaiting_clarification", "awaiting_confirmation"]
    events: tuple[ExtractionResult, ...] = ()


class ExtractionContext(BaseModel):
    """Trusted values supplied by an authenticated backend dependency.

    Constructing this model does not authenticate the caller. Founder/business
    identifiers and product references are not forwarded to Gemini.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    founder_id: str = Field(min_length=1, max_length=128)
    business_id: str | None = Field(default=None, min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    source_utterance_id: str | None = Field(default=None, min_length=1, max_length=128)
    reference_timestamp: datetime | None = None
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    preferred_language: str | None = None
    available_products: tuple[ProductReference, ...] = ()
    available_orders: tuple[TrustedOrderReference, ...] = ()
    pending_draft: PendingDraftContext | None = None

    @field_validator("preferred_language")
    @classmethod
    def validate_preferred_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if value == "unknown":
            return value
        normalized = canonical_language(value)
        if normalized is None:
            raise ValueError("preferred_language must be a supported language code")
        return normalized

    @model_validator(mode="after")
    def validate_reference_timestamp(self):
        if (self.reference_timestamp is not None
                and (self.reference_timestamp.tzinfo is None
                     or self.reference_timestamp.utcoffset() is None)):
            raise ValueError("reference_timestamp must include a timezone")
        return self


class FinancialFactsV1(BaseModel):
    """Decimal-compatible wire values; no derived values are calculated here."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    quantity: Decimal | None = Field(default=None, ge=0)
    unit_price: Decimal | None = Field(default=None, ge=0)
    unit_selling_price: Decimal | None = Field(default=None, ge=0)
    total_amount: Decimal | None = Field(default=None, ge=0)
    stated_price: Decimal | None = Field(default=None, ge=0)
    amount: Decimal | None = Field(default=None, ge=0)
    paid_amount: Decimal | None = Field(default=None, ge=0)
    remaining_amount: Decimal | None = Field(default=None, ge=0)
    suggested_advance_amount: Decimal | None = Field(default=None, ge=0)
    target_quantity: Decimal | None = Field(default=None, ge=0)
    available_quantity: Decimal | None = Field(default=None, ge=0)

    @classmethod
    def from_extraction(cls, extraction: ExtractionResult) -> "FinancialFactsV1":
        values = {}
        for field_name in cls.model_fields:
            value = getattr(extraction, field_name, None)
            values[field_name] = Decimal(str(value)) if value is not None else None
        return cls.model_validate(values)

    @classmethod
    def from_ledger_event(cls, event: LedgerEventExtraction) -> "FinancialFactsV1":
        values = {
            "quantity": event.quantity,
            "unit_price": event.unit_price,
            "unit_selling_price": event.unit_selling_price,
            "total_amount": event.total_amount,
            "stated_price": event.stated_price,
            "amount": event.amount,
            "paid_amount": event.paid_amount,
            "remaining_amount": event.remaining_amount,
            "suggested_advance_amount": event.suggested_advance_amount,
        }
        return cls.model_validate({
            key: Decimal(value) if value is not None else None for key, value in values.items()
        })


class ExtractedEventV1(BaseModel):
    """One event plus its own evidence and deterministic validation result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    position: int = Field(ge=0)
    # Populated only by the Phase 12C.1 compatibility fallback. New extraction
    # responses use the exact ledger fields below and do not round-trip through
    # float-based ExtractionResult.
    extraction: ExtractionResult | None = None
    event_type: LedgerEventType | None = None
    product_mention: str | None = None
    resolved_product_reference_id: str | None = None
    quantity: Decimal | None = Field(default=None, ge=0)
    unit: str | None = None
    payment_status: PaymentStatus | None = None
    order_operation: OrderOperation | None = None
    order_reference_mention: str | None = None
    resolved_order_reference_id: str | None = None
    deadline_wording: str | None = None
    backend_mapping_status: Literal[
        "ledger_event_type_known", "adapter_required", "reconciliation_required", "unsupported"
    ] = "adapter_required"
    source_evidence: str | None = None
    field_evidence: dict[str, str] = Field(default_factory=dict)
    unverifiable_evidence: tuple[str, ...] = ()
    financial_facts: FinancialFactsV1 = Field(default_factory=FinancialFactsV1)
    validation: ValidationResult
    missing_fields: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    contradictions: tuple[str, ...] = ()
    clarification_question: str | None = None
    correction_target: str | None = None
    correction_value: str | None = None
    relative_date_wording: str | None = None
    unsupported_operation: bool = False

    @model_validator(mode="after")
    def keep_decimal_facts_aligned(self):
        if self.extraction is not None:
            expected = FinancialFactsV1.from_extraction(self.extraction)
            empty = FinancialFactsV1()
            if self.financial_facts == empty:
                object.__setattr__(self, "financial_facts", expected)
            elif self.financial_facts != expected:
                raise ValueError("financial_facts must preserve extraction values without calculation")
            if self.quantity is None and self.extraction.quantity is not None:
                object.__setattr__(self, "quantity", Decimal(str(self.extraction.quantity)))
        if self.quantity != self.financial_facts.quantity:
            raise ValueError("event quantity and financial_facts.quantity must match")
        return self


RoutingCategory = Literal[
    "business_event", "read_query", "correction", "cancellation",
    "unsupported", "ambiguous", "multiple_events",
]


_REQUIRED_BY_EVENT: dict[LedgerEventType, tuple[str, ...]] = {
    LedgerEventType.OPENING_STOCK: ("product_mention", "quantity"),
    LedgerEventType.PRODUCTION: ("product_mention", "quantity"),
    LedgerEventType.SALE: ("product_mention", "quantity", "sale_price", "payment_status"),
    LedgerEventType.CASH_SALE: ("product_mention", "quantity", "sale_price"),
    LedgerEventType.CREDIT_SALE: ("product_mention", "quantity", "sale_price"),
    LedgerEventType.PARTIAL_SALE: ("product_mention", "quantity", "sale_price", "paid_amount"),
    LedgerEventType.EXPENSE: ("amount",),
    LedgerEventType.CREDIT_REPAYMENT: ("amount",),
    LedgerEventType.GIFT: ("product_mention", "quantity"),
    LedgerEventType.DAMAGE: ("product_mention", "quantity"),
    LedgerEventType.PHYSICAL_STOCK_OBSERVATION: ("product_mention", "quantity"),
    LedgerEventType.CORRECTION: ("correction_target", "correction_value"),
    LedgerEventType.ORDER_FEASIBILITY: (),
    LedgerEventType.ORDER_ACCEPTANCE_REQUEST: ("order_reference",),
    LedgerEventType.ADVANCE: ("order_reference", "amount"),
}

_EVENT_LABELS_EN = {
    LedgerEventType.OPENING_STOCK: "opening stock",
    LedgerEventType.PRODUCTION: "production",
    LedgerEventType.CASH_SALE: "cash sale",
    LedgerEventType.CREDIT_SALE: "credit sale",
    LedgerEventType.SALE: "sale",
    LedgerEventType.PARTIAL_SALE: "partially paid sale",
    LedgerEventType.EXPENSE: "expense",
    LedgerEventType.CREDIT_REPAYMENT: "credit repayment",
    LedgerEventType.GIFT: "gift",
    LedgerEventType.DAMAGE: "damage",
    LedgerEventType.PHYSICAL_STOCK_OBSERVATION: "physical stock count",
    LedgerEventType.ORDER_FEASIBILITY: "order request",
    LedgerEventType.CORRECTION: "correction",
    LedgerEventType.ORDER_ACCEPTANCE_REQUEST: "order acceptance",
    LedgerEventType.ADVANCE: "advance receipt",
}

_EVENT_LABELS_TE = {
    LedgerEventType.OPENING_STOCK: "\u0c2a\u0c4d\u0c30\u0c3e\u0c30\u0c02\u0c2d \u0c28\u0c3f\u0c32\u0c4d\u0c35",
    LedgerEventType.PRODUCTION: "\u0c09\u0c24\u0c4d\u0c2a\u0c3e\u0c26\u0c28",
    LedgerEventType.CASH_SALE: "\u0c28\u0c17\u0c26\u0c41 \u0c05\u0c2e\u0c4d\u0c2e\u0c15\u0c02",
    LedgerEventType.CREDIT_SALE: "\u0c2c\u0c3e\u0c15\u0c40 \u0c05\u0c2e\u0c4d\u0c2e\u0c15\u0c02",
    LedgerEventType.EXPENSE: "\u0c16\u0c30\u0c4d\u0c1a\u0c41",
    LedgerEventType.CREDIT_REPAYMENT: "\u0c2c\u0c3e\u0c15\u0c40 \u0c35\u0c38\u0c42\u0c32\u0c41",
    LedgerEventType.GIFT: "\u0c15\u0c3e\u0c28\u0c41\u0c15",
    LedgerEventType.DAMAGE: "\u0c26\u0c46\u0c2c\u0c4d\u0c2c\u0c24\u0c3f\u0c28\u0c4d\u0c28 \u0c35\u0c38\u0c4d\u0c24\u0c41\u0c35\u0c41\u0c32\u0c41",
    LedgerEventType.PHYSICAL_STOCK_OBSERVATION: "\u0c2d\u0c4c\u0c24\u0c3f\u0c15 \u0c28\u0c3f\u0c32\u0c4d\u0c35 \u0c32\u0c46\u0c15\u0c4d\u0c15",
    LedgerEventType.ORDER_FEASIBILITY: "\u0c06\u0c30\u0c4d\u0c21\u0c30\u0c4d \u0c35\u0c3f\u0c28\u0c4d\u0c28\u0c2a\u0c02",
    LedgerEventType.CORRECTION: "\u0c38\u0c30\u0c3f\u0c26\u0c3f\u0c26\u0c4d\u0c26\u0c41\u0c2c\u0c3e\u0c1f\u0c41",
    LedgerEventType.ORDER_ACCEPTANCE_REQUEST: "\u0c06\u0c30\u0c4d\u0c21\u0c30\u0c4d \u0c06\u0c2e\u0c4b\u0c26\u0c02",
    LedgerEventType.ADVANCE: "\u0c05\u0c21\u0c4d\u0c35\u0c3e\u0c28\u0c4d\u0c38\u0c4d \u0c38\u0c4d\u0c35\u0c40\u0c15\u0c30\u0c23",
}


def _present_event_value(event: LedgerEventExtraction, field_name: str) -> bool:
    if field_name == "sale_price":
        return event.total_amount is not None or event.unit_price is not None or event.stated_price is not None
    value = getattr(event, field_name, None)
    if field_name == "payment_status":
        return event.payment_status.value != "unknown"
    if field_name == "product_reference":
        return False  # satisfied by a trusted, deterministic resolution below
    if field_name == "order_reference":
        return False  # satisfied by a trusted, deterministic resolution below
    return value is not None and value != ""


def _normalized_reference(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _order_eligible(event: LedgerEventExtraction, order: TrustedOrderReference) -> bool:
    if event.event_type == LedgerEventType.ORDER_ACCEPTANCE_REQUEST:
        return order.status == "pending"
    if event.event_type == LedgerEventType.ADVANCE:
        return order.status == "accepted"
    return order.status in {"pending", "accepted"}


def _resolve_reference(mention: str | None, references):
    if not mention:
        return None, 0
    key = _normalized_reference(mention)
    matches = [item for item in references if key in {
        _normalized_reference(item.display_name),
        *(_normalized_reference(alias) for alias in item.aliases),
    }]
    unique = {item.reference_id: item for item in matches}
    if len(unique) == 1:
        return next(iter(unique)), 1
    return None, len(unique)


_KNOWN_LEDGER_EVENT_TYPES = {
    LedgerEventType.OPENING_STOCK, LedgerEventType.PRODUCTION,
    LedgerEventType.CASH_SALE, LedgerEventType.CREDIT_SALE,
    LedgerEventType.EXPENSE, LedgerEventType.CREDIT_REPAYMENT,
    LedgerEventType.GIFT, LedgerEventType.DAMAGE,
}


def _validate_ledger_event(
    event: LedgerEventExtraction,
    *,
    source: str,
    position: int,
    preferred_language: str | None,
    detected_language: Language,
    event_count: int,
    context: ExtractionContext,
) -> ExtractedEventV1:
    resolved_product_id, product_match_count = _resolve_reference(
        event.product_mention, context.available_products
    )
    eligible_orders = tuple(order for order in context.available_orders if _order_eligible(event, order))
    resolved_order_id, order_match_count = _resolve_reference(
        event.order_reference_mention, eligible_orders
    )
    operation = event.order_operation
    needs_existing_order = (
        event.event_type in {LedgerEventType.ORDER_ACCEPTANCE_REQUEST, LedgerEventType.ADVANCE}
        or operation in {
            OrderOperation.EXISTING_ORDER_REASSESSMENT,
            OrderOperation.ADVANCE_ADVISORY,
        }
    )
    if needs_existing_order and event.order_reference_mention is None and len(eligible_orders) == 1:
        resolved_order_id = eligible_orders[0].reference_id
        order_match_count = 1

    required_fields = list(_REQUIRED_BY_EVENT.get(event.event_type, ()))
    if event.event_type == LedgerEventType.ORDER_FEASIBILITY:
        if operation is None:
            required_fields.append("order_operation")
        elif operation == OrderOperation.NEW_FEASIBILITY_CHECK:
            required_fields.extend(("product_mention", "product_reference", "quantity", "unit_selling_price", "deadline_wording"))
        elif operation in {OrderOperation.EXISTING_ORDER_REASSESSMENT, OrderOperation.ADVANCE_ADVISORY}:
            required_fields.append("order_reference")
        else:
            required_fields.append("order_operation")
    if event.event_type == LedgerEventType.ADVANCE and "amount" not in required_fields:
        required_fields.append("amount")

    missing = [
        field_name for field_name in required_fields
        if not _present_event_value(event, field_name)
        and not (field_name == "product_reference" and resolved_product_id is not None)
        and not (field_name == "order_reference" and resolved_order_id is not None)
    ]
    if event.event_type == LedgerEventType.ORDER_FEASIBILITY and operation == OrderOperation.NEW_FEASIBILITY_CHECK:
        if resolved_product_id is None and "product_reference" not in missing:
            missing.append("product_reference")
    if needs_existing_order and resolved_order_id is None and "order_reference" not in missing:
        missing.append("order_reference")
    ambiguities = list(event.ambiguities)
    if event.event_type == LedgerEventType.ORDER_FEASIBILITY and operation == OrderOperation.NEW_FEASIBILITY_CHECK:
        if event.product_mention and product_match_count != 1:
            ambiguities.append("product mention does not identify exactly one active product")
    if needs_existing_order and event.order_reference_mention and order_match_count != 1:
        ambiguities.append("order reference does not identify exactly one trusted order")
    unverifiable = []
    if event.source_evidence not in source:
        unverifiable.append("source_evidence")
    facts_requiring_evidence = {
        "product_mention": event.product_mention,
        "quantity": event.quantity,
        "unit": event.unit,
        "unit_price": event.unit_price,
        "unit_selling_price": event.unit_selling_price,
        "total_amount": event.total_amount,
        "stated_price": event.stated_price,
        "amount": event.amount,
        "paid_amount": event.paid_amount,
        "remaining_amount": event.remaining_amount,
        "date_wording": event.date_wording,
        "deadline_wording": event.deadline_wording,
        "order_reference_mention": event.order_reference_mention,
        "suggested_advance_amount": event.suggested_advance_amount,
        "correction_target": event.correction_target,
        "correction_value": event.correction_value,
        "unsupported_operation": event.unsupported_operation,
    }
    if event.payment_status.value != "unknown":
        facts_requiring_evidence["payment_status"] = event.payment_status.value
    if event.price_basis.value != "unknown":
        facts_requiring_evidence["price_basis"] = event.price_basis.value
    if event.order_operation is not None:
        facts_requiring_evidence["order_operation"] = event.order_operation.value
    for field_name, value in facts_requiring_evidence.items():
        if value is not None and field_name not in event.field_evidence:
            unverifiable.append(field_name)
    for field_name, evidence in event.field_evidence.items():
        if not evidence or evidence not in source:
            unverifiable.append(field_name)
    if event.event_type == LedgerEventType.AMBIGUOUS and not ambiguities:
        ambiguities.append("event type is ambiguous")
    contradictions: list[str] = []
    if unverifiable:
        contradictions.append("model evidence does not match the original utterance")

    if event.event_type == LedgerEventType.UNSUPPORTED:
        status = ValidationStatus.INVALID
        missing = []
        if not ambiguities:
            ambiguities = ["operation is not supported by this extraction interface"]
    elif contradictions:
        status = ValidationStatus.INVALID
    elif missing or ambiguities:
        status = ValidationStatus.INCOMPLETE
    else:
        status = ValidationStatus.READY

    first_missing = missing[0] if missing else None
    validation = ValidationResult(
        status=status,
        missing_fields=missing,
        ambiguities=ambiguities,
        contradictions=contradictions,
        clarification_key=first_missing or ("ambiguity" if ambiguities else None),
    )
    question = None
    if status == ValidationStatus.INCOMPLETE:
        lang = preferred_language or detected_language.value
        # Language is set by the model on the envelope. Use preferred language
        # as the deterministic question language only when provided; caller
        # below passes a normalized language key for the detected utterance.
        use_telugu = lang == "te"
        label = (_EVENT_LABELS_TE if use_telugu else _EVENT_LABELS_EN).get(
            event.event_type, event.event_type.value.replace("_", " ")
        )
        field_prompts_en = {
            "product_mention": "which product is this about?",
            "quantity": "how many items are involved?",
            "amount": "what amount was stated?",
            "sale_price": "what sale price was stated, per item or in total?",
            "correction_target": "which detail should be corrected?",
            "correction_value": "what is the corrected value?",
            "payment_status": "was this sale paid in cash, entirely on credit, or partly paid?",
            "paid_amount": "how much did the customer actually pay?",
            "product_reference": "which active product from your business is this order for?",
            "unit_selling_price": "what is the selling price per item for this order?",
            "deadline_wording": "when does the customer need the order by?",
            "order_reference": "which existing order do you mean?",
            "order_operation": "do you want a new feasibility check, an existing-order reassessment, acceptance, or an advance review?",
        }
        field_prompts_te = {
            "product_mention": "\u0c0f \u0c09\u0c24\u0c4d\u0c2a\u0c24\u0c4d\u0c24\u0c3f \u0c17\u0c41\u0c30\u0c3f\u0c02\u0c1a\u0c3f \u0c1a\u0c46\u0c2c\u0c41\u0c24\u0c41\u0c28\u0c4d\u0c28\u0c3e\u0c30\u0c41?",
            "quantity": "\u0c0e\u0c28\u0c4d\u0c28\u0c3f \u0c35\u0c38\u0c4d\u0c24\u0c41\u0c35\u0c41\u0c32\u0c41?",
            "amount": "\u0c0f \u0c2e\u0c4a\u0c24\u0c4d\u0c24\u0c02 \u0c1a\u0c46\u0c2a\u0c4d\u0c2a\u0c3e\u0c30\u0c41?",
            "sale_price": "\u0c12\u0c15\u0c4d\u0c15\u0c4b\u0c15\u0c4d\u0c15\u0c1f\u0c3f \u0c27\u0c30 \u0c32\u0c47\u0c26\u0c3e \u0c2e\u0c4a\u0c24\u0c4d\u0c24\u0c02 \u0c05\u0c2e\u0c4d\u0c2e\u0c15\u0c2a\u0c41 \u0c27\u0c30 \u0c0f\u0c26\u0c3f?",
            "correction_target": "\u0c0f \u0c35\u0c3f\u0c35\u0c30\u0c3e\u0c28\u0c4d\u0c28\u0c3f \u0c38\u0c30\u0c3f\u0c1a\u0c47\u0c2f\u0c3e\u0c32\u0c3f?",
            "correction_value": "\u0c38\u0c30\u0c48\u0c28 \u0c35\u0c3f\u0c32\u0c41\u0c35 \u0c0f\u0c26\u0c3f?",
            "payment_status": "\u0c08 \u0c05\u0c2e\u0c4d\u0c2e\u0c15\u0c02 cash \u0c32\u0c4b\u0c28\u0c3e, credit \u0c2a\u0c48\u0c28\u0c3e, \u0c32\u0c47\u0c26\u0c3e \u0c15\u0c4a\u0c02\u0c24 \u0c1a\u0c46\u0c32\u0c4d\u0c32\u0c3f\u0c02\u0c1a\u0c3e\u0c30\u0c3e?",
            "paid_amount": "\u0c15\u0c38\u0c4d\u0c1f\u0c2e\u0c30\u0c4d \u0c28\u0c3f\u0c1c\u0c02\u0c17\u0c3e \u0c0e\u0c02\u0c24 \u0c1a\u0c46\u0c32\u0c4d\u0c32\u0c3f\u0c02\u0c1a\u0c3e\u0c30\u0c41?",
            "product_reference": "\u0c2e\u0c40 \u0c35\u0c4d\u0c2f\u0c3e\u0c2a\u0c3e\u0c30\u0c02\u0c32\u0c4b \u0c0f active product \u0c15\u0c4b\u0c38\u0c02 order?",
            "unit_selling_price": "\u0c12\u0c15\u0c4d\u0c15\u0c4b item \u0c05\u0c2e\u0c4d\u0c2e\u0c15\u0c2a\u0c41 \u0c27\u0c30 \u0c0e\u0c02\u0c24?",
            "deadline_wording": "\u0c06 order \u0c0e\u0c2a\u0c4d\u0c2a\u0c1f\u0c3f\u0c32\u0c4b\u0c17\u0c3e \u0c15\u0c3e\u0c35\u0c3e\u0c32\u0c3f?",
            "order_reference": "\u0c0f existing order \u0c17\u0c41\u0c30\u0c3f\u0c02\u0c1a\u0c3f \u0c1a\u0c46\u0c2c\u0c41\u0c24\u0c41\u0c28\u0c4d\u0c28\u0c3e\u0c30\u0c41?",
            "order_operation": "\u0c2e\u0c40\u0c15\u0c41 kotha order check, existing order review, acceptance, \u0c32\u0c47\u0c26\u0c3e advance gurinchi aduguthunnara?",
        }
        if first_missing:
            detail = (field_prompts_te if use_telugu else field_prompts_en).get(
                first_missing, "\u0c0e\u0c15\u0c4d\u0c15\u0c21 \u0c35\u0c3f\u0c35\u0c30\u0c02 \u0c24\u0c46\u0c32\u0c3f\u0c2f\u0c1c\u0c47\u0c2f\u0c02?" if lang == "te" else "what detail is missing?"
            )
            prefix = f"Event {position + 1} ({label})" if event_count > 1 else f"{label} event"
            question = (f"{prefix}: {detail}" if not use_telugu else f"{label}: {detail}")
        elif ambiguities:
            question = (
                "\u0c0f \u0c35\u0c3f\u0c35\u0c30\u0c02 \u0c05\u0c38\u0c4d\u0c2a\u0c37\u0c4d\u0c1f\u0c02\u0c17\u0c3e \u0c09\u0c02\u0c26\u0c3f. \u0c26\u0c2f\u0c1a\u0c47\u0c38\u0c3f \u0c35\u0c3f\u0c35\u0c30\u0c02 \u0c1a\u0c46\u0c2a\u0c4d\u0c24\u0c3e\u0c30\u0c3e?"
                if use_telugu else f"For the {label} event, which interpretation did you mean?"
            )
    return ExtractedEventV1(
        position=position,
        event_type=event.event_type,
        product_mention=event.product_mention,
        resolved_product_reference_id=resolved_product_id,
        quantity=Decimal(event.quantity) if event.quantity is not None else None,
        unit=event.unit,
        payment_status=event.payment_status,
        order_operation=event.order_operation,
        order_reference_mention=event.order_reference_mention,
        resolved_order_reference_id=resolved_order_id,
        deadline_wording=event.deadline_wording,
        backend_mapping_status=(
            "unsupported" if event.event_type == LedgerEventType.UNSUPPORTED
            else "reconciliation_required" if event.event_type == LedgerEventType.PHYSICAL_STOCK_OBSERVATION
            else "ledger_event_type_known" if event.event_type in _KNOWN_LEDGER_EVENT_TYPES
            else "adapter_required"
        ),
        source_evidence=event.source_evidence,
        field_evidence=event.field_evidence,
        unverifiable_evidence=tuple(unverifiable),
        financial_facts=FinancialFactsV1.from_ledger_event(event),
        validation=validation,
        missing_fields=tuple(missing),
        ambiguities=tuple(ambiguities),
        contradictions=tuple(contradictions),
        clarification_question=question,
        correction_target=event.correction_target,
        correction_value=event.correction_value,
        relative_date_wording=event.deadline_wording or event.date_wording,
        unsupported_operation=event.event_type == LedgerEventType.UNSUPPORTED,
    )


class ExtractionResponseV1(BaseModel):
    """Versioned GenAI response; not a backend persistence payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    source_utterance_id: str | None = None
    original_utterance: str
    detected_language: Language
    routing_category: RoutingCategory
    events: tuple[ExtractedEventV1, ...]
    missing_fields: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    contradictions: tuple[str, ...] = ()
    clarification_questions: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_routing_category(self):
        if len(self.events) > 1 and self.routing_category != "multiple_events":
            raise ValueError("multiple events require routing_category='multiple_events'")
        return self


class ExtractionProvider(Protocol):
    def extract_events(
        self, message: str, *, preferred_language: str | None = None
    ) -> LedgerExtractionEnvelope: ...


class ExtractionServiceError(RuntimeError):
    """Sanitized failure contract for callers; never includes utterance text."""

    def __init__(self, message: str, *, category: str, status_code: int | None = None):
        super().__init__(message)
        self.category = category
        self.status_code = status_code


def _routing_category(intent: Intent) -> RoutingCategory:
    if intent == Intent.UNSUPPORTED:
        return "unsupported"
    if intent == Intent.AMBIGUOUS:
        return "ambiguous"
    if intent == Intent.CORRECTION:
        return "correction"
    if intent == Intent.CANCELLATION:
        return "cancellation"
    if intent in {Intent.CASH_QUERY, Intent.INVENTORY_QUERY, Intent.BUSINESS_PROGRESS_RECORD}:
        return "read_query"
    return "business_event"


def extract_utterance(
    text: str,
    context: ExtractionContext,
    *,
    extractor: ExtractionProvider,
) -> ExtractionResponseV1:
    """Extract and validate one utterance without persistence or tool execution.

    The current EntityExtractor and Gemini client are synchronous, so this
    function is intentionally synchronous.
    """
    if not isinstance(text, str) or not text.strip() or len(text) > 10_000:
        raise ValueError("text must be non-empty and within the message size limit")
    try:
        extract_events = getattr(extractor, "extract_events", None)
        if callable(extract_events):
            envelope = extract_events(text, preferred_language=context.preferred_language)
            if not isinstance(envelope, LedgerExtractionEnvelope):
                raise ExtractionServiceError(
                    "GenAI returned an invalid extraction object.", category="invalid_model_output"
                )
            events = tuple(
                _validate_ledger_event(
                    event,
                    source=text,
                    position=index,
                    preferred_language=context.preferred_language,
                    detected_language=envelope.language,
                    event_count=len(envelope.events),
                    context=context,
                )
                for index, event in enumerate(envelope.events)
            )
            routing_category = _routing_from_ledger(events)
            return ExtractionResponseV1(
                source_utterance_id=context.source_utterance_id,
                original_utterance=text,
                detected_language=envelope.language,
                routing_category=routing_category,
                events=events,
                missing_fields=tuple(dict.fromkeys(
                    field for event in events for field in event.missing_fields
                )),
                ambiguities=tuple(detail for event in events for detail in event.ambiguities),
                contradictions=tuple(detail for event in events for detail in event.contradictions),
                clarification_questions=tuple(
                    event.clarification_question for event in events if event.clarification_question
                ),
            )
        # Phase 12C.1 providers remain accepted for compatibility. The actual
        # EntityExtractor implements extract_events and takes the one-call path.
        extraction = extractor.extract(text, preferred_language=context.preferred_language)
    except LLMClientError as exc:
        raise ExtractionServiceError(
            "GenAI extraction failed.", category=exc.category, status_code=exc.status_code
        ) from exc
    except TimeoutError as exc:
        raise ExtractionServiceError("GenAI extraction timed out.", category="timeout") from exc
    except ValidationError as exc:
        raise ExtractionServiceError(
            "GenAI returned an invalid extraction object.", category="invalid_model_output"
        ) from exc

    if not isinstance(extraction, ExtractionResult):
        raise ExtractionServiceError("GenAI returned an invalid extraction object.",
                                     category="invalid_model_output")

    # Reassert exact source locally. Trusted IDs/context are assigned by this
    # service and are never taken from model output.
    extraction = extraction.model_copy(update={"original_utterance": text})
    validation = validate_extraction(extraction)
    clarification = clarify(extraction, context.preferred_language, validation)
    event = ExtractedEventV1(
        position=0,
        extraction=extraction,
            quantity=Decimal(str(extraction.quantity)) if extraction.quantity is not None else None,
        financial_facts=FinancialFactsV1.from_extraction(extraction),
        validation=validation,
        missing_fields=tuple(validation.missing_fields),
        ambiguities=tuple(validation.ambiguities),
        contradictions=tuple(validation.contradictions),
        clarification_question=clarification.question,
        correction_target=extraction.correction_target,
        correction_value=extraction.correction_value,
        relative_date_wording=extraction.date_reference,
        unsupported_operation=extraction.intent == Intent.UNSUPPORTED,
    )
    return ExtractionResponseV1(
        source_utterance_id=context.source_utterance_id,
        original_utterance=text,
        detected_language=extraction.language,
        routing_category=_routing_category(extraction.intent),
        events=(event,),
        missing_fields=event.missing_fields,
        ambiguities=event.ambiguities,
        contradictions=event.contradictions,
        clarification_questions=((clarification.question,) if clarification.question else ()),
    )


def _routing_from_ledger(events: tuple[ExtractedEventV1, ...]) -> RoutingCategory:
    if len(events) > 1:
        return "multiple_events"
    event_type = events[0].event_type
    if event_type in {LedgerEventType.CASH_QUERY, LedgerEventType.INVENTORY_QUERY,
                      LedgerEventType.BUSINESS_PROGRESS_RECORD}:
        return "read_query"
    if event_type == LedgerEventType.CORRECTION:
        return "correction"
    if event_type == LedgerEventType.CANCELLATION:
        return "cancellation"
    if event_type == LedgerEventType.UNSUPPORTED:
        return "unsupported"
    if event_type == LedgerEventType.AMBIGUOUS or events[0].ambiguities:
        return "ambiguous"
    return "business_event"
