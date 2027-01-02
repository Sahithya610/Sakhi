from decimal import Decimal

import pytest
from pydantic import ValidationError

from sakhi_genai.genai.entity_extractor import EntityExtractor
from sakhi_genai.genai.extraction_service import ExtractionContext, ExtractionServiceError, extract_utterance
from sakhi_genai.genai.ledger_extraction import (
    LedgerEventExtraction,
    LedgerEventType as E,
    LedgerExtractionEnvelope,
    OrderOperation as O,
    PaymentStatus,
)
from sakhi_genai.genai.llm_client import _gemini_developer_json_schema
from sakhi_genai.genai.output_schemas import Language


def ctx(language="en"):
    return ExtractionContext(founder_id="trusted-founder", session_id="s-1", preferred_language=language)


def event(kind, evidence, **kwargs):
    if "field_evidence" not in kwargs:
        facts = {
            "product_mention": kwargs.get("product_mention"),
            "quantity": kwargs.get("quantity"),
            "unit": kwargs.get("unit"),
            "unit_price": kwargs.get("unit_price"),
            "total_amount": kwargs.get("total_amount"),
            "stated_price": kwargs.get("stated_price"),
            "amount": kwargs.get("amount"),
            "paid_amount": kwargs.get("paid_amount"),
            "remaining_amount": kwargs.get("remaining_amount"),
            "date_wording": kwargs.get("date_wording"),
            "correction_target": kwargs.get("correction_target"),
            "correction_value": kwargs.get("correction_value"),
            "unsupported_operation": kwargs.get("unsupported_operation"),
        }
        status = kwargs.get("payment_status", PaymentStatus.UNKNOWN)
        if status != PaymentStatus.UNKNOWN:
            facts["payment_status"] = status.value if isinstance(status, PaymentStatus) else str(status)
        basis = kwargs.get("price_basis")
        if basis is not None and getattr(basis, "value", basis) != "unknown":
            facts["price_basis"] = getattr(basis, "value", basis)
        kwargs["field_evidence"] = {
            key: str(value) for key, value in facts.items()
            if value is not None and str(value).casefold() in evidence.casefold()
        }
    return LedgerEventExtraction(event_type=kind, source_evidence=evidence, **kwargs)


class MultiExtractor:
    def __init__(self, envelope):
        self.envelope = envelope
        self.calls = []

    def extract_events(self, message, *, preferred_language=None):
        self.calls.append((message, preferred_language))
        return self.envelope


class FakeLLM:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def generate_structured_response(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


@pytest.mark.parametrize("kind,phrase,kwargs", [
    (E.OPENING_STOCK, "I started with 50 bottles.", {"product_mention": "bottles", "quantity": "50"}),
    (E.PRODUCTION, "I made 20 more bottles.", {"product_mention": "bottles", "quantity": "20"}),
    (E.CASH_SALE, "I sold 10 bottles for 1500 rupees in cash.", {"product_mention": "bottles", "quantity": "10", "total_amount": "1500", "payment_status": PaymentStatus.CASH}),
    (E.CREDIT_SALE, "I sold 10 bottles on credit for 1500 rupees.", {"product_mention": "bottles", "quantity": "10", "total_amount": "1500", "payment_status": PaymentStatus.CREDIT}),
    (E.EXPENSE, "I spent 300 rupees on mangoes.", {"product_mention": "mangoes", "amount": "300"}),
    (E.CREDIT_REPAYMENT, "The customer repaid 500 rupees of old credit.", {"amount": "500"}),
    (E.GIFT, "I gave 3 bottles as gifts.", {"product_mention": "bottles", "quantity": "3"}),
    (E.DAMAGE, "Two bottles were damaged.", {"product_mention": "bottles", "quantity": "2", "field_evidence": {"product_mention": "bottles", "quantity": "Two bottles"}}),
    (E.PHYSICAL_STOCK_OBSERVATION, "I counted 35 bottles today.", {"product_mention": "bottles", "quantity": "35", "date_wording": "today"}),
])
def test_each_ledger_event_type_is_extracted_as_its_own_event(kind, phrase, kwargs):
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(event(kind, phrase, **kwargs),)))
    result = extract_utterance(phrase, ctx(), extractor=extractor)
    assert result.events[0].event_type == kind
    assert result.events[0].source_evidence == phrase
    assert result.events[0].validation.status.value == "ready"


