from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.access import Access, Database, authorized, cookie_name, runtime, session_token, verify_csrf
from app.api.common import RESPONSES
from app.schemas.auth import DeleteAccount
from app.services.auth import AuthService
from app.schemas.business import (
    BusinessCreate, BusinessResponse, BusinessSummary, OpeningCashConfirm, ProductCreate, ProductResponse,
    UtteranceCreate, UtteranceResponse,
)

router = APIRouter(tags=["Business"], responses=RESPONSES)


@router.post("/businesses", response_model=BusinessResponse, status_code=201)
def create_business(service: Access, body: BusinessCreate):
    return authorized(service).create_business(body)


@router.get("/businesses/me", response_model=BusinessResponse)
def my_business(service: Access):
    return authorized(service).get_business()


@router.put("/businesses/me/opening-cash", response_model=BusinessResponse)
def initialize_cash(service: Access, body: OpeningCashConfirm):
    return authorized(service).initialize_cash(body)


@router.get("/products", response_model=list[ProductResponse])
def list_products(service: Access):
    return authorized(service).list_products()


@router.post("/products", response_model=ProductResponse, status_code=201)
def create_product(service: Access, body: ProductCreate):
    return authorized(service).register_product(body)


@router.post("/utterances", response_model=UtteranceResponse, status_code=201)
def create_utterance(service: Access, body: UtteranceCreate):
    return authorized(service).save_utterance(body)


@router.get("/summary", response_model=BusinessSummary)
def summary(service: Access):
    return authorized(service).summary()


def deletion_context(request: Request, database: Database):
    active = runtime(request)
    token = session_token(request)
    if not active or not token:
        raise HTTPException(401)
    with database() as db:
        auth = AuthService(db, *active)
        auth.identity(token)
        verify_csrf(request, auth, token)
        yield auth, token


@router.delete("/users/me", status_code=204, response_model=None)
def delete_me(body: DeleteAccount, context=Depends(deletion_context)):
    auth, token = context
    auth.delete_account(token)
    response = Response(status_code=204)
    response.delete_cookie(cookie_name(auth.config), path="/", secure=auth.config.cookie_secure,
                           httponly=True, samesite=auth.config.cookie_samesite)
    return response
