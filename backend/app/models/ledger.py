from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.business import scoped_fk


class Utterance(Base):
    __tablename__ = "utterances"
    __table_args__ = (UniqueConstraint("business_id", "id"),)

    business_id: Mapped[UUID] = mapped_column(ForeignKey("businesses.id"))
    original_text: Mapped[str]
    language: Mapped[str | None]


class EventDraft(Base):
    __tablename__ = "event_drafts"
    __table_args__ = (
        UniqueConstraint("business_id", "id"),
        scoped_fk("utterance_id", "utterances"),
        Index(None, "business_id", "status", "created_at"),
        CheckConstraint("status IN ('pending','confirmed','rejected')", name="status"),
    )

    business_id: Mapped[UUID] = mapped_column(ForeignKey("businesses.id"))
    utterance_id: Mapped[UUID | None]
    provenance: Mapped[dict] = mapped_column(JSONB)
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(server_default="pending")


class BusinessEvent(Base):
    __tablename__ = "business_events"
    __table_args__ = (
        UniqueConstraint("business_id", "id"),
        UniqueConstraint("business_id", "idempotency_key"),
        UniqueConstraint("business_id", "draft_id"),
        UniqueConstraint("business_id", "reverses_id"),
        scoped_fk("draft_id", "event_drafts"),
        scoped_fk("product_id", "products"),
        scoped_fk("order_id", "orders"),
        scoped_fk("reverses_id", "business_events"),
        scoped_fk("related_event_id", "business_events"),
        scoped_fk("reconciliation_id", "reconciliations"),
        Index(None, "business_id", "occurred_at"),
        Index(None, "business_id", "reconciliation_id"),
        CheckConstraint("btrim(idempotency_key) <> ''", name="key"),
        CheckConstraint(
            "event_type IN ('production','opening_stock','cash_sale','credit_sale',"
            "'gift','damage','expense','credit_repayment','order_acceptance',"
            "'advance','reversal','stock_adjustment','stock_received')", name="event_type",
        ),
        CheckConstraint(
            "event_type <> 'stock_received' OR (product_id IS NOT NULL AND "
            "quantity IS NOT NULL AND amount IS NULL AND order_id IS NULL AND related_event_id IS NULL)",
            name="stock_received",
        ),
        CheckConstraint(
            "event_type <> 'stock_adjustment' OR (reconciliation_id IS NOT NULL AND "
            "product_id IS NOT NULL AND quantity IS NOT NULL AND amount IS NULL)",
            name="stock_adjustment",
        ),
        CheckConstraint(
            "(event_type = 'reversal') = (reverses_id IS NOT NULL) AND reverses_id <> id",
            name="reversal",
        ),
        CheckConstraint("quantity > 0 AND amount >= 0", name="values"),
        CheckConstraint(
            "event_type NOT IN ('production','opening_stock','cash_sale','credit_sale',"
            "'gift','damage') OR (quantity IS NOT NULL AND product_id IS NOT NULL)",
            name="movement",
        ),
        CheckConstraint(
            "event_type NOT IN ('cash_sale','credit_sale','expense','credit_repayment',"
            "'advance') OR amount IS NOT NULL", name="money",
        ),
        CheckConstraint("event_type <> 'order_acceptance' OR order_id IS NOT NULL", name="order"),
    )

    business_id: Mapped[UUID]
    draft_id: Mapped[UUID]
    product_id: Mapped[UUID | None]
    order_id: Mapped[UUID | None]
    reconciliation_id: Mapped[UUID | None]
    reverses_id: Mapped[UUID | None]
    related_event_id: Mapped[UUID | None]
    idempotency_key: Mapped[str]
    occurred_at: Mapped[datetime]
    event_type: Mapped[str]
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 3))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