def test_actual_entity_extractor_uses_one_native_structured_request_for_many_events():
    source = "I started with 50 bottles, made 20 more, and gave 3 as gifts."
    envelope = LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.OPENING_STOCK, "I started with 50 bottles", product_mention="bottles", quantity="50"),
        event(E.PRODUCTION, "made 20 more", product_mention="bottles", quantity="20"),
        event(E.GIFT, "gave 3 as gifts", product_mention="bottles", quantity="3"),
    ))
    llm = FakeLLM(envelope)
    response = extract_utterance(source, ctx(), extractor=EntityExtractor(llm))
    assert len(llm.calls) == 1
    assert llm.calls[0]["response_schema"] is LedgerExtractionEnvelope
    assert [item.event_type for item in response.events] == [E.OPENING_STOCK, E.PRODUCTION, E.GIFT]
    assert [item.position for item in response.events] == [0, 1, 2]
    assert response.routing_category == "multiple_events"
    assert response.original_utterance == source


def test_repeated_events_keep_order_and_do_not_share_quantities():
    source = "I gifted two bottles and damaged three."
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.GIFT, "gifted two bottles", product_mention="bottles", quantity="2"),
        event(E.DAMAGE, "damaged three", product_mention="bottles", quantity="3"),
    )))
    result = extract_utterance(source, ctx(), extractor=extractor)
    assert [item.quantity for item in result.events] == [Decimal("2"), Decimal("3")]
    assert [item.event_type for item in result.events] == [E.GIFT, E.DAMAGE]


def test_repeated_same_type_events_remain_separate():
    source = "I gave 2 bottles to Asha and 3 bottles to Ravi as gifts."
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.GIFT, "gave 2 bottles to Asha", product_mention="bottles", quantity="2"),
        event(E.GIFT, "3 bottles to Ravi as gifts", product_mention="bottles", quantity="3"),
    )))
    result = extract_utterance(source, ctx(), extractor=extractor)
    assert len(result.events) == 2
    assert [item.event_type for item in result.events] == [E.GIFT, E.GIFT]
    assert [item.quantity for item in result.events] == [Decimal("2"), Decimal("3")]
    assert [item.source_evidence for item in result.events] == [
        "gave 2 bottles to Asha", "3 bottles to Ravi as gifts"
    ]


def test_mixed_complete_and_incomplete_events_are_validated_independently():
    source = "I made 20 bottles and spent money on labels."
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.PRODUCTION, "made 20 bottles", product_mention="bottles", quantity="20"),
        event(E.EXPENSE, "spent money on labels", product_mention="labels"),
    )))
    result = extract_utterance(source, ctx(), extractor=extractor)
    assert result.events[0].validation.status.value == "ready"
    assert result.events[1].validation.status.value == "incomplete"
    assert result.events[1].missing_fields == ("amount",)
    assert "expense" in result.events[1].clarification_question


def test_observation_and_explanations_remain_separate_without_reconciliation():
    source = "I counted 35 bottles today; two were gifted and three were damaged."
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.PHYSICAL_STOCK_OBSERVATION, "counted 35 bottles today", product_mention="bottles", quantity="35", date_wording="today"),
        event(E.GIFT, "two were gifted", product_mention="bottles", quantity="2", field_evidence={"product_mention": "bottles", "quantity": "two"}),
        event(E.DAMAGE, "three were damaged", product_mention="bottles", quantity="3", field_evidence={"product_mention": "bottles", "quantity": "three"}),
    )))
    result = extract_utterance(source, ctx(), extractor=extractor)
    assert [item.event_type for item in result.events] == [E.PHYSICAL_STOCK_OBSERVATION, E.GIFT, E.DAMAGE]
    assert result.events[0].financial_facts.quantity == Decimal("35")
    assert all(item.validation.status.value == "ready" for item in result.events)


