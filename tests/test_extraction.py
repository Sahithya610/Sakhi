from types import SimpleNamespace

import pytest

from app.genai.entity_extractor import EntityExtractor
from app.genai.intent_classifier import IntentClassifier
from app.genai.llm_client import LLMClientError
from app.genai.output_schemas import ExtractionResult, Intent, Language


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
])
def test_multilingual_and_business_examples(message, result):
    fake = FakeLLM(result)
    extracted = EntityExtractor(fake).extract(message)
    assert extracted == result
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
