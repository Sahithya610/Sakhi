"""Short, stateless Sarvam REST transcription."""
from contextlib import asynccontextmanager
import re

import anyio
import httpx

from app.schemas.speech import SPEECH_LOCALES, ProviderTranscript, Transcript
from app.services.audio_upload import audio_type, read_upload
from app.services.ledger import LedgerError
from app.services.speech import SpeechBudget, limited

ENDPOINT = "https://api.sarvam.ai/speech-to-text"


def unavailable():
    return LedgerError(503, "transcription_unavailable", "Transcription unavailable")


def failed():
    return LedgerError(502, "transcription_failed", "Transcription failed")


def timeout():
    return LedgerError(504, "transcription_timeout", "Transcription timed out")


@asynccontextmanager
async def transcription_pool(config):
    if config.stt_provider != "sarvam" or not re.fullmatch(
        r"[!-~]+", config.sarvam_api_key.get_secret_value()
    ):
        yield None
        return
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(config.stt_read_seconds, connect=config.stt_connect_seconds),
        trust_env=False, follow_redirects=False,
        limits=httpx.Limits(max_connections=config.stt_max_streams),
    ) as client:
        yield Transcriber(config, client)


class Transcriber(SpeechBudget):
    def __init__(self, config, client):
        super().__init__(config.stt_max_streams, config.stt_requests_per_minute)
        self.config = config
        self.client = client

    async def transcribe(self, request, owner):
        cfg = self.config
        with self.reserve(owner):
            try:
                with anyio.fail_after(cfg.stt_total_seconds):
                    data, language = await read_upload(request, cfg.stt_max_audio_bytes)
                    ext, media = await anyio.to_thread.run_sync(
                        audio_type, data, cfg.stt_max_audio_seconds)
                    outbound = httpx.Request(
                        "POST", ENDPOINT, headers={
                            "api-subscription-key": cfg.sarvam_api_key.get_secret_value(),
                            "Accept": "application/json", "Accept-Encoding": "identity",
                        },
                        data={"model": cfg.sarvam_stt_model, "mode": cfg.sarvam_stt_mode,
                              "language_code": language},
                        files={"file": ("recording." + ext, data, media)},
                    )
                    response = await self.client.send(outbound, stream=True)
                    try:
                        return await parse_transcript(response)
                    finally:
                        with anyio.move_on_after(2, shield=True):
                            await response.aclose()
            except (TimeoutError, httpx.TimeoutException):
                raise timeout() from None
            except (httpx.HTTPError, OSError, ValueError):
                raise failed() from None


async def parse_transcript(response):
    status = response.status_code
    if status == 429:
        retry = response.headers.get("retry-after", "")
        raise limited(int(retry) if re.fullmatch(r"[0-9]{1,6}", retry) else 60)
    if status in (408, 504):
        raise timeout()
    if status == 503:
        raise unavailable()
    if status in (400, 413, 415, 422):
        raise LedgerError(422, "invalid_audio", "Recording could not be transcribed")
    media = response.headers.get("content-type", "").partition(";")[0].lower().strip()
    if (status != 200 or media != "application/json"
            or response.headers.get("content-encoding", "identity").lower() != "identity"):
        raise failed()
    raw = bytearray()
    async for chunk in response.aiter_bytes():
        if len(raw) + len(chunk) > 131072:
            raise failed()
        raw.extend(chunk)
    result = ProviderTranscript.model_validate_json(raw)
    code = result.language_code
    if code is None or code == "unknown":
        raise LedgerError(422, "language_undetected", "Unable to detect the spoken language")
    if not re.fullmatch(r"[a-z]{2,3}-[A-Z]{2}", code):
        raise failed()
    if code not in SPEECH_LOCALES:
        raise LedgerError(422, "unsupported_language", "Please speak Telugu, Hindi, Kannada or Indian English")
    return Transcript(transcript=result.transcript, language_code=code,
                      language_probability=result.language_probability)