def test_opening_stock_production_and_credit_sale_are_distinct():
    source = "Started with 50 bottles; made 20; sold 10 on credit."
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.OPENING_STOCK, "Started with 50 bottles", product_mention="bottles", quantity="50"),
        event(E.PRODUCTION, "made 20", product_mention="bottles", quantity="20"),
        event(E.CREDIT_SALE, "sold 10 on credit", product_mention="bottles", quantity="10", payment_status=PaymentStatus.CREDIT),
    )))
    result = extract_utterance(source, ctx(), extractor=extractor)
    assert [item.event_type for item in result.events] == [E.OPENING_STOCK, E.PRODUCTION, E.CREDIT_SALE]
    assert result.events[2].missing_fields == ("sale_price",)
    assert result.events[2].financial_facts.total_amount is None


@pytest.mark.parametrize("phrase,operation", [
    ("A customer returned two bottles.", "customer_return"),
    ("I bought supplies on supplier credit.", "supplier_credit"),
])
def test_unsupported_operations_are_not_mapped_to_another_event(phrase, operation):
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.UNSUPPORTED, phrase, unsupported_operation=operation),
    )))
    result = extract_utterance(phrase, ctx(), extractor=extractor)
    assert result.routing_category == "unsupported"
    assert result.events[0].unsupported_operation is True
    assert result.events[0].event_type == E.UNSUPPORTED
    assert result.events[0].event_type not in {E.GIFT, E.DAMAGE, E.EXPENSE, E.PRODUCTION}


def test_exact_decimal_precision_and_zero_are_preserved_without_float_conversion():
    source = "The customer paid 12345678901234567890.1200 rupees; remaining is 0."
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.CREDIT_REPAYMENT, source, amount="12345678901234567890.1200", remaining_amount="0"),
    )))
    result = extract_utterance(source, ctx(), extractor=extractor)
    facts = result.events[0].financial_facts
    assert facts.amount == Decimal("12345678901234567890.1200")
    assert facts.remaining_amount == Decimal("0")
    assert facts.paid_amount is None
    assert result.model_dump(mode="json")["events"][0]["financial_facts"]["amount"] == "12345678901234567890.1200"


def test_explicit_unit_price_total_and_ambiguous_stated_price_remain_separate():
    source = "Sold 3 jars at 33.33 each; total 100 rupees in cash."
    sale = event(E.CASH_SALE, source, product_mention="jars", quantity="3",
                 unit_price="33.33", total_amount="100", payment_status=PaymentStatus.CASH)
    response = extract_utterance(source, ctx(), extractor=MultiExtractor(LedgerExtractionEnvelope(
        language=Language.ENGLISH, events=(sale,),
    )))
    facts = response.events[0].financial_facts
    assert facts.quantity == Decimal("3")
    assert facts.unit_price == Decimal("33.33")
    assert facts.total_amount == Decimal("100")
    assert response.events[0].contradictions == ()  # backend owns product/total comparison

    ambiguous_source = "Sold 4 jars at 100."
    ambiguous = event(E.AMBIGUOUS, ambiguous_source, product_mention="jars", quantity="4",
                      stated_price="100", ambiguities=("price basis is unclear",))
    result = extract_utterance(ambiguous_source, ctx(), extractor=MultiExtractor(
        LedgerExtractionEnvelope(language=Language.ENGLISH, events=(ambiguous,)),
    ))
    assert result.events[0].financial_facts.stated_price == Decimal("100")
    assert result.events[0].financial_facts.total_amount is None
    assert result.events[0].validation.status.value == "incomplete"


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1e4", "1,000", "-1", "1.2.3", 10])
def test_malformed_or_invalid_decimal_values_are_rejected(value):
    with pytest.raises(ValidationError):
        event(E.PRODUCTION, "made bottles", product_mention="bottles", quantity=value)


def test_zero_quantity_is_valid_only_for_opening_stock_or_physical_observation():
    assert event(E.OPENING_STOCK, "started with zero", product_mention="bottles", quantity="0").quantity == "0"
    assert event(E.PHYSICAL_STOCK_OBSERVATION, "counted none", product_mention="bottles", quantity="0").quantity == "0"
    with pytest.raises(ValidationError):
        event(E.PRODUCTION, "made zero", product_mention="bottles", quantity="0")


