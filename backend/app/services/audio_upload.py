"""Bounded multipart parsing in memory. No UploadFile or temporary file is created."""
import re
import struct

from fastapi import HTTPException
from python_multipart import MultipartParser
from python_multipart.multipart import parse_options_header

from app.schemas.speech import STT_HINTS


def require(condition):
    if not condition:
        raise HTTPException(422)


async def read_upload(request, limit):
    # Allow a small envelope for the two parts. Count actual bytes even without
    # Content-Length. Bound part headers separately from binary content.
    remaining = limit + 16384
    headers = request.headers
    size = headers.get("content-length")
    if size is not None:
        require(re.fullmatch("[0-9]{1,10}", size) and int(size) <= remaining)
    content_type = headers.get("content-type", "")
    require(len(content_type) <= 512)
    parts = {}
    fields = {}
    field = bytearray()
    value = bytearray()
    current = None
    finished = False

    def header(target):
        def append(data, start, end):
            require(len(target) + end - start <= 2048)
            target.extend(data[start:end])
        return append

    def header_end():
        name = bytes(field).lower()
        require(name not in fields and len(fields) < 8)
        fields[name] = bytes(value)
        field.clear()
        value.clear()

    def headers_finished():
        nonlocal current
        disposition, options = parse_options_header(fields.get(b"content-disposition", b""))
        current = options.get(b"name")
        require(disposition == b"form-data" and current in (b"file", b"language_code"))
        require(current not in parts and (b"filename" in options) == (current == b"file"))
        parts[current] = bytearray()
        fields.clear()

    def part_data(data, start, end):
        cap = limit if current == b"file" else 16
        require(current in parts and len(parts[current]) + end - start <= cap)
        parts[current].extend(data[start:end])

    def complete():
        nonlocal finished
        finished = True

    try:
        media, params = parse_options_header(content_type)
        boundary = params.get(b"boundary", b"")
        require(media == b"multipart/form-data" and re.fullmatch(rb"[!-~]{1,70}", boundary))
        parser = MultipartParser(boundary, {
            "on_header_field": header(field), "on_header_value": header(value),
            "on_header_end": header_end, "on_headers_finished": headers_finished,
            "on_part_data": part_data, "on_end": complete,
        })
        try:
            async for chunk in request.stream():
                remaining -= len(chunk)
                require(remaining >= 0)
                if chunk:
                    parser.write(chunk)
            parser.finalize()
        finally:
            parser.close()
        require(finished and parts.get(b"file"))
        language = parts.get(b"language_code", b"unknown").decode("ascii")
        require(language in STT_HINTS)
        return bytes(parts[b"file"]), language
    except (ValueError, KeyError, IndexError, OverflowError):
        raise HTTPException(422) from None
    finally:
        parts.clear()


