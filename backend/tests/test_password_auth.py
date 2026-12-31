"""Use only the existing isolated PostgreSQL writers fixture and synthetic users."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import secrets
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import select, text

from app.core.config import Settings
from app.main import app
from app.models import AuthSession, User
from app.schemas.auth import PasswordRegister
from app.services.auth import AuthService, token_hash
from app.services.ledger import LedgerError
from tests.test_auth_postgres import BASE, IP, ORIGIN, browser, cfg, writers
from tests.test_conversation_postgres import provider, source

REGISTER = BASE + "/auth/register"
LOGIN = BASE + "/auth/login"
ME = BASE + "/auth/me"
SHOP = BASE + "/businesses"
LOGOUT = BASE + "/auth/logout"


def credentials(name="First_Founder"):
    return {"username": name, "password": secrets.token_urlsafe(24)}


def csrf(response):
    return {"X-CSRF-Token": response.json()["csrf_token"]}


@pytest.fixture
def local(browser, cfg):
    client, _ = browser
    cfg.otp_provider = "disabled"
    cfg.local_password_auth = True
    app.state.password_demo = True
    app.state.delivery = None
    return client


@pytest.mark.parametrize("overrides", [
    {"environment": "production"}, {"environment": "staging"}, {"otp_digest_secret": ""},
    {"cors_origins": ["https://external.example"]},
])
def test_password_settings(overrides):
    args = dict(local_password_auth=True, otp_digest_secret=secrets.token_hex(32),
                cors_origins=[ORIGIN], otp_provider="disabled")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**args, **overrides})


@pytest.mark.parametrize("changes", [
    {"username": "a"}, {"username": "x y"}, {"username": "a" * 33},
    {"username": "abc!"}, {"password": "too short"}, {"password": " " * 20},
    {"password": "x" * 129}, {"is_demo_account": True}, {"owner_id": "forged"},
])
def test_input_validation(changes):
    with pytest.raises(ValidationError):
        PasswordRegister(**{**credentials(), **changes})


def test_requires_explicit_local_launcher(browser, cfg):
    client, _ = browser
    for route in [REGISTER, LOGIN]:
        assert client.post(route, json=credentials()).status_code == 503
    cfg.local_password_auth = True
    assert client.post(REGISTER, json=credentials()).status_code == 503


def test_local_boundary(local):
    assert local.post(BASE + "/auth/request-otp", json={"phone_number": "9876543210"}).status_code == 503
    for url in (REGISTER, LOGIN):
        for headers, expected in [({"Origin": "https://other.example"}, 403),
                                  ({"X-Forwarded-For": IP}, 503), ({"Host": "other.example"}, 503)]:
            assert local.post(url, json=credentials(), headers=headers).status_code == expected
    assert local.post(REGISTER, json=credentials(" Admin ")).status_code == 409
    invalid = local.post(REGISTER, json={"username": "bad", "password": "redacted"})
    assert invalid.status_code == 422 and "redacted" not in invalid.text


def test_password_lifecycle_and_isolation(local, writers, provider):
    body = credentials(" FIRST_Founder ")
    first = local.post(REGISTER, json=body)
    assert first.status_code == 201
    identity = first.json()
    assert identity["onboarding_required"] and identity["display_name"] == "first_founder"
    assert identity["phone_number"] is None and identity["phone_verified_at"] is None
    assert "password" not in first.text and body["password"] not in first.text
    assert "HttpOnly" in first.headers["set-cookie"] and first.headers["cache-control"] == "no-store"
    with writers() as db:
        user = db.get(User, UUID(identity["user_id"]))
        assert not user.is_demo_account and user.password_hash.startswith("$argon2id$")
    assert local.get(ME).json() == identity
    assert local.post(REGISTER, json=credentials("first_founder")).status_code == 409
    headers = csrf(first)
    assert local.post(SHOP, json={"name": "Test"}).status_code == 403
    assert local.post(SHOP, json={"name": "Test"}, headers=headers).status_code == 201
    assert local.post(BASE + "/products", json={"name": "Pickle", "unit": "jar"}, headers=headers).status_code == 201
    url, _ = source((local, headers, None))
    review = local.post(url, json={}, headers=headers)
    assert review.status_code == 200 and review.json()["drafts"][0]["status"] == "pending"
    assert local.post(LOGOUT).status_code == 403
    assert local.post(LOGOUT, headers=headers).status_code == 204
    assert local.get(ME).status_code == 401
    second = local.post(REGISTER, json=credentials("other_founder"))
    assert second.status_code == 201
    assert local.get(SHOP + "/me", headers={"X-User-ID": identity["user_id"]}).status_code == 404
    assert local.post(LOGOUT, headers=csrf(second)).status_code == 204
    wrong = local.post(LOGIN, json=credentials())
    missing = local.post(LOGIN, json=credentials("unknown"))
    assert wrong.status_code == missing.status_code == 401 and wrong.json() == missing.json()
    returned = local.post(LOGIN, json={**body, "username": "first_founder"})
    assert returned.status_code == 200 and returned.json()["user_id"] == identity["user_id"]
    assert not returned.json()["onboarding_required"] and csrf(returned) != headers
    assert local.get(SHOP + "/me").json()["name"] == "Test"
    assert local.post(LOGOUT, headers=headers).status_code == 403


@pytest.mark.parametrize("setting", ["register_ip_limit", "login_username_limit", "login_ip_limit"])
def test_password_limits(local, cfg, setting):
    setattr(cfg, setting, 1)
    register = setting == "register_ip_limit"
    route = REGISTER if register else LOGIN
    assert local.post(route, json=credentials("limit_founder")).status_code == (201 if register else 401)
    name = "LIMIT_FOUNDER" if setting == "login_username_limit" else "another"
    assert local.post(route, json=credentials(name)).status_code == 429


def test_concurrent_registration(writers, cfg):
    cfg.local_password_auth = True
    barrier = Barrier(2)

    def attempt(name):
        with writers() as db:
            barrier.wait(timeout=10)
            try:
                AuthService(db, cfg, None).register(PasswordRegister(**credentials(name)), IP)
                return 201
            except LedgerError as error:
                return error.status

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(attempt, ["Founder", "FOUNDER"])) == [201, 409]


def test_password_deletion_requires_recent_login(local, writers):
    body = credentials("delete_founder")
    first = local.post(REGISTER, json=body)
    assert first.status_code == 201
    token = local.cookies.get("__Host-sakhi")
    with writers() as db, db.begin():
        row = db.scalar(select(AuthSession).filter_by(token_hash=token_hash(token)))
        row.created_at = datetime.now(UTC) - timedelta(minutes=6)

    def erase(headers):
        return local.request("DELETE", BASE + "/users/me", headers=headers,
                             json={"confirmation": "DELETE MY ACCOUNT"})

    assert erase(csrf(first)).status_code == 403
    recent = local.post(LOGIN, json=body)
    assert erase({}).status_code == 403
    assert erase(csrf(recent)).status_code == 204
    assert local.get(ME).status_code == 401
    assert local.post(LOGIN, json=body).status_code == 401


def test_upgrade_preserves_existing_phone_business(writers):
    owner, shop = uuid4(), uuid4()
    with writers() as db:
        # All schema and data changes are rolled back when this session closes.
        conn = db.connection()
        schema = "password_upgrade_" + uuid4().hex
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
        conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
        config = Config("alembic.ini")
        config.attributes["connection"] = conn
        command.upgrade(config, "d92be46c710a")
        conn.execute(text("""
            INSERT INTO users (id, display_name, phone_number, phone_verified_at)
            VALUES (:owner, 'Existing', '+919876543210', now())
        """), {"owner": owner})
        conn.execute(text("""
            INSERT INTO businesses (id, owner_id, name) VALUES (:shop, :owner, 'Existing shop')
        """), {"shop": shop, "owner": owner})
        command.upgrade(config, "head")
        row = conn.execute(text("""
            SELECT u.id, b.id, b.name, u.phone_number, u.username, u.password_hash, u.is_demo_account
            FROM users u JOIN businesses b ON b.owner_id = u.id
        """)).one()
        assert tuple(row) == (owner, shop, "Existing shop", "+919876543210", None, None, False)
