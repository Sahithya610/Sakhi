from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import Field

from app.schemas.common import (
    Contract, Entity, Instant, Money, MoneyFormat, Name, QuantityFormat, Reading, exact_number,
)


class UserCreate(Contract):
    display_name: Name


class UserUpdate(Contract):
    display_name: Name


class UserResponse(UserCreate, Entity):
    pass


class BusinessCreate(Contract):
    name: Name


class BusinessUpdate(Contract):
    name: Name


class OpeningCashConfirm(Contract):
    opening_cash: Money


class BusinessResponse(BusinessCreate, Entity):
    opening_cash: Money | None = None
    opening_cash_confirmed_at: Instant | None = None
    owner_id: UUID


class ProductCreate(Contract):
    name: Name
    unit: Name


class ProductUpdate(Contract):
    name: Name


class ProductResponse(ProductCreate, Entity):
    business_id: UUID
    is_active: bool


class UtteranceCreate(Contract):
    original_text: Annotated[str, Field(min_length=1, max_length=4000, pattern=r"\S")]
    language: Name | None = None


class UtteranceResponse(UtteranceCreate, Entity):
    business_id: UUID
    draft_ids: list[UUID]


# Aggregates may exceed a single NUMERIC(18, scale) column.
CashTotal = Annotated[Decimal, Field(decimal_places=2), exact_number(2), MoneyFormat]
StockTotal = Annotated[Decimal, Field(decimal_places=3), exact_number(3), QuantityFormat]


class BusinessSummary(Contract):
    product_id: UUID
    recorded_inventory: Reading[StockTotal]
    available_cash: Reading[CashTotal]
    outstanding_receivables: Reading[CashTotal]
    net_cash_movement: Reading[CashTotal] | None = None
