from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, model_validator,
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


Instant = Annotated[AwareDatetime, BeforeValidator(timestamp)]
Name = Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")]
Note = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"\S")]
Key = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^\S+$")]
SignedMoney = Annotated[Decimal, Field(max_digits=18, decimal_places=2), exact_number(2)]
Money = Annotated[SignedMoney, Field(ge=0)]
SignedQuantity = Annotated[Decimal, Field(max_digits=18, decimal_places=3), exact_number(3)]
Stock = Annotated[SignedQuantity, Field(ge=0)]
Quantity = Annotated[SignedQuantity, Field(gt=0)]


class Entity(Contract):
    id: UUID
    created_at: Instant


class Action(Contract):
    idempotency_key: Key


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

