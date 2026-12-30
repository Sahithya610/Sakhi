"""No database or external service. Exercise the real session gate with a stub identity."""
import asyncio
import json
import struct
from email.parser import BytesParser
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.main import app
from app.services.audio_upload import read_upload
from app.services.speech import SpeechPool
from app.services.transcription import Transcriber
from tests.test_speech import Audio, BASE, FRAME, KEY, browser, settings

URL = BASE + "/speech/stt"
TEXT = "  ఇవాళ 12 jars అమ్మాను, ₹1,490.00  "
RESULT = {"transcript": TEXT, "language_code": "te-IN", "language_probability": 0.92}


def config(**changes):
    return settings(**{"tts_provider": "disabled", "stt_provider": "sarvam", **changes})


def wav(seconds=1):
    pcm = bytes(32000 * seconds)
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) +
            b"data" + struct.pack("<I", len(pcm)) + pcm)


def box(tag, data, *, extended=False):
    if extended:
        return struct.pack(">I4sQ", 1, tag, len(data) + 16) + data
    return struct.pack(">I", len(data) + 8) + tag + data


FTYP = box(b"ftyp", b"M4A " + bytes(4) + b"M4A isommp42")


def movie(*, version=0, duration=30000, track_duration=30000, handler=b"soun", codec=b"mp4a"):
    def clock(tag, ticks):
        prefix = bytes([version]) + bytes(19 if version else 11)
        return box(tag, prefix + struct.pack(">IQ" if version else ">II", 1000, ticks) + bytes(4))

    entry = bytes(6) + struct.pack(">H", 1) + bytes(8) + struct.pack(">HHII", 1, 16, 0, 16000 << 16)
    stsd = box(b"stsd", struct.pack(">II", 0, 1) + box(codec, entry))
    hdlr = box(b"hdlr", bytes(8) + handler + bytes(13))
    media = clock(b"mdhd", track_duration) + hdlr + box(b"minf", box(b"stbl", stsd))
    return box(b"moov", clock(b"mvhd", duration) + box(b"trak", box(b"mdia", media)))


def page(content, end):
    return b"OggS\x00\x00" + struct.pack("<q", end) + bytes(12) + bytes([1, len(content)]) + content


def upload(content):
    return {"file": ("private-name.bin", content, "application/octet-stream")}


def reply(data=RESULT):
    return Audio(json.dumps(data, ensure_ascii=False).encode())


