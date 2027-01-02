"""Authenticated, two-step utterance understanding. No public extraction input."""
from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute

from app.api.access import Database, runtime, session_token, trusted_owner
from app.api.common import RESPONSES
from app.core.temporal import device_zone
from app.schemas.common import ErrorResponse
from app.services.auth import AuthService
from app.services.conversation import (
    ConversationService, ExtractionProvider, GuidanceTurn, Understanding, UnderstandRequest, extract,
)


class ConversationRoute(APIRoute):
    async def handle(self, scope, receive, send):
        remaining = 1024

        async def limited():
            nonlocal remaining
            message = await receive()
            remaining -= len(message.get("body", b""))
            if remaining < 0:
                raise HTTPException(422)
            return message

        await super().handle(scope, limited, send)


router = APIRouter(tags=["Conversation"], route_class=ConversationRoute)


def extraction_provider(request: Request) -> ExtractionProvider | None:
    """Return the lifespan-owned provider only after successful initialization."""
    state = request.app.state
    if not getattr(state, "genai_initialized", False):
        return None
    return getattr(state, "genai_provider", None)


@router.post("/utterances/{id}/understand", responses={
    **RESPONSES,
    502: {"model": ErrorResponse, "description": "Invalid extraction"},
    503: {"model": ErrorResponse, "description": "Understanding unavailable"},
    504: {"model": ErrorResponse, "description": "Extraction timed out"},
})
async def understand(id: UUID, body: UnderstandRequest, request: Request, response: Response, database: Database,
                     owner: Annotated[UUID | None, Depends(trusted_owner)],
                     provider: Annotated[ExtractionProvider | None, Depends(extraction_provider)]
                     ) -> Understanding:
    active, token = runtime(request), session_token(request)
    if owner is None or not active or not token:
        raise HTTPException(401)
    zone = device_zone.get()

    def capture():
        with database() as db:
            quick_auth = (AuthService(db, *active), token) if body.quick_stock else None
            return ConversationService(db, owner).capture(
                id, body.pending_draft_id, zone, body.revision, body.stock,
                quick_auth=quick_auth, stock_choice=body.stock_choice, previous_queries=body.previous_queries)

    turn = await to_thread.run_sync(capture)
    if isinstance(turn, Understanding):
        return turn
    answer_context = None
    if isinstance(turn, GuidanceTurn):
        snapshot, batch = turn.snapshot, turn.batch
        response.headers["X-Sakhi-Understanding"] = "deterministic-guidance"
    else:
        snapshot = turn
        if body.answer is not None:
            answer_context = replace(snapshot.context, original_text=body.answer, reference_time=datetime.now(UTC))
        batch = await extract(provider, answer_context or snapshot.context)

    def persist():
        with database() as db:
            return ConversationService(db, owner).persist(
                snapshot, batch, AuthService(db, *active), token, answer_context=answer_context,
                previous_queries=body.previous_queries,
            )

    return await to_thread.run_sync(persist)
