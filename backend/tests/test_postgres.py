from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Business, BusinessEvent, EventDraft, Product, User, Utterance


@pytest.fixture(scope="module")
def connection():
    settings = Settings()
    if not settings.test_db_name:
        pytest.skip("Set TEST_DB_NAME=sakhi_test to opt into PostgreSQL tests")
    engine = create_engine(settings.database_url(testing=True), hide_parameters=True)
    try:
        with engine.connect() as conn:
            with conn.begin() as transaction:
                if conn.scalar(text("SELECT current_database()")) != "sakhi_test":
                    pytest.fail("Unexpected test database")
                schema = "test_" + uuid4().hex
                conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                config = Config("alembic.ini")
                config.attributes["connection"] = conn
                command.upgrade(config, "head")
                yield conn
                transaction.rollback()
    finally:
        engine.dispose()


@pytest.fixture
def db(connection):
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        yield session


def insert(db, row):
    db.add(row)
    db.flush()
    return row.id


@pytest.fixture
def business(db):
    owner = insert(db, User(display_name="Test"))
    return insert(db, Business(owner_id=owner, name="Test"))


def test_connectivity(db):
    assert db.scalar(text("SELECT current_database()")) == "sakhi_test"
    assert db.scalar(text("SHOW server_encoding")) == "UTF8"


def test_crud_telugu(db, business):
    value = "నేడు 5 బాక్సులు sold"
    key = insert(db, Utterance(business_id=business, original_text=value))
    db.expire_all()
    row = db.get(Utterance, key)
    assert row.original_text == value
    row.language = "mixed"
    db.flush()
    db.refresh(row)
    assert row.language == "mixed"
    db.delete(row)
    db.flush()
    assert db.get(Utterance, key) is None


def test_fk_and_rollback(db, business):
    with pytest.raises(IntegrityError) as error:
        insert(db, Business(owner_id=uuid4(), name="Invalid"))
    assert error.value.orig.sqlstate == "23503"
    db.rollback()
    assert db.get(Business, business) is None


def test_cross_business(db, business):
    other = insert(db, Business(owner_id=db.get(Business, business).owner_id, name="Other"))
    source = insert(db, Utterance(business_id=other, original_text="test"))
    with pytest.raises(IntegrityError) as error:
        insert(db, EventDraft(business_id=business, utterance_id=source, payload={}, provenance={}))
    assert error.value.orig.sqlstate == "23503"


def test_active_product(db, business):
    insert(db, Product(business_id=business, name="A", unit="box"))
    with pytest.raises(IntegrityError) as error:
        insert(db, Product(business_id=business, name="B", unit="box"))
    assert error.value.orig.diag.constraint_name == "uq_products_active"


def event(db, business, key, draft=None, target=None):
    draft = draft or insert(db, EventDraft(
        business_id=business, payload={}, provenance={}, status="confirmed"
    ))
    return insert(db, BusinessEvent(
        business_id=business, draft_id=draft, idempotency_key=key,
        occurred_at=datetime.now(UTC), reverses_id=target,
        event_type="reversal" if target else "expense",
        amount=None if target else Decimal("900719925474099.31"),
    ))


def test_precision(db, business):
    key = event(db, business, "first")
    db.expire_all()
    assert db.get(BusinessEvent, key).amount == Decimal("900719925474099.31")


@pytest.mark.parametrize("field", ["draft_id", "idempotency_key", "reverses_id"])
def test_duplicate(db, business, field):
    original = event(db, business, "first")
    draft = db.get(BusinessEvent, original).draft_id if field == "draft_id" else None
    key = "first" if field == "idempotency_key" else "second"
    target = original if field == "reverses_id" else None
    if target:
        event(db, business, "reverse", target=target)
    with pytest.raises(IntegrityError) as error:
        event(db, business, key, draft, target)
    assert error.value.orig.diag.constraint_name == f"uq_business_events_business_id_{field}"