def test_telugu_romanized_and_code_mixed_examples_preserve_text_and_date():
    telugu = "\u0c28\u0c47\u0c28\u0c41 50 \u0c38\u0c40\u0c38\u0c3e\u0c32\u0c24\u0c4b \u0c2a\u0c4d\u0c30\u0c3e\u0c30\u0c02\u0c2d\u0c3f\u0c02\u0c1a\u0c3e\u0c28\u0c41."
    cases = [
        (telugu, Language.TELUGU, telugu, E.OPENING_STOCK, "50", None),
        ("Nenu 50 bottles tho start chesanu.", Language.TELUGU, "50 bottles tho start chesanu", E.OPENING_STOCK, "50", None),
        ("Ninna 10 pickle bottles cash lo total 1500 rupees ki ammanu.", Language.CODE_MIXED, "Ninna 10 pickle bottles cash lo total 1500 rupees ki ammanu", E.CASH_SALE, "10", "1500"),
    ]
    for source, language, evidence, kind, quantity, total in cases:
        product = "\u0c38\u0c40\u0c38\u0c3e\u0c32\u0c24\u0c4b" if source == telugu else "bottles"
        if source.startswith("Ninna"):
            product = "pickle bottles"
        kwargs = {"product_mention": product, "quantity": quantity}
        if total is not None:
            kwargs["total_amount"] = total
        if kind == E.CASH_SALE:
            kwargs["payment_status"] = PaymentStatus.CASH
            kwargs["date_wording"] = "Ninna"
        result = extract_utterance(source, ctx(), extractor=MultiExtractor(LedgerExtractionEnvelope(
            language=language, events=(event(kind, evidence, **kwargs),),
        )))
        assert result.original_utterance == source
        assert result.detected_language == language
        assert result.events[0].source_evidence == evidence
        assert result.events[0].unverifiable_evidence == ()
        if total is not None:
            assert result.events[0].relative_date_wording == "Ninna"


def test_telugu_script_start_production_and_gift_are_distinct_events():
    source = (
        "\u0c28\u0c47\u0c28\u0c41 50 \u0c38\u0c40\u0c38\u0c3e\u0c32\u0c24\u0c4b \u0c2e\u0c4a\u0c26\u0c32\u0c41\u0c2a\u0c46\u0c1f\u0c4d\u0c1f\u0c3e\u0c28\u0c41. "
        "\u0c08\u0c30\u0c4b\u0c1c\u0c41 20 \u0c38\u0c40\u0c38\u0c3e\u0c32\u0c41 \u0c24\u0c2f\u0c3e\u0c30\u0c41 \u0c1a\u0c47\u0c36\u0c3e\u0c28\u0c41. "
        "3 \u0c38\u0c40\u0c38\u0c3e\u0c32\u0c41 \u0c2c\u0c39\u0c41\u0c2e\u0c24\u0c3f\u0c17\u0c3e \u0c07\u0c1a\u0c4d\u0c1a\u0c3e\u0c28\u0c41."
    )
    opening = "50 \u0c38\u0c40\u0c38\u0c3e\u0c32\u0c24\u0c4b \u0c2e\u0c4a\u0c26\u0c32\u0c41\u0c2a\u0c46\u0c1f\u0c4d\u0c1f\u0c3e\u0c28\u0c41"
    production = "20 \u0c38\u0c40\u0c38\u0c3e\u0c32\u0c41 \u0c24\u0c2f\u0c3e\u0c30\u0c41 \u0c1a\u0c47\u0c36\u0c3e\u0c28\u0c41"
    gift = "3 \u0c38\u0c40\u0c38\u0c3e\u0c32\u0c41 \u0c2c\u0c39\u0c41\u0c2e\u0c24\u0c3f\u0c17\u0c3e \u0c07\u0c1a\u0c4d\u0c1a\u0c3e\u0c28\u0c41"
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.TELUGU, events=(
        event(E.OPENING_STOCK, opening, product_mention="\u0c38\u0c40\u0c38\u0c3e\u0c32\u0c24\u0c4b", quantity="50"),
        event(E.PRODUCTION, production, product_mention="\u0c38\u0c40\u0c38\u0c3e\u0c32\u0c41", quantity="20"),
        event(E.GIFT, gift, product_mention="\u0c38\u0c40\u0c38\u0c3e\u0c32\u0c41", quantity="3"),
    )))
    response = extract_utterance(source, ctx("te"), extractor=extractor)
    assert [item.event_type for item in response.events] == [E.OPENING_STOCK, E.PRODUCTION, E.GIFT]
    assert all(item.validation.status.value == "ready" for item in response.events)
    assert response.original_utterance == source


