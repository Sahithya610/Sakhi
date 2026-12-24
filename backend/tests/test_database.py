from io import StringIO
from unittest.mock import MagicMock

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from pydantic import ValidationError

import app.models
from app.core.config import Settings
from app.database import session
from app.database.base import Base


def test_url():
    password = "test@:/#%?"
    settings = Settings(_env_file=None, db_password=password, db_name="example")
    url = settings.database_url()
    assert url.drivername == "postgresql+psycopg"
    assert url.database == "example"
    assert url.password == password
    assert password not in repr(settings) + str(url)


def test_config_validation():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, db_port=65536)
    with pytest.raises(ValueError, match="DB_PASSWORD"):
        Settings(_env_file=None, db_password="").database_url()


@pytest.mark.parametrize("name", [None, "", "sakhi_db", "ownbooks", "ownbooks_test"])
def test_unsafe_targets(name):
    settings = Settings(_env_file=None, test_db_name=name)
    with pytest.raises(ValueError, match="separate"):
        settings.database_url(testing=True)


def test_test_target():
    settings = Settings(_env_file=None, db_password="dummy", db_name="example",
                        test_db_name="sakhi_test")
    assert settings.database_url(testing=True).database == "sakhi_test"
    settings.db_name = "sakhi_test"
    with pytest.raises(ValueError):
        settings.database_url(testing=True)


def test_session_cleanup(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(session, "session_factory", lambda: factory)
    dependency = session.get_db()
    db = next(dependency)
    with pytest.raises(RuntimeError):
        dependency.throw(RuntimeError())
    db.rollback.assert_called_once()
    factory.return_value.__exit__.assert_called_once()


def test_metadata():
    tables = Base.metadata.tables
    assert len(tables) == 13
    assert {"otp_challenges", "auth_sessions", "auth_rate_buckets"} <= set(tables)
    for table in tables.values():
        assert table.c.id.primary_key and isinstance(table.c.id.type, sa.Uuid)
        assert table.c.created_at.type.timezone
    events = tables["business_events"]
    assert events.c.occurred_at.type.timezone
    for column in [events.c.amount, tables["orders"].c.unit_selling_price,
                   tables["cost_profiles"].c.batch_material_cost]:
        assert column.type.asdecimal and column.type.scale == 2
    unique = {tuple(c.columns.keys()) for c in events.constraints
              if isinstance(c, sa.UniqueConstraint)}
    for key in ["draft_id", "idempotency_key", "reverses_id"]:
        assert ("business_id", key) in unique
    for fk in events.foreign_key_constraints:
        assert fk.column_keys[0] == "business_id"
        assert fk.elements[0].column.name == "business_id"
    active, = tables["products"].indexes
    assert active.unique and str(active.dialect_options["postgresql"]["where"]) == "is_active"


def test_offline_migration():
    output = StringIO()
    cfg = Config("alembic.ini", output_buffer=output)
    command.upgrade(cfg, "head", sql=True)
    command.downgrade(cfg, "head:base", sql=True)
    sql = output.getvalue()
    for table in Base.metadata.sorted_tables:
        assert f"CREATE TABLE {table.name} (" in sql
        assert f"DROP TABLE {table.name};" in sql
        for obj in table.constraints | table.indexes:
            assert obj.name in sql
