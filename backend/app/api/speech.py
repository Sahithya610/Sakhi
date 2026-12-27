from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute

from app.api.access import trusted_owner
from app.api.common import ERRORS, RESPONSES
from app.schemas.common import ErrorResponse
from app.schemas.speech import SpeechRequest, Transcript
from app.services.transcription import unavailable
from app.services.ledger import LedgerError
from app.services.speech import SpeechStream


class SpeechRoute(APIRoute):
    async def handle(self, scope, receive, send):
        # Bound JSON before parsing, including chunked requests and escaped Unicode.
        remaining = 1024 + 12 * scope["app"].state.settings.tts_max_chars

        async def bounded_receive():
            nonlocal remaining
            message = await receive()
            remaining -= len(message.get("body", b""))
            if remaining < 0:
                raise HTTPException(422)
            return message

        await super().handle(scope, bounded_receive, send)


router = APIRouter(prefix="/speech", tags=["Speech"], route_class=SpeechRoute)
responses = {**RESPONSES, **{
    code: {"model": ErrorResponse, "description": ERRORS[code][1]} for code in (502, 504)
}}
responses[503] = {"model": ErrorResponse, "description": "Speech synthesis unavailable"}
responses[200] = {"content": {"audio/mpeg": {"schema": {"type": "string", "format": "binary"}}}}


@router.post("/tts", response_class=StreamingResponse, responses=responses)
async def synthesize(body: SpeechRequest, request: Request,
                     owner: Annotated[UUID | None, Depends(trusted_owner)]):
    if owner is None:
        raise HTTPException(401)
    if len(body.text) > request.app.state.settings.tts_max_chars:
        raise HTTPException(422)
    pool = getattr(request.state, "speech", None)
    if pool is None:
        raise LedgerError(503, "speech_unavailable", "Speech synthesis unavailable")
    return SpeechStream(pool, owner, body)


# Parse only after authentication. FastAPI File/Form parameters would parse
# (and potentially spool) the request before resolving trusted_owner.
stt_router = APIRouter(prefix="/speech", tags=["Speech"])
upload_schema = {
    "type": "object", "required": ["file"], "additionalProperties": False,
    "properties": {
        "file": {"type": "string", "format": "binary"},
        "language_code": {"type": "string", "enum": ["unknown", "en-IN", "te-IN"], "default": "unknown"},
    },
}


@stt_router.post("/stt", response_model=Transcript, responses={
    **RESPONSES,
    502: {"model": ErrorResponse, "description": "Transcription failed"},
    503: {"model": ErrorResponse, "description": "Transcription unavailable"},
    504: {"model": ErrorResponse, "description": "Transcription timed out"},
}, openapi_extra={"requestBody": {
    "required": True, "content": {"multipart/form-data": {"schema": upload_schema}},
}})
async def transcribe(request: Request, owner: Annotated[UUID | None, Depends(trusted_owner)]):
    if owner is None:
        raise HTTPException(401)
    pool = getattr(request.state, "transcription", None)
    if pool is None:
        raise unavailable()
    return await pool.transcribe(request, owner)