def test_unverifiable_model_evidence_is_flagged_and_blocks_ready_status():
    source = "I made 20 bottles."
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.PRODUCTION, "I made 200 bottles.", product_mention="bottles", quantity="20",
              field_evidence={"product_mention": "bottles", "quantity": "200"}),
    )))
    result = extract_utterance(source, ctx(), extractor=extractor)
    assert result.events[0].unverifiable_evidence == ("source_evidence", "quantity")
    assert result.events[0].validation.status.value == "invalid"
    assert "evidence" in result.events[0].contradictions[0]


def test_event_limit_is_rejected_instead_of_silently_truncating():
    events = tuple(event(E.GIFT, "x", product_mention="bottles", quantity="1") for _ in range(21))
    with pytest.raises(ValidationError):
        LedgerExtractionEnvelope(language=Language.ENGLISH, events=events)


def test_malformed_extractor_response_fails_safely_without_partial_events():
    class BadExtractor:
        def extract_events(self, message, *, preferred_language=None):
            return {"events": "not-an-array"}

    with pytest.raises(ExtractionServiceError) as caught:
        extract_utterance("I made 20 bottles.", ctx(), extractor=BadExtractor())
    assert caught.value.category == "invalid_model_output"


def test_developer_api_schema_conversion_preserves_enums_decimal_strings_and_strict_validation():
    schema = _gemini_developer_json_schema(LedgerExtractionEnvelope)
    nodes = []

    def walk(value):
        if isinstance(value, dict):
            nodes.append(value)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(schema)
    assert all("additionalProperties" not in node and "default" not in node for node in nodes)
    assert schema["$defs"]["LedgerEventType"]["enum"] == [kind.value for kind in E]
    assert schema["$defs"]["OrderOperation"]["enum"] == [kind.value for kind in O]
    assert schema["$defs"]["PaymentStatus"]["enum"] == [item.value for item in PaymentStatus]
    assert schema["$defs"]["LedgerEventExtraction"]["properties"]["quantity"]["anyOf"][0]["type"] == "string"
    with pytest.raises(ValidationError):
        LedgerExtractionEnvelope.model_validate({"language": "en", "events": [{
            "event_type": "production", "quantity": "Infinity", "source_evidence": "bad"
        }]})


def test_reads_corrections_cancellations_and_unsupported_have_safe_routing():
    for kind, expected in ((E.INVENTORY_QUERY, "read_query"), (E.CORRECTION, "correction"),
                           (E.CANCELLATION, "cancellation"), (E.UNSUPPORTED, "unsupported")):
        source = kind.value
        kwargs = {"unsupported_operation": "unknown operation"} if kind == E.UNSUPPORTED else {}
        if kind == E.CORRECTION:
            kwargs.update(correction_target="quantity", correction_value="3")
        response = extract_utterance(source, ctx(), extractor=MultiExtractor(LedgerExtractionEnvelope(
            language=Language.ENGLISH, events=(event(kind, source, **kwargs),),
        )))
        assert response.routing_category == expected


def test_extraction_service_has_no_backend_or_speech_execution_path():
    source = "I made 20 bottles and counted 35 today."
    extractor = MultiExtractor(LedgerExtractionEnvelope(language=Language.ENGLISH, events=(
        event(E.PRODUCTION, "made 20 bottles", product_mention="bottles", quantity="20"),
        event(E.PHYSICAL_STOCK_OBSERVATION, "counted 35 today", product_mention="bottles", quantity="35"),
    )))
    response = extract_utterance(source, ctx(), extractor=extractor)
    assert len(extractor.calls) == 1
    assert not hasattr(extractor, "backend")
    assert not hasattr(extractor, "tools")
    assert not hasattr(extractor, "speech")
    assert len(response.events) == 2
