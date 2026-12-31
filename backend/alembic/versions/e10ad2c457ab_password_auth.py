"""Optional local password credentials. Existing phone identities are unchanged."""
from alembic import op
import sqlalchemy as sa

revision = "e10ad2c457ab"
down_revision = "d92be46c710a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("username", sa.String()))
    op.add_column("users", sa.Column("password_hash", sa.String()))
    op.add_column("users", sa.Column("is_demo_account", sa.Boolean(),
                                     nullable=False, server_default=sa.false()))
    op.create_unique_constraint(op.f("uq_users_username"), "users", ["username"])
    op.create_check_constraint(op.f("ck_users_password_pair"), "users",
                               "(username IS NULL) = (password_hash IS NULL)")
    op.create_check_constraint(op.f("ck_users_username_format"), "users",
                               "username COLLATE \"C\" ~ '^[a-z0-9_]{3,32}$'")
    op.create_check_constraint(op.f("ck_users_demo_credentials"), "users",
                               "NOT is_demo_account OR username IS NOT NULL")


def downgrade() -> None:
    # Keep the protection in generated SQL as well as online migrations.
    op.execute("LOCK TABLE users IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM users WHERE username IS NOT NULL) THEN
                RAISE EXCEPTION 'Downgrade would remove founder credentials';
            END IF;
        END $$;
    """)
    for name in ("demo_credentials", "username_format", "password_pair"):
        op.drop_constraint(op.f("ck_users_" + name), "users", type_="check")
    op.drop_constraint(op.f("uq_users_username"), "users", type_="unique")
    for column in ("is_demo_account", "password_hash", "username"):
        op.drop_column("users", column)
