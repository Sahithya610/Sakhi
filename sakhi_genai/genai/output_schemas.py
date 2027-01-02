"""LLM extraction contracts. These models are not persistence or tool payloads."""

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Language(str, Enum):
    TELUGU = "te"
    ENGLISH = "en"
    HINDI = "hi"
    TAMIL = "ta"
    KANNADA = "kn"
    MALAYALAM = "ml"
    MARATHI = "mr"
    BENGALI = "bn"
    GUJARATI = "gu"
    ODIA = "or"
    PUNJABI = "pa"
    CODE_MIXED = "code_mixed"
    UNKNOWN = "unknown"


class Intent(str, Enum):
    SALE = "sale"
    EXPENSE = "expense"
    PRODUCTION = "production"
    STOCK = "stock"
    UDHAAR = "udhaar"
    PARTIAL_PAYMENT = "partial_payment"
    CUSTOMER_ADVANCE = "customer_advance"
    SUPPLIER_CREDIT = "supplier_credit"
    RETURN = "return"
    ORDER_FEASIBILITY = "order_feasibility"
    CASH_QUERY = "cash_query"
    INVENTORY_QUERY = "inventory_query"
    BUSINESS_PROGRESS_RECORD = "business_progress_record"
    CORRECTION = "correction"
    CANCELLATION = "cancellation"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"


class PriceBasis(str, Enum):
    UNIT = "unit"
    TOTAL = "total"
    UNKNOWN = "unknown"


class ExtractionResult(BaseModel):
    """Possibly incomplete understanding of a user message; never executable."""

    model_config = ConfigDict(extra="forbid")

    intent: Intent
    language: Language = Language.UNKNOWN
    # Filled by EntityExtractor from the exact input. Never ask an LLM to
    # reconstruct the transcript. Evidence quotes below preserve field source.
    original_utterance: Optional[str] = None
    field_provenance: dict[str, str] = Field(default_factory=dict)
    # Keep the original wording so downstream clarification can preserve context.
    date_reference: Optional[str] = None
    item: Optional[str] = None
    quantity: Optional[float] = Field(default=None, ge=0)
    unit: Optional[str] = None
    # For sales, keep a stated per-unit price separate from an explicit total.
    # Extraction must not derive one from the other.
    unit_price: Optional[float] = Field(default=None, ge=0)
    total_amount: Optional[float] = Field(default=None, ge=0)
    stated_price: Optional[float] = Field(default=None, ge=0)
    price_basis: PriceBasis = PriceBasis.UNKNOWN
    # General/legacy event amount. A sale may use this only for an explicitly
    # stated total; unit prices belong in unit_price.
    amount: Optional[float] = Field(default=None, ge=0)
    paid_amount: Optional[float] = Field(default=None, ge=0)
    remaining_amount: Optional[float] = Field(default=None, ge=0)
    counterparty: Optional[str] = None
    order_reference: Optional[str] = None
    target_quantity: Optional[float] = Field(default=None, ge=0)
    available_quantity: Optional[float] = Field(default=None, ge=0)
    correction_target: Optional[str] = None
    correction_value: Optional[str] = None
    missing_information: list[str] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_event_semantics(self):
        # A stated transaction amount/quantity must be positive. Zero remains a
        # valid explicit result for stock and query quantities; absence is None.
        if self.intent in {Intent.SALE, Intent.EXPENSE, Intent.UDHAAR,
                           Intent.PARTIAL_PAYMENT, Intent.CUSTOMER_ADVANCE,
                           Intent.SUPPLIER_CREDIT, Intent.RETURN}:
            if self.amount is not None and self.amount <= 0:
                raise ValueError("transaction amount must be greater than zero")
        if self.intent == Intent.SALE:
            for name in ("unit_price", "total_amount"):
                value = getattr(self, name)
                if value is not None and value <= 0:
                    raise ValueError(f"{name} must be greater than zero")
        if self.intent in {Intent.SALE, Intent.PRODUCTION, Intent.RETURN}:
            if self.quantity is not None and self.quantity <= 0:
                raise ValueError("event quantity must be greater than zero")
        if self.intent == Intent.PARTIAL_PAYMENT and self.paid_amount is not None and self.paid_amount <= 0:
            raise ValueError("partial payment must be greater than zero")
        if self.intent == Intent.ORDER_FEASIBILITY:
            if self.target_quantity is not None and self.target_quantity <= 0:
                raise ValueError("target quantity must be greater than zero")
        return self

    @property
    def is_complete(self) -> bool:
        """Whether extraction itself found no gaps; not authorization to write."""
        return not self.missing_information and not self.ambiguities and self.intent not in {
            Intent.UNSUPPORTED, Intent.AMBIGUOUS
        }


# Named aliases provide intent-specific schema names while keeping one consistent
# wire format for Gemini's native structured output (no discriminated union).
SaleExtraction = ExtractionResult
ExpenseExtraction = ExtractionResult
ProductionExtraction = ExtractionResult
StockExtraction = ExtractionResult
UdhaarExtraction = ExtractionResult
PartialPaymentExtraction = ExtractionResult
CustomerAdvanceExtraction = ExtractionResult
SupplierCreditExtraction = ExtractionResult
ReturnExtraction = ExtractionResult
OrderFeasibilityExtraction = ExtractionResult
BusinessQueryExtraction = ExtractionResult
ProgressRecordExtraction = ExtractionResult
CorrectionExtraction = ExtractionResult
CancellationExtraction = ExtractionResult
