"""Internal untrusted activity data. The caller supplies all identity and clock context."""
from typing import Annotated, Literal, get_args
from uuid import UUID

from pydantic import AfterValidator, Field, StrictBool, model_validator

from app.schemas.common import Contract, Money, Name, Note, Quantity, Stock
from app.schemas.events import DraftResponse
from app.services.financial import SaleInput


def mention_only(value: str) -> str:
    try:
        UUID(value.strip())
    except ValueError:
        return value
    raise ValueError("Use a descriptive mention, not a resource UUID")


class Evidence(Contract):
    apparently_current: StrictBool = False
    date_reference: Name | None = None
    evidence: Note | None = None
    unresolved: list[Note] = Field(default_factory=list, max_length=12)


class ProductMention(Evidence):
    product_name: Annotated[Name, AfterValidator(mention_only)] | None = None
    unit: Name | None = None


class MovementActivity(ProductMention):
    intent: Literal["opening_inventory", "stock_received", "production", "gift", "damage"]
    quantity: Quantity | None = None


class SaleActivity(ProductMention, SaleInput):
    intent: Literal["sale"]


class MoneyActivity(Evidence):
    intent: Literal["expense", "credit_repayment"]
    stated_total: Money | None = None


GuidanceIntent = Literal[
    "guide_goal_query", "guide_sales_query", "guide_cash_query", "guide_costs_query",
    "guide_waste_query", "guide_stock_query", "guide_credit_query", "guide_performance_query",
    "guide_plan_query", "guide_profit_query", "guide_more_query",
]
GUIDANCE_INTENTS = get_args(GuidanceIntent)


QueryIntent = Literal[
    GuidanceIntent,
    "balance_query", "cash_query", "inventory_query", "records",
    "receivables_query", "sales_query", "cash_sales_query", "credit_sales_query",
    "partial_sales_query", "expenses_query", "production_query", "repayments_query",
    "received_at_sale_query", "partial_receipts_query",
    "advances_query", "orders_query", "net_cash_query", "collections_query", "period_query",
]
QUERY_INTENTS = get_args(QueryIntent)


class OperationProposal(ProductMention):
    intent: Literal["stock_observation", "order_check", "order_acceptance", "order_reassessment",
                    "advance", QueryIntent,
                    "correction", "draft_cancellation", "reversal"]
    quantity: Stock | None = None
    unit_price: Money | None = None
    stated_total: Money | None = None
    reference: Annotated[Note, AfterValidator(mention_only)] | None = None

    @model_validator(mode="after")
    def no_query_values(self):
        if self.intent in GUIDANCE_INTENTS and self.reference is not None:
            raise ValueError("Advice cannot supply resource references")
        if self.intent in QUERY_INTENTS and any(
            v is not None for v in (self.quantity, self.unit_price, self.stated_total)
        ):
            raise ValueError("Queries cannot supply calculated values")
        return self


Activity = Annotated[
    MovementActivity | SaleActivity | MoneyActivity | OperationProposal,
    Field(discriminator="intent"),
]


class ActivityBatch(Contract):
    language: Name
    activities: list[Activity] = Field(min_length=1, max_length=50)


class AdapterResult(Contract):
    utterance_id: UUID
    drafts: list[DraftResponse]
    proposals: list[OperationProposal]
