from datetime import UTC, datetime, timedelta
import secrets
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import app, settings
from app.schemas.auth import AuthIdentity, OtpRequest, OtpVerify
from app.services.auth import generate_otp
from app.services.delivery import SimulatedDelivery


def test_auth_identity_preserves_instant_and_microseconds_in_utc():
    local = datetime.fromisoformat("2027-01-22T14:44:44.253010+05:30")
    utc = datetime.fromisoformat("2027-01-22T09:14:44.253010Z")
    fields = dict(user_id=uuid4(), display_name="Test", phone_number="+919876543210",
                  onboarding_required=True, csrf_token="test")
    verified = AuthIdentity(**fields, expires_at=utc, phone_verified_at=utc - timedelta(days=30))
    restored = AuthIdentity(**fields, expires_at=local, phone_verified_at=local - timedelta(days=30))
    assert restored.expires_at == local
    assert restored.expires_at.tzinfo is UTC
    assert restored.model_dump(mode="json") == verified.model_dump(mode="json")
    assert restored.model_dump(mode="json")["expires_at"] == "2027-01-22T09:14:44.253010Z"
    with pytest.raises(ValidationError):
        AuthIdentity(**fields, expires_at=local.replace(tzinfo=None), phone_verified_at=utc)


@pytest.mark.parametrize("number", ["9876543210", "+91 98765 43210", "09876543210"])
def test_normalization(number):
    assert OtpRequest(phone_number=number).phone_number == "+919876543210"


@pytest.mark.parametrize("number", ["1234", "+14155552671", "01123456789", "foo9876543210", "1234567890"])
def test_invalid_mobile(number):
    with pytest.raises(ValidationError):
        OtpRequest(phone_number=number)


def test_channel_selection_and_code_format():
    with pytest.raises(ValidationError):
        OtpRequest(phone_number="9876543210", channel="sms")
    with pytest.raises(ValidationError):
        OtpVerify(challenge_id=uuid4(), otp="12345x")


def test_random_generation_and_local_inbox(monkeypatch):
    monkeypatch.setattr(secrets, "randbelow", lambda upper: upper // 100)
    code = generate_otp(6)
    assert len(code) == 6 and code.startswith("0") and code.isascii() and code.isdigit()
    box = SimulatedDelivery()
    key = uuid4()
    for channel in ("sms", "whatsapp"):
        assert box.send(channel, "9876543210", key, code, datetime.now(UTC) + timedelta(minutes=1))
    assert box.take(key) == code
    assert box.take(key) is None


@pytest.mark.parametrize("changes", [
    {"environment": "production"}, {"environment": "staging"},
    {"otp_digest_secret": ""}, {"otp_digest_secret": "0" * 64},
    {"cookie_secure": False, "cookie_samesite": "none"},
    {"cors_origins": ["https://public.example"]}, {"cors_origins": ["https://*.example"]},
    {"otp_length": 4}, {"otp_max_attempts": 0},
])
def test_unsafe_configuration(changes):
    config = dict(environment="development", otp_provider="simulated",
                  otp_digest_secret=secrets.token_hex(32), cors_origins=["https://localhost:5173"])
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{**config, **changes})


def test_fail_closed_and_public_health():
    with TestClient(app) as client:
        for path in ["/", "/health", settings.api_prefix + "/health"]:
            assert client.get(path).status_code == 200
        result = client.post(settings.api_prefix + "/auth/request-otp", json={"phone_number": "9876543210"})
        assert result.status_code == 503 and result.headers["cache-control"] == "no-store"
        for path in ["/auth/me", "/businesses/me", "/summary"]:
            assert client.get(settings.api_prefix + path, headers={"X-User-Id": str(uuid4())}).status_code == 401
        assert client.post(settings.api_prefix + "/auth/logout").status_code == 401
