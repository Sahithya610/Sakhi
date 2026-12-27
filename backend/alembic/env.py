from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import app.models  # Register all mapped tables.
from app.core.config import Settings
from app.database.base import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)


def migrate(**options):
    context.configure(target_metadata=Base.metadata, **options)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    migrate(dialect_name="postgresql", literal_binds=True)
elif config.attributes.get("connection") is not None:
    migrate(connection=config.attributes["connection"])
else:
    engine = create_engine(
        Settings().database_url(), poolclass=pool.NullPool, hide_parameters=True
    )
    with engine.connect() as connection:
        migrate(connection=connection)
