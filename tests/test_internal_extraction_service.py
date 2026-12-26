from datetime import datetime, timezone
from decimal import Decimal
import json

import pytest
from pydantic import ValidationError

from sakhi_genai.genai.extraction_service import (
    ExtractionContext,
    ExtractionResponseV1,
    ExtractionServiceError,
    ExtractedEventV1,
    PendingDraftContext,
    ProductReference,
    extract_utterance,
)
from sakhi_genai.genai.llm_client import LLMClientError
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent, Language
from sakhi_genai.genai.validators import validate_extraction


class FakeExtractor:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def extract(self, message, *, preferred_language=None):
        self.calls.append((message, preferred_language))
        if self.error:
            raise self.error
        return self.result


def context(**updates):
    values = {
        "founder_id": "founder-verified-by-host",
        "business_id": "business-verified-by-host",
        "session_id": "session-1",
        "source_utterance_id": "utterance-42",
        "reference_timestamp": datetime(2026, 12, 24, 10, 30, tzinfo=timezone.utc),
        "timezone": "Asia/Kolkata",
        "preferred_language": "en",
        "available_products": (ProductReference(reference_id="catalog-1", display_name="pickle jars"),),
        "pending_draft": PendingDraftContext(draft_id="draft-1", state="draft"),
    }
    values.update(updates)
    return ExtractionContext.model_validate(values)


def test_english_extraction_preserves_source_and_context_id_is_backend_assigned():
    source = "I sold 10 pickle jars at 150 rupees each."
    extractor = FakeExtractor(ExtractionResult(intent=Intent.SALE, language=Language.ENGLISH,
        item="pickle jars", quantity=10, unit_price=150, price_basis="unit"))
    response = extract_utterance(source, context(), extractor=extractor)
    assert response.original_utterance == source
    assert response.events[0].extraction.original_utterance == source
    assert response.source_utterance_id == "utterance-42"
    assert response.events[0].missing_fields == ("total_amount",)
    assert response.events[0].financial_facts.unit_price == Decimal("150.0")
    assert response.events[0].financial_facts.total_amount is None
    assert extractor.calls == [(source, "en")]


def test_telugu_and_code_mixed_inputs_keep_utf8_and_relative_date_wording():
    telugu = "\u0c08 \u0c30\u0c4b\u0c1c\u0c41 20 \u0c1c\u0c3e\u0c21\u0c40\u0c32\u0c41 \u0c24\u0c2f\u0c3e\u0c30\u0c41 \u0c1a\u0c47\u0c36\u0c3e\u0c28\u0c41"
    te_extractor = FakeExtractor(ExtractionResult(intent=Intent.PRODUCTION, language=Language.TELUGU,
        item="\u0c1c\u0c3e\u0c21\u0c40\u0c32\u0c41", quantity=20, date_reference="\u0c08 \u0c30\u0c4b\u0c1c\u0c41"))
    te = extract_utterance(telugu, context(preferred_language="te"), extractor=te_extractor)
    assert te.original_utterance == telugu
    wire = json.dumps(te.model_dump(mode="json"), ensure_ascii=False).encode("utf-8")
    assert telugu.encode("utf-8") in wire
    assert te.events[0].relative_date_wording == "\u0c08 \u0c30\u0c4b\u0c1c\u0c41"

    mixed = "Ninna 10 pickle jars ammanu, each 150 rupees"
    mixed_extractor = FakeExtractor(ExtractionResult(intent=Intent.SALE, language=Language.CODE_MIXED,
        item="pickle jars", quantity=10, unit_price=150, date_reference="Ninna", price_basis="unit"))
    mixed_result = extract_utterance(mixed, context(preferred_language="code_mixed"), extractor=mixed_extractor)
    assert mixed_result.detected_language is Language.CODE_MIXED
    assert mixed_result.events[0].relative_date_wording == "Ninna"


def test_context_validation_requires_trusted_identity_valid_timezone_and_language():
    with pytest.raises(ValidationError):
        context(founder_id="")
    with pytest.raises(ValidationError, match="at least 1 character"):
        context(timezone="")
    with pytest.raises(ValidationError, match="timezone"):
        context(reference_timestamp=datetime(2026, 12, 24, 10, 30))
    with pytest.raises(ValidationError, match="supported language"):
        context(preferred_language="xx")


