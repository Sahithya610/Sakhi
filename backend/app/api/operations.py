from uuid import UUID

from fastapi import APIRouter

from app.api.access import Access, authorized
from app.services.reconciliation import ReconciliationService
from app.api.common import RESPONSES
from app.services.orders import OrderService
from app.schemas.events import EventResponse
from app.schemas.operations import (
    AdvanceCreate, CostProfilePut, CostProfileResponse, OrderAccept, OrderCheck,
    OrderFeasibility, OrderResponse, ReconciliationConfirm, ReconciliationCreate,
    ReconciliationResponse,
)

router = APIRouter(tags=["Stock and orders"], responses=RESPONSES)


@router.post("/reconciliations", response_model=ReconciliationResponse, status_code=201)
def reconcile(service: Access, body: ReconciliationCreate):
    ledger = authorized(service)
    return ReconciliationService(ledger.db, ledger.owner_id).observe(body)


@router.post("/reconciliations/{id}/confirm", response_model=ReconciliationResponse)
def confirm_reconciliation(service: Access, id: UUID, body: ReconciliationConfirm):
    ledger = authorized(service)
    return ReconciliationService(ledger.db, ledger.owner_id).confirm_review(id, body)


def orders(service):
    ledger = authorized(service)
    return OrderService(ledger.db, ledger.owner_id)


@router.put("/cost-profile", response_model=CostProfileResponse)
def put_cost_profile(service: Access, body: CostProfilePut):
    return orders(service).put_profile(body)


@router.post("/orders/check", response_model=OrderFeasibility)
def check_order(service: Access, body: OrderCheck):
    return orders(service).check(body)


@router.post("/orders/{id}/accept", response_model=OrderResponse)
def accept_order(service: Access, id: UUID, body: OrderAccept):
    return orders(service).accept(id, body)


@router.post("/orders/{id}/advance", response_model=EventResponse, status_code=201)
def record_advance(service: Access, id: UUID, body: AdvanceCreate):
    return orders(service).advance(id, body)
