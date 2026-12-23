"""Deterministic, one-question-at-a-time clarification prompts."""

from dataclasses import dataclass

from app.genai.output_schemas import ExtractionResult, Language
from app.genai.validators import ValidationResult, ValidationStatus, validate_extraction


@dataclass(frozen=True)
class ClarificationResult:
    validation: ValidationResult
    question: str | None
    field: str | None

    @property
    def needs_clarification(self) -> bool:
        return self.validation.status != ValidationStatus.READY


QUESTIONS = {
    "en": {
        "item": "Which product was this for?", "quantity": "How many did you sell?",
        "amount": "How much did you sell each jar for?", "paid_amount": "How much did the customer pay?",
        "target_quantity": "How many items are in the order?", "correction_target": "Which business entry should I correct?",
        "correction_value": "What should the corrected value be?", "order_reference": "Which order should I cancel?",
        "intent": "Was this a sale, an advance, or something else?",
        "contradiction": "I found conflicting payment details. What amount was paid?",
        "ambiguous_date": "Which date did you mean?", "ambiguous_product": "Which product did you mean?",
    },
    "te": {
        "item": "ఏ ఉత్పత్తి గురించి చెబుతున్నారు?", "quantity": "ఎన్ని అమ్మారు?",
        "amount": "ఒక్కో జార్ ఎంతకు అమ్మారు?", "paid_amount": "కస్టమర్ ఎంత చెల్లించారు?",
        "target_quantity": "ఆర్డర్‌లో ఎన్ని వస్తువులు ఉన్నాయి?", "correction_target": "ఏ వ్యాపార నమోదును సరిచేయాలి?",
        "correction_value": "సరిచేసిన విలువ ఎంత?", "order_reference": "ఏ ఆర్డర్‌ను రద్దు చేయాలి?",
        "intent": "ఇది అమ్మకమా, అడ్వాన్సా, లేక మరేదైనా?",
        "contradiction": "చెల్లింపు వివరాల్లో తేడా ఉంది. ఎంత చెల్లించారు?",
        "ambiguous_date": "మీరు ఏ తేదీని ఉద్దేశించారు?", "ambiguous_product": "మీరు ఏ ఉత్పత్తిని ఉద్దేశించారు?",
    },
    "code_mixed": {
        "item": "ఏ product గురించి చెబుతున్నారు?", "quantity": "ఎన్ని sell చేశారు?",
        "amount": "ఒక్కో jar ఎంతకు sell చేశారు?", "paid_amount": "Customer ఎంత pay చేశారు?",
        "target_quantity": "Order లో ఎన్ని items ఉన్నాయి?", "correction_target": "ఏ business entry correct చేయాలి?",
        "correction_value": "Correct చేసిన value ఎంత?", "order_reference": "ఏ order cancel చేయాలి?",
        "intent": "ఇది saleనా, advanceనా, లేక ఇంకేదైనా?",
        "contradiction": "Payment details లో తేడా ఉంది. ఎంత pay చేశారు?",
        "ambiguous_date": "ఏ date ఉద్దేశించారు?", "ambiguous_product": "ఏ product ఉద్దేశించారు?",
    },
}


def clarify(extraction: ExtractionResult) -> ClarificationResult:
    validation = validate_extraction(extraction)
    if validation.status == ValidationStatus.READY:
        return ClarificationResult(validation, None, None)
    field = validation.clarification_key or "intent"
    if extraction.ambiguities and any(token in extraction.ambiguities[0].lower() for token in ("product", "item")):
        field = "ambiguous_product"
    elif extraction.ambiguities and "date" in extraction.ambiguities[0].lower():
        field = "ambiguous_date"
    if field.startswith("clarify "):
        detail = field.removeprefix("clarify ").lower()
        field = "ambiguous_date" if "date" in detail else "ambiguous_product" if "product" in detail or "item" in detail else "intent"
    lang = extraction.language.value
    language = lang if lang in QUESTIONS else "en"
    key = field if field in QUESTIONS[language] else "intent"
    return ClarificationResult(validation, QUESTIONS[language][key], field)


def get_clarification(extraction: ExtractionResult) -> ClarificationResult:
    """Alias with an explicit name for conversation-manager call sites."""
    return clarify(extraction)
