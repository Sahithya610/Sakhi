from uuid import UUID

from fastapi import APIRouter, Query

from app.api.access import Access, authorized
from app.services.reconciliation import ReconciliationService
from app.api.common import RESPONSES
from app.services.orders import OrderService
from app.schemas.events import DraftResponse, EventFields, EventResponse
from app.schemas.operations import (
    AdvanceCreate, CostProfilePut, CostProfileResponse, OrderAccept, OrderCheck,
    OrderFeasibility, OrderResponse, ReconciliationConfirm, ReconciliationCreate,
    ReconciliationExplanations, ReconciliationResponse, StockConfirmation, StockReport,
)

router = APIRouter(tags=["Stock and orders"], responses=RESPONSES)


def reviews(service):
    ledger = authorized(service)
    return ReconciliationService(ledger.db, ledger.owner_id)


@router.get("/records/stock", response_model=StockReport)
def stock_records(service: Access, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    return reviews(service).stock_report(offset, limit)


@router.post("/stock/confirm", response_model=EventResponse, status_code=201)
def confirm_stock(service: Access, body: StockConfirmation):
    return authorized(service).confirm_stock(body)


@router.post("/reconciliations", response_model=ReconciliationResponse, status_code=201)
def reconcile(service: Access, body: ReconciliationCreate):
    return reviews(service).observe(body)


@router.get("/reconciliations/{id}", response_model=ReconciliationResponse)
def get_reconciliation(service: Access, id: UUID):
    return reviews(service).get_review(id)


@router.put("/reconciliations/{id}/drafts/{utterance_id}", response_model=DraftResponse)
def guided_explanation(service: Access, id: UUID, utterance_id: UUID, body: EventFields):
    return reviews(service).guided_explanation(id, utterance_id, body)


@router.put("/reconciliations/{id}/explanations", response_model=ReconciliationResponse)
def update_explanations(service: Access, id: UUID, body: ReconciliationExplanations):
    return reviews(service).propose(id, body.draft_ids)


@router.post("/reconciliations/{id}/cancel", response_model=ReconciliationResponse)
def cancel_reconciliation(service: Access, id: UUID):
    return reviews(service).cancel(id)


@router.post("/reconciliations/{id}/confirm", response_model=ReconciliationResponse)
def confirm_reconciliation(service: Access, id: UUID, body: ReconciliationConfirm):
    return reviews(service).confirm_review(id, body)


def orders(service):
    ledger = authorized(service)
    return OrderService(ledger.db, ledger.owner_id)


@router.put("/cost-profile", response_model=CostProfileResponse)
def put_cost_profile(service: Access, body: CostProfilePut):
    return orders(service).put_profile(body)


@router.post("/orders/check", response_model=OrderFeasibility)
def check_order(service: Access, body: OrderCheck):
    return orders(service).check(body)


@router.get("/orders/{id}/decision", response_model=OrderFeasibility)
def order_decision(service: Access, id: UUID):
    return orders(service).reassess(id)


@router.post("/orders/{id}/accept", response_model=OrderResponse)
def accept_order(service: Access, id: UUID, body: OrderAccept):
    return orders(service).accept(id, body)


@router.post("/orders/{id}/advance", response_model=EventResponse, status_code=201)
def record_advance(service: Access, id: UUID, body: AdvanceCreate):
    return orders(service).advance(id, body)
