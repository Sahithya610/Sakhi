"""Backend adapter requiring explicitly configured, provisional contract mappings."""

from dataclasses import dataclass
from typing import Any, Mapping, Protocol
from urllib.parse import urljoin, urlparse

import httpx
from pydantic import BaseModel

from sakhi_genai.genai.tool_registry import AuthenticatedFounder


class BackendError(RuntimeError):
    pass


@dataclass(frozen=True)
class EndpointContract:
    method: str
    path: str
    idempotent_writes: bool = False


class BackendOperations(Protocol):
    def call(self, operation: str, access: AuthenticatedFounder,
             arguments: BaseModel, idempotency_key: str | None = None) -> Any: ...


class HttpxBackendClient:
    """Trusted backend adapter; ownership must derive from verified bearer auth.

    founder_id only scopes local GenAI state and is never sent as an ownership claim.
    Endpoint mappings remain provisional and caller supplied. See the Phase 12B
    contract decision list before configuring routes against origin/backend.
    """

    def __init__(self, base_url: str, contracts: Mapping[str, EndpointContract],
                 client: httpx.Client | None = None, timeout_seconds: float = 10):
        parsed = urlparse(base_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("Backend base URL must use HTTPS")
        self.base_url = base_url.rstrip("/") + "/"
        self.contracts = dict(contracts)
        for contract in self.contracts.values():
            if contract.method.upper() not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                raise ValueError("Unsupported backend HTTP method")
            path = urlparse(contract.path)
            if path.scheme or path.netloc or contract.path.startswith("/") or ".." in path.path.split("/"):
                raise ValueError("Contract path must be relative and remain under the configured backend")
        self.client = client or httpx.Client(timeout=timeout_seconds)

    def call(self, operation: str, access: AuthenticatedFounder,
             arguments: BaseModel, idempotency_key: str | None = None) -> Any:
        contract = self.contracts.get(operation)
        if contract is None:
            raise BackendError("No agreed endpoint contract is configured for this operation")
        method = contract.method.upper()
        if method != "GET" and contract.idempotent_writes and not idempotency_key:
            raise BackendError("Idempotent write contract requires an idempotency key")
        # Ownership must come from backend token verification. Never let this
        # client select the owner's account with a founder-id header.
        headers = {"Authorization": f"Bearer {access.access_token}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        url = urljoin(self.base_url, contract.path)
        try:
            response = self.client.request(method, url, headers=headers,
                                           json=arguments.model_dump(mode="json"))
        except httpx.TimeoutException as exc:
            raise BackendError("Backend request timed out") from exc
        except httpx.HTTPError as exc:
            raise BackendError("Backend communication failed") from exc
        if not response.is_success:
            raise BackendError(f"Backend returned HTTP {response.status_code}")
        if not response.content:
            raise BackendError("Backend returned no confirmation body")
        try:
            return response.json()
        except ValueError as exc:
            raise BackendError("Backend returned malformed response data") from exc


class MockBackendClient:
    """Clearly labelled test double. It does not model real API routes or calculations."""

    def __init__(self, response: Any = None, fail: bool = False):
        self.response, self.fail, self.calls = response or {"ok": True}, fail, []

    def call(self, operation, access, arguments, idempotency_key=None):
        self.calls.append((operation, access.founder_id, arguments, idempotency_key))
        if self.fail:
            raise BackendError("Mock backend failure")
        return self.response
