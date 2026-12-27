"""Opening balance confirmation and cost profile confidence."""

from alembic import op
import sqlalchemy as sa

revision = "c83f62ab10d4"
down_revision = "b714d9e36c52"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("businesses", sa.Column("opening_cash", sa.Numeric(18, 2)))
    op.add_column("businesses", sa.Column("opening_cash_confirmed_at", sa.DateTime(timezone=True)))
    op.add_column("businesses", sa.Column("opening_cash_confirmed_by", sa.Uuid()))
    op.create_foreign_key(op.f("fk_businesses_opening_cash_confirmed_by"), "businesses",
                          "users", ["opening_cash_confirmed_by"], ["id"])
    op.create_check_constraint(op.f("ck_businesses_opening_cash"), "businesses", "opening_cash >= 0")
    op.create_check_constraint(
        op.f("ck_businesses_opening_confirmation"), "businesses",
        "(opening_cash IS NULL) = (opening_cash_confirmed_at IS NULL) AND "
        "(opening_cash IS NULL) = (opening_cash_confirmed_by IS NULL)",
    )
    for flag in ("cost_estimated", "capacity_estimated"):
        op.add_column("cost_profiles", sa.Column(flag, sa.Boolean(), nullable=False, server_default="true"))


def downgrade() -> None:
    for flag in ("capacity_estimated", "cost_estimated"):
        op.drop_column("cost_profiles", flag)
    for name in ("opening_confirmation", "opening_cash"):
        op.drop_constraint(op.f("ck_businesses_" + name), "businesses", type_="check")
    op.drop_constraint(op.f("fk_businesses_opening_cash_confirmed_by"), "businesses", type_="foreignkey")
    for column in ("opening_cash_confirmed_by", "opening_cash_confirmed_at", "opening_cash"):
        op.drop_column("businesses", column)
