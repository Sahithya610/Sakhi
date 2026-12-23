"""All connections use the existing checked sakhi_test random-schema fixture."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from itertools import count
import secrets
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from starlette.datastructures import State

from app.api.access import database, trusted_owner
from app.core.config import Settings
from app.main import app, settings
from app.models import AuthSession, OtpChallenge, User
from app.schemas.auth import OtpRequest, OtpVerify
from app.services.auth import AuthService, token_hash
from app.services.delivery import SimulatedDelivery
from app.services.ledger import LedgerError
from tests.test_ledger_postgres import writers

BASE = settings.api_prefix
IP = "127.0.0.1"
ORIGIN = "https://127.0.0.1:5173"
numbers = count()


def phone():
    return OtpRequest(phone_number=f"98765432{next(numbers):02d}")


@pytest.fixture
def cfg():
    return Settings(_env_file=None, environment="test", otp_provider="simulated",
                    otp_digest_secret=secrets.token_hex(32), cookie_secure=True,
                    cors_origins=[ORIGIN], cookie_samesite="none")


class Capture(SimulatedDelivery):
    def __init__(self, fail=()):
        super().__init__()
        self.fail = fail
        self.calls = {}

    def send(self, channel, number, challenge_id, code, expires_at):
        self.calls[channel] = code
        if channel in self.fail:
            raise RuntimeError("provider failed")
        return super().send(channel, number, challenge_id, code, expires_at)


def issue(service, number):
    challenge = service.request(number, IP)
    return OtpVerify(challenge_id=challenge.challenge_id, otp=service.delivery.take(challenge.challenge_id))


def cooldown_elapsed(db, key):
    with db.begin():
        db.get(OtpChallenge, key).resend_at = datetime.now(UTC) - timedelta(seconds=1)


@pytest.mark.parametrize("fail", [(), ("sms",), ("whatsapp",), ("sms", "whatsapp")])
def test_delivery_outcomes(writers, cfg, fail):
    capture = Capture(fail)
    with writers() as db:
        auth = AuthService(db, cfg, capture)
        number = phone()
        if len(fail) == 2:
            with pytest.raises(LedgerError) as error:
                auth.request(number, IP)
            assert error.value.status == 503
            with db.begin():
                row = db.scalar(select(OtpChallenge).filter_by(phone_number=number.phone_number))
                assert row.closed_at and not row.sms_sent and not row.whatsapp_sent
                assert db.scalar(select(User).filter_by(phone_number=number.phone_number)) is None
        else:
            challenge = auth.request(number, IP)
            assert challenge.sms_sent == ("sms" not in fail)
            assert challenge.whatsapp_sent == ("whatsapp" not in fail)
            value = capture.take(challenge.challenge_id)
            assert "otp" not in challenge.model_dump()
            with db.begin():
                row = db.get(OtpChallenge, challenge.challenge_id)
                assert row.digest != value.encode() and len(row.digest) == 32
                assert row.digest == auth.digest(f"otp:{row.id}", value)
                assert db.scalar(select(User).filter_by(phone_number=number.phone_number)) is None
            user, token = auth.verify(OtpVerify(challenge_id=challenge.challenge_id, otp=value), IP)
            assert user.onboarding_required
            with db.begin():
                session = db.scalar(select(AuthSession).filter_by(user_id=user.user_id))
                assert session.token_hash == token_hash(token) and session.token_hash != token.encode()
        assert capture.calls["sms"] == capture.calls["whatsapp"]


def test_resend_attempts_and_expiry(writers, cfg):
    with writers() as db:
        auth = AuthService(db, cfg, Capture())
        number = phone()
        original = issue(auth, number)
        with pytest.raises(LedgerError) as cooldown:
            auth.request(number, IP)
        assert cooldown.value.status == 429
        cooldown_elapsed(db, original.challenge_id)
        new = issue(auth, number)
        with pytest.raises(LedgerError):
            auth.verify(original, IP)
        wrong = str((int(new.otp.get_secret_value()) + 1) % 1000000).zfill(6)
        for _ in range(cfg.otp_max_attempts):
            with pytest.raises(LedgerError):
                auth.verify(OtpVerify(challenge_id=new.challenge_id, otp=wrong), IP)
        with db.begin():
            row = db.get(OtpChallenge, new.challenge_id)
            assert row.attempts == cfg.otp_max_attempts and row.closed_at is not None
        with pytest.raises(LedgerError):
            auth.verify(new, IP)
        expired = issue(auth, phone())
        with db.begin():
            db.get(OtpChallenge, expired.challenge_id).expires_at = datetime.now(UTC) - timedelta(seconds=1)
        with pytest.raises(LedgerError):
            auth.verify(expired, IP)


@pytest.mark.parametrize("scope", ["ip", "phone"])
def test_persistent_limits(writers, cfg, scope):
    setattr(cfg, f"otp_request_{scope}_limit", 1)
    number = phone()
    with writers() as db:
        first = issue(AuthService(db, cfg, Capture()), number)
        cooldown_elapsed(db, first.challenge_id)
    with writers() as db, pytest.raises(LedgerError) as error:
        AuthService(db, cfg, Capture()).request(phone() if scope == "ip" else number,
                                               IP if scope == "ip" else "127.0.0.2")
    assert error.value.status == 429


def test_concurrent_verification_and_return(writers, cfg):
    number = phone()
    with writers() as db:
        with db.begin():
            legacy = User(display_name="Legacy")
            db.add(legacy)
            db.flush()
            legacy_id = legacy.id
        request = issue(AuthService(db, cfg, Capture()), number)
    barrier = Barrier(2)

    def verify(ip):
        with writers() as db:
            barrier.wait(timeout=10)
            try:
                return AuthService(db, cfg, Capture()).verify(request, ip)[0].user_id
            except LedgerError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(verify, [IP, "127.0.0.2"]))
    assert results.count("invalid_otp") == 1
    with writers() as db:
        auth = AuthService(db, cfg, Capture())
        with pytest.raises(LedgerError):
            auth.verify(request, IP)
        cooldown_elapsed(db, request.challenge_id)
        returning, _ = auth.verify(issue(auth, number), IP)
        assert returning.user_id in results and returning.user_id != legacy_id
        with db.begin():
            assert db.get(User, legacy_id).phone_number is None
            assert db.scalar(select(func.count()).select_from(User).filter_by(phone_number=number.phone_number)) == 1


@contextmanager
def isolated_browser(writers, cfg):
    box = SimulatedDelivery()
    # State stores dynamic attributes outside its instance dictionary. Keep the
    # original container untouched and restore it after TestClient shutdown.
    state = State({"settings": cfg, "delivery": box})
    with (
        patch.object(app, "state", state),
        patch.dict(app.dependency_overrides, {database: lambda: writers}),
        TestClient(app, base_url="https://127.0.0.1:8000", client=(IP, 51234),
                   headers={"Origin": ORIGIN}) as client,
    ):
        assert trusted_owner not in app.dependency_overrides
        yield client, box


@pytest.fixture
def browser(writers, cfg):
    with isolated_browser(writers, cfg) as browser_context:
        yield browser_context


def test_repeated_browser_lifespans_restore_state(cfg):
    original = app.state
    overrides = app.dependency_overrides.copy()

    def no_database():
        pytest.fail("Unauthenticated requests must not open a database session")

    for _ in range(2):
        with isolated_browser(no_database, cfg) as (client, box):
            assert app.state.settings is cfg
            assert app.state.delivery is box
            assert client.get(BASE + "/auth/me").status_code == 401
        assert app.state is original
        assert app.state.settings is settings
        assert app.dependency_overrides == overrides
        with TestClient(app) as client:
            result = client.get(BASE + "/summary", headers={"X-User-Id": str(uuid4())})
            assert result.status_code == 401
            assert result.json()["error"]["code"] == "unauthorized"


def login(client, box, number):
    result = client.post(BASE + "/auth/request-otp", json={"phone_number": number.phone_number})
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    payload = result.json()
    assert set(payload) == {"challenge_id", "delivery", "expires_at", "resend_at", "sms_sent", "whatsapp_sent"}
    assert payload["delivery"] == "simulated"
    otp = box.take(UUID(payload["challenge_id"]))
    response = client.post(BASE + "/auth/verify-otp", json={"challenge_id": payload["challenge_id"], "otp": otp})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=none" in cookie and "max-age=" in cookie
    assert "token" not in response.json() and "otp" not in response.json()
    return response.json(), UUID(payload["challenge_id"])


def test_cookie_authentication_business_and_logout(browser, writers):
    client, box = browser
    number = phone()
    identity, key = login(client, box, number)
    assert identity["onboarding_required"]
    assert client.get(BASE + "/auth/me").json() == identity
    for field in ("expires_at", "phone_verified_at"):
        assert identity[field].endswith("Z")
    csrf = {"X-CSRF-Token": identity["csrf_token"]}
    business = BASE + "/businesses"
    assert client.post(business, json={"name": "Shop"}).status_code == 403
    assert client.post(business, json={"name": "Shop"}, headers={**csrf, "Origin": "https://invalid.example"}).status_code == 403
    assert client.post(business, json={"name": "Shop"}, headers=csrf).status_code == 201
    product = client.post(BASE + "/products", headers=csrf, json={"name": "Jar", "unit": "jar"})
    assert product.status_code == 201
    assert client.put(business + "/me/opening-cash", headers=csrf, json={"opening_cash": "0"}).status_code == 200
    assert client.get(BASE + "/summary").json()["available_cash"]["state"] == "confirmed"
    assert not client.get(BASE + "/auth/me").json()["onboarding_required"]
    raw = client.cookies.get("__Host-sakhi")
    assert client.post(BASE + "/auth/logout").status_code == 403
    assert client.post(BASE + "/auth/logout", headers=csrf).status_code == 204
    assert client.get(BASE + "/auth/me").status_code == 401
    with writers() as db:
        with db.begin():
            assert db.scalar(select(AuthSession).filter_by(token_hash=token_hash(raw))).revoked_at
        cooldown_elapsed(db, key)
    with writers() as db, pytest.raises(LedgerError) as error:
        AuthService(db, app.state.settings, box).identity(raw)
    assert error.value.status == 401
    returned, _ = login(client, box, number)
    assert returned["user_id"] == identity["user_id"] and not returned["onboarding_required"]
    assert client.get(business + "/me").json()["name"] == "Shop"
    assert client.post(BASE + "/auth/logout", headers={"X-CSRF-Token": returned["csrf_token"]}).status_code == 204
    other, _ = login(client, box, phone())
    forged = {"X-User-ID": identity["user_id"], "X-CSRF-Token": other["csrf_token"]}
    assert client.get(business + "/me", headers=forged).status_code == 404
    assert client.post(business, json={"name": "Other"}, headers=forged).status_code == 201
    assert client.put(BASE + "/cost-profile", headers=forged, json={
        "product_id": product.json()["id"], "batch_quantity": 1, "batch_material_cost": 10,
    }).status_code == 404


def test_expired_invalid_and_forwarded(browser, writers):
    client, box = browser
    assert client.get(BASE + "/auth/me", headers={"Cookie": "__Host-sakhi=invalid"}).status_code == 401
    assert client.post(BASE + "/auth/request-otp", headers={"X-Forwarded-For": IP},
                       json={"phone_number": phone().phone_number}).status_code == 503
    login(client, box, phone())
    with writers() as db, db.begin():
        row = db.scalar(select(AuthSession).filter_by(token_hash=token_hash(client.cookies.get("__Host-sakhi"))))
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert client.get(BASE + "/auth/me").status_code == 401
    assert client.get(BASE + "/summary").status_code == 401


@pytest.mark.parametrize("scope", ["ip", "phone"])
def test_verification_buckets(writers, cfg, scope):
    setattr(cfg, f"otp_verify_{scope}_limit", 1)
    with writers() as db:
        auth = AuthService(db, cfg, Capture())
        valid = issue(auth, phone())
        wrong = str((int(valid.otp.get_secret_value()) + 1) % 1000000).zfill(6)
        with pytest.raises(LedgerError) as error:
            auth.verify(OtpVerify(challenge_id=valid.challenge_id, otp=wrong), IP)
        assert error.value.status == 400
    with writers() as db:
        auth = AuthService(db, cfg, Capture())
        other = issue(auth, phone()) if scope == "ip" else valid
        with pytest.raises(LedgerError) as limited:
            auth.verify(other, IP if scope == "ip" else "127.0.0.2")
        assert limited.value.status == 429


def test_concurrent_request_single_open_challenge(writers, cfg):
    number = phone()
    barrier = Barrier(2)

    def attempt(ip):
        with writers() as db:
            auth = AuthService(db, cfg, Capture())
            barrier.wait(timeout=10)
            try:
                auth.request(number, ip)
                return 200
            except LedgerError as exc:
                return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, [IP, "127.0.0.2"])) == [200, 429]
    with writers() as db:
        assert db.scalar(select(func.count()).select_from(OtpChallenge).filter_by(
            phone_number=number.phone_number, closed_at=None,
        )) == 1
