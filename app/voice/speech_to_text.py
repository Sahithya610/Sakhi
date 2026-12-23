"""Validated multilingual speech input with a replaceable provider boundary."""

import os
from dataclasses import dataclass
from typing import Protocol

import httpx


SUPPORTED_AUDIO_TYPES = {"audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp3", "audio/aac",
                         "audio/flac", "audio/ogg", "audio/mp4", "audio/m4a", "audio/webm",
                         "audio/amr", "audio/aiff", "audio/x-ms-wma"}


@dataclass(frozen=True)
class Transcription:
    text: str
    language_code: str | None
    confidence: float | None
    uncertain: bool
    provider: str


class SpeechToTextProvider(Protocol):
    def transcribe(self, audio: bytes, *, content_type: str, filename: str,
                   mode: str = "codemix") -> Transcription: ...


class SpeechServiceError(RuntimeError):
    pass


@dataclass(frozen=True)
class VoiceTurnResult:
    orchestration: object | None
    transcript: str | None
    language_code: str | None
    clarification_required: bool
    text_response: str
    spoken_audio: bytes | None
    spoken_required: bool
    speech_available: bool


class VoiceTurnService:
    """Adapts one uploaded clip to the existing text orchestrator."""

    def __init__(self, stt: SpeechToTextProvider, tts, orchestrator):
        self.stt, self.tts, self.orchestrator = stt, tts, orchestrator

    def process_audio(self, founder, audio: bytes, *, content_type: str,
                      filename: str = "audio.wav") -> VoiceTurnResult:
        transcription = self.stt.transcribe(audio, content_type=content_type, filename=filename)
        if transcription.uncertain or not transcription.text.strip():
            prompt = "I couldn't clearly hear the amount, quantity, or product. Please repeat or type it."
            spoken = self._speak(prompt, transcription.language_code)
            return VoiceTurnResult(None, None, transcription.language_code, True, prompt, spoken, False, spoken is not None)
        result = self.orchestrator.process_message(founder, transcription.text)
        # Confirmation requests must be spoken in the voice journey. TTS failure
        # returns the exact text for dashboard fallback; no confirmation is inferred.
        spoken_required = result.status == "confirmation_required"
        spoken = self._speak(result.message, transcription.language_code)
        return VoiceTurnResult(result, transcription.text, transcription.language_code, False,
                               result.message, spoken, spoken_required, spoken is not None)

    def _speak(self, text: str, language_code: str | None) -> bytes | None:
        if self.tts is None:
            return None
        language = "te-IN" if language_code and language_code.startswith("te") else "en-IN"
        try:
            return self.tts.synthesize(text, language=language).audio
        except Exception:
            return None


class SarvamSpeechToText:
    ENDPOINT = "https://api.sarvam.ai/speech-to-text"

    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None,
                 *, max_bytes: int = 15_000_000, confidence_threshold: float = 0.65):
        self.api_key = api_key if api_key is not None else os.getenv("SARVAM_API_KEY", "")
        self.client = client or httpx.Client(timeout=30)
        self.max_bytes, self.confidence_threshold = max_bytes, confidence_threshold

    def transcribe(self, audio: bytes, *, content_type: str, filename: str = "audio.wav",
                   mode: str = "codemix") -> Transcription:
        if not isinstance(audio, bytes) or not audio:
            raise ValueError("audio must be non-empty bytes")
        if len(audio) > self.max_bytes:
            raise ValueError("audio exceeds the configured upload size limit")
        content_type = content_type.split(";", 1)[0].lower()
        if content_type not in SUPPORTED_AUDIO_TYPES:
            raise ValueError("unsupported audio content type")
        if mode not in {"transcribe", "codemix", "verbatim", "translit"}:
            raise ValueError("unsupported transcription mode")
        if not self.api_key:
            raise SpeechServiceError("Speech service is not configured")
        try:
            response = self.client.post(
                self.ENDPOINT,
                headers={"api-subscription-key": self.api_key},
                data={"model": "saaras:v4", "mode": mode},
                files={"file": (filename, audio, content_type)},
            )
        except httpx.HTTPError as exc:
            raise SpeechServiceError("Speech transcription service is unavailable") from exc
        if not response.is_success:
            raise SpeechServiceError(f"Speech transcription failed with status {response.status_code}")
        try:
            payload = response.json()
            text = payload.get("transcript")
            lang = payload.get("language_code")
            confidence = payload.get("language_probability")
            if confidence is not None:
                confidence = float(confidence)
        except (ValueError, TypeError, AttributeError) as exc:
            raise SpeechServiceError("Speech service returned malformed data") from exc
        if not isinstance(text, str) or not text.strip():
            return Transcription("", lang, confidence, True, "sarvam")
        uncertain = confidence is None or confidence < self.confidence_threshold
        return Transcription(text.strip(), lang, confidence, uncertain, "sarvam")
