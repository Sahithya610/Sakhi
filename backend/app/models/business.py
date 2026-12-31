from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Numeric, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def scoped_fk(column: str, table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["business_id", column], [f"{table}.business_id", f"{table}.id"]
    )


class User(Base):
    __tablename__ = "users"

    __table_args__ = (
        CheckConstraint("(phone_number IS NULL) = (phone_verified_at IS NULL)", name="phone_verified"),
        CheckConstraint("(username IS NULL) = (password_hash IS NULL)", name="password_pair"),
        CheckConstraint("username COLLATE \"C\" ~ '^[a-z0-9_]{3,32}$'", name="username_format"),
        CheckConstraint("NOT is_demo_account OR username IS NOT NULL", name="demo_credentials"),
        CheckConstraint("phone_number ~ '^[+]91[6-9][0-9]{9}$'", name="indian_mobile"),
    )

    display_name: Mapped[str]
    username: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    is_demo_account: Mapped[bool] = mapped_column(server_default=text("false"))
    phone_number: Mapped[str | None] = mapped_column(unique=True)
    phone_verified_at: Mapped[datetime | None]


class Business(Base):
    __tablename__ = "businesses"

    __table_args__ = (
        CheckConstraint("opening_cash >= 0", name="opening_cash"),
        CheckConstraint(
            "(opening_cash IS NULL) = (opening_cash_confirmed_at IS NULL) AND "
            "(opening_cash IS NULL) = (opening_cash_confirmed_by IS NULL)",
            name="opening_confirmation",
        ),
    )

    opening_cash: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    opening_cash_confirmed_at: Mapped[datetime | None]
    opening_cash_confirmed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str]


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("business_id", "id"),
        Index("uq_products_active", "business_id", unique=True,
              postgresql_where=text("is_active")),
        CheckConstraint("btrim(unit) <> ''", name="unit"),
    )

    business_id: Mapped[UUID] = mapped_column(ForeignKey("businesses.id"))
    name: Mapped[str]
    unit: Mapped[str]
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
