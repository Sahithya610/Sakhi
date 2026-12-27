"""Spoken response generation behind a provider-neutral interface."""

import base64
import os
from dataclasses import dataclass
from typing import Protocol

import httpx

from sakhi_genai.genai.language_registry import LANGUAGES, canonical_language


@dataclass(frozen=True)
class SpeechAudio:
    audio: bytes
    content_type: str
    provider: str


class TextToSpeechProvider(Protocol):
    def synthesize(self, text: str, *, language: str) -> SpeechAudio: ...


class SpeechSynthesisError(RuntimeError):
    pass


class SarvamTextToSpeech:
    ENDPOINT = "https://api.sarvam.ai/text-to-speech"

    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None,
                 *, speaker_te: str = "shubh", speaker_en: str = "ishita", speakers: dict[str, str] | None = None):
        self.api_key = api_key if api_key is not None else os.getenv("SARVAM_API_KEY", "")
        self.client = client or httpx.Client(timeout=30)
        self.speakers = {spec.tts_code: spec.tts_speaker for spec in LANGUAGES.values()}
        self.speakers.update({"te-IN": speaker_te, "en-IN": speaker_en})
        if speakers:
            self.speakers.update(speakers)

    def synthesize(self, text: str, *, language: str) -> SpeechAudio:
        if not isinstance(text, str) or not text.strip() or len(text) > 2500:
            raise ValueError("text must contain between 1 and 2500 characters")
        canonical = canonical_language(language)
        if canonical not in LANGUAGES:
            raise ValueError("unsupported Sarvam Bulbul v3 language")
        language = LANGUAGES[canonical].tts_code
        if language not in self.speakers:
            raise ValueError("no speaker is configured for this language")
        if not self.api_key:
            raise SpeechSynthesisError("Speech service is not configured")
        try:
            response = self.client.post(self.ENDPOINT, headers={"api-subscription-key": self.api_key},
                json={"text": text, "language_code": language, "model": "bulbul:v3",
                      "speaker": self.speakers[language], "output_audio_codec": "wav"})
        except httpx.HTTPError as exc:
            raise SpeechSynthesisError("Speech synthesis service is unavailable") from exc
        if not response.is_success:
            raise SpeechSynthesisError(f"Speech synthesis failed with status {response.status_code}")
        try:
            encoded = response.json()["audios"][0]
            audio = base64.b64decode(encoded, validate=True)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise SpeechSynthesisError("Speech service returned malformed audio") from exc
        if not audio:
            raise SpeechSynthesisError("Speech service returned empty audio")
        return SpeechAudio(audio, "audio/wav", "sarvam")
