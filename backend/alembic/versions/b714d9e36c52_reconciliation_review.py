"""Persist reconciliation review and confirmation metadata."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b714d9e36c52"
down_revision = "a25c3b718fd0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = "reconciliations"
    op.add_column(table, sa.Column("status", sa.String(), nullable=False, server_default="pending"))
    op.add_column(table, sa.Column("confirmed_at", sa.DateTime(timezone=True)))
    op.add_column(table, sa.Column("confirmation_key", sa.String()))
    op.add_column(table, sa.Column("review_context", postgresql.JSONB()))
    op.create_unique_constraint(
        op.f("uq_reconciliations_business_id_confirmation_key"),
        table, ["business_id", "confirmation_key"],
    )
    op.create_check_constraint(
        op.f("ck_reconciliations_status"), table,
        "status IN ('pending', 'confirmed', 'cancelled')",
    )
    op.create_check_constraint(
        op.f("ck_reconciliations_confirmation"), table,
        "(status = 'confirmed') = (confirmed_at IS NOT NULL) AND "
        "(status = 'confirmed') = (confirmation_key IS NOT NULL)",
    )


def downgrade() -> None:
    table = "reconciliations"
    op.drop_constraint(op.f("ck_reconciliations_confirmation"), table, type_="check")
    op.drop_constraint(op.f("ck_reconciliations_status"), table, type_="check")
    op.drop_constraint(op.f("uq_reconciliations_business_id_confirmation_key"), table, type_="unique")
    for name in ("review_context", "confirmation_key", "confirmed_at", "status"):
        op.drop_column(table, name)
