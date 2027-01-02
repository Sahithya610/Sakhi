"""Offline speech contracts. Replace the HTTP transport and session lookup only."""
import asyncio
from contextlib import contextmanager
import json
import secrets
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.core.config import Settings
from app.main import app
from app.schemas.speech import SpeechRequest
from app.services.auth import AuthService
from app.services.speech import ENDPOINT, InterruptedSpeech, SpeechPool, SpeechStream, speech_pool
from app.services.transcription import transcription_pool
from tests.test_auth_postgres import BASE, isolated_browser

URL = BASE + "/speech/tts"
KEY = "synthetic-key"
TEXT = "మీ దగ్గర 12 jars ఉన్నాయి."
BODY = {"text": TEXT, "language_code": "te-IN"}
FRAME = b"\xff\xf3\x84\x00" + bytes(188)


def settings(**changes):
    values = dict(environment="test", otp_provider="simulated", otp_digest_secret=secrets.token_hex(32),
                  cookie_secure=True, cookie_samesite="none", cors_origins=["https://127.0.0.1:5173"],
                  tts_provider="sarvam", sarvam_api_key=KEY, stt_provider="disabled")
    return Settings(_env_file=None, **{**values, **changes})


class Audio(httpx.AsyncByteStream):
    def __init__(self, *parts):
        self.parts = parts
        self.closed = False

    async def __aiter__(self):
        for part in self.parts:
            if isinstance(part, Exception):
                raise part
            yield part

    async def aclose(self):
        self.closed = True


@contextmanager
def fake_database():
    yield None


@contextmanager
def browser(cfg, stream, status=200, media="audio/mpeg"):
    requests = []

    async def provider(self, request):
        await request.aread()
        requests.append(request)
        if isinstance(stream, Exception):
            raise stream
        return httpx.Response(status, stream=stream, headers={"Content-Type": media, "Retry-After": "12"})

    token = secrets.token_urlsafe(32)
    identity = SimpleNamespace(user_id=uuid4())
    with (patch.object(httpx.AsyncHTTPTransport, "handle_async_request", provider),
          # Exercise both real adapters only inside the mocked transport.
          patch("app.main.speech_pool", speech_pool),
          patch("app.main.transcription_pool", transcription_pool),
          patch.object(AuthService, "identity", return_value=identity),
          isolated_browser(fake_database, cfg) as (client, box)):
        headers = {"Cookie": "__Host-sakhi=" + token,
                   "X-CSRF-Token": AuthService(None, cfg, box).csrf(token)}
        yield client, headers, requests


@pytest.mark.parametrize("changes", [
    {"tts_provider": "disabled"}, {"sarvam_api_key": ""}, {"sarvam_tts_speaker": ""},
    {"sarvam_tts_speaker": "aarti"},
])
def test_unavailable(changes):
    with browser(settings(**changes), Audio(FRAME)) as (client, headers, requests):
        result = client.post(URL, json=BODY, headers=headers)
        assert result.status_code == 503 and result.json()["error"]["code"] == "speech_unavailable"
        assert not requests


def test_config_and_schema():
    cfg = settings()
    assert KEY not in repr(cfg) and KEY not in cfg.model_dump_json()
    assert TEXT not in repr(SpeechRequest(**BODY))
    for change in ({"tts_max_chars": 3501}, {"tts_total_seconds": 0}, {"sarvam_tts_sample_rate": 12000},
                   {"sarvam_tts_pace": 3}, {"sarvam_tts_codec": "wav"}, {"tts_max_streams": 0}):
        with pytest.raises(ValidationError):
            settings(**change)
    success = app.openapi()["paths"][URL]["post"]["responses"]["200"]
    assert set(success["content"]) == {"audio/mpeg"}


def test_session_origin_csrf_and_validation():
    with browser(settings(), Audio(FRAME)) as (client, headers, requests):
        assert client.post(URL, json=BODY, headers={"X-User-ID": str(uuid4())}).status_code == 401
        assert client.post(URL, json=BODY, headers={"Cookie": headers["Cookie"]}).status_code == 403
        for change in ({"Origin": "https://wrong.example"}, {"X-CSRF-Token": "wrong"}):
            assert client.post(URL, json=BODY, headers={**headers, **change}).status_code == 403
        for change in ({"text": " "}, {"text": 12}, {"text": "x" * 1001}, {"text": "x" * 20000},
                       {"text": "+91 98765 43210"}, {"text": str(uuid4())}, {"text": "OTP 123456"},
                       {"language_code": "ta-IN"}, {"user_id": str(uuid4())}, {"model": "other"},
                       {"speaker": "other"}, {"api_key": KEY}, {"url": "https://wrong.example"},
                       {TEXT: KEY}):
            result = client.post(URL, json={**BODY, **change}, headers=headers)
            assert result.status_code == 422 and TEXT not in result.text and KEY not in result.text
        assert not requests


def test_character_boundary_and_id3():
    tag = b"ID3\x04\x00\x00\x00\x00\x00\x00"
    with browser(settings(tts_max_chars=10), Audio(tag, FRAME)) as (client, headers, requests):
        assert client.post(URL, json=BODY, headers=headers).status_code == 422
        result = client.post(URL, json={"text": "a" * 10, "language_code": "en-IN"}, headers=headers)
        assert result.content == tag + FRAME and len(requests) == 1


@pytest.mark.parametrize("failure,status", [(httpx.ConnectTimeout(KEY), 504), (httpx.ConnectError(KEY), 502)])
def test_connect_failure(failure, status):
    with browser(settings(), failure) as (client, headers, requests):
        result = client.post(URL, json=BODY, headers=headers)
        assert result.status_code == status and KEY not in result.text and len(requests) == 1


