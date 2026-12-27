"""Verified mobile identity, short-lived challenges, throttling and sessions."""
from alembic import op
import sqlalchemy as sa

revision = "d92be46c710a"
down_revision = "c83f62ab10d4"
branch_labels = None
depends_on = None


def identity():
    return (
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def upgrade() -> None:
    timestamp = sa.DateTime(timezone=True)
    op.add_column("users", sa.Column("phone_number", sa.String()))
    op.add_column("users", sa.Column("phone_verified_at", timestamp))
    op.create_unique_constraint(op.f("uq_users_phone_number"), "users", ["phone_number"])
    op.create_check_constraint(op.f("ck_users_phone_verified"), "users",
                               "(phone_number IS NULL) = (phone_verified_at IS NULL)")
    op.create_check_constraint(op.f("ck_users_indian_mobile"), "users",
                               "phone_number ~ '^[+]91[6-9][0-9]{9}$'")
    op.create_table(
        "otp_challenges", *identity(),
        sa.Column("phone_number", sa.String(), nullable=False),
        sa.Column("digest", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", timestamp, nullable=False),
        sa.Column("resend_at", timestamp, nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("closed_at", timestamp),
        sa.Column("consumed_at", timestamp),
        sa.Column("sms_sent", sa.Boolean(), nullable=False),
        sa.Column("whatsapp_sent", sa.Boolean(), nullable=False),
    )
    op.create_index("uq_open_phone", "otp_challenges", ["phone_number"], unique=True,
                    postgresql_where=sa.text("closed_at IS NULL"))
    op.create_index("ix_otp_challenges_phone_number_created_at", "otp_challenges",
                    ["phone_number", "created_at"])
    op.create_index("ix_otp_challenges_expires_at", "otp_challenges", ["expires_at"])
    op.create_table(
        "auth_rate_buckets", *identity(),
        sa.Column("key_hash", sa.LargeBinary(), nullable=False, unique=True),
        sa.Column("window_start", timestamp, nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False),
    )
    op.create_index("ix_auth_rate_buckets_window_start", "auth_rate_buckets", ["window_start"])
    op.create_table(
        "auth_sessions", *identity(),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False, unique=True),
        sa.Column("expires_at", timestamp, nullable=False),
        sa.Column("revoked_at", timestamp),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])


def downgrade() -> None:
    for table in ("auth_sessions", "auth_rate_buckets", "otp_challenges"):
        op.drop_table(table)
    op.drop_constraint(op.f("ck_users_indian_mobile"), "users", type_="check")
    op.drop_constraint(op.f("ck_users_phone_verified"), "users", type_="check")
    op.drop_constraint(op.f("uq_users_phone_number"), "users", type_="unique")
    op.drop_column("users", "phone_verified_at")
    op.drop_column("users", "phone_number")
