"""Deterministic checks over extracted facts; no financial calculations."""

from enum import Enum
from pydantic import BaseModel, ConfigDict

from app.genai.output_schemas import ExtractionResult, Intent


class ValidationStatus(str, Enum):
    READY = "ready"
    INCOMPLETE = "incomplete"
    INVALID = "invalid"


class ValidationResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: ValidationStatus
    missing_fields: list[str] = []
    contradictions: list[str] = []
    invalid_values: list[str] = []
    clarification_key: str | None = None

    @property
    def can_continue(self) -> bool:
        return self.status == ValidationStatus.READY


# These are extraction completeness requirements, not persistence contracts.
REQUIRED_FIELDS: dict[Intent, tuple[str, ...]] = {
    Intent.SALE: ("item", "quantity"),
    Intent.EXPENSE: ("item", "amount"),
    Intent.PRODUCTION: ("item", "quantity"),
    Intent.STOCK: ("item",),
    Intent.UDHAAR: ("amount",),
    Intent.PARTIAL_PAYMENT: ("paid_amount", "amount"),
    Intent.CUSTOMER_ADVANCE: ("amount",),
    Intent.SUPPLIER_CREDIT: ("item", "amount"),
    Intent.RETURN: ("item", "quantity"),
    Intent.ORDER_FEASIBILITY: ("item", "target_quantity"),
    Intent.CORRECTION: ("correction_target", "correction_value"),
    Intent.CANCELLATION: ("order_reference",),
}


def validate_extraction(extraction: ExtractionResult) -> ValidationResult:
    if extraction.intent in {Intent.UNSUPPORTED, Intent.AMBIGUOUS}:
        return ValidationResult(status=ValidationStatus.INCOMPLETE,
                                missing_fields=list(extraction.missing_information),
                                clarification_key="intent")
    missing = [name for name in REQUIRED_FIELDS.get(extraction.intent, ())
               if getattr(extraction, name) is None or getattr(extraction, name) == ""]
    if extraction.intent == Intent.SALE and extraction.stated_price is not None and extraction.price_basis.value == "unknown":
        missing.append("price_basis")
    if extraction.intent == Intent.SALE and extraction.stated_price is None and extraction.total_amount is None and extraction.amount is None:
        # The provisional backend event requires an explicit total amount. A
        # unit price alone cannot be promoted to a total by GenAI.
        missing.append("total_amount")
    # Extraction-provided missing markers can include semantic details such as
    # sale unit price versus total price, which this generic model cannot infer.
    missing.extend(name for name in extraction.missing_information if name not in missing)
    contradictions: list[str] = []
    if extraction.paid_amount is not None and extraction.remaining_amount is not None:
        if extraction.paid_amount <= 0 or extraction.remaining_amount < 0:
            contradictions.append("payment amounts are inconsistent")
    if extraction.intent == Intent.PARTIAL_PAYMENT and extraction.amount is not None:
        if extraction.paid_amount is not None and extraction.paid_amount > extraction.amount:
            contradictions.append("paid_amount exceeds stated amount")
        if extraction.remaining_amount is not None and extraction.remaining_amount > extraction.amount:
            contradictions.append("remaining_amount exceeds stated amount")
    if extraction.quantity is not None and extraction.target_quantity is not None:
        if extraction.quantity > extraction.target_quantity:
            contradictions.append("quantity exceeds target_quantity")
    if extraction.ambiguities:
        missing.append("clarify " + extraction.ambiguities[0])
    # Model-level constraints reject negative values before this validator;
    # these checks cover cross-field semantic errors.
    if contradictions:
        return ValidationResult(status=ValidationStatus.INVALID, missing_fields=missing,
                                contradictions=contradictions, clarification_key="contradiction")
    if missing:
        first = missing[0]
        return ValidationResult(status=ValidationStatus.INCOMPLETE, missing_fields=missing,
                                clarification_key=first)
    return ValidationResult(status=ValidationStatus.READY)
