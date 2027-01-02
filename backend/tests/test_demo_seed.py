"""Only synthetic founders in the opt-in, isolated PostgreSQL test schemas."""
import secrets
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import app
from app.models import User
from app.seed_demo import SeedRefused, seed_demo
from app.services.auth import hash_password
from app.services.transactions import LedgerService
from tests.test_auth_postgres import BASE, browser, cfg, login, phone, writers
from tests.test_ledger_postgres import post
from tests.test_postgres import connection


def demo_settings(**changes):
    options = dict(environment="development", local_password_auth=True,
                   demo_account_enabled=True, db_host="127.0.0.1",
                   otp_digest_secret=secrets.token_hex(32))
    return Settings(_env_file=None, **{**options, **changes})


@pytest.mark.parametrize("changes", [
    {"environment": "production"}, {"environment": "staging"}, {"environment": "test"},
    {"local_password_auth": False}, {"db_host": "db.example.org"},
    {"cors_origins": ["https://other.example"]},
])
def test_reject_unsafe_settings(changes):
    with pytest.raises(ValidationError):
        demo_settings(**changes)


def test_seed_disabled_before_database_access():
    with pytest.raises(SeedRefused):
        seed_demo(None, demo_settings(demo_account_enabled=False))


def test_seed_never_claims_another_founder(connection):
    with Session(connection, join_transaction_mode="create_savepoint") as db:
        digest = hash_password(secrets.token_urlsafe(24))
        with db.begin():
            owner = User(username="admin", password_hash=digest, display_name="Original")
            db.add(owner)
            db.flush()
            original = owner.id
        with pytest.raises(SeedRefused):
            seed_demo(db, demo_settings())
        db.expire_all()
        user = db.get(User, original)
        assert not user.is_demo_account and user.password_hash == digest
        assert user.display_name == "Original"


def test_demo_is_an_isolated_founder_and_seed_is_idempotent(browser, writers, cfg):
    client, box = browser
    cfg.environment = "development"
    cfg.local_password_auth = cfg.demo_account_enabled = True
    app.state.password_demo = True
    credentials = {"username": "admin", "password": "admin"}
    register = BASE + "/auth/register"
    assert client.post(register, json=credentials).status_code == 422
    reserved = {"username": " AdMiN ", "password": secrets.token_urlsafe(24)}
    assert client.post(register, json=reserved).status_code == 409
    with writers() as db:
        assert seed_demo(db, cfg)
        user = db.scalar(select(User).filter_by(username="admin"))
        owner, digest = user.id, user.password_hash
        assert user.is_demo_account and digest.startswith("$argon2id$")

    path = BASE + "/auth/login"
    response = client.post(path, json=credentials)
    assert response.status_code == 200
    identity = response.json()
    assert UUID(identity["user_id"]) == owner and identity["onboarding_required"]
    headers = {"X-CSRF-Token": identity["csrf_token"]}
    shop = BASE + "/businesses"
    assert client.post(shop, json={"name": "Demo shop"}).status_code == 403
    assert client.post(shop, json={"name": "Demo shop"}, headers=headers).status_code == 201
    assert client.post(BASE + "/products", headers=headers,
                       json={"name": "Pickle", "unit": "jar"}).status_code == 201
    with writers() as db:
        post(LedgerService(db, owner), "opening_stock", quantity=10)
    records = client.get(BASE + "/events")
    assert records.status_code == 200
    assert client.post(BASE + "/auth/logout", headers=headers).status_code == 204

    other, _ = login(client, box, phone())
    assert other["user_id"] != identity["user_id"]
    other_headers = {"X-CSRF-Token": other["csrf_token"]}
    assert client.get(shop + "/me", headers={"X-User-ID": str(owner)}).status_code == 404
    assert client.post(shop, headers=other_headers, json={"name": "Other shop"}).status_code == 201
    with writers() as db:
        assert not seed_demo(db, cfg)
        assert not seed_demo(db, cfg)
        assert db.get(User, owner).password_hash == digest
    assert client.get(shop + "/me").json()["name"] == "Other shop"
    assert client.post(BASE + "/auth/logout", headers=other_headers).status_code == 204
    returned = client.post(path, json=credentials).json()
    assert returned["user_id"] == str(owner) and not returned["onboarding_required"]
    assert client.get(shop + "/me").json()["name"] == "Demo shop"
    assert client.get(BASE + "/events").json() == records.json()
    cfg.demo_account_enabled = False
    assert client.get(BASE + "/auth/me").status_code == 401
    assert client.post(path, json=credentials).status_code == 401
