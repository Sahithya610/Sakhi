import pytest

from sakhi_genai.genai.confirmation import ConfirmationService
from sakhi_genai.genai.conversation import ConversationManager
from sakhi_genai.genai.language_registry import LANGUAGES, canonical_language
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent, Language
from sakhi_genai.genai.clarification import clarify
from sakhi_genai.genai.orchestrator import parse_regional_number
from sakhi_genai.genai.orchestrator import SakhiOrchestrator
from sakhi_genai.genai.backend_client import MockBackendClient
from sakhi_genai.genai.tool_registry import AuthenticatedFounder, ToolRegistry


def test_central_registry_has_exact_codes_for_all_requested_languages():
    assert set(LANGUAGES) == {"te", "en", "hi", "ta", "kn", "ml", "mr", "bn", "gu", "or", "pa"}
    assert LANGUAGES["or"].stt_code == "od-IN"  # Sarvam REST STT/TTS spelling
    assert canonical_language("od-IN") == "or"
    assert canonical_language("te-IN") == "te"
    assert canonical_language("xx-IN") is None


@pytest.mark.parametrize("language,affirmative", [
    ("te", "అవును"), ("en", "yes"), ("hi", "हाँ"), ("ta", "ஆம்"),
    ("kn", "ಹೌದು"), ("ml", "അതെ"), ("mr", "हो"), ("bn", "হ্যাঁ"),
    ("gu", "હા"), ("or", "ହଁ"), ("pa", "ਹਾਂ"),
])
def test_exact_multilingual_affirmatives_confirm_and_ambiguous_text_does_not(language, affirmative):
    manager = ConversationManager()
    manager.begin_extraction("f", "s")
    manager.submit_extraction("f", "s", ExtractionResult(
        intent=Intent.SALE, item="jars", quantity=1, total_amount=100,
        language=Language(language)))
    manager.get("f", "s").preferred_language = language
    gate = ConfirmationService(manager)
    assert gate.respond("f", "s", "probably " + affirmative).outcome == "clarification_required"
    assert not manager.get("f", "s").explicitly_confirmed
    assert gate.respond("f", "s", affirmative).outcome == "confirmed"


@pytest.mark.parametrize("language,negative", [
    ("te", "వద్దు"), ("en", "no"), ("hi", "नहीं"), ("ta", "இல்லை"),
])
def test_multilingual_negative_cancels_without_authorizing(language, negative):
    manager = ConversationManager()
    manager.begin_extraction("f", "s")
    manager.submit_extraction("f", "s", ExtractionResult(
        intent=Intent.SALE, item="jars", quantity=1, total_amount=100))
    manager.get("f", "s").preferred_language = language
    result = ConfirmationService(manager).respond("f", "s", negative)
    assert result.outcome == "rejected"
    assert manager.get("f", "s").state.value == "cancelled"


@pytest.mark.parametrize("language,expected", [
    ("te", "మొత్తం అమ్మకం మొత్తం ఎంత?"), ("hi", "बिक्री की कुल राशि कितनी थी?"),
    ("ta", "மொத்த விற்பனைத் தொகை எவ்வளவு?"), ("en", "What was the total sale amount?"),
])
def test_preferred_language_controls_clarification(language, expected):
    event = ExtractionResult(intent=Intent.SALE, language=Language.ENGLISH, item="jars", quantity=2)
    assert clarify(event, preferred_language=language).question == expected


def test_language_switch_does_not_change_event_numbers_or_original_utterance():
    source = "Ninna 10 pickle jars ammanu, each 150 rupees"
    event = ExtractionResult(intent=Intent.SALE, language=Language.CODE_MIXED,
                             item="pickle jars", quantity=10, unit_price=150,
                             original_utterance=source,
                             field_provenance={"quantity": "10", "unit_price": "each 150 rupees"})
    assert event.model_copy(update={"language": Language.HINDI}).original_utterance == source
    assert event.quantity == 10 and event.unit_price == 150 and event.total_amount is None


def test_preferred_language_can_switch_on_a_pending_turn_without_changing_event():
    class Extractor:
        def extract(self, message, **kwargs):
            return ExtractionResult(intent=Intent.SALE, item="jars", quantity=2, total_amount=300,
                                    language=Language.ENGLISH, original_utterance=message)
    manager = ConversationManager()
    gate = ConfirmationService(manager)
    founder = AuthenticatedFounder(founder_id="f", session_id="s", access_token="unused")
    app = SakhiOrchestrator(Extractor(), manager, gate,
                            ToolRegistry(MockBackendClient({"ok": True}), gate))
    app.process_message(founder, "sold two jars", preferred_language="te")
    event = manager.get("f", "s").pending_event
    app.process_message(founder, "maybe", preferred_language="hi")
    conversation = manager.get("f", "s")
    assert conversation.preferred_language == "hi"
    assert conversation.pending_event == event
    assert not conversation.explicitly_confirmed


