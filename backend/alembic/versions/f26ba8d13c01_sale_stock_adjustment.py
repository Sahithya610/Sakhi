"""Permit a positive adjustment only with a linked reconciliation."""
from alembic import op

revision = "f26ba8d13c01"
down_revision = "e10ad2c457ab"
branch_labels = None
depends_on = None

KINDS = ("'production','opening_stock','cash_sale','credit_sale','gift','damage',"
         "'expense','credit_repayment','order_acceptance','advance','reversal'")


def change_types(kinds):
    name = op.f("ck_business_events_event_type")
    op.drop_constraint(name, "business_events", type_="check")
    op.create_check_constraint(name, "business_events", f"event_type IN ({kinds})")


def upgrade():
    change_types(KINDS + ",'stock_adjustment'")
    op.create_check_constraint(op.f("ck_business_events_stock_adjustment"), "business_events",
                               "event_type <> 'stock_adjustment' OR (reconciliation_id IS NOT NULL AND "
                               "product_id IS NOT NULL AND quantity IS NOT NULL AND amount IS NULL)")


def downgrade():
    # PostgreSQL rejects this transaction if any adjustments already exist.
    change_types(KINDS)
    op.drop_constraint(op.f("ck_business_events_stock_adjustment"), "business_events", type_="check")
