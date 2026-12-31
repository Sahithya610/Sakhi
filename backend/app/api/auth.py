from fastapi import APIRouter, HTTPException, Request, Response

from app.api.access import Database, cookie_name, require_origin, runtime, session_token, verify_csrf
from app.api.common import RESPONSES
from app.schemas.auth import AuthIdentity, ChallengeResponse, OtpRequest, OtpVerify, PasswordLogin, PasswordRegister
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"], responses={
    status: details for status, details in RESPONSES.items() if status != 501
})


def login_context(request):
    active = runtime(request)
    if not active:
        raise HTTPException(503)
    require_origin(request, active[0])
    return active


@router.post("/request-otp", response_model=ChallengeResponse)
def request_otp(body: OtpRequest, request: Request, database: Database):
    active = login_context(request)
    with database() as db:
        return AuthService(db, *active).request(body, request.client.host)


@router.post("/verify-otp", response_model=AuthIdentity)
def verify_otp(body: OtpVerify, request: Request, response: Response, database: Database):
    config, delivery = login_context(request)
    with database() as db:
        identity, token = AuthService(db, config, delivery).verify(body, request.client.host)
    return issue_cookie(response, config, identity, token)


def issue_cookie(response, config, identity, token):
    response.set_cookie(cookie_name(config), token, max_age=config.session_days * 86400,
                        httponly=True, secure=config.cookie_secure, samesite=config.cookie_samesite,
                        path="/")
    return identity


@router.post("/register", response_model=AuthIdentity, status_code=201)
def register(body: PasswordRegister, request: Request, response: Response, database: Database):
    config, delivery = login_context(request)
    with database() as db:
        identity, token = AuthService(db, config, delivery).register(body, request.client.host)
    return issue_cookie(response, config, identity, token)


@router.post("/login", response_model=AuthIdentity)
def login(body: PasswordLogin, request: Request, response: Response, database: Database):
    config, delivery = login_context(request)
    with database() as db:
        identity, token = AuthService(db, config, delivery).login(body, request.client.host)
    return issue_cookie(response, config, identity, token)


@router.get("/me", response_model=AuthIdentity)
def me(request: Request, database: Database):
    token = session_token(request)
    active = runtime(request)
    if not active or not token:
        raise HTTPException(401)
    with database() as db:
        return AuthService(db, *active).identity(token)


@router.post("/logout", status_code=204)
def logout(request: Request, database: Database):
    token = session_token(request)
    active = runtime(request)
    if not active or not token:
        raise HTTPException(401)
    config, provider = active
    with database() as db:
        auth = AuthService(db, config, provider)
        auth.identity(token)
        verify_csrf(request, auth, token)
        auth.logout(token)
    response = Response(status_code=204)
    response.delete_cookie(cookie_name(config), path="/", secure=config.cookie_secure,
                           httponly=True, samesite=config.cookie_samesite)
    return response
