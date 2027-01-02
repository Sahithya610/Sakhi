"""Allow stock receipts without treating them as production or a count correction."""
from alembic import op

revision = "a51c81e7f302"
down_revision = "f26ba8d13c01"
branch_labels = depends_on = None

KINDS = ("'production','opening_stock','cash_sale','credit_sale','gift','damage',"
         "'expense','credit_repayment','order_acceptance','advance','reversal','stock_adjustment'")


def change_types(kinds):
    name = op.f("ck_business_events_event_type")
    op.drop_constraint(name, "business_events", type_="check")
    op.create_check_constraint(name, "business_events", f"event_type IN ({kinds})")


def upgrade():
    change_types(KINDS + ",'stock_received'")
    op.create_check_constraint(
        op.f("ck_business_events_stock_received"), "business_events",
        "event_type <> 'stock_received' OR (product_id IS NOT NULL AND "
        "quantity IS NOT NULL AND amount IS NULL AND order_id IS NULL AND related_event_id IS NULL)",
    )


def downgrade():
    # Fail transactionally if there are receipts. Never rewrite the ledger.
    change_types(KINDS)
    op.drop_constraint(op.f("ck_business_events_stock_received"), "business_events", type_="check")