@pytest.mark.parametrize("text,language", [
    ("आज 5 jars", "hi-IN"), ("ಇಂದು 5 jars", "kn-IN"),
    (TEXT, "te-IN"), ("మీకు నమస్కారం", "te-IN"), ("  You have 12 jars. ₹1,490.00  ", "en-IN"),
])
def test_exact_payload_and_stream(text, language, caplog):
    stream = Audio(FRAME[:2], FRAME[2:], FRAME)
    with browser(settings(), stream) as (client, headers, requests):
        body = {"text": text, "language_code": language}
        result = client.post(URL, json=body, headers=headers)
        assert result.status_code == 200 and result.content == FRAME * 2
        assert result.headers["content-type"] == "audio/mpeg"
        assert result.headers["cache-control"] == "no-store" and stream.closed
        request, = requests
        assert str(request.url) == ENDPOINT and request.method == "POST"
        assert request.headers["api-subscription-key"] == KEY
        assert not {"cookie", "origin", "x-csrf-token", "authorization"} & set(request.headers)
        assert json.loads(request.content) == {
            **body, "model": "bulbul:v4-flash", "speaker": "aarti_hi_customer",
            "pace": 1.05, "loudness": 1.0, "pitch": 0.0, "speech_sample_rate": 24000,
            "output_audio_codec": "mp3", "enable_preprocessing": True,
        }
        assert KEY not in caplog.text and text not in caplog.text


@pytest.mark.parametrize("status,media,parts,expected", [
    (200, "application/json", [FRAME], 502), (200, "audio/mpeg", [], 502),
    (200, "audio/mpeg", [b"bad audio"], 502), (200, "audio/mpeg", [b"ID3"], 502),
    (200, "audio/mpeg", [FRAME[:8]], 502),
    (200, "audio/mpeg", [httpx.ReadTimeout(KEY)], 504),
    (401, "text/plain", [KEY.encode()], 502), (500, "text/plain", [TEXT.encode()], 502),
    (429, "application/json", [], 429), (503, "text/plain", [], 503), (504, "text/plain", [], 504),
])
def test_provider_failures(status, media, parts, expected, caplog):
    stream = Audio(*parts)
    with browser(settings(), stream, status, media) as (client, headers, requests):
        result = client.post(URL, json=BODY, headers=headers)
        assert result.status_code == expected and result.json()["error"]["status"] == expected
        assert len(requests) == 1 and stream.closed
        if expected == 429:
            assert result.headers["Retry-After"] == "12"
        assert KEY not in result.text + caplog.text and TEXT not in result.text + caplog.text


def test_late_failure_and_local_budget():
    stream = Audio(FRAME, httpx.ReadError(KEY))
    with browser(settings(tts_requests_per_minute=1), stream) as (client, headers, requests):
        # TestClient raises even if middleware already signalled a clean EOF.
        # Inspect the actual ASGI messages seen by the server as well.
        stack = app.middleware_stack
        frames = []

        async def observe(scope, receive, send):
            async def capture(message):
                frames.append(message)
                await send(message)
            await stack(scope, receive, capture)

        with patch.object(app, "middleware_stack", observe), pytest.raises(
            InterruptedSpeech, match="Speech stream interrupted"
        ):
            client.post(URL, json=BODY, headers=headers)
        assert frames[-1]["body"] == FRAME and frames[-1]["more_body"] is True
        assert stream.closed
        limited = client.post(URL, json=BODY, headers=headers)
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
        assert len(requests) == 1


def test_concurrent_reservations():
    pool = SpeechPool(settings(tts_max_streams=2), None)
    owner = uuid4()
    with pool.reserve(owner):
        with pytest.raises(HTTPException) as error, pool.reserve(owner):
            pytest.fail("same founder acquired a second slot")
        assert error.value.status_code == 429
        with pool.reserve(uuid4()):
            with pytest.raises(HTTPException) as full, pool.reserve(uuid4()):
                pytest.fail("exceeded global capacity")
            assert full.value.status_code == 429
    assert not pool.active


@pytest.mark.parametrize("mode", ["disconnect", "cancel", "deadline", "late_timeout"])
def test_blocked_stream_cleanup(mode):
    async def scenario():
        blocked = asyncio.Event()
        sent = []

        class Blocked(Audio):
            async def __aiter__(self):
                if mode != "deadline":
                    yield FRAME
                blocked.set()
                await asyncio.Event().wait()

        stream = Blocked()
        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream,
                                       headers={"Content-Type": "audio/mpeg"}))

        async def receive():
            if mode == "disconnect":
                await blocked.wait()
                return {"type": "http.disconnect"}
            await asyncio.Event().wait()

        async def send(message):
            sent.append(message)

        async with httpx.AsyncClient(transport=transport) as client:
            cfg = settings(tts_total_seconds=0.1 if mode in ("deadline", "late_timeout") else 5)
            pool = SpeechPool(cfg, client)
            response = SpeechStream(pool, uuid4(), SpeechRequest(**BODY))
            task = asyncio.create_task(response({}, receive, send))
            await asyncio.wait_for(blocked.wait(), timeout=1)
            if mode == "deadline":
                with pytest.raises(HTTPException) as failure:
                    await task
                assert failure.value.status_code == 504 and not sent
            else:
                assert sent[1]["body"] == FRAME
                if mode == "cancel":
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                elif mode == "late_timeout":
                    with pytest.raises(InterruptedSpeech):
                        await asyncio.wait_for(task, timeout=1)
                    assert sent[-1]["more_body"] is True
                else:
                    await asyncio.wait_for(task, timeout=1)
            assert stream.closed and not pool.active

    asyncio.run(scenario())