def test_contract_and_configuration():
    post = app.openapi()["paths"][URL]["post"]
    schema = post["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert schema["required"] == ["file"] and schema["properties"]["language_code"]["default"] == "unknown"
    assert {"200", "401", "403", "422", "429", "502", "503", "504"} <= set(post["responses"])
    for overrides in ({"stt_max_audio_bytes": 5242881}, {"stt_max_audio_seconds": 31},
                      {"stt_total_seconds": 0}, {"sarvam_stt_mode": "translate"}):
        with pytest.raises(ValidationError):
            config(**overrides)


@pytest.mark.parametrize("cfg", [config(stt_provider="disabled"), config(sarvam_api_key="")])
def test_guards_and_disabled(cfg):
    with browser(cfg, reply()) as (client, headers, calls):
        assert client.post(URL, headers={"X-User-Id": str(uuid4())}).status_code == 401
        for invalid in ({"Cookie": headers["Cookie"]}, {**headers, "X-CSRF-Token": "wrong"},
                        {**headers, "Origin": "https://other.example"}):
            assert client.post(URL, headers=invalid).status_code == 403
        response = client.post(URL, headers=headers, files=upload(wav()))
        assert response.status_code == 503 and not calls


@pytest.mark.parametrize("hint", [None, "unknown", "te-IN", "en-IN", "hi-IN", "kn-IN"])
def test_exact_provider_contract_and_no_business_writes(hint, caplog):
    data = {} if hint is None else {"language_code": hint}
    result = RESULT if hint != "en-IN" else {"transcript": "  12 jars.", "language_code": "en-IN"}
    if hint in ("hi-IN", "kn-IN"):
        result = {"language_code": hint, "transcript": "आज pickle jars" if hint == "hi-IN" else "ಇಂದು pickle jars"}
    stream = reply({**result, "private": "ignored"})
    with (browser(config(), stream, media="application/json") as (client, headers, calls),
          patch("app.services.transactions.LedgerService.__init__", side_effect=AssertionError),
          patch("tempfile.SpooledTemporaryFile", side_effect=AssertionError)):
        response = client.post(URL, headers=headers, files=upload(wav()), data=data)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.json() == {"language_probability": None, **result}
        request, = calls
        assert request.method == "POST" and str(request.url) == "https://api.sarvam.ai/speech-to-text"
        assert request.headers["api-subscription-key"] == KEY
        assert not set(request.headers).intersection({"cookie", "origin", "authorization", "x-csrf-token"})
        message = BytesParser().parsebytes(
            b"Content-Type: " + request.headers["content-type"].encode() + b"\r\n\r\n" + request.content)
        parts = {p.get_param("name", header="content-disposition"): p for p in message.get_payload()}
        assert {k: p.get_payload(decode=True) for k, p in parts.items()} == {
            "model": b"saaras:v4", "mode": b"codemix", "language_code": (hint or "unknown").encode(),
            "file": wav(),
        }
        assert parts["file"].get_filename() == "recording.wav"
        assert parts["file"].get_content_type() == "audio/wav"
        assert stream.closed and TEXT not in caplog.text and KEY not in caplog.text


@pytest.mark.parametrize("data,media", [
    (FRAME, "audio/mpeg"),
    (b"\x1a\x45\xdf\xa3webmA_OPUSOpusHead\x1f\x43\xb6\x75\xa3abcdef", "audio/webm"),
    (page(b"OpusHead" + bytes(11), 0) + page(b"packet", 48000), "audio/ogg"),
    (FTYP + movie() + box(b"mdat", b"sound"), "audio/mp4"),
])
def test_container_signatures(data, media):
    with browser(config(), reply(), media="application/json") as (client, headers, calls):
        assert client.post(URL, headers=headers, files=upload(data)).status_code == 200
        assert media.encode() in calls[0].content


@pytest.mark.parametrize("payload", [
    b"", b"not audio", b"RIFF", wav()[:-1], wav(31), FRAME[:10], b"OggS", b"\x1a\x45\xdf\xa3webm",
    b"\x00\x00\x00\x10ftyp", page(b"OpusHead" + bytes(11), 0) + page(b"x", 48000*31),
])
def test_invalid_audio(payload):
    with browser(config(), reply()) as (client, headers, calls):
        files = {"file": ("recording.wav", payload, "audio/wav")}
        assert client.post(URL, headers=headers, files=files).status_code == 422
        assert not calls


def test_mp4_compatible_brand_and_final_mdat_to_eof():
    clip = box(b"ftyp", b"isom" + bytes(4) + b"M4A mp42") + movie() + bytes(4) + b"mdatsound"
    with browser(config(), reply(), media="application/json") as (client, headers, calls):
        assert client.post(URL, headers=headers, files=upload(clip)).status_code == 200
        assert len(calls) == 1


def test_mp4_extended_mdat_before_metadata():
    # Reproduce the reported offsets with synthetic bytes, never recorded speech.
    prefix = FTYP + box(b"mdat", bytes(0x14ed5 - 16), extended=True)
    assert len(FTYP) == 28 and prefix[28:44] == bytes.fromhex("00000001 6d646174 0000000000014ed5")
    metadata = movie(version=1)
    clip = prefix + metadata + box(b"free", bytes(87611 - len(prefix) - len(metadata) - 8))
    assert len(clip) == 87611
    with browser(config(), reply(), media="application/json") as (client, headers, calls):
        result = client.post(URL, headers=headers, files={"file": ("english.mp4", clip, "video/mp4")},
                             data={"language_code": "en-IN"})
        assert result.status_code == 200
        request, = calls
        assert b"audio/mp4" in request.content and clip in request.content


@pytest.mark.parametrize("body", [
    struct.pack(">I4s", 1, b"mdat") + bytes(7),
    struct.pack(">I4sQ", 1, b"mdat", 15) + movie(),
    movie() + box(b"mdat", b"", extended=True),
    movie() + struct.pack(">I4sQ", 1, b"mdat", 2**64 - 1) + b"x",
    box(b"mdat", b"sound", extended=True),
    box(b"mdat", b"sound") + box(b"moov", box(b"free", b"sounmp4a")),
    box(b"mdat", b"sound") + movie(handler=b"vide"),
    box(b"mdat", b"sound") + movie(codec=b"alac"),
    box(b"mdat", b"sound") + movie(duration=30001),
    box(b"mdat", b"sound") + movie(version=1, track_duration=30001),
    box(b"mdat", b"sound") + movie()[:-1],
])
def test_mp4_invalid_structure_or_duration(body):
    with browser(config(), reply(), media="application/json") as (client, headers, calls):
        result = client.post(URL, headers=headers, files={"file": ("clip.m4a", FTYP + body, "audio/mp4")})
        assert result.status_code == 422 and not calls


def test_extra_malformed_duplicate_and_oversize():
    # All eight requests must reach multipart validation for the same founder.
    cfg = config(stt_max_audio_bytes=200, stt_requests_per_minute=12)
    with browser(cfg, reply()) as (client, headers, calls):
        for fields in ({"language_code": "ta-IN"}, {"language_code": ""}, {"owner_id": "private"}):
            assert client.post(URL, headers=headers, files=upload(FRAME), data=fields).status_code == 422
        assert client.post(URL, headers=headers, files=upload(FRAME * 2)).status_code == 422
        assert client.post(URL, headers=headers, files=upload(wav())).status_code == 422
        assert client.post(URL, headers=headers, files=list(upload(FRAME).items()) * 2).status_code == 422
        assert client.post(URL, headers=headers, files={"language_code": (None, "unknown")}).status_code == 422
        assert client.post(URL, headers={**headers, "Content-Type": "multipart/form-data; boundary=x"},
                           content=b"--x\r\n").status_code == 422
        assert not calls


def test_chunked_body_limit_and_cleanup():
    class Upload:
        headers = {"content-type": "multipart/form-data; boundary=x"}

        async def stream(self):
            yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="test"\r\n\r\n'
            yield bytes(20000)
            pytest.fail("must stop after size limit")

    with patch("app.services.audio_upload.MultipartParser.close") as close:
        with pytest.raises(HTTPException) as error:
            asyncio.run(read_upload(Upload(), 100))
        assert error.value.status_code == 422
        close.assert_called_once()


def test_duration_boundary_and_configured_limit():
    with browser(config(), reply(), media="application/json") as (client, headers, calls):
        assert client.post(URL, headers=headers, files=upload(wav(30))).status_code == 200
        assert len(calls) == 1
    with browser(config(stt_max_audio_seconds=1), reply()) as (client, headers, calls):
        assert client.post(URL, headers=headers, files=upload(wav(2))).status_code == 422
        assert not calls


@pytest.mark.parametrize("media,data", [
    ("text/plain", b"{}"), ("application/json", b""), ("application/json", bytes(131073)),
])
def test_invalid_provider_envelope(media, data):
    stream = Audio(data)
    with browser(config(), stream, media=media) as (client, headers, calls):
        result = client.post(URL, headers=headers, files=upload(FRAME))
        assert result.status_code == 502 and stream.closed and len(calls) == 1


@pytest.mark.parametrize("data,code", [
    ({}, "transcription_failed"), ({"transcript": TEXT}, "transcription_failed"),
    ({**RESULT, "transcript": " "}, "transcription_failed"),
    ({**RESULT, "language_probability": 1.1}, "transcription_failed"),
    ({**RESULT, "language_probability": "0.7"}, "transcription_failed"),
    ({**RESULT, "language_code": "ta-IN"}, "unsupported_language"),
    ({**RESULT, "language_code": None}, "language_undetected"),
])
def test_bad_result(data, code):
    with browser(config(), reply(data), media="application/json") as (client, headers, calls):
        response = client.post(URL, headers=headers, files=upload(FRAME))
        assert response.status_code == (502 if code == "transcription_failed" else 422)
        assert response.json()["error"]["code"] == code and TEXT not in response.text


@pytest.mark.parametrize("status,expected", [
    (200, 502), (302, 502), (400, 422), (401, 502), (429, 429), (500, 502), (503, 503), (504, 504),
])
def test_provider_errors(status, expected, caplog):
    stream = Audio((KEY + TEXT).encode())
    with browser(config(), stream, status, "application/json") as (client, headers, calls):
        result = client.post(URL, headers=headers, files=upload(FRAME))
        assert result.status_code == expected and len(calls) == 1 and stream.closed
        assert KEY not in result.text + caplog.text and TEXT not in result.text + caplog.text
        if status == 429:
            assert result.headers["retry-after"] == "12"


def test_timeout_and_budget():
    with browser(config(stt_requests_per_minute=1), httpx.ReadTimeout(KEY)) as (client, headers, calls):
        result = client.post(URL, headers=headers, files=upload(FRAME))
        assert result.status_code == 504 and KEY not in result.text
        second = client.post(URL, headers=headers, files=upload(FRAME))
        assert second.status_code == 429 and int(second.headers["retry-after"]) > 0 and len(calls) == 1


def test_independent_slots():
    cfg = config(stt_max_streams=1)
    stt, tts = Transcriber(cfg, None), SpeechPool(cfg, None)
    owner = uuid4()
    with stt.reserve(owner), tts.reserve(owner):
        for other in (owner, uuid4()):
            with pytest.raises(HTTPException) as error, stt.reserve(other):
                pytest.fail("capacity exceeded")
            assert error.value.status_code == 429
    assert not stt.active and not tts.active