def test_multiple_events_keep_independent_evidence_missing_and_validation():
    first = ExtractionResult(intent=Intent.SALE, language=Language.ENGLISH,
        original_utterance="Sold jars for 300; spent 40 on labels.", item="jars", quantity=2,
        total_amount=300, field_provenance={"item": "jars", "total_amount": "300"})
    second = ExtractionResult(intent=Intent.EXPENSE, language=Language.ENGLISH,
        original_utterance="Sold jars for 300; spent 40 on labels.", item="labels",
        field_provenance={"item": "labels", "amount": "40"})
    events = tuple(ExtractedEventV1(
        position=index,
        extraction=event,
        validation=validate_extraction(event),
        missing_fields=tuple(validate_extraction(event).missing_fields),
    ) for index, event in enumerate((first, second)))
    response = ExtractionResponseV1(
        original_utterance=first.original_utterance,
        detected_language=Language.ENGLISH,
        routing_category="multiple_events",
        events=events,
    )
    assert len(response.events) == 2
    assert response.events[0].extraction.field_provenance["total_amount"] == "300"
    assert response.events[1].missing_fields == ("amount",)
    payload = json.loads(json.dumps(response.model_dump(mode="json"), ensure_ascii=False))
    assert len(payload["events"]) == 2
    assert payload["events"][1]["missing_fields"] == ["amount"]


def test_unknown_values_remain_none_and_missing_fields_are_not_zero():
    extractor = FakeExtractor(ExtractionResult(intent=Intent.PARTIAL_PAYMENT,
        language=Language.ENGLISH, paid_amount=500))
    response = extract_utterance("The customer paid 500.", context(), extractor=extractor)
    event = response.events[0]
    assert event.extraction.amount is None
    assert event.extraction.total_amount is None
    assert event.extraction.remaining_amount is None
    assert event.financial_facts.amount is None
    assert "amount" in event.missing_fields
    assert event.extraction.amount != 0


def test_invalid_extractor_object_and_trusted_identifier_in_model_output_fail_safely():
    bad = FakeExtractor({"intent": "sale", "founder_id": "attacker-value"})
    with pytest.raises(ExtractionServiceError) as caught:
        extract_utterance("sale", context(), extractor=bad)
    assert caught.value.category == "invalid_model_output"
    assert "attacker-value" not in str(caught.value)
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate({"intent": "sale", "founder_id": "attacker-value"})


def test_provider_timeout_and_failure_are_sanitized_and_categorized():
    with pytest.raises(ExtractionServiceError) as timeout:
        extract_utterance("private founder utterance", context(), extractor=FakeExtractor(error=TimeoutError()))
    assert timeout.value.category == "timeout"
    assert "private founder utterance" not in str(timeout.value)

    provider_error = LLMClientError("safe provider failure", status_code=503, category="service_unavailable")
    with pytest.raises(ExtractionServiceError) as failure:
        extract_utterance("private founder utterance", context(), extractor=FakeExtractor(error=provider_error))
    assert failure.value.category == "service_unavailable"
    assert failure.value.status_code == 503
    assert "private founder utterance" not in str(failure.value)


def test_extraction_service_has_no_backend_or_speech_execution_dependency():
    extractor = FakeExtractor(ExtractionResult(intent=Intent.CASH_QUERY, language=Language.ENGLISH))
    response = extract_utterance("How much cash do I have?", context(), extractor=extractor)
    assert response.routing_category == "read_query"
    assert not hasattr(extractor, "backend")
    assert not hasattr(extractor, "tools")


def test_decimal_wire_facts_keep_values_separate_and_serialize_as_decimal_strings():
    extractor = FakeExtractor(ExtractionResult(intent=Intent.PARTIAL_PAYMENT,
        language=Language.ENGLISH, total_amount=1200, paid_amount=500))
    response = extract_utterance("The sale total was 1200; paid 500.", context(), extractor=extractor)
    facts = response.events[0].financial_facts
    assert facts.total_amount == Decimal("1200.0")
    assert facts.paid_amount == Decimal("500.0")
    assert facts.remaining_amount is None
    dumped = response.model_dump(mode="json")
    assert dumped["events"][0]["financial_facts"]["total_amount"] == "1200.0"


def test_detectable_contradiction_is_returned_without_calculating_a_balance():
    extractor = FakeExtractor(ExtractionResult(intent=Intent.PARTIAL_PAYMENT,
        language=Language.ENGLISH, amount=1000, paid_amount=1200))
    response = extract_utterance("Sale was 1000; customer paid 1200.", context(), extractor=extractor)
    event = response.events[0]
    assert event.validation.status.value == "invalid"
    assert event.contradictions == ("paid_amount exceeds stated amount",)
    assert event.financial_facts.remaining_amount is None
