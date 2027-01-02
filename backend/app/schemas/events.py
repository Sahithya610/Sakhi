from datetime import date
from typing import Annotated, Literal, Self, get_args
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.schemas.business import CashTotal, StockTotal
from app.schemas.common import (
    Action, ActivityTime, Contract, Entity, ImmediateAction, Instant, Money, Name, Note, Quantity,
    Reading, TimeContext,
)

EventType = Literal[
    "production", "opening_stock", "cash_sale", "credit_sale", "gift", "damage",
    "expense", "credit_repayment", "order_acceptance", "advance", "reversal",
]
DraftStatus = Literal["pending", "confirmed", "rejected"]
FieldName = Literal[
    "event_type", "occurred_at", "product_id", "quantity", "amount",
    "order_id", "related_event_id", "reverses_id", "received",
]


class DraftFields(Contract):
    event_type: EventType | Literal["stock_adjustment", "stock_received"] | None = None
    occurred_at: ActivityTime | None = None
    product_id: UUID | None = None
    quantity: Quantity | None = None
    amount: Money | None = None
    received: Money | None = None
    order_id: UUID | None = None
    related_event_id: UUID | None = None
    reverses_id: UUID | None = None


class DraftUpdate(DraftFields):
    event_type: EventType | None = None

    @model_validator(mode="after")
    def require_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply a correction or explicitly clear a field")
        return self


class ExtractionSource(Contract):
    state: Literal["estimated", "unknown"]
    evidence: Note | None = None
    confidence: Annotated[float, Field(ge=0, le=1, strict=True)] | None = None


class ReviewedSource(Contract):
    state: Literal["confirmed", "estimated", "unknown"]
    evidence: Note | None = None
    confidence: Annotated[float, Field(ge=0, le=1, strict=True)] | None = None


class DraftIssues(Contract):
    missing_fields: list[FieldName] = Field(default_factory=list, max_length=8)
    ambiguities: list[Note] = Field(default_factory=list, max_length=20)
    contradictions: list[Note] = Field(default_factory=list, max_length=20)
    potential_duplicates: list[Note] = Field(default_factory=list, max_length=20)


class ExtractedDraft(DraftIssues):
    fields: DraftFields
    provenance: dict[FieldName, ExtractionSource]
    # Evidence only. A product mention must never implicitly select a UUID.
    product_name: Name | None = None

    @model_validator(mode="after")
    def check_sources(self) -> Self:
        for field in get_args(FieldName):
            present = getattr(self.fields, field) is not None
            source = self.provenance.get(field)
            if present != (source is not None and source.state == "estimated"):
                raise ValueError("Every extracted value must have estimated provenance")
            if present and field in self.missing_fields:
                raise ValueError("Provided values cannot be marked missing")
        return self


class ExtractionResult(Contract):
    utterance_id: UUID
    drafts: list[ExtractedDraft] = Field(max_length=50)


class DraftResponse(DraftIssues, Entity):
    activity_context: TimeContext | None = None
    business_id: UUID
    utterance_id: UUID | None
    extracted_product_name: Name | None = None
    status: DraftStatus
    fields: DraftFields
    provenance: dict[FieldName, ReviewedSource]
    corrections: list[DraftUpdate]


class EventFields(DraftFields):
    event_type: EventType | Literal["stock_received"]
    occurred_at: ActivityTime

    @model_validator(mode="after")
    def require_event_fields(self) -> Self:
        movement = {"stock_adjustment", "stock_received", "production", "opening_stock", "cash_sale", "credit_sale", "gift", "damage"}
        monetary = {"cash_sale", "credit_sale", "expense", "credit_repayment", "advance"}
        if self.event_type in movement and (self.product_id is None or self.quantity is None):
            raise ValueError("Movement requires product and quantity")
        if self.event_type in monetary and self.amount is None:
            raise ValueError("Amount required")
        if self.event_type == "order_acceptance" and self.order_id is None:
            raise ValueError("Order required")
        if (self.event_type == "reversal") != (self.reverses_id is not None):
            raise ValueError("Only reversals require an original event")
        return self


class DraftConfirm(Action):
    fields: EventFields
    revision: int | None = Field(default=None, ge=0, strict=True)
    stock_review_id: UUID | None = None


class ReversalCreate(ImmediateAction):
    stock_only: bool = Field(default=False, strict=True)


class EventResponse(EventFields, Entity):
    event_type: EventType | Literal["stock_adjustment", "stock_received"]
    activity_context: TimeContext | None = None
    business_id: UUID
    draft_id: UUID
    reconciliation_id: UUID | None


class RecordQuery(Contract):
    view: Literal["ledger", "diary"] = "ledger"
    start_date: date | None = None
    end_date: date | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def calendar_date(cls, value):
        if isinstance(value, str) and date.fromisoformat(value).isoformat() != value:
            raise ValueError("Expected YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def ordered(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("Invalid date range")
        return self


class PeriodActivity(Contract):
    cash_sales: CashTotal
    credit_sales: CashTotal
    repayments: CashTotal
    expenses: CashTotal
    advances: CashTotal
    net_cash_movement: CashTotal
    orders_accepted: int


class SaleReceipts(Contract):
    total_sales: CashTotal
    received_at_sale: CashTotal
    immediate_partial_payments: CashTotal
    later_repayments: CashTotal


class ProductRecord(Contract):
    product_id: UUID
    name: Name
    unit: Name
    period_production: StockTotal
    current_recorded_inventory: Reading[StockTotal]


class CurrentRecords(Contract):
    available_cash: Reading[CashTotal]
    outstanding_receivables: Reading[CashTotal]
    accepted_orders: int
    pending_checks: int
    fulfilled_orders: int
    cancelled_orders: int


class BusinessRecords(Contract):
    designation: Literal["Self-reported business records"] = "Self-reported business records"
    business_id: UUID
    business_name: Name
    generated_at: Instant
    timezone: str
    start_date: date | None
    end_date: date | None
    confirmed_activity: PeriodActivity
    sale_receipts: SaleReceipts
    immediate_receipts: list[EventResponse]
    current: CurrentRecords
    products: list[ProductRecord]
    total_events: int
    offset: int
    limit: int
    events: list[EventResponse]
    drafts: list[DraftResponse]
