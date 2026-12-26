"""Strict internal ledger-event extraction schema used by one Gemini call.

Numeric facts are JSON strings so a model response never passes through a
binary float before local Decimal validation. These are extraction contracts,
not backend persistence models.
"""

from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from sakhi_genai.genai.output_schemas import Language, PriceBasis


class LedgerEventType(str, Enum):
    OPENING_STOCK = "opening_stock"
    PRODUCTION = "production"
    SALE = "sale"
    CASH_SALE = "cash_sale"
    CREDIT_SALE = "credit_sale"
    PARTIAL_SALE = "partial_sale"
    EXPENSE = "expense"
    CREDIT_REPAYMENT = "credit_repayment"
    ADVANCE = "advance"
    GIFT = "gift"
    DAMAGE = "damage"
    PHYSICAL_STOCK_OBSERVATION = "physical_stock_observation"
    CASH_QUERY = "cash_query"
    INVENTORY_QUERY = "inventory_query"
    BUSINESS_PROGRESS_RECORD = "business_progress_record"
    ORDER_FEASIBILITY = "order_feasibility"
    ORDER_ACCEPTANCE_REQUEST = "order_acceptance_request"
    CORRECTION = "correction"
    CANCELLATION = "cancellation"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"


class PaymentStatus(str, Enum):
    CASH = "cash"
    CREDIT = "credit"
    PARTIAL = "partial"
    UNKNOWN = "unknown"


class OrderOperation(str, Enum):
    NEW_FEASIBILITY_CHECK = "new_feasibility_check"
    EXISTING_ORDER_REASSESSMENT = "existing_order_reassessment"
    ADVANCE_ADVISORY = "advance_advisory"


# Restrict output to plain base-10 representations. Exponent notation, commas,
# NaN and Infinity are rejected; the source text remains in evidence.
DecimalText = Annotated[
    str,
    Field(strict=True, pattern=r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$", max_length=64),
]


def _validate_decimal_text(value: str | None, *, field_name: str, allow_zero: bool) -> str | None:
    if value is None:
        return None
    try:
        parsed = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field_name} must be a finite decimal string") from exc
    if not parsed.is_finite() or parsed.is_signed() or (parsed == 0 and not allow_zero):
        qualifier = "non-negative" if allow_zero else "greater than zero"
        raise ValueError(f"{field_name} must be {qualifier}")
    return value


class LedgerEventExtraction(BaseModel):
    """One ordered, independently evidenced event from an utterance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_type: LedgerEventType
    product_mention: str | None = Field(default=None, max_length=200)
    quantity: DecimalText | None = None
    unit: str | None = Field(default=None, max_length=80)
    # Values remain semantically separate. No derived total or balance is made.
    unit_price: DecimalText | None = None
    unit_selling_price: DecimalText | None = None
    total_amount: DecimalText | None = None
    stated_price: DecimalText | None = None
    price_basis: PriceBasis = PriceBasis.UNKNOWN
    amount: DecimalText | None = None
    paid_amount: DecimalText | None = None
    remaining_amount: DecimalText | None = None
    payment_status: PaymentStatus = PaymentStatus.UNKNOWN
    date_wording: str | None = Field(default=None, max_length=120)
    deadline_wording: str | None = Field(default=None, max_length=120)
    order_operation: OrderOperation | None = None
    order_reference_mention: str | None = Field(default=None, max_length=160)
    suggested_advance_amount: DecimalText | None = None
    correction_target: str | None = Field(default=None, max_length=120)
    correction_value: str | None = Field(default=None, max_length=200)
    source_evidence: str = Field(min_length=1, max_length=500)
    field_evidence: dict[str, str] = Field(default_factory=dict)
    ambiguities: tuple[str, ...] = ()
    unsupported_operation: str | None = Field(default=None, max_length=120)

    @field_validator("quantity", "unit_price", "unit_selling_price", "total_amount", "stated_price", "amount", "paid_amount", "remaining_amount", "suggested_advance_amount")
    @classmethod
    def check_decimal_text(cls, value: str | None, info):
        field_name = info.field_name
        return _validate_decimal_text(value, field_name=field_name, allow_zero=True)

    @model_validator(mode="after")
    def event_semantics(self):
        if (self.quantity == "0" or (self.quantity is not None and Decimal(self.quantity) == 0)) and self.event_type not in {
            LedgerEventType.OPENING_STOCK, LedgerEventType.PHYSICAL_STOCK_OBSERVATION
        }:
            raise ValueError("quantity must be greater than zero for this event")
        if self.event_type == LedgerEventType.ADVANCE and self.amount is not None and Decimal(self.amount) == 0:
            raise ValueError("an actual advance receipt must be greater than zero")
        if self.event_type == LedgerEventType.PARTIAL_SALE and self.paid_amount is not None and Decimal(self.paid_amount) == 0:
            raise ValueError("a partial sale requires a positive amount actually paid")
        if self.event_type == LedgerEventType.UNSUPPORTED and not self.unsupported_operation:
            raise ValueError("unsupported events require an operation label")
        if self.event_type != LedgerEventType.UNSUPPORTED and self.unsupported_operation is not None:
            raise ValueError("supported events cannot carry unsupported_operation")
        expected_payment = {
            LedgerEventType.CASH_SALE: PaymentStatus.CASH,
            LedgerEventType.CREDIT_SALE: PaymentStatus.CREDIT,
            LedgerEventType.PARTIAL_SALE: PaymentStatus.PARTIAL,
        }.get(self.event_type)
        if expected_payment is not None and self.payment_status != expected_payment:
            raise ValueError("sale event type and payment_status must agree")
        if self.event_type == LedgerEventType.SALE and self.payment_status not in {
            PaymentStatus.UNKNOWN
        }:
            raise ValueError("sale with known payment status must use its explicit sale event type")
        if self.event_type == LedgerEventType.PARTIAL_SALE and self.payment_status != PaymentStatus.PARTIAL:
            raise ValueError("partial_sale must use partial payment status")
        return self


class LedgerExtractionEnvelope(BaseModel):
    """One native structured response containing all events in source order."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    language: Language = Language.UNKNOWN
    events: tuple[LedgerEventExtraction, ...] = Field(min_length=1, max_length=20)

