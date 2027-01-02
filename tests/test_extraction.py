from types import SimpleNamespace

import pytest

from sakhi_genai.genai.entity_extractor import EntityExtractor
from sakhi_genai.genai.intent_classifier import IntentClassifier
from sakhi_genai.genai.llm_client import LLMClientError
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent, Language
from sakhi_genai.genai.prompts import SAKHI_EXTRACTION_SYSTEM_INSTRUCTION


class FakeLLM:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def generate_structured_response(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.result


@pytest.mark.parametrize("message,result", [
    ("I sold 10 pickle jars for 150 rupees each.", ExtractionResult(
        intent=Intent.SALE, language=Language.ENGLISH, quantity=10, item="pickle jars",
        unit="jars", amount=150, missing_information=["total amount"])),
    ("Ninna 10 pickle bottles ammanu.", ExtractionResult(
        intent=Intent.SALE, language=Language.CODE_MIXED, date_reference="Ninna",
        quantity=10, item="pickle bottles", missing_information=["amount"])),
    ("Customer paid 500, remaining amount is pending.", ExtractionResult(
        intent=Intent.PARTIAL_PAYMENT, language=Language.ENGLISH, paid_amount=500,
        missing_information=["remaining amount"])),
    ("I spent 300 rupees on mangoes.", ExtractionResult(
        intent=Intent.EXPENSE, language=Language.ENGLISH, amount=300, item="mangoes")),
    ("Can I accept an order for 30 jars?", ExtractionResult(
        intent=Intent.ORDER_FEASIBILITY, language=Language.ENGLISH, target_quantity=30,
        item="jars", missing_information=["available inventory", "production capacity"])),
    ("मैंने अचार के पाँच जार हर जार 200 रुपये में बेचे", ExtractionResult(
        intent=Intent.SALE, language=Language.HINDI, quantity=5, unit_price=200,
        item="अचार के जार", missing_information=["total_amount"])),
    ("மாம்பழத்திற்கு முந்நூறு ரூபாய் செலவிட்டேன்", ExtractionResult(
        intent=Intent.EXPENSE, language=Language.TAMIL, amount=300, item="மாம்பழம்")),
    ("आज 20 जार बनाए", ExtractionResult(
        intent=Intent.PRODUCTION, language=Language.HINDI, quantity=20, item="जार")),
    ("என்னிடம் எத்தனை ஊறுகாய் ஜாடிகள் உள்ளன?", ExtractionResult(
        intent=Intent.INVENTORY_QUERY, language=Language.TAMIL, item="ஊறுகாய் ஜாடிகள்")),
    ("కస్టమర్‌కు 500 రూపాయలు ఉధారంగా ఇచ్చాను", ExtractionResult(
        intent=Intent.UDHAAR, language=Language.TELUGU, amount=500)),
    ("ग्राहक ने 500 रुपये का भुगतान किया", ExtractionResult(
        intent=Intent.PARTIAL_PAYMENT, language=Language.HINDI, paid_amount=500,
        missing_information=["amount"])),
])
def test_multilingual_and_business_examples(message, result):
    fake = FakeLLM(result)
    extracted = EntityExtractor(fake).extract(message)
    assert extracted.model_copy(update={"original_utterance": None}) == result
    assert extracted.original_utterance == message
    assert len(fake.calls) == 1
    assert fake.calls[0]["response_schema"] is ExtractionResult
    assert "<user_message>" in fake.calls[0]["prompt"]


def test_ambiguous_and_unsupported_requests():
    fake = FakeLLM(ExtractionResult(intent=Intent.AMBIGUOUS, language=Language.UNKNOWN,
                                    ambiguities=["could mean sale or advance"]))
    assert EntityExtractor(fake).extract("500 received").intent is Intent.AMBIGUOUS
    fake.result = ExtractionResult(intent=Intent.UNSUPPORTED)
    assert IntentClassifier(EntityExtractor(fake)).classify("tell me a joke") is Intent.UNSUPPORTED
    assert len(fake.calls) == 2


def test_malformed_llm_output_is_propagated_without_fallback():
    fake = FakeLLM(error=LLMClientError("Gemini returned malformed structured output."))
    with pytest.raises(LLMClientError, match="malformed"):
        EntityExtractor(fake).extract("I sold something")
    assert len(fake.calls) == 1


def test_empty_message_rejected_without_model_call():
    fake = FakeLLM(ExtractionResult(intent=Intent.AMBIGUOUS))
    with pytest.raises(ValueError):
        EntityExtractor(fake).extract("  ")
    assert not fake.calls


def test_prompt_has_evidence_based_event_field_mappings():
    assert "Never multiply quantity by unit price" in SAKHI_EXTRACTION_SYSTEM_INSTRUCTION
    assert "For a customer advance, amount is the stated advance value" in SAKHI_EXTRACTION_SYSTEM_INSTRUCTION
    assert "For a correction, use a concise canonical correction_target" in SAKHI_EXTRACTION_SYSTEM_INSTRUCTION
    assert "Transliteration changes script, not language" in SAKHI_EXTRACTION_SYSTEM_INSTRUCTION
    assert "meaningful content from multiple languages" in SAKHI_EXTRACTION_SYSTEM_INSTRUCTION
