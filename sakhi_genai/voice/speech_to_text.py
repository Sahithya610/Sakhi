"""Validated multilingual speech input with a replaceable provider boundary."""

import os
from dataclasses import dataclass
from typing import Protocol

import httpx

from sakhi_genai.genai.language_registry import LANGUAGES, canonical_language, normalize_response


SUPPORTED_AUDIO_TYPES = {"audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp3", "audio/aac",
                         "audio/flac", "audio/ogg", "audio/mp4", "audio/m4a", "audio/webm",
                         "audio/amr", "audio/aiff", "audio/x-ms-wma"}


@dataclass(frozen=True)
class Transcription:
    text: str
    language_code: str | None
    # Sarvam supplies language_probability (language identification), not ASR
    # transcript confidence. Keep the two concepts separate and unknown here.
    transcription_confidence: float | None
    language_confidence: float | None
    uncertain: bool
    provider: str


class SpeechToTextProvider(Protocol):
    def transcribe(self, audio: bytes, *, content_type: str, filename: str,
                   mode: str = "codemix", language_code: str | None = None) -> Transcription: ...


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
                      filename: str = "audio.wav", preferred_language: str | None = None) -> VoiceTurnResult:
        selected = canonical_language(preferred_language) if preferred_language else None
        if preferred_language and (selected is None or selected == "code_mixed"):
            prompt = "That language is not available yet. The audio was not processed; choose a supported language or use text."
            return VoiceTurnResult(None, None, None, True, prompt, None, False, False)
        provider_code = LANGUAGES[selected].stt_code if selected else None
        transcription = self.stt.transcribe(audio, content_type=content_type, filename=filename, language_code=provider_code)
        if transcription.uncertain or not transcription.text.strip():
            prompt = "I couldn't clearly hear the amount, quantity, or product. Please repeat or type it."
            spoken = self._speak(prompt, preferred_language or transcription.language_code)
            return VoiceTurnResult(None, None, transcription.language_code, True, prompt, spoken, False, spoken is not None)
        # A spoken affirmative cannot pass the financial gate unless the exact
        # current read-back was successfully synthesized in this voice journey.
        manager = getattr(self.orchestrator, "conversations", None)
        confirmation = getattr(self.orchestrator, "confirmation", None)
        founder_id, session_id = getattr(founder, "founder_id", None), getattr(founder, "session_id", None)
        if manager and confirmation and founder_id and session_id:
            c = manager.get(founder_id, session_id)
            yes = {normalize_response(word) for spec in LANGUAGES.values() for word in spec.affirmative}
            if c.state.value == "awaiting_confirmation" and normalize_response(transcription.text) in yes and not manager.spoken_readback_is_current(founder_id, session_id):
                summary = confirmation.read_back(founder_id, session_id, preferred_language)
                spoken = self._speak(summary, preferred_language or transcription.language_code)
                if spoken is not None:
                    manager.mark_spoken_readback(founder_id, session_id)
                prompt = "Please listen to the read-back, then confirm again. " + summary
                return VoiceTurnResult(None, transcription.text, transcription.language_code, True,
                                       prompt, spoken, True, spoken is not None)
        if preferred_language is None:
            result = self.orchestrator.process_message(founder, transcription.text)
        else:
            result = self.orchestrator.process_message(founder, transcription.text, preferred_language=preferred_language)
        # Confirmation requests must be spoken in the voice journey. TTS failure
        # returns the exact text for dashboard fallback; no confirmation is inferred.
        spoken_required = result.status == "confirmation_required"
        spoken = self._speak(result.message, preferred_language or transcription.language_code)
        if spoken_required and spoken is not None and manager and founder_id and session_id:
            manager.mark_spoken_readback(founder_id, session_id)
        return VoiceTurnResult(result, transcription.text, transcription.language_code, False,
                               result.message, spoken, spoken_required, spoken is not None)

    def _speak(self, text: str, language_code: str | None) -> bytes | None:
        if self.tts is None:
            return None
        canonical = canonical_language(language_code)
        if canonical not in LANGUAGES:
            return None
        language = LANGUAGES[canonical].tts_code
        try:
            return self.tts.synthesize(text, language=language).audio
        except Exception:
            return None


class SarvamSpeechToText:
    ENDPOINT = "https://api.sarvam.ai/speech-to-text"

    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None,
                 *, max_bytes: int = 15_000_000):
        self.api_key = api_key if api_key is not None else os.getenv("SARVAM_API_KEY", "")
        self.client = client or httpx.Client(timeout=30)
        self.max_bytes = max_bytes

    def transcribe(self, audio: bytes, *, content_type: str, filename: str = "audio.wav",
                   mode: str = "codemix", language_code: str | None = None) -> Transcription:
        if not isinstance(audio, bytes) or not audio:
            raise ValueError("audio must be non-empty bytes")
        if len(audio) > self.max_bytes:
            raise ValueError("audio exceeds the configured upload size limit")
        content_type = content_type.split(";", 1)[0].lower()
        if content_type not in SUPPORTED_AUDIO_TYPES:
            raise ValueError("unsupported audio content type")
        if mode not in {"transcribe", "codemix", "verbatim", "translit"}:
            raise ValueError("unsupported transcription mode")
        if language_code is not None and language_code != "unknown" and canonical_language(language_code) not in LANGUAGES:
            raise ValueError("unsupported Sarvam Saaras v4 language")
        if not self.api_key:
            raise SpeechServiceError("Speech service is not configured")
        try:
            response = self.client.post(
                self.ENDPOINT,
                headers={"api-subscription-key": self.api_key},
                data={"model": "saaras:v4", "mode": mode, "language_code": language_code or "unknown"},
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
            language_confidence = payload.get("language_probability")
            if language_confidence is not None:
                language_confidence = float(language_confidence)
        except (ValueError, TypeError, AttributeError) as exc:
            raise SpeechServiceError("Speech service returned malformed data") from exc
        if not isinstance(text, str) or not text.strip():
            return Transcription("", lang, None, language_confidence, True, "sarvam")
        # A non-empty transcript is still not asserted accurate. It proceeds to
        # extraction/read-back, where critical details require explicit review.
        return Transcription(text.strip(), lang, None, language_confidence, False, "sarvam")
