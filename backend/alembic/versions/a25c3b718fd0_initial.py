"""Initial Sakhi schema."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a25c3b718fd0"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('users',
        sa.Column('display_name', sa.String(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_users'))
    )
    op.create_table('businesses',
        sa.Column('owner_id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], name=op.f('fk_businesses_owner_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_businesses'))
    )
    op.create_index(op.f('ix_businesses_owner_id'), 'businesses', ['owner_id'], unique=False)
    op.create_table('products',
        sa.Column('business_id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('unit', sa.String(), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("btrim(unit) <> ''", name=op.f('ck_products_unit')),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], name=op.f('fk_products_business_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_products')),
        sa.UniqueConstraint('business_id', 'id', name=op.f('uq_products_business_id_id'))
    )
    op.create_index('uq_products_active', 'products', ['business_id'], unique=True, postgresql_where=sa.text('is_active'))
    op.create_table('utterances',
        sa.Column('business_id', sa.Uuid(), nullable=False),
        sa.Column('original_text', sa.String(), nullable=False),
        sa.Column('language', sa.String(), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], name=op.f('fk_utterances_business_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_utterances')),
        sa.UniqueConstraint('business_id', 'id', name=op.f('uq_utterances_business_id_id'))
    )
    op.create_table('cost_profiles',
        sa.Column('business_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=False),
        sa.Column('batch_quantity', sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column('batch_material_cost', sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column('daily_capacity', sa.Numeric(precision=18, scale=3), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('batch_material_cost >= 0', name=op.f('ck_cost_profiles_cost')),
        sa.CheckConstraint('batch_quantity > 0', name=op.f('ck_cost_profiles_batch')),
        sa.CheckConstraint('daily_capacity > 0', name=op.f('ck_cost_profiles_capacity')),
        sa.ForeignKeyConstraint(['business_id', 'product_id'], ['products.business_id', 'products.id'], name=op.f('fk_cost_profiles_business_id_product_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_cost_profiles'))
    )
    op.create_index(op.f('ix_cost_profiles_business_id_product_id_created_at'), 'cost_profiles', ['business_id', 'product_id', 'created_at'], unique=False)
    op.create_table('event_drafts',
        sa.Column('business_id', sa.Uuid(), nullable=False),
        sa.Column('utterance_id', sa.Uuid(), nullable=True),
        sa.Column('provenance', postgresql.JSONB(), nullable=False),
        sa.Column('payload', postgresql.JSONB(), nullable=False),
        sa.Column('status', sa.String(), server_default='pending', nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('pending','confirmed','rejected')", name=op.f('ck_event_drafts_status')),
        sa.ForeignKeyConstraint(['business_id', 'utterance_id'], ['utterances.business_id', 'utterances.id'], name=op.f('fk_event_drafts_business_id_utterance_id')),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], name=op.f('fk_event_drafts_business_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_event_drafts')),
        sa.UniqueConstraint('business_id', 'id', name=op.f('uq_event_drafts_business_id_id'))
    )
    op.create_index(op.f('ix_event_drafts_business_id_status_created_at'), 'event_drafts', ['business_id', 'status', 'created_at'], unique=False)
    op.create_table('orders',
        sa.Column('business_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=False),
        sa.Column('quantity', sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column('unit_selling_price', sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column('deadline', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(), server_default='pending', nullable=False),
        sa.Column('feasibility_snapshot', postgresql.JSONB(), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('pending','accepted','fulfilled','cancelled')", name=op.f('ck_orders_status')),
        sa.CheckConstraint('quantity > 0', name=op.f('ck_orders_quantity')),
        sa.CheckConstraint('unit_selling_price >= 0', name=op.f('ck_orders_price')),
        sa.ForeignKeyConstraint(['business_id', 'product_id'], ['products.business_id', 'products.id'], name=op.f('fk_orders_business_id_product_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_orders')),
        sa.UniqueConstraint('business_id', 'id', name=op.f('uq_orders_business_id_id'))
    )
    op.create_index(op.f('ix_orders_business_id_status_deadline'), 'orders', ['business_id', 'status', 'deadline'], unique=False)
    op.create_table('stock_observations',
        sa.Column('business_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=False),
        sa.Column('quantity', sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('quantity >= 0', name=op.f('ck_stock_observations_quantity')),
        sa.ForeignKeyConstraint(['business_id', 'product_id'], ['products.business_id', 'products.id'], name=op.f('fk_stock_observations_business_id_product_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_stock_observations')),
        sa.UniqueConstraint('business_id', 'id', name=op.f('uq_stock_observations_business_id_id'))
    )
    op.create_index(op.f('ix_stock_observations_business_id_product_id_observed_at'), 'stock_observations', ['business_id', 'product_id', 'observed_at'], unique=False)
    op.create_table('reconciliations',
        sa.Column('business_id', sa.Uuid(), nullable=False),
        sa.Column('observation_id', sa.Uuid(), nullable=False),
        sa.Column('discrepancy', sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column('explanation', sa.String(), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['business_id', 'observation_id'], ['stock_observations.business_id', 'stock_observations.id'], name=op.f('fk_reconciliations_business_id_observation_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_reconciliations')),
        sa.UniqueConstraint('business_id', 'id', name=op.f('uq_reconciliations_business_id_id'))
    )
    op.create_index(op.f('ix_reconciliations_business_id_observation_id'), 'reconciliations', ['business_id', 'observation_id'], unique=False)
    op.create_table('business_events',
        sa.Column('business_id', sa.Uuid(), nullable=False),
        sa.Column('draft_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=True),
        sa.Column('order_id', sa.Uuid(), nullable=True),
        sa.Column('reconciliation_id', sa.Uuid(), nullable=True),
        sa.Column('reverses_id', sa.Uuid(), nullable=True),
        sa.Column('related_event_id', sa.Uuid(), nullable=True),
        sa.Column('idempotency_key', sa.String(), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('event_type', sa.String(), nullable=False),
        sa.Column('quantity', sa.Numeric(precision=18, scale=3), nullable=True),
        sa.Column('amount', sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("(event_type = 'reversal') = (reverses_id IS NOT NULL) AND reverses_id <> id", name=op.f('ck_business_events_reversal')),
        sa.CheckConstraint("btrim(idempotency_key) <> ''", name=op.f('ck_business_events_key')),
        sa.CheckConstraint("event_type <> 'order_acceptance' OR order_id IS NOT NULL", name=op.f('ck_business_events_order')),
        sa.CheckConstraint("event_type IN ('production','opening_stock','cash_sale','credit_sale','gift','damage','expense','credit_repayment','order_acceptance','advance','reversal')", name=op.f('ck_business_events_event_type')),
        sa.CheckConstraint("event_type NOT IN ('cash_sale','credit_sale','expense','credit_repayment','advance') OR amount IS NOT NULL", name=op.f('ck_business_events_money')),
        sa.CheckConstraint("event_type NOT IN ('production','opening_stock','cash_sale','credit_sale','gift','damage') OR (quantity IS NOT NULL AND product_id IS NOT NULL)", name=op.f('ck_business_events_movement')),
        sa.CheckConstraint('quantity > 0 AND amount >= 0', name=op.f('ck_business_events_values')),
        sa.ForeignKeyConstraint(['business_id', 'draft_id'], ['event_drafts.business_id', 'event_drafts.id'], name=op.f('fk_business_events_business_id_draft_id')),
        sa.ForeignKeyConstraint(['business_id', 'order_id'], ['orders.business_id', 'orders.id'], name=op.f('fk_business_events_business_id_order_id')),
        sa.ForeignKeyConstraint(['business_id', 'product_id'], ['products.business_id', 'products.id'], name=op.f('fk_business_events_business_id_product_id')),
        sa.ForeignKeyConstraint(['business_id', 'reconciliation_id'], ['reconciliations.business_id', 'reconciliations.id'], name=op.f('fk_business_events_business_id_reconciliation_id')),
        sa.ForeignKeyConstraint(['business_id', 'related_event_id'], ['business_events.business_id', 'business_events.id'], name=op.f('fk_business_events_business_id_related_event_id')),
        sa.ForeignKeyConstraint(['business_id', 'reverses_id'], ['business_events.business_id', 'business_events.id'], name=op.f('fk_business_events_business_id_reverses_id')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_business_events')),
        sa.UniqueConstraint('business_id', 'draft_id', name=op.f('uq_business_events_business_id_draft_id')),
        sa.UniqueConstraint('business_id', 'id', name=op.f('uq_business_events_business_id_id')),
        sa.UniqueConstraint('business_id', 'idempotency_key', name=op.f('uq_business_events_business_id_idempotency_key')),
        sa.UniqueConstraint('business_id', 'reverses_id', name=op.f('uq_business_events_business_id_reverses_id'))
    )
    op.create_index(op.f('ix_business_events_business_id_occurred_at'), 'business_events', ['business_id', 'occurred_at'], unique=False)
    op.create_index(op.f('ix_business_events_business_id_reconciliation_id'), 'business_events', ['business_id', 'reconciliation_id'], unique=False)


def downgrade() -> None:
    op.drop_table("business_events")
    op.drop_table("reconciliations")
    op.drop_table("stock_observations")
    op.drop_table("orders")
    op.drop_table("event_drafts")
    op.drop_table("cost_profiles")
    op.drop_table("utterances")
    op.drop_table("products")
    op.drop_table("businesses")
    op.drop_table("users")
