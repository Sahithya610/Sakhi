from datetime import UTC, datetime
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, StrictBool, field_validator

from app.core.temporal import DEFAULT_ZONE, device_zone, upper_bound
from app.schemas.business import CashTotal, StockTotal

from app.schemas.common import (
    Action, ActivityTime, Contract, Entity, ImmediateAction, Instant, Key, Money, Note, Quantity, Reading,
    TimeContext,
    SignedQuantity, Stock,
)


class StockConfirmation(Action):
    product_id: UUID
    kind: Literal["opening_stock", "stock_received", "production", "gift", "damage"]
    quantity: Quantity
    confirmed: StrictBool

    @field_validator("confirmed")
    @classmethod
    def require_confirmation(cls, value):
        if not value:
            raise ValueError("Review and confirm the stock movement")
        return value


class StockObservationCreate(Contract):
    product_id: UUID
    quantity: Stock
    observed_at: Instant

    @field_validator("observed_at")
    @classmethod
    def not_future(cls, value: datetime) -> datetime:
        if value > datetime.now(UTC):
            raise ValueError("Observation cannot be in the future")
        return value


class StockObservationResponse(StockObservationCreate, Entity):
    business_id: UUID


class ReconciliationCreate(Contract):
    # The founder explicitly places today's date-only entries before this count.
    counted_after_version: int | None = Field(default=None, ge=0, strict=True)
    require_new_check: StrictBool = False
    observation: StockObservationCreate
    draft_ids: list[UUID] = Field(default_factory=list)
    explanation: Note | None = None
    idempotency_key: Key | None = None


class ReconciliationExplanations(Contract):
    draft_ids: list[UUID]


class ReconciliationConfirm(Action):
    explanation: Note | None = None
    draft_ids: list[UUID]


class ReconciliationResponse(Entity):
    stale: bool = False
    observation: StockObservationResponse
    expected_stock: Reading[SignedQuantity]
    discrepancy: Reading[SignedQuantity]
    proposed_explanations: list[Note]
    unresolved_discrepancy: Reading[SignedQuantity]
    explained_discrepancy: Reading[SignedQuantity]
    draft_ids: list[UUID]
    confirmed_at: Instant | None
    confirmation_status: Literal["pending", "confirmed", "cancelled"]
    event_ids: list[UUID]


class StockMovement(Contract):
    id: UUID
    occurred_at: ActivityTime
    kind: str
    change: StockTotal
    partial: bool
    reverses_id: UUID | None
    reversed: bool
    reconciliation_id: UUID | None


class StockReport(Contract):
    product_id: UUID
    name: str
    unit: str
    timezone: str
    today: date
    recorded: Reading[StockTotal]
    produced: StockTotal
    sold: StockTotal
    needs_order_check: bool
    latest_count: StockObservationResponse | None
    pending: list[ReconciliationResponse]
    total: int
    offset: int
    history: list[StockMovement]


class CostProfilePut(Contract):
    product_id: UUID
    batch_quantity: Quantity
    batch_material_cost: Money
    daily_capacity: Quantity | None = None
    cost_estimated: StrictBool = False
    capacity_estimated: StrictBool = False


class CostProfileResponse(CostProfilePut, Entity):
    business_id: UUID


class OrderTerms(Contract):
    product_id: UUID
    quantity: Quantity
    unit_selling_price: Money
    deadline: Instant


class OrderCheck(OrderTerms):
    deadline: ActivityTime

    @field_validator("deadline")
    @classmethod
    def future_deadline(cls, value):
        if upper_bound(value, device_zone.get()) <= datetime.now(UTC):
            raise ValueError("Deadline must be in the future")
        return value


class Commitment(Contract):
    order_id: UUID
    quantity: Quantity
    deadline: Instant
    deadline_timezone: str = DEFAULT_ZONE


class DecisionInputs(Contract):
    terms: OrderTerms
    deadline_context: TimeContext | None = None
    inventory: StockTotal
    cash: CashTotal | None
    receivables: CashTotal
    profile: CostProfileResponse | None
    commitments: list[Commitment]
    unresolved_stock: bool
    other_product_commitments: bool = False
    advances_received: CashTotal = Decimal(0)


class OrderFeasibility(Contract):
    order_id: UUID
    requested_quantity: Quantity
    available_stock: Reading[StockTotal]
    additional_production_required: Reading[Stock]
    estimated_material_cost: Reading[CashTotal]
    available_cash: Reading[CashTotal]
    cash_shortfall: Reading[CashTotal]
    projected_revenue: CashTotal | None = None
    outstanding_receivables: CashTotal | None = None
    production_days: int | None = None
    suggested_advance: CashTotal | None = None
    maximum_affordable_quantity: Stock | None = None
    minimum_production_days: int | None = None
    committed_quantity: StockTotal | None = None
    reserved_material_funding: CashTotal | None = None
    reason_codes: list[str] = Field(default_factory=list)
    inputs: DecisionInputs | None = None
    checked_at: Instant | None = None
    capacity_assessment: Literal["sufficient", "insufficient", "unknown"]
    feasibility_status: Literal["feasible", "conditional", "infeasible", "unknown"]
    conditions: list[Note]
    alternatives: list[Note]


class OrderAccept(ImmediateAction):
    acknowledge_conditions: StrictBool = False


class AdvanceCreate(ImmediateAction):
    amount: Money = Field(gt=0)


class OrderResponse(OrderTerms, Entity):
    business_id: UUID
    status: Literal["pending", "accepted", "fulfilled", "cancelled"]
    feasibility_snapshot: OrderFeasibility | None
