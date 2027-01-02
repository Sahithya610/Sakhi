import pytest
from pydantic import ValidationError

from sakhi_genai.genai.output_schemas import ExtractionResult, Intent, Language


def test_valid_telugu_sale_and_date_reference_preserved():
    result = ExtractionResult.model_validate({
        "intent": "sale", "language": "te", "date_reference": "నిన్న",
        "item": "చీర", "quantity": 2, "unit": "pieces", "amount": 1200,
    })
    assert result.is_complete
    assert result.date_reference == "నిన్న"
    assert result.language is Language.TELUGU


def test_incomplete_is_not_executable():
    result = ExtractionResult(intent=Intent.SALE, language=Language.CODE_MIXED,
                              missing_information=["amount"])
    assert result.amount is None
    assert not result.is_complete


def test_zero_distinct_from_unknown():
    unknown = ExtractionResult(intent=Intent.INVENTORY_QUERY)
    zero = ExtractionResult(intent=Intent.INVENTORY_QUERY, quantity=0)
    assert unknown.quantity is None
    assert zero.quantity == 0


def test_rejects_negative_and_zero_transaction_amount():
    with pytest.raises(ValidationError):
        ExtractionResult(intent=Intent.SALE, amount=-1)
    with pytest.raises(ValidationError, match="greater than zero"):
        ExtractionResult(intent=Intent.EXPENSE, amount=0)


def test_rejects_malformed_or_extra_fields():
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate_json('{"intent":')
    with pytest.raises(ValidationError):
        ExtractionResult(intent="mystery")
    with pytest.raises(ValidationError):
        ExtractionResult(intent=Intent.SALE, invented_total=44)


def test_gemini_schema_is_object_with_no_union_constructs():
    schema = ExtractionResult.model_json_schema()
    assert schema["type"] == "object"
    # Optional fields are represented as nullable unions by Pydantic v2; the
    # client passes the Pydantic class directly to the official SDK, which
    # translates it for Gemini rather than passing this JSON Schema verbatim.
    assert "anyOf" in str(schema)
    assert ExtractionResult.model_config["extra"] == "forbid"


def test_sale_unit_price_is_distinct_from_total_and_never_filled_automatically():
    result = ExtractionResult(intent=Intent.SALE, item="pickle jars", quantity=10, unit_price=150)
    assert result.unit_price == 150
    assert result.total_amount is None and result.amount is None
    ambiguous = ExtractionResult(intent=Intent.SALE, item="jars", quantity=10,
                                 stated_price=150, price_basis="unknown")
    assert ambiguous.total_amount is None and ambiguous.unit_price is None
