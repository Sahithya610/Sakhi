"""Auth transactions commit rejected-attempt counters before reporting errors."""
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import AuthSession, Business, OtpChallenge, RateBucket, User
from app.schemas.auth import AuthIdentity, ChallengeResponse, OtpRequest, OtpVerify
from app.services.delivery import Delivery
from app.services.ledger import LedgerError


def generate_otp(length: int) -> str:
    return str(secrets.randbelow(10 ** length)).zfill(length)


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def invalid_code():
    return LedgerError(400, "invalid_otp", "Invalid or expired code")


def throttled():
    return LedgerError(429, "rate_limited", "Please wait before trying again")


class AuthService:
    def __init__(self, db: Session, config: Settings, delivery: Delivery):
        self.db = db
        self.config = config
        self.delivery = delivery
        if config.otp_provider != "simulated" or config.environment not in {"development", "test"}:
            raise LedgerError(503, "auth_unavailable", "Authentication unavailable")
        self._key = bytes.fromhex(config.otp_digest_secret.get_secret_value())

    def digest(self, purpose: str, value: str) -> bytes:
        return hmac.digest(self._key, f"{purpose}:{value}".encode(), "sha256")

    def csrf(self, token: str) -> str:
        return self.digest("csrf", token).hex()

    def _allow(self, scope: str, value: str, limit: int):
        key = self.digest("limit:" + scope, value)
        self.db.execute(insert(RateBucket).values(
            key_hash=key, window_start=datetime.now(UTC), hits=0
        ).on_conflict_do_nothing(index_elements=["key_hash"]))
        bucket = self.db.scalar(select(RateBucket).filter_by(key_hash=key).with_for_update())
        now = datetime.now(UTC)
        if now >= bucket.window_start + timedelta(seconds=self.config.auth_window_seconds):
            bucket.hits = 0
            bucket.window_start = now
        if bucket.hits >= limit:
            return False
        bucket.hits += 1
        return True

    def request(self, body: OtpRequest, ip: str) -> ChallengeResponse:
        with self.db.begin():
            outcome = self._issue(body.phone_number, ip)
        if isinstance(outcome, LedgerError):
            raise outcome
        return outcome

    def _issue(self, phone, ip):
        cfg = self.config
        # Serialize issuers for a phone even when no challenge exists yet.
        if not self._allow("request-ip", ip, cfg.otp_request_ip_limit):
            return throttled()
        if not self._allow("request-phone", phone, cfg.otp_request_phone_limit):
            return throttled()
        latest = self.db.scalar(select(OtpChallenge).filter_by(phone_number=phone)
                                .order_by(OtpChallenge.created_at.desc()).limit(1).with_for_update())
        now = datetime.now(UTC)
        if latest and now < latest.resend_at:
            return throttled()
        if latest and latest.closed_at is None:
            latest.closed_at = now
            self.db.flush()
        challenge_id = uuid4()
        code = generate_otp(cfg.otp_length)
        expiry = now + timedelta(seconds=cfg.otp_ttl_seconds)
        resend = now + timedelta(seconds=cfg.otp_cooldown_seconds)
        outcomes = {}
        for channel in ("sms", "whatsapp"):
            try:
                outcomes[channel] = self.delivery.send(channel, phone, challenge_id, code, expiry) is True
            except Exception:
                # Provider exceptions may contain message bodies or credentials.
                outcomes[channel] = False
        delivered = any(outcomes.values())
        self.db.add(OtpChallenge(
            id=challenge_id, created_at=now, phone_number=phone,
            digest=self.digest(f"otp:{challenge_id}", code), expires_at=expiry, resend_at=resend,
            closed_at=None if delivered else now, sms_sent=outcomes["sms"],
            whatsapp_sent=outcomes["whatsapp"],
        ))
        if not delivered:
            return LedgerError(503, "delivery_failed", "Delivery unavailable. Try again later")
        return ChallengeResponse(challenge_id=challenge_id, expires_at=expiry, resend_at=resend,
                                 delivery="simulated", sms_sent=outcomes["sms"],
                                 whatsapp_sent=outcomes["whatsapp"])

    def verify(self, body: OtpVerify, ip: str) -> tuple[AuthIdentity, str]:
        with self.db.begin():
            outcome = self._verify(body, ip)
        if isinstance(outcome, LedgerError):
            raise outcome
        return outcome

    def _verify(self, body, ip):
        cfg = self.config
        if not self._allow("verify-ip", ip, cfg.otp_verify_ip_limit):
            return throttled()
        phone = self.db.scalar(select(OtpChallenge.phone_number).filter_by(id=body.challenge_id))
        if not phone:
            return invalid_code()
        if not self._allow("verify-phone", phone, cfg.otp_verify_phone_limit):
            return throttled()
        row = self.db.scalar(select(OtpChallenge).filter_by(id=body.challenge_id).with_for_update())
        now = datetime.now(UTC)
        if not row or row.closed_at or row.expires_at <= now or row.attempts >= cfg.otp_max_attempts:
            return invalid_code()
        supplied = self.digest(f"otp:{row.id}", body.otp.get_secret_value())
        if not hmac.compare_digest(row.digest, supplied):
            row.attempts += 1
            if row.attempts >= cfg.otp_max_attempts:
                row.closed_at = now
            return invalid_code()
        row.closed_at = row.consumed_at = now
        self.db.execute(insert(User).values(
            phone_number=phone, phone_verified_at=now, display_name="Sakhi user"
        ).on_conflict_do_nothing(index_elements=["phone_number"]))
        user = self.db.scalar(select(User).filter_by(phone_number=phone))
        token = secrets.token_urlsafe(32)
        session = AuthSession(user_id=user.id, token_hash=token_hash(token), created_at=now,
                              expires_at=now + timedelta(days=cfg.session_days))
        self.db.add(session)
        return self._identity(user, session, token), token

    def _identity(self, user, session, token):
        business = self.db.scalar(select(Business.id).filter_by(owner_id=user.id).limit(1))
        return AuthIdentity(user_id=user.id, display_name=user.display_name,
                            phone_number=user.phone_number, phone_verified_at=user.phone_verified_at,
                            onboarding_required=business is None, csrf_token=self.csrf(token),
                            expires_at=session.expires_at)

    def _session(self, token, *, lock=False):
        query = select(AuthSession).filter_by(token_hash=token_hash(token))
        session = self.db.scalar(query.with_for_update() if lock else query)
        if not session or session.revoked_at or session.expires_at <= datetime.now(UTC):
            raise LedgerError(401, "unauthorized", "Authentication required")
        return session

    def identity(self, token: str) -> AuthIdentity:
        with self.db.begin():
            session = self._session(token)
            user = self.db.get(User, session.user_id)
            if not user or not user.phone_verified_at:
                raise LedgerError(401, "unauthorized", "Authentication required")
            return self._identity(user, session, token)

    def logout(self, token: str):
        with self.db.begin():
            self._session(token, lock=True).revoked_at = datetime.now(UTC)
