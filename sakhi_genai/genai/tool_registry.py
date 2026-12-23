"""Allowlisted typed tools; operation names and arguments are never model-executed."""

from enum import Enum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from sakhi_genai.genai.output_schemas import ExtractionResult, Intent


class Access(str, Enum):
    READ = "read"
    WRITE = "write"
    MUTATING_READ = "mutating_read"


class AuthenticatedFounder(BaseModel):
    """Trusted-host context; a founder_id supplied by a client is not proof."""
    model_config = ConfigDict(frozen=True)
    founder_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    access_token: str = Field(min_length=1, repr=False)


class EventArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: ExtractionResult


class QueryArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str | None = None
    date_reference: str | None = None


class OrderFeasibilityArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: ExtractionResult


class BackendOperations(Protocol):
    def call(self, operation: str, access: AuthenticatedFounder,
             arguments: BaseModel, idempotency_key: str | None = None) -> Any: ...


WRITE_INTENTS = {Intent.SALE, Intent.EXPENSE, Intent.PRODUCTION, Intent.STOCK,
                 Intent.UDHAAR, Intent.PARTIAL_PAYMENT, Intent.CUSTOMER_ADVANCE,
                 Intent.SUPPLIER_CREDIT, Intent.RETURN}


class ToolRegistry:
    READ_TOOLS = {"get_cash_position", "get_inventory",
                  "recalculate_order_feasibility", "get_business_progress_record",
                  "generate_business_progress_record"}
    MUTATING_READ_TOOLS = {"check_order_feasibility"}
    WRITE_TOOLS = {"record_sale", "record_expense", "record_production", "record_stock_event",
                   "record_udhaar", "record_customer_advance", "record_supplier_credit",
                   "record_return", "reconcile_stock", "record_partial_payment"}

    def __init__(self, backend: BackendOperations, confirmation_service=None):
        self.backend, self.confirmation_service = backend, confirmation_service
        # Backend contract says POST /orders/check creates a pending order.
        # Disabled until an explicit review/authorization flow is agreed.
        self.allow_order_check_creation = False

    def access(self, operation: str) -> Access:
        if operation in self.READ_TOOLS:
            return Access.READ
        if operation in self.MUTATING_READ_TOOLS:
            return Access.MUTATING_READ
        if operation in self.WRITE_TOOLS:
            return Access.WRITE
        raise ValueError("Tool is not allowlisted")

    def _backend_supports(self, operation: str) -> bool:
        # Real adapters may publish their provisioned contract set. Do not
        # pretend an allowlisted intent is a deployed endpoint.
        contracts = getattr(self.backend, "contracts", None)
        return contracts is None or operation in contracts

    def invoke(self, operation: str, arguments: BaseModel,
               founder: AuthenticatedFounder, *, confirmed: bool = False) -> Any:
        mode = self.access(operation)
        if not self._backend_supports(operation):
            raise ValueError("No agreed backend contract is configured for this operation")
        expected = QueryArguments if mode == Access.READ and operation not in {
            "check_order_feasibility", "recalculate_order_feasibility", "generate_business_progress_record"
        } else OrderFeasibilityArguments if operation in {
            "check_order_feasibility", "recalculate_order_feasibility"
        } else EventArguments if mode == Access.WRITE else QueryArguments
        if not isinstance(arguments, expected):
            raise ValueError(f"{operation} requires {expected.__name__}")
        if mode == Access.MUTATING_READ and not self.allow_order_check_creation:
            raise PermissionError("Order check creates a pending order and is disabled pending an agreed review flow")
        idempotency_key = None
        if mode == Access.WRITE:
            if not confirmed or self.confirmation_service is None:
                raise PermissionError("Confirmed founder session is required for write tools")
            event = arguments.event
            pending = self.confirmation_service.manager.get(founder.founder_id, founder.session_id).pending_event
            if pending is None or event != pending:
                raise PermissionError("Write arguments do not match the confirmed pending event")
            if event.intent not in WRITE_INTENTS:
                raise ValueError("Event intent is not valid for a write operation")
            if event.intent == Intent.SALE and event.total_amount is None and event.amount is None:
                raise ValueError("Backend sale confirmation requires an explicit total amount")
            expected_intents = {
                "record_sale": {Intent.SALE}, "record_expense": {Intent.EXPENSE},
                "record_production": {Intent.PRODUCTION}, "record_stock_event": {Intent.STOCK},
                "reconcile_stock": {Intent.STOCK}, "record_udhaar": {Intent.UDHAAR, Intent.PARTIAL_PAYMENT},
                "record_partial_payment": {Intent.PARTIAL_PAYMENT},
                "record_customer_advance": {Intent.CUSTOMER_ADVANCE},
                "record_supplier_credit": {Intent.SUPPLIER_CREDIT}, "record_return": {Intent.RETURN},
            }
            if operation in expected_intents and event.intent not in expected_intents[operation]:
                raise ValueError("Event intent does not match the requested operation")
            idempotency_key = self.confirmation_service.claim_execution_once(
                founder.founder_id, founder.session_id)
        return self.backend.call(operation, founder, arguments, idempotency_key)