@pytest.mark.parametrize("language,phrase,value", [
    ("te", "పది", 10), ("hi", "पाँच", 5), ("ta", "பத்து", 10),
    ("en", "20", 20),
])
def test_regional_number_words_are_parsed_only_when_known(language, phrase, value):
    assert parse_regional_number(phrase, language) == value
    assert parse_regional_number("many", language) is None


def test_clarification_answer_provenance_is_kept_separate_from_normalized_value():
    manager = ConversationManager()
    manager.begin_extraction("f", "s")
    manager.submit_extraction("f", "s", ExtractionResult(
        intent=Intent.SALE, item="jars", quantity=2, missing_information=["total_amount"]))
    updated = manager.merge_clarification("f", "s", "total_amount", 300,
                                          provenance="மொத்தம் 300 ரூபாய்")
    assert updated.pending_event.total_amount == 300
    assert updated.pending_event.field_provenance["total_amount"] == "மொத்தம் 300 ரூபாய்"


@pytest.mark.parametrize("language,correction_text,cancel_text", [
    ("hi", "बदलें राशि को 200", "रद्द"),
    ("kn-en", "ಬದಲಿಸಿ ಮೊತ್ತ 200", "ರದ್ದು ಮಾಡಿ"),
    ("ta", "திருத்து தொகை 200", "ரத்து"),
])
def test_multilingual_correction_and_cancellation_stay_local(language, correction_text, cancel_text):
    class Extractor:
        def __init__(self): self.results = [
            ExtractionResult(intent=Intent.SALE, item="jars", quantity=2, total_amount=100),
            ExtractionResult(intent=Intent.CORRECTION, correction_target="total_amount", correction_value="200"),
        ]
        def extract(self, message, **kwargs): return self.results.pop(0)

    manager = ConversationManager()
    gate = ConfirmationService(manager)
    backend = MockBackendClient({"ok": True})
    founder = AuthenticatedFounder(founder_id="f", session_id="s", access_token="unused")
    app = SakhiOrchestrator(Extractor(), manager, gate, ToolRegistry(backend, gate))
    app.process_message(founder, "sale", preferred_language=language)
    corrected = app.process_message(founder, correction_text)
    assert corrected.status == "confirmation_required"
    assert manager.get("f", "s").pending_event.total_amount == 200
    assert manager.get("f", "s").pending_event.field_provenance["total_amount"] == correction_text
    cancelled = app.process_message(founder, cancel_text)
    assert cancelled.status == "rejected"
    if language in ("hi", "kn-en"):
        assert "200" in corrected.message and ("दर्ज" if language == "hi" else "ದಾಖಲಿಸಲೇ") in corrected.message
        assert ("रद्द" if language == "hi" else "ರದ್ದು") in cancelled.message
    assert manager.get("f", "s").pending_event is None
    assert not backend.calls


@pytest.mark.parametrize("locale,yes,ask", [
    ("hi-en", "हाँ", "दर्ज"), ("kn-en", "ಹೌದು", "ದಾಖಲಿಸಲೇ"),
])
def test_mixed_gate_requires_explicit_current_confirmation(locale, yes, ask):
    manager = ConversationManager()
    manager.begin_extraction("f", "s")
    event = ExtractionResult(intent=Intent.SALE, language=Language.CODE_MIXED,
                             quantity=2, item="pickle", total_amount=200)
    c = manager.submit_extraction("f", "s", event)
    c.preferred_language = canonical_language(locale)
    gate = ConfirmationService(manager)
    assert ask in gate.read_back("f", "s")
    for reply in ["जी", "ji", "ठीक है", "ಸರಿ", "sari", "ok", yes + "?", yes + "…", yes + " maybe"]:
        assert gate.respond("f", "s", reply).outcome == "clarification_required"
        with pytest.raises(PermissionError):
            gate.claim_execution_once("f", "s")
    confirmed = gate.respond("f", "s", yes)
    assert confirmed.outcome == "confirmed"
    assert ("पुष्टि" if locale == "hi-en" else "ದೃಢಪಡಿಸಿದ್ದೀರಿ") in confirmed.message
    gate.claim_execution_once("f", "s")
    with pytest.raises(PermissionError):
        gate.claim_execution_once("f", "s")

