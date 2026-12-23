import pytest
from pydantic import ValidationError

from app.genai.clarification import clarify
from app.genai.output_schemas import ExtractionResult, Intent, Language
from app.genai.validators import ValidationStatus, validate_extraction


def test_missing_sale_fields_and_one_question():
    result = ExtractionResult(intent=Intent.SALE, item="pickle jars", quantity=10)
    answer = clarify(result)
    assert answer.validation.status is ValidationStatus.INCOMPLETE
    assert answer.validation.missing_fields == ["total_amount"]
    assert answer.question == "What was the total sale amount?"
    assert answer.field == "total_amount"


def test_valid_expense_ready_without_question():
    result = ExtractionResult(intent=Intent.EXPENSE, item="mangoes", amount=300)
    answer = clarify(result)
    assert answer.validation.status is ValidationStatus.READY
    assert not answer.needs_clarification
    assert answer.question is None


def test_contradictory_payment_is_invalid():
    result = ExtractionResult(intent=Intent.PARTIAL_PAYMENT, paid_amount=700, amount=500)
    validation = validate_extraction(result)
    assert validation.status is ValidationStatus.INVALID
    assert "paid_amount exceeds stated amount" in validation.contradictions


def test_invalid_values_rejected_by_schema():
    with pytest.raises(ValidationError):
        ExtractionResult(intent=Intent.SALE, amount=-12)


def test_telugu_and_code_mixed_questions():
    te = clarify(ExtractionResult(intent=Intent.SALE, language=Language.TELUGU,
                                  item="పచ్చడి", quantity=10))
    mixed = clarify(ExtractionResult(intent=Intent.SALE, language=Language.CODE_MIXED,
                                     item="pickle", quantity=10))
    assert te.question == "\u0c2e\u0c4a\u0c24\u0c4d\u0c24\u0c02 \u0c05\u0c2e\u0c4d\u0c2e\u0c15\u0c02 \u0c2e\u0c4a\u0c24\u0c4d\u0c24\u0c02 \u0c0e\u0c02\u0c24?"
    assert mixed.question == "Total sale amount \u0c0e\u0c02\u0c24?"


def test_ambiguous_product_asks_about_reference():
    result = ExtractionResult(intent=Intent.SALE, language=Language.ENGLISH,
                              ambiguities=["product reference unclear"])
    answer = clarify(result)
    assert answer.validation.status is ValidationStatus.INCOMPLETE
    assert answer.question == "Which product did you mean?"


def test_partial_payment_never_infers_status_or_balance():
    result = ExtractionResult(intent=Intent.PARTIAL_PAYMENT, paid_amount=500)
    answer = clarify(result)
    assert answer.validation.status is ValidationStatus.INCOMPLETE
    assert "amount" in answer.validation.missing_fields
    assert result.remaining_amount is None


def test_ambiguous_sale_price_requests_price_basis():
    result = ExtractionResult(intent=Intent.SALE, item="jars", quantity=10,
                              stated_price=100, price_basis="unknown",
                              ambiguities=["price basis unclear"])
    answer = clarify(result)
    assert answer.field == "price_basis"
    assert answer.question == "Was that price per item or the total for the sale?"
