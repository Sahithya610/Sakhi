import base64
import json

import httpx
import pytest

from app.voice.speech_to_text import (SarvamSpeechToText, Transcription,
                                      VoiceTurnService)
from app.voice.text_to_speech import SarvamTextToSpeech, SpeechAudio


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


def test_audio_validation_and_uncertain_transcription():
    stt = SarvamSpeechToText("secret", client_for(lambda request: httpx.Response(200, json={
        "transcript": "five hundred", "language_code": "en-IN", "language_probability": 0.2})))
    with pytest.raises(ValueError):
        stt.transcribe(b"x", content_type="application/pdf")
    result = stt.transcribe(b"x", content_type="audio/wav")
    assert result.uncertain
    with pytest.raises(ValueError):
        stt.transcribe(b"", content_type="audio/wav")


def test_missing_language_confidence_is_uncertain():
    stt = SarvamSpeechToText("secret", client_for(lambda request: httpx.Response(200, json={
        "transcript": "I spent 300 rupees", "language_code": "en-IN"})))
    assert stt.transcribe(b"x", content_type="audio/wav").uncertain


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
    def process_message(self, founder, text):
        self.messages.append((founder.founder_id, text))
        return type("Result", (), {"status": "confirmation_required", "message": "You sold 2 jars. Shall I record this?"})()


def test_voice_input_integrates_text_orchestrator_and_speaks_readback():
    stt = FakeSTT(Transcription("I sold 2 jars for 100", "en-IN", 0.99, False, "mock"))
    tts, orchestrator = FakeTTS(), FakeOrchestrator()
    result = VoiceTurnService(stt, tts, orchestrator).process_audio(
        type("Founder", (), {"founder_id": "f"})(), b"audio", content_type="audio/wav")
    assert orchestrator.messages[0][1] == "I sold 2 jars for 100"
    assert result.spoken_required and result.spoken_audio == b"voice"
    assert tts.spoken[0][1] == "en-IN"


def test_uncertain_audio_never_reaches_orchestrator_and_tts_failure_falls_back():
    uncertain = FakeSTT(Transcription("sold 2 jars for 100", "te-IN", 0.2, True, "mock"))
    orchestrator = FakeOrchestrator()
    result = VoiceTurnService(uncertain, FakeTTS(), orchestrator).process_audio(
        object(), b"audio", content_type="audio/wav")
    assert result.clarification_required and not orchestrator.messages
    confident = FakeSTT(Transcription("I sold 2 jars", "te-IN", 0.99, False, "mock"))
    fallback = VoiceTurnService(confident, FakeTTS(fail=True), orchestrator).process_audio(
        type("Founder", (), {"founder_id": "f"})(), b"audio", content_type="audio/wav")
    assert fallback.spoken_required and fallback.spoken_audio is None
    assert fallback.text_response == "You sold 2 jars. Shall I record this?"