def check_wav(data, seconds):
    require(data[8:12] == b"WAVE" and int.from_bytes(data[4:8], "little") + 8 == len(data))
    cursor = 12
    rate = block = frames = 0
    while cursor + 8 <= len(data):
        tag, size = struct.unpack_from("<4sI", data, cursor)
        cursor += 8
        require(cursor + size <= len(data))
        if tag == b"fmt ":
            require(size >= 16 and not rate)
            fmt, channels, rate, speed, block, bits = struct.unpack_from("<HHIIHH", data, cursor)
            require(fmt == 1 and channels in (1, 2) and bits in (8, 16, 24, 32))
            require(rate > 0 and block == channels * bits // 8 and speed == block * rate)
        elif tag == b"data":
            require(block and size > 0 and size % block == 0)
            frames += size // block
        cursor += size + size % 2
    require(cursor in (len(data), len(data) + 1) and 0 < frames <= rate * seconds)


def check_mp3(data, seconds):
    pos = 0
    if data.startswith(b"ID3"):
        require(len(data) >= 10 and max(data[6:10]) < 128)
        pos = 10 + sum(n << shift for n, shift in zip(data[6:10], (21, 14, 7, 0)))
        if data[3] == 4 and data[5] & 16:
            pos += 10
    samples = rate = 0
    while pos + 4 <= len(data):
        if len(data) - pos == 128 and data[pos:pos + 3] == b"TAG":
            pos += 128
            break
        a, b, c = data[pos:pos + 3]
        version = (b >> 3) & 3
        require(a == 255 and b & 0xE6 == 0xE2 and version != 1)
        require(c >> 4 not in (0, 15) and c & 12 != 12)
        hz = (44100, 48000, 32000)[(c >> 2) & 3] // {3: 1, 2: 2, 0: 4}[version]
        require(rate in (0, hz))
        rate = hz
        kbps = ((0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
                if version == 3 else (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160))
        pos += (144000 if version == 3 else 72000) * kbps[c >> 4] // hz + ((c >> 1) & 1)
        samples += 1152 if version == 3 else 576
        require(samples <= rate * seconds)
    require(samples and pos == len(data))


def mp4_boxes(data, *, top_level=False):
    """Yield bounded payload views. Box sizes include the entire header."""
    cursor = 0
    while cursor < len(data):
        remaining = len(data) - cursor
        require(remaining >= 8)
        size, tag = struct.unpack_from(">I4s", data, cursor)
        header = 8
        if size == 1:
            header = 16
            require(remaining >= header)
            size = struct.unpack_from(">Q", data, cursor + 8)[0]
        elif size == 0:
            # Only a final top-level media box may extend to EOF here.
            require(top_level and tag == b"mdat")
            size = remaining
        require(header <= size <= remaining)
        yield tag, data[cursor + header:cursor + size]
        cursor += size


def check_mp4_duration(info, seconds):
    require(len(info) >= 4 and info[0] in (0, 1))
    wide = info[0] == 1
    require(len(info) >= (32 if wide else 20))
    scale, duration = struct.unpack_from(">IQ" if wide else ">II", info, 20 if wide else 12)
    require(scale > 0)
    if duration != (0xffffffffffffffff if wide else 0xffffffff):
        require(duration <= seconds * scale)


def mp4_children(data, tag):
    return (payload for kind, payload in mp4_boxes(data) if kind == tag)


def mp4_audio_track(media, seconds):
    sound = mp4a = False
    for tag, info in mp4_boxes(media):
        if tag == b"mdhd":
            check_mp4_duration(info, seconds)
        elif tag == b"hdlr":
            require(len(info) >= 12 and info[8:12] != b"vide")
            sound = info[8:12] == b"soun"
        elif tag == b"minf":
            for table in mp4_children(info, b"stbl"):
                for desc in mp4_children(table, b"stsd"):
                    require(len(desc) >= 8)
                    count = 0
                    for codec, entry in mp4_boxes(desc[8:]):
                        count += 1
                        if codec == b"mp4a":
                            require(len(entry) >= 28)
                            mp4a = True
                    require(count == int.from_bytes(desc[4:8], "big"))
    return sound and mp4a


def check_mp4(data, seconds):
    audio = payload = False
    for tag, info in mp4_boxes(memoryview(data), top_level=True):
        if tag == b"ftyp":
            # Major brand, minor version, then zero or more compatible brands.
            # A brand alone cannot establish whether this is an audio recording.
            require(len(info) >= 8 and len(info) % 4 == 0)
        elif tag == b"mdat":
            require(len(info) > 0)
            payload = True
        elif tag == b"moov":
            for kind, part in mp4_boxes(info):
                if kind == b"mvhd":
                    check_mp4_duration(part, seconds)
                elif kind == b"trak":
                    for media in mp4_children(part, b"mdia"):
                        # Inspect later tracks too, including any video handler.
                        audio |= mp4_audio_track(media, seconds)
    require(audio and payload)


def audio_type(data, seconds):
    # Content determines both outbound filename and MIME, never browser metadata.
    if data.startswith(b"RIFF"):
        check_wav(data, seconds)
        return "wav", "audio/wav"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        require(b"webm" in data[:256] and b"A_OPUS" in data and b"OpusHead" in data)
        cluster = data.find(b"\x1f\x43\xb6\x75")
        require(0 < cluster < len(data) - 8 and b"V_" not in data[:cluster])
        require(b"\xa3" in data[cluster:] or b"\xa1" in data[cluster:])
        return "webm", "audio/webm"
    if data.startswith(b"OggS"):
        pos = pages = 0
        opus = data.find(b"OpusHead", 0, 512)
        vorbis = data.find(b"\x01vorbis", 0, 512)
        require(opus >= 0 or vorbis >= 0)
        rate = 48000 if opus >= 0 else int.from_bytes(data[vorbis+12:vorbis+16], "little")
        require(rate > 0)
        preskip = int.from_bytes(data[opus+10:opus+12], "little") if opus >= 0 else 0
        audio = False
        while pos < len(data):
            require(pos + 27 <= len(data) and data[pos:pos + 5] == b"OggS\x00")
            granule = int.from_bytes(data[pos+6:pos+14], "little", signed=True)
            require(granule <= rate * seconds + preskip)
            audio |= granule > 0
            end = pos + 27 + data[pos + 26]
            require(end <= len(data))
            pos = end + sum(data[pos + 27:end])
            pages += 1
        require(pos == len(data) and pages >= 2 and audio)
        return "ogg", "audio/ogg"
    if data[4:8] == b"ftyp":
        check_mp4(data, seconds)
        return "m4a", "audio/mp4"
    check_mp3(data, seconds)
    return "mp3", "audio/mpeg"
