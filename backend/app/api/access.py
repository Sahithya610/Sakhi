"""Trusted server boundary. No client data establishes ownership."""
from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends

from app.api.common import unavailable
from app.database.session import get_db
from app.services.transactions import LedgerService


def trusted_owner() -> UUID | None:
    # Replace with a verified identity provider when authentication is available.
    return None


def ledger_service(owner: Annotated[UUID | None, Depends(trusted_owner)]) -> Iterator[LedgerService | None]:
    if owner is None:
        yield None
        return
    for db in get_db():
        yield LedgerService(db, owner)


Access = Annotated[LedgerService | None, Depends(ledger_service)]


def authorized(service: LedgerService | None) -> LedgerService:
    # Check after request validation so malformed requests still receive 422.
    if service is None:
        unavailable()
    return service
