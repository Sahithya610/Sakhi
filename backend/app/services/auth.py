"""Auth transactions commit rejected-attempt counters before reporting errors."""
from datetime import UTC, datetime, timedelta
from functools import cache
import hashlib
import hmac
import secrets
from uuid import uuid4

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import (
    AuthSession, Business, BusinessEvent, CostProfile, EventDraft, Order, OtpChallenge,
    Product, RateBucket, Reconciliation, StockObservation, User, Utterance,
)
from app.schemas.auth import AuthIdentity, ChallengeResponse, OtpRequest, OtpVerify, PasswordLogin, PasswordRegister
from app.services.delivery import Delivery, SimulatedDelivery
from app.services.ledger import LedgerError


_hasher = PasswordHasher(type=Type.ID)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


@cache
def _dummy_hash():
    return _hasher.hash(secrets.token_urlsafe(32))


def generate_otp(length: int) -> str:
    return str(secrets.randbelow(10 ** length)).zfill(length)


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def invalid_code():
    return LedgerError(400, "invalid_otp", "Invalid or expired code")


def throttled():
    return LedgerError(429, "rate_limited", "Please wait before trying again")


class AuthService:
    def __init__(self, db: Session, config: Settings, delivery: Delivery | None):
        self.db = db
        self.config = config
        self.delivery = delivery
        if config.environment not in {"development", "test"} or not (
            config.local_password_auth or config.otp_provider == "simulated"
        ):
            raise LedgerError(503, "auth_unavailable", "Authentication unavailable")
        self._key = bytes.fromhex(config.otp_digest_secret.get_secret_value())

    def eligible(self, user):
        if not user:
            return False
        if user.is_demo_account and not self.config.demo_account_allowed:
            return False
        if user.username is not None:
            return self.config.local_password_auth and bool(user.password_hash)
        return self.delivery is not None and bool(user.phone_verified_at)

    def _require_otp(self):
        if self.config.otp_provider != "simulated" or self.delivery is None:
            raise LedgerError(503, "auth_unavailable", "Authentication unavailable")

    def digest(self, purpose: str, value: str) -> bytes:
        return hmac.digest(self._key, f"{purpose}:{value}".encode(), "sha256")

    def csrf(self, token: str) -> str:
        return self.digest("csrf", token).hex()

    def _bucket(self, scope: str, value: str):
        key = self.digest("limit:" + scope, value)
        statement = insert(RateBucket).values(
            key_hash=key, window_start=datetime.now(UTC), hits=0
        )
        # A no-op conflict update locks the existing row without resetting its budget.
        return self.db.scalars(statement.on_conflict_do_update(
            index_elements=["key_hash"], set_={"key_hash": key}
        ).returning(RateBucket).execution_options(populate_existing=True)).one()

    def _allow(self, scope: str, value: str, limit: int):
        bucket = self._bucket(scope, value)
        now = datetime.now(UTC)
        if now >= bucket.window_start + timedelta(seconds=self.config.auth_window_seconds):
            bucket.hits = 0
            bucket.window_start = now
        if bucket.hits >= limit:
            return False
        bucket.hits += 1
        return True

    def request(self, body: OtpRequest, ip: str) -> ChallengeResponse:
        self._require_otp()
        with self.db.begin():
            outcome = self._issue(body.phone_number, ip)
            self._clean_buckets()
        if isinstance(outcome, LedgerError):
            raise outcome
        return outcome

    def _clean_buckets(self):
        # Bounded opportunistic cleanup. Never wait on another request's budget.
        cutoff = datetime.now(UTC) - timedelta(seconds=self.config.auth_window_seconds)
        expired = select(RateBucket.id).where(RateBucket.window_start < cutoff).order_by(
            RateBucket.window_start).limit(32).with_for_update(skip_locked=True)
        self.db.execute(delete(RateBucket).where(RateBucket.id.in_(expired))
                        .execution_options(synchronize_session=False))

    def _issue(self, phone, ip):
        cfg = self.config
        # Serialize issuers for a phone even when no challenge exists yet.
        if not self._allow("request-ip", ip, cfg.otp_request_ip_limit):
            return throttled()
        if not self._allow("request-phone", phone, cfg.otp_request_phone_limit):
            return throttled()
        # A deleted account can still be within the previous OTP resend interval.
        until = self.db.scalar(select(RateBucket.window_start).filter_by(
            key_hash=self.digest("limit:deleted-resend", phone)))
        if until and datetime.now(UTC) < until:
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
        self._require_otp()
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
        return self._start_session(user)

    def _password_budget(self, ip, username=None):
        if not self.config.local_password_auth:
            raise LedgerError(503, "auth_unavailable", "Authentication unavailable")
        # Commit before hashing, including failures. Do not hold the bucket lock
        # while running Argon2 or opening the account transaction.
        with self.db.begin():
            if username is None:
                allowed = self._allow("register-ip", ip, self.config.register_ip_limit)
            else:
                allowed = (self._allow("login-ip", ip, self.config.login_ip_limit)
                           and self._allow("login-name", username, self.config.login_username_limit))
            self._clean_buckets()
        if not allowed:
            raise throttled()

    def register(self, body: PasswordRegister, ip: str):
        self._password_budget(ip)
        digest = hash_password(body.password.get_secret_value())
        with self.db.begin():
            user = None
            if body.username != "admin":
                user = self.db.scalar(insert(User).values(
                    username=body.username, display_name=body.username, password_hash=digest
                ).on_conflict_do_nothing(index_elements=["username"]).returning(User))
            if user is None:
                raise LedgerError(409, "username_unavailable", "Username unavailable")
            return self._start_session(user)

    def login(self, body: PasswordLogin, ip: str):
        self._password_budget(ip, body.username)
        dummy = _dummy_hash()
        with self.db.begin():
            user = self.db.scalar(select(User).filter_by(username=body.username).with_for_update())
            digest = user.password_hash if user else dummy
            password = body.password.get_secret_value()
            try:
                valid = _hasher.verify(digest, password)
            except (InvalidHashError, VerificationError):
                valid = False
            if not valid or not self.eligible(user):
                raise LedgerError(401, "invalid_credentials", "Invalid username or password")
            if _hasher.check_needs_rehash(digest):
                user.password_hash = hash_password(password)
            return self._start_session(user)

    def _start_session(self, user):
        now = datetime.now(UTC)
        token = secrets.token_urlsafe(32)
        session = AuthSession(user_id=user.id, token_hash=token_hash(token), created_at=now,
                              expires_at=now + timedelta(days=self.config.session_days))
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
        session = self.db.scalar(query.with_for_update().execution_options(
            populate_existing=True) if lock else query)
        if not session or session.revoked_at or session.expires_at <= datetime.now(UTC):
            raise LedgerError(401, "unauthorized", "Authentication required")
        return session

    def identity(self, token: str) -> AuthIdentity:
        with self.db.begin():
            session = self._session(token)
            user = self.db.get(User, session.user_id)
            if not self.eligible(user):
                raise LedgerError(401, "unauthorized", "Authentication required")
            return self._identity(user, session, token)

    def logout(self, token: str):
        with self.db.begin():
            self._session(token, lock=True).revoked_at = datetime.now(UTC)

    def delete_account(self, token: str):
        with self.db.begin():
            owner = self._session(token).user_id
            phone = self.db.scalar(select(User.phone_number).filter_by(id=owner))
            # Same serialization points as OTP issuance and verification. Take
            # these before user/session locks, including for concurrent deletes.
            if phone:
                self._bucket("request-phone", phone)
                self._bucket("verify-phone", phone)
            session = self._session(token, lock=True)
            user = self.db.scalar(select(User).filter_by(id=owner).with_for_update())
            if not self.eligible(user) or user.phone_number != phone or session.user_id != owner:
                raise LedgerError(401, "unauthorized", "Authentication required")
            ids = self.db.scalars(select(Business.id).filter_by(owner_id=owner)
                                  .order_by(Business.id).with_for_update()).all()
            now = datetime.now(UTC)
            if session.revoked_at or session.expires_at <= now:
                raise LedgerError(401, "unauthorized", "Authentication required")
            if not timedelta(0) <= now - session.created_at < timedelta(minutes=5):
                raise LedgerError(403, "reauthentication_required", "Sign in again")
            if self.db.scalar(select(Business.id).where(
                Business.opening_cash_confirmed_by == owner, Business.owner_id != owner
            ).limit(1)):
                raise LedgerError(409, "account_conflict", "Account requires review")

            challenges = self.db.execute(delete(OtpChallenge).where(
                OtpChallenge.phone_number == phone
            ).returning(OtpChallenge.id, OtpChallenge.resend_at)).all() if phone else []
            resend = max((row.resend_at for row in challenges), default=now)
            if resend > now:
                # Separate keyed marker. Its timestamp is the absolute cooldown end.
                self._bucket("deleted-resend", phone).window_start = resend
            if ids:
                # A single event DELETE also covers self-referencing reversals.
                for model in (BusinessEvent, Reconciliation, StockObservation, Order,
                              CostProfile, EventDraft, Utterance, Product):
                    self.db.execute(delete(model).where(model.business_id.in_(ids)))
                self.db.execute(delete(Business).where(Business.owner_id == owner))
            # auth_sessions.user_id cascades, including revoked and other devices.
            self.db.execute(delete(User).where(User.id == owner))
        # Only consume process-local simulated codes after the database commit.
        if isinstance(self.delivery, SimulatedDelivery):
            for row in challenges:
                self.delivery.take(row.id)
