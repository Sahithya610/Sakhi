"""HTTP identity boundary. Only a verified opaque session supplies the owner UUID."""
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
import hmac
from ipaddress import ip_address
import re
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.services.auth import AuthService
from app.services.delivery import SimulatedDelivery
from app.services.transactions import LedgerService


def database():
    # A separate short transaction authenticates before the business service begins.
    return contextmanager(get_db)


Database = Annotated[Callable[[], AbstractContextManager[Session]], Depends(database)]


def cookie_name(config):
    return "__Host-sakhi" if config.cookie_secure else "sakhi_local"


def local_address(value):
    try:
        return ip_address(value).is_loopback
    except ValueError:
        return False


def runtime(request: Request):
    state = request.app.state
    config = state.settings
    provider = getattr(state, "delivery", None)
    if config.otp_provider != "simulated" or not isinstance(provider, SimulatedDelivery):
        provider = None
    # A setting alone must never activate password routes on normal Uvicorn.
    if config.local_password_auth and not getattr(state, "password_demo", False):
        return None
    server = request.scope.get("server")
    if not (
        config.environment in {"development", "test"}
        and (config.local_password_auth or provider is not None)
        and request.client and local_address(request.client.host)
        and server and server[0] in {"localhost", "127.0.0.1", "::1"}
        and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
        and not any(name == "forwarded" or name.startswith("x-forwarded-") for name in request.headers)
        and (not config.cookie_secure or request.url.scheme == "https")
    ):
        return None
    return config, provider


def require_origin(request, config):
    trusted = {str(url).rstrip("/") for url in config.cors_origins}
    if request.headers.get("origin") not in trusted:
        raise HTTPException(403)


def session_token(request):
    token = request.cookies.get(cookie_name(request.app.state.settings), "")
    return token if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) else None


def verify_csrf(request, auth, token):
    require_origin(request, auth.config)
    value = request.headers.get(auth.config.csrf_header, "")
    if not value.isascii() or not hmac.compare_digest(value, auth.csrf(token)):
        raise HTTPException(403)


def trusted_owner(request: Request, database: Database) -> UUID | None:
    token = session_token(request)
    active = runtime(request)
    if not token or not active:
        return None
    with database() as db:
        auth = AuthService(db, *active)
        identity = auth.identity(token)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            verify_csrf(request, auth, token)
        return identity.user_id


def ledger_service(owner: Annotated[UUID | None, Depends(trusted_owner)],
                   database: Database) -> Iterator[LedgerService | None]:
    if owner is None:
        yield None
        return
    with database() as db:
        yield LedgerService(db, owner)


Access = Annotated[LedgerService | None, Depends(ledger_service)]


def authorized(service: LedgerService | None) -> LedgerService:
    # Preserve Phase 3 body and path validation before rejecting an absent identity.
    if service is None:
        raise HTTPException(401)
    return service
