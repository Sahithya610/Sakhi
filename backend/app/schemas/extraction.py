"""Internal untrusted activity data. The caller supplies all identity and clock context."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, StrictBool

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
    intent: Literal["opening_inventory", "production", "gift", "damage"]
    quantity: Quantity | None = None


class SaleActivity(ProductMention, SaleInput):
    intent: Literal["sale"]


class MoneyActivity(Evidence):
    intent: Literal["expense", "credit_repayment"]
    stated_total: Money | None = None


class OperationProposal(ProductMention):
    intent: Literal["stock_observation", "order_check", "order_acceptance", "order_reassessment",
                    "advance", "balance_query", "cash_query", "inventory_query", "records",
                    "correction", "draft_cancellation", "reversal"]
    quantity: Stock | None = None
    unit_price: Money | None = None
    stated_total: Money | None = None
    reference: Annotated[Note, AfterValidator(mention_only)] | None = None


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
