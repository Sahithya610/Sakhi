"""Pure sale arithmetic for founder review. No event construction or persistence."""
from collections.abc import Mapping
from decimal import Decimal, DecimalException, localcontext
from typing import Literal

from pydantic import Field, TypeAdapter, ValidationError

from app.schemas.common import Contract, Money, Quantity
from app.services.decision import line_totals

Payment = Literal["cash", "credit", "partial", "unknown"]
Status = Literal["ready_for_review", "missing_information", "contradictory_information",
                 "invalid_values", "unsupported_payment"]
MONEY = TypeAdapter(Money)


class SaleInput(Contract):
    quantity: Quantity | None = None
    unit_price: Money | None = None
    stated_total: Money | None = None
    payment: Payment | None = None
    paid: Money | None = None
    outstanding: Money | None = None


class SaleCalculation(Contract):
    status: Status
    supplied: SaleInput | None
    supplied_fields: list[str]
    exact_product: Decimal | None = None
    derived_total: Money | None = None
    rounded: bool = False
    proposed_total: Money | None = None
    total_source: Literal["stated", "quantity_times_unit_price"] | None = None
    missing_fields: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    invalid_fields: list[str] = Field(default_factory=list)
    unsupported_partial: bool = False


def _payment_checks(sale: SaleInput, total: Decimal | None, conflicts: list[str]) -> bool:
    """Check only supplied evidence. Never infer a full payment classification."""
    paid, due = sale.paid, sale.outstanding
    split = sale.payment == "partial"
    if paid is not None and due is not None:
        if total is not None and paid + due != total:
            conflicts.append("Paid plus outstanding does not equal the total")
        if paid > 0 and due > 0:
            split = True

    for name, value in (("paid", paid), ("outstanding", due)):
        if value is None:
            continue
        if total is not None:
            if value > total:
                conflicts.append(f"{name} exceeds the total")
            if 0 < value < total:
                split = True
        if sale.payment == "partial" and (value == 0 or value == total):
            conflicts.append(f"Partial payment requires a positive {name} below the total")

    if sale.payment == "partial" and total == 0:
        conflicts.append("A zero total cannot be split")
    if sale.payment == "cash":
        if due is not None and due != 0:
            conflicts.append("Cash sale has an outstanding balance")
        if paid is not None and total is not None and paid != total:
            conflicts.append("Cash sale must be paid in full")
    if sale.payment == "credit":
        if paid is not None and paid != 0:
            conflicts.append("Full credit sale includes a payment")
        if due is not None and total is not None and due != total:
            conflicts.append("Full credit sale must leave the entire total outstanding")
    return split


def calculate_sale(payload: SaleInput | Mapping[str, object]) -> SaleCalculation:
    """Validate extracted facts and propose a total only for a consistent full sale."""
    raw = payload.model_dump(exclude_unset=True) if isinstance(payload, SaleInput) else dict(payload)
    fields = [name for name in SaleInput.model_fields if name in raw]
    with localcontext() as ctx:
        ctx.prec = 64
        try:
            sale = SaleInput.model_validate(raw)
        except ValidationError as exc:
            invalid = [str(issue["loc"][0]) for issue in exc.errors(include_input=False)]
            # Keep independently valid evidence, especially an explicit total.
            valid = SaleInput.model_validate({k: raw[k] for k in fields if k not in invalid})
            return SaleCalculation(
                status="invalid_values", supplied=valid, supplied_fields=fields, invalid_fields=invalid,
            )
        except DecimalException:
            return SaleCalculation(status="invalid_values", supplied=None, supplied_fields=fields,
                                   invalid_fields=["numeric_input"])

        exact = derived = None
        if sale.quantity is not None and sale.unit_price is not None:
            try:
                exact, rounded_total = line_totals(sale.quantity, sale.unit_price)
                derived = MONEY.validate_python(rounded_total)
            except (ValidationError, DecimalException):
                return SaleCalculation(status="invalid_values", supplied=sale, supplied_fields=fields,
                                       exact_product=exact, invalid_fields=["derived_total"])

        conflicts = []
        total = sale.stated_total if sale.stated_total is not None else derived
        if sale.stated_total is not None and derived is not None and sale.stated_total != derived:
            conflicts.append("Stated total differs from quantity times unit price rounded to paise")
        missing = []
        if sale.quantity is None:
            missing.append("quantity")
        if sale.stated_total is None and sale.unit_price is None:
            missing.append("unit_price")
        if sale.payment in (None, "unknown"):
            missing.append("payment")

        partial = _payment_checks(sale, total, conflicts)
        status: Status
        if conflicts:
            status = "contradictory_information"
        elif partial:
            status = "unsupported_payment"
        elif missing:
            status = "missing_information"
        else:
            status = "ready_for_review"

        source: Literal["stated", "quantity_times_unit_price"] | None = None
        if sale.stated_total is not None:
            source = "stated"
        elif derived is not None:
            source = "quantity_times_unit_price"
        return SaleCalculation(
            status=status, supplied=sale, supplied_fields=fields, exact_product=exact,
            derived_total=derived, rounded=exact is not None and exact != derived,
            proposed_total=total if status == "ready_for_review" else None,
            total_source=source, missing_fields=missing, contradictions=conflicts,
            unsupported_partial=partial,
        )
