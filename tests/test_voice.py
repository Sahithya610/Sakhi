import base64
import json

import httpx
import pytest

from sakhi_genai.voice.speech_to_text import (SarvamSpeechToText, Transcription,
                                      VoiceTurnService)
from sakhi_genai.voice.text_to_speech import SarvamTextToSpeech, SpeechAudio
from sakhi_genai.genai.confirmation import ConfirmationService
from sakhi_genai.genai.conversation import ConversationManager
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_sarvam_stt_request_and_metadata():
    def handler(request):
        assert request.url.path == "/speech-to-text"
        assert request.headers["api-subscription-key"] == "secret"
        assert b"saaras:v4" in request.content and b"codemix" in request.content
        return httpx.Response(200, json={"transcript": "Ninna 10 pickle jars ammanu",
                                         "language_code": "te-IN", "language_probability": 0.98})
    result = SarvamSpeechToText("secret", client_for(handler)).transcribe(
        b"wav-data", content_type="audio/wav")
    assert result.text == "Ninna 10 pickle jars ammanu"
    assert result.language_code == "te-IN" and not result.uncertain
    assert result.transcription_confidence is None
    assert result.language_confidence == 0.98


def test_audio_validation_and_language_confidence_is_not_transcription_confidence():
    stt = SarvamSpeechToText("secret", client_for(lambda request: httpx.Response(200, json={
        "transcript": "five hundred", "language_code": "en-IN", "language_probability": 0.2})))
    with pytest.raises(ValueError):
        stt.transcribe(b"x", content_type="application/pdf")
    result = stt.transcribe(b"x", content_type="audio/wav")
    assert not result.uncertain
    assert result.transcription_confidence is None
    assert result.language_confidence == 0.2
    with pytest.raises(ValueError):
        stt.transcribe(b"", content_type="audio/wav")


def test_missing_language_confidence_and_transcription_confidence_are_unknown():
    stt = SarvamSpeechToText("secret", client_for(lambda request: httpx.Response(200, json={
        "transcript": "I spent 300 rupees", "language_code": "en-IN"})))
    result = stt.transcribe(b"x", content_type="audio/wav")
    assert result.language_confidence is None
    assert result.transcription_confidence is None
    assert not result.uncertain


def test_sarvam_tts_decodes_audio_and_uses_telugu_settings():
    encoded = base64.b64encode(b"RIFF-audio").decode()
    def handler(request):
        body = json.loads(request.content)
        assert body["language_code"] == "te-IN"
        assert body["model"] == "bulbul:v3"
        assert body["speaker"] == "shubh"
        return httpx.Response(200, json={"audios": [encoded]})
    speech = SarvamTextToSpeech("secret", client_for(handler)).synthesize("నమస్కారం", language="te-IN")
    assert speech.audio == b"RIFF-audio"
    assert speech.content_type == "audio/wav"


@pytest.mark.parametrize("code", ["te-IN", "en-IN", "hi-IN", "ta-IN", "kn-IN", "ml-IN",
                                  "mr-IN", "bn-IN", "gu-IN", "od-IN", "pa-IN"])
def test_tts_uses_verified_bulbul_v3_language_and_speaker(code):
    encoded = base64.b64encode(b"audio").decode()
    seen = {}
    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"audios": [encoded]})
    SarvamTextToSpeech("key", client_for(handler)).synthesize("Read back", language=code)
    assert seen["language_code"] == code
    assert seen["model"] == "bulbul:v3"
    assert seen["speaker"]


def test_stt_explicit_language_uses_verified_rest_code_and_auto_is_default():
    requests = []
    def handler(request):
        requests.append(request.content)
        return httpx.Response(200, json={"transcript":"hello", "language_code":"hi-IN"})
    stt = SarvamSpeechToText("key", client_for(handler))
    stt.transcribe(b"audio", content_type="audio/wav", language_code="hi-IN")
    stt.transcribe(b"audio", content_type="audio/wav")
    assert b"hi-IN" in requests[0]
    assert b"unknown" in requests[1]


def test_unknown_detected_language_does_not_silently_speak_english():
    stt = FakeSTT(Transcription("hello", "xx-IN", None, 0.91, False, "mock"))
    tts, orchestrator = FakeTTS(), FakeOrchestrator()
    result = VoiceTurnService(stt, tts, orchestrator).process_audio(
        type("Founder", (), {"founder_id":"f"})(), b"audio", content_type="audio/wav")
    assert result.spoken_audio is None
    assert result.speech_available is False
    assert not tts.spoken


