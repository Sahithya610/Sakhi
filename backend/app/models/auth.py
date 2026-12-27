from datetime import datetime
from uuid import UUID

from sqlalchemy import ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"
    __table_args__ = (
        Index("uq_open_phone", "phone_number", unique=True,
              postgresql_where=text("closed_at IS NULL")),
        Index(None, "phone_number", "created_at"),
    )

    phone_number: Mapped[str]
    digest: Mapped[bytes]
    expires_at: Mapped[datetime] = mapped_column(index=True)
    resend_at: Mapped[datetime]
    attempts: Mapped[int] = mapped_column(default=0)
    closed_at: Mapped[datetime | None]
    consumed_at: Mapped[datetime | None]
    sms_sent: Mapped[bool]
    whatsapp_sent: Mapped[bool]


class RateBucket(Base):
    __tablename__ = "auth_rate_buckets"

    key_hash: Mapped[bytes] = mapped_column(unique=True)
    window_start: Mapped[datetime] = mapped_column(index=True)
    hits: Mapped[int]


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)
    revoked_at: Mapped[datetime | None]
