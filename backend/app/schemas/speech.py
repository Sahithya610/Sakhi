import re
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import Contract


SpeechLocale = Literal["en-IN", "te-IN", "hi-IN", "kn-IN"]
SPEECH_LOCALES = get_args(SpeechLocale)
STT_HINTS = ("unknown", *SPEECH_LOCALES)

# Reject common accidental disclosures. Never redact or rewrite financial values.
PRIVATE = re.compile(
    r"(?<!\d)(?:\+?91[ -]?|0)?[6-9](?:[ -]?\d){9}(?!\d)"
    r"|\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b"
    r"|\b(?:otp|password|passcode|bearer|api[-_ ]?key|api-subscription-key|csrf[_-]?token)\b"
    r"|(?<![a-z0-9_-])(?:[a-z0-9_-]{43}|[a-f0-9]{64})(?![a-z0-9_-])",
    re.I,
)


class SpeechRequest(Contract):
    text: str = Field(strict=True, min_length=1, max_length=3500, repr=False)
    language_code: SpeechLocale

    @field_validator("text")
    @classmethod
    def safe_text(cls, value):
        if (not value.strip() or value.lstrip().startswith(("{", "["))
                or PRIVATE.search(value) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", value)):
            raise ValueError("Invalid speech text")
        return value


class ProviderTranscript(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True, allow_inf_nan=False)
    transcript: str = Field(min_length=1, max_length=16000, repr=False)
    language_code: str | None = Field(max_length=32)
    language_probability: float | None = Field(None, ge=0, le=1)

    @field_validator("transcript")
    @classmethod
    def nonempty(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("Empty transcript")
        return value


class Transcript(Contract):
    transcript: str = Field(repr=False)
    language_code: SpeechLocale
    language_probability: float | None