def test_explicit_unsupported_language_returns_text_without_processing_audio():
    stt = FakeSTT(Transcription("should not be used", "en-IN", None, None, False, "mock"))
    orchestrator, tts = FakeOrchestrator(), FakeTTS()
    result = VoiceTurnService(stt, tts, orchestrator).process_audio(
        object(), b"audio", content_type="audio/wav", preferred_language="xx")
    assert result.clarification_required and not result.speech_available
    assert stt.calls == 0 and not orchestrator.messages and not tts.spoken


def test_explicit_preference_is_forwarded_for_stt_orchestrator_and_tts():
    class PrefSTT:
        def transcribe(self, *args, **kwargs):
            assert kwargs["language_code"] == "ta-IN"
            return Transcription("நான் விற்றேன்", "ta-IN", None, None, False, "mock")
    tts, orchestrator = FakeTTS(), FakeOrchestrator()
    VoiceTurnService(PrefSTT(), tts, orchestrator).process_audio(
        type("Founder", (), {"founder_id":"f"})(), b"audio", content_type="audio/wav",
        preferred_language="ta")
    assert orchestrator.messages[0][1] == "நான் விற்றேன்"
    assert tts.spoken[0][1] == "ta-IN"


class FakeSTT:
    def __init__(self, result): self.result, self.calls = result, 0
    def transcribe(self, *args, **kwargs): self.calls += 1; return self.result


class FakeTTS:
    def __init__(self, fail=False): self.fail, self.spoken = fail, []
    def synthesize(self, text, *, language):
        self.spoken.append((text, language))
        if self.fail: raise RuntimeError("offline")
        return SpeechAudio(b"voice", "audio/wav", "mock")


class FakeOrchestrator:
    def __init__(self): self.messages = []
    def process_message(self, founder, text, **kwargs):
        self.messages.append((founder.founder_id, text))
        return type("Result", (), {"status": "confirmation_required", "message": "You sold 2 jars. Shall I record this?"})()


def test_voice_input_integrates_text_orchestrator_and_speaks_readback():
    stt = FakeSTT(Transcription("I sold 2 jars for 100", "en-IN", None, 0.99, False, "mock"))
    tts, orchestrator = FakeTTS(), FakeOrchestrator()
    result = VoiceTurnService(stt, tts, orchestrator).process_audio(
        type("Founder", (), {"founder_id": "f"})(), b"audio", content_type="audio/wav")
    assert orchestrator.messages[0][1] == "I sold 2 jars for 100"
    assert result.spoken_required and result.spoken_audio == b"voice"
    assert tts.spoken[0][1] == "en-IN"


def test_uncertain_audio_never_reaches_orchestrator_and_tts_failure_falls_back():
    uncertain = FakeSTT(Transcription("", "te-IN", None, 0.99, True, "mock"))
    orchestrator = FakeOrchestrator()
    result = VoiceTurnService(uncertain, FakeTTS(), orchestrator).process_audio(
        object(), b"audio", content_type="audio/wav")
    assert result.clarification_required and not orchestrator.messages
    confident = FakeSTT(Transcription("I sold 2 jars", "te-IN", None, 0.99, False, "mock"))
    fallback = VoiceTurnService(confident, FakeTTS(fail=True), orchestrator).process_audio(
        type("Founder", (), {"founder_id": "f"})(), b"audio", content_type="audio/wav")
    assert fallback.spoken_required and fallback.spoken_audio is None
    assert fallback.text_response == "You sold 2 jars. Shall I record this?"


def test_voice_yes_is_held_until_exact_readback_was_spoken():
    manager = ConversationManager()
    manager.begin_extraction("f", "s")
    manager.submit_extraction("f", "s", ExtractionResult(
        intent=Intent.SALE, item="jars", quantity=2, total_amount=100))
    gate = ConfirmationService(manager)

    class PendingOrchestrator:
        conversations = manager
        confirmation = gate
        def __init__(self): self.calls = 0
        def process_message(self, founder, text, **kwargs):
            self.calls += 1
            return type("Result", (), {"status":"completed", "message":"Recorded."})()

    stt = FakeSTT(Transcription("yes", "en-IN", None, None, False, "mock"))
    orchestrator = PendingOrchestrator()
    service = VoiceTurnService(stt, FakeTTS(), orchestrator)
    founder = type("Founder", (), {"founder_id":"f", "session_id":"s"})()
    first = service.process_audio(founder, b"audio", content_type="audio/wav")
    assert first.clarification_required and first.spoken_required and first.spoken_audio == b"voice"
    assert orchestrator.calls == 0
    second = service.process_audio(founder, b"audio", content_type="audio/wav")
    assert orchestrator.calls == 1
    assert second.transcript == "yes"
