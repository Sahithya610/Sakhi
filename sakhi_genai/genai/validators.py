"""Deterministic checks over extracted facts; no financial calculations."""

from enum import Enum
from pydantic import BaseModel, ConfigDict, Field

from sakhi_genai.genai.output_schemas import ExtractionResult, Intent


class ValidationStatus(str, Enum):
    READY = "ready"
    INCOMPLETE = "incomplete"
    INVALID = "invalid"


class ValidationResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: ValidationStatus
    missing_fields: list[str] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    invalid_values: list[str] = Field(default_factory=list)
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
    # Cancellation of the current pending draft is session-scoped and needs no
    # transaction identifier. A request to cancel an already recorded item is
    # handled as unsupported until a reversal contract exists.
    Intent.CANCELLATION: (),
}

# Fields in each group are alternatives. None means unknown/not supplied;
# numeric zero remains an explicit value and is not treated as missing here.
REQUIRED_FIELD_ALTERNATIVES: dict[Intent, tuple[tuple[str, ...], ...]] = {
    Intent.SALE: (("item",), ("quantity",), ("total_amount", "amount")),
    Intent.EXPENSE: (("item",), ("amount", "total_amount")),
    Intent.UDHAAR: (("amount", "total_amount"),),
    Intent.PARTIAL_PAYMENT: (("paid_amount",), ("amount", "total_amount")),
    Intent.CUSTOMER_ADVANCE: (("amount", "total_amount"),),
    Intent.SUPPLIER_CREDIT: (("item",), ("amount", "total_amount")),
}

# Documented non-required event details. These remain optional unless a future
# agreed backend contract imposes a requirement.
OPTIONAL_FIELDS: dict[Intent, tuple[str, ...]] = {
    Intent.SALE: ("unit_price", "paid_amount", "remaining_amount", "date_reference", "counterparty"),
    Intent.EXPENSE: ("quantity", "unit", "date_reference"),
    Intent.RETURN: ("amount", "total_amount", "date_reference", "counterparty"),
    Intent.PARTIAL_PAYMENT: ("remaining_amount", "date_reference", "counterparty"),
    Intent.CUSTOMER_ADVANCE: ("paid_amount", "remaining_amount", "date_reference", "counterparty"),
    Intent.PRODUCTION: ("date_reference",),
    Intent.ORDER_FEASIBILITY: ("available_quantity", "date_reference"),
}


def validate_extraction(extraction: ExtractionResult) -> ValidationResult:
    if extraction.intent in {Intent.UNSUPPORTED, Intent.AMBIGUOUS}:
        return ValidationResult(status=ValidationStatus.INCOMPLETE,
                                missing_fields=list(extraction.missing_information),
                                ambiguities=list(extraction.ambiguities),
                                clarification_key="intent")
    missing = []
    alternative_groups = REQUIRED_FIELD_ALTERNATIVES.get(extraction.intent, ())
    covered_fields = {name for group in alternative_groups for name in group}
    for group in alternative_groups:
        has_value = any(getattr(extraction, name) not in (None, "") for name in group)
        unresolved_stated_price = (extraction.intent == Intent.SALE and "total_amount" in group
                                   and extraction.stated_price is not None
                                   and extraction.price_basis.value == "unknown")
        if not has_value and not unresolved_stated_price:
            missing.append("sale_price" if extraction.intent == Intent.SALE and "unit_price" in group else group[0])
    missing.extend(name for name in REQUIRED_FIELDS.get(extraction.intent, ())
                   if name not in covered_fields and getattr(extraction, name) in (None, ""))
    if extraction.intent == Intent.SALE and extraction.stated_price is not None and extraction.price_basis.value == "unknown":
        missing.insert(0, "price_basis")
    # Collapse model-reported alternatives into one genuinely missing event
    # requirement, and do not re-add a field already covered by an alternative.
    aliases = {name for group in alternative_groups for name in group}
    optional = set(OPTIONAL_FIELDS.get(extraction.intent, ()))
    if extraction.intent == Intent.SALE:
        aliases.update({"unit_price", "stated_price"})
    for name in extraction.missing_information:
        if name in optional:
            continue
        if extraction.intent == Intent.CANCELLATION and name == "order_reference":
            continue
        if name not in aliases and name not in missing and getattr(extraction, name, None) is None:
            missing.append(name)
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
    # Model-level constraints reject negative values before this validator;
    # these checks cover cross-field semantic errors.
    if contradictions:
        return ValidationResult(status=ValidationStatus.INVALID, missing_fields=missing,
                                ambiguities=list(extraction.ambiguities),
                                contradictions=contradictions, clarification_key="contradiction")
    if missing or extraction.ambiguities:
        first = missing[0] if missing else None
        if first is None:
            detail = extraction.ambiguities[0].lower()
            first = ("price_basis" if "price" in detail else
                     "ambiguous_date" if "date" in detail else
                     "ambiguous_product" if "product" in detail or "item" in detail else "ambiguity")
        return ValidationResult(status=ValidationStatus.INCOMPLETE, missing_fields=missing,
                                ambiguities=list(extraction.ambiguities), clarification_key=first)
    return ValidationResult(status=ValidationStatus.READY)
