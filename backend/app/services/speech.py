"""One HTTP pool and one in-memory speech budget per ASGI lifespan."""
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from math import ceil
import re
from time import monotonic

import anyio
import httpx
from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from app.services.ledger import LedgerError

ENDPOINT = "https://api.sarvam.ai/text-to-speech/stream"


def limited(seconds):
    return HTTPException(429, headers={"Retry-After": str(max(1, ceil(seconds)))})


@asynccontextmanager
async def speech_pool(config):
    key = config.sarvam_api_key.get_secret_value()
    if (config.tts_provider != "sarvam" or not re.fullmatch(r"[!-~]+", key)
            or not config.sarvam_tts_speaker or config.sarvam_tts_speaker == "aarti"):
        yield None
        return
    timeout = httpx.Timeout(config.tts_read_seconds, connect=config.tts_connect_seconds)
    async with httpx.AsyncClient(timeout=timeout, trust_env=False, follow_redirects=False,
                                 limits=httpx.Limits(max_connections=config.tts_max_streams)) as client:
        yield SpeechPool(config, client)


class SpeechBudget:
    def __init__(self, max_streams, requests_per_minute):
        self.max_streams = max_streams
        self.requests_per_minute = requests_per_minute
        self.active = set()
        self.recent = {}

    @contextmanager
    def reserve(self, owner):
        # No await between checking and reserving on the lifespan's event loop.
        now = monotonic()
        if owner in self.active or len(self.active) >= self.max_streams:
            raise limited(1)
        for key, times in list(self.recent.items()):
            while times and times[0] <= now - 60:
                times.popleft()
            if not times:
                del self.recent[key]
        if owner not in self.recent and len(self.recent) >= 4096:
            raise limited(60)
        times = self.recent.setdefault(owner, deque())
        if len(times) >= self.requests_per_minute:
            raise limited(60 - (now - times[0]))
        times.append(now)
        self.active.add(owner)
        try:
            yield
        finally:
            self.active.remove(owner)


class SpeechPool(SpeechBudget):
    def __init__(self, config, client):
        super().__init__(config.tts_max_streams, config.tts_requests_per_minute)
        self.config = config
        self.client = client

    def request(self, body):
        cfg = self.config
        # Build independently of the cookie jar. Never forward browser headers.
        return httpx.Request("POST", ENDPOINT, headers={
            "api-subscription-key": cfg.sarvam_api_key.get_secret_value(),
            "Accept": "audio/mpeg", "Accept-Encoding": "identity",
        }, json={
            "text": body.text, "language_code": body.language_code,
            "model": cfg.sarvam_tts_model, "speaker": cfg.sarvam_tts_speaker,
            "pace": cfg.sarvam_tts_pace, "loudness": cfg.sarvam_tts_loudness,
            "pitch": cfg.sarvam_tts_pitch, "speech_sample_rate": cfg.sarvam_tts_sample_rate,
            "output_audio_codec": cfg.sarvam_tts_codec, "enable_preprocessing": True,
        })


async def first_audio(upstream, chunks):
    if upstream.status_code == 429:
        delay = upstream.headers.get("retry-after", "")
        raise limited(int(delay) if re.fullmatch(r"[0-9]{1,6}", delay) else 60)
    if upstream.status_code == 503:
        raise LedgerError(503, "speech_unavailable", "Speech synthesis unavailable")
    if upstream.status_code in (408, 504):
        raise HTTPException(504)
    media = upstream.headers.get("content-type", "").partition(";")[0].strip().lower()
    if (upstream.status_code != 200 or media != "audio/mpeg"
            or upstream.headers.get("content-encoding", "identity").lower() != "identity"):
        raise HTTPException(502)
    # Check a Layer III frame header, allowing a bounded leading ID3v2 tag.
    prefix = bytearray()
    start = 0
    async for chunk in chunks:
        prefix.extend(chunk)
        if len(prefix) < 4:
            continue
        if prefix.startswith(b"ID3"):
            if len(prefix) < 10:
                continue
            size = prefix[6:10]
            if any(n > 127 for n in size):
                raise HTTPException(502)
            start = 10 + sum(n << shift for n, shift in zip(size, (21, 14, 7, 0)))
            if prefix[3] == 4 and prefix[5] & 16:
                start += 10
            if start > 16384:
                raise HTTPException(502)
        if len(prefix) <= start + 4:
            continue
        a, b, c = prefix[start:start + 3]
        if (a != 255 or b & 0xE6 != 0xE2 or b & 0x18 == 8
                or c >> 4 in (0, 15) or c & 0x0C == 0x0C):
            raise HTTPException(502)
        # Wait for one complete frame so a truncated header cannot trigger a 200.
        version = (b >> 3) & 3
        rates = (44100, 48000, 32000)
        hz = rates[(c >> 2) & 3] // {3: 1, 2: 2, 0: 4}[version]
        kbps = ((0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
                if version == 3 else (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160))
        length = (144000 if version == 3 else 72000) * kbps[c >> 4] // hz + ((c >> 1) & 1)
        if len(prefix) < start + length:
            continue
        return bytes(prefix)
    raise HTTPException(502)


class InterruptedSpeech(RuntimeError):
    """Abort an already-started response without exposing provider details."""


async def remaining(first, chunks):
    yield first
    try:
        async for chunk in chunks:
            yield chunk
    except (httpx.HTTPError, OSError, TimeoutError, ValueError):
        # A clean EOF would let a partial MP3 trigger playback completion and
        # reopen the microphone. Headers are committed, so abort the transfer.
        raise InterruptedSpeech("Speech stream interrupted") from None


class SpeechStream(StreamingResponse):
    """Own the reservation and upstream even if the first downstream send fails."""

    def __init__(self, pool, owner, body):
        super().__init__(iter(()), media_type="audio/mpeg",
                         headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        self.pool, self.owner, self.body_input = pool, owner, body

    async def __call__(self, scope, receive, send):
        with self.pool.reserve(self.owner):
            failure = None
            async with anyio.create_task_group() as tasks:
                async def disconnect():
                    while (await receive())["type"] != "http.disconnect":
                        await anyio.sleep(0)
                    tasks.cancel_scope.cancel()

                tasks.start_soon(disconnect)
                try:
                    await self.forward(send)
                except (HTTPException, LedgerError, InterruptedSpeech) as exc:
                    failure = exc
                finally:
                    tasks.cancel_scope.cancel()
            # Keep pre-stream failures out of an ExceptionGroup.
            if failure is not None:
                raise failure

    async def forward(self, send):
        upstream = None
        deadline = monotonic() + self.pool.config.tts_total_seconds
        try:
            try:
                with anyio.fail_after(self.pool.config.tts_total_seconds):
                    upstream = await self.pool.client.send(
                        self.pool.request(self.body_input), stream=True)
                    chunks = upstream.aiter_bytes()
                    first = await first_audio(upstream, chunks)
            except (TimeoutError, httpx.TimeoutException):
                raise HTTPException(504) from None
            except (httpx.HTTPError, OSError, ValueError):
                raise HTTPException(502) from None
            self.body_iterator = remaining(first, chunks)
            if monotonic() >= deadline:
                raise HTTPException(504)
            with anyio.move_on_after(max(0, deadline - monotonic())) as forwarding:
                try:
                    await self.stream_response(send)
                except OSError:
                    return  # Disconnected while sending.
            if forwarding.cancelled_caught:
                raise InterruptedSpeech("Speech stream timed out")
        finally:
            if upstream is not None:
                with anyio.move_on_after(2, shield=True):
                    try:
                        await upstream.aclose()
                    except (httpx.HTTPError, OSError):
                        pass
