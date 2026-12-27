from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.access import Access, authorized
from app.api.common import RESPONSES
from app.schemas.events import (
    BusinessRecords, DraftConfirm, DraftResponse, DraftUpdate, EventResponse, RecordQuery, ReversalCreate,
)

router = APIRouter(tags=["Drafts and events"], responses=RESPONSES)


@router.get("/drafts/{id}", response_model=DraftResponse)
def get_draft(service: Access, id: UUID):
    return authorized(service).get_draft(id)


@router.patch("/drafts/{id}", response_model=DraftResponse)
def correct_draft(service: Access, id: UUID, body: DraftUpdate):
    return authorized(service).correct(id, body)


@router.post("/drafts/{id}/cancel", response_model=DraftResponse)
def cancel_draft(service: Access, id: UUID):
    return authorized(service).reject(id)


@router.post("/drafts/{id}/confirm", response_model=EventResponse, status_code=201)
def confirm_draft(service: Access, id: UUID, body: DraftConfirm):
    return authorized(service).confirm(id, body)


@router.get("/events", response_model=list[EventResponse])
def list_events(service: Access):
    return authorized(service).events()


@router.post("/events/{id}/reverse", response_model=EventResponse, status_code=201)
def reverse_event(service: Access, id: UUID, body: ReversalCreate):
    return authorized(service).reverse(id, body)


@router.get("/records", response_model=BusinessRecords)
def records(service: Access, query: Annotated[RecordQuery, Query()]):
    return authorized(service).records(query)
