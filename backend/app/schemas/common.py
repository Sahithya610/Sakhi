from datetime import datetime
from datetime import date
from decimal import Decimal
import re
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer,
    field_validator, model_validator,
)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def exact_number(places: int):
    def validate(value):
        if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
            raise ValueError("Use a decimal string or integer")
        try:
            number = Decimal(value)
        except ArithmeticError as exc:
            raise ValueError("Invalid decimal") from exc
        if not number.is_finite() or number.as_tuple().exponent < -places:
            raise ValueError("Invalid precision or non-finite number")
        return number

    return BeforeValidator(validate, json_schema_input_type=str | int)


def timestamp(value):
    if not isinstance(value, (datetime, str)) or (
        isinstance(value, str) and "T" not in value
    ):
        raise ValueError("Expected ISO timestamp with time zone")
    return value


def calendar_input(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return date.fromisoformat(value)
    value = timestamp(value)
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.utcoffset() is None:
        raise ValueError("An explicit UTC offset is required")
    return value


Instant = Annotated[AwareDatetime, BeforeValidator(timestamp)]
# A strict date branch prevents a naive midnight datetime from becoming a date.
ActivityTime = Annotated[Instant | Annotated[date, Field(strict=True)], BeforeValidator(calendar_input)]


class TimeContext(Contract):
    precision: Literal["date", "instant", "system", "legacy"]
    timezone: str
    original: str | None = None


def time_context(value: date, zone: str) -> TimeContext:
    return TimeContext(precision="instant" if isinstance(value, datetime) else "date",
                       timezone=zone, original=value.isoformat())


def money_text(value: Decimal) -> str:
    return format(value, ".2f") if value else "0.00"


def quantity_text(value: Decimal) -> str:
    return format(value, ".3f").rstrip("0").rstrip(".") if value else "0"


MoneyFormat = PlainSerializer(money_text, return_type=str, when_used="json")
QuantityFormat = PlainSerializer(quantity_text, return_type=str, when_used="json")
Name = Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")]
Note = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"\S")]
Key = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^\S+$")]
SignedMoney = Annotated[Decimal, Field(max_digits=18, decimal_places=2), exact_number(2), MoneyFormat]
Money = Annotated[SignedMoney, Field(ge=0)]
SignedQuantity = Annotated[Decimal, Field(max_digits=18, decimal_places=3), exact_number(3), QuantityFormat]
Stock = Annotated[SignedQuantity, Field(ge=0)]
Quantity = Annotated[SignedQuantity, Field(gt=0)]


class Entity(Contract):
    id: UUID
    created_at: Instant


class Action(Contract):
    idempotency_key: Key


class ImmediateAction(Action):
    occurred_at: Instant | None = None

    @field_validator("occurred_at", mode="before")
    @classmethod
    def explicit_time_must_be_known(cls, value):
        if value is None:
            raise ValueError("Omit occurred_at for an immediate action or supply an exact time")
        return value


class Reading[T](Contract):
    state: Literal["confirmed", "estimated", "unknown"]
    value: T | None

    @model_validator(mode="after")
    def check_state(self) -> Self:
        if (self.state == "unknown") != (self.value is None):
            raise ValueError("Only unknown readings have null values")
        return self


class ErrorDetail(Contract):
    location: list[str | int]
    code: str
    message: str


class Error(Contract):
    status: int
    message: str
    code: str | None = None
    details: list[ErrorDetail] | None = None


class ErrorResponse(Contract):
    error: Error


class Health(Contract):
    status: Literal["ok"]


class Root(Contract):
    name: str
    version: str

