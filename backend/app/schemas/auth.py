import re
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

import phonenumbers as phones
from pydantic import AfterValidator, Field, SecretStr, field_validator

from app.schemas.common import Contract, Instant


def as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


# Instant first validates timezone awareness. PostgreSQL may return a local offset.
AuthInstant = Annotated[Instant, AfterValidator(as_utc)]


class PasswordLogin(Contract):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9_]+$", repr=False)
    password: SecretStr = Field(min_length=1, max_length=128, repr=False)

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username(cls, value):
        if not isinstance(value, str) or not value.isascii():
            raise ValueError("Use letters, digits or underscores")
        return value.strip().lower()


class PasswordRegister(PasswordLogin):
    password: SecretStr = Field(min_length=15, max_length=128, repr=False)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        if not value.get_secret_value().strip():
            raise ValueError("Password cannot be blank")
        return value


class OtpRequest(Contract):
    phone_number: str = Field(max_length=32, repr=False)

    @field_validator("phone_number")
    @classmethod
    def normalize(cls, value: str) -> str:
        compact = re.sub(r"[ ()-]", "", value.strip())
        if not re.fullmatch(r"(?:\+91|0)?[6-9][0-9]{9}", compact):
            raise ValueError("Enter an Indian mobile number")
        try:
            number = phones.parse(compact, "IN")
        except phones.NumberParseException:
            raise ValueError("Invalid phone number") from None
        if not phones.is_valid_number_for_region(number, "IN") or phones.number_type(number) not in {
            phones.PhoneNumberType.MOBILE, phones.PhoneNumberType.FIXED_LINE_OR_MOBILE,
        }:
            raise ValueError("Invalid mobile number")
        return phones.format_number(number, phones.PhoneNumberFormat.E164)


class OtpVerify(Contract):
    challenge_id: UUID
    otp: SecretStr = Field(repr=False)

    @field_validator("otp")
    @classmethod
    def digits(cls, value: SecretStr):
        if not re.fullmatch(r"[0-9]{6,8}", value.get_secret_value()):
            raise ValueError("Expected a numeric code")
        return value


class ChallengeResponse(Contract):
    challenge_id: UUID
    expires_at: AuthInstant
    resend_at: AuthInstant
    delivery: Literal["simulated"]
    sms_sent: bool
    whatsapp_sent: bool


class DeleteAccount(Contract):
    confirmation: Literal["DELETE MY ACCOUNT"]


class AuthIdentity(Contract):
    user_id: UUID
    display_name: str
    phone_number: str | None
    phone_verified_at: AuthInstant | None
    onboarding_required: bool
    csrf_token: str = Field(repr=False)
    expires_at: AuthInstant
