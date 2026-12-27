from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, Index, Numeric, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.business import scoped_fk


class CostProfile(Base):
    __tablename__ = "cost_profiles"
    __table_args__ = (
        scoped_fk("product_id", "products"),
        Index(None, "business_id", "product_id", "created_at"),
        CheckConstraint("batch_quantity > 0", name="batch"),
        CheckConstraint("batch_material_cost >= 0", name="cost"),
        CheckConstraint("daily_capacity > 0", name="capacity"),
    )

    business_id: Mapped[UUID]
    product_id: Mapped[UUID]
    batch_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    batch_material_cost: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    cost_estimated: Mapped[bool] = mapped_column(server_default="true")
    capacity_estimated: Mapped[bool] = mapped_column(server_default="true")
    daily_capacity: Mapped[Decimal | None] = mapped_column(Numeric(18, 3))


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        scoped_fk("product_id", "products"),
        UniqueConstraint("business_id", "id"),
        Index(None, "business_id", "status", "deadline"),
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint("unit_selling_price >= 0", name="price"),
        CheckConstraint("status IN ('pending','accepted','fulfilled','cancelled')", name="status"),
    )

    business_id: Mapped[UUID]
    product_id: Mapped[UUID]
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    unit_selling_price: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    deadline: Mapped[datetime]
    status: Mapped[str] = mapped_column(server_default="pending")
    feasibility_snapshot: Mapped[dict | None] = mapped_column(JSONB)


class StockObservation(Base):
    __tablename__ = "stock_observations"
    __table_args__ = (
        scoped_fk("product_id", "products"),
        UniqueConstraint("business_id", "id"),
        Index(None, "business_id", "product_id", "observed_at"),
        CheckConstraint("quantity >= 0", name="quantity"),
    )

    business_id: Mapped[UUID]
    product_id: Mapped[UUID]
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    observed_at: Mapped[datetime]


class Reconciliation(Base):
    __tablename__ = "reconciliations"
    __table_args__ = (
        scoped_fk("observation_id", "stock_observations"),
        UniqueConstraint("business_id", "id"),
        Index(None, "business_id", "observation_id"),
        UniqueConstraint("business_id", "confirmation_key"),
        CheckConstraint("status IN ('pending', 'confirmed', 'cancelled')", name="status"),
        CheckConstraint(
            "(status = 'confirmed') = (confirmed_at IS NOT NULL) AND "
            "(status = 'confirmed') = (confirmation_key IS NOT NULL)",
            name="confirmation",
        ),
    )

    business_id: Mapped[UUID]
    observation_id: Mapped[UUID]
    discrepancy: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    explanation: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="pending")
    confirmed_at: Mapped[datetime | None]
    confirmation_key: Mapped[str | None]
    review_context: Mapped[dict | None] = mapped_column(JSONB)
