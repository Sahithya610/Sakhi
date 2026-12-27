import pytest

from sakhi_genai.genai.backend_client import BackendError, EndpointContract, HttpxBackendClient, MockBackendClient
from sakhi_genai.genai.confirmation import ConfirmationService
from sakhi_genai.genai.conversation import ConversationManager
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent
from sakhi_genai.genai.tool_registry import (Access, AuthenticatedFounder, EventArguments,
                                     QueryArguments, ToolRegistry)


def context(manager, founder="f", session="s"):
    manager.begin_extraction(founder, session)
    manager.submit_extraction(founder, session, ExtractionResult(
        intent=Intent.SALE, item="jars", quantity=10, amount=1500))
    service = ConfirmationService(manager)
    return service, AuthenticatedFounder(founder_id=founder, session_id=session, access_token="secret")


def test_successful_write_needs_confirmation_and_uses_idempotency_key():
    manager = ConversationManager()
    service, founder = context(manager)
    backend = MockBackendClient({"recorded": True})
    registry = ToolRegistry(backend, service)
    args = EventArguments(event=manager.get("f", "s").pending_event)
    with pytest.raises(PermissionError):
        registry.invoke("record_sale", args, founder)
    service.respond("f", "s", "yes")
    result = registry.invoke("record_sale", args, founder, confirmed=True)
    assert result == {"recorded": True}
    assert backend.calls[0][0] == "record_sale"
    assert backend.calls[0][3]


def test_read_only_tool_does_not_require_confirmation():
    backend = MockBackendClient({"cash": 42})
    registry = ToolRegistry(backend)
    result = registry.invoke("get_cash_position", QueryArguments(),
                             AuthenticatedFounder(founder_id="f", session_id="s", access_token="token"))
    assert result["cash"] == 42
    assert registry.access("get_cash_position") is Access.READ


def test_invalid_arguments_and_unallowlisted_tools_rejected():
    registry = ToolRegistry(MockBackendClient())
    founder = AuthenticatedFounder(founder_id="f", session_id="s", access_token="token")
    with pytest.raises(ValueError, match="not allowlisted"):
        registry.invoke("run_sql", QueryArguments(), founder)
    with pytest.raises(ValueError, match="requires"):
        registry.invoke("record_sale", QueryArguments(), founder)


def test_wrong_intent_unauthorized_session_and_duplicate_are_rejected():
    manager = ConversationManager()
    service, founder = context(manager)
    service.respond("f", "s", "yes")
    registry = ToolRegistry(MockBackendClient(), service)
    args = EventArguments(event=manager.get("f", "s").pending_event)
    wrong = AuthenticatedFounder(founder_id="other", session_id="s", access_token="token")
    with pytest.raises(PermissionError):
        registry.invoke("record_sale", args, wrong, confirmed=True)
    with pytest.raises(ValueError):
        registry.invoke("record_expense", args, founder, confirmed=True)
    registry.invoke("record_sale", args, founder, confirmed=True)
    with pytest.raises(PermissionError):
        registry.invoke("record_sale", args, founder, confirmed=True)


def test_backend_failure_propagates_without_claiming_success():
    manager = ConversationManager()
    service, founder = context(manager)
    service.respond("f", "s", "yes")
    registry = ToolRegistry(MockBackendClient(fail=True), service)
    args = EventArguments(event=manager.get("f", "s").pending_event)
    with pytest.raises(BackendError, match="Mock backend failure"):
        registry.invoke("record_sale", args, founder, confirmed=True)


def test_sale_unit_price_without_backend_total_is_not_executed():
    manager = ConversationManager()
    manager.begin_extraction("f", "s")
    manager.submit_extraction("f", "s", ExtractionResult(
        intent=Intent.SALE, item="jars", quantity=10, unit_price=150))
    service = ConfirmationService(manager)
    backend = MockBackendClient()
    registry = ToolRegistry(backend, service)
    founder = AuthenticatedFounder(founder_id="f", session_id="s", access_token="token")
    args = EventArguments(event=manager.get("f", "s").pending_event)
    with pytest.raises(ValueError, match="explicit total"):
        registry.invoke("record_sale", args, founder, confirmed=True)
    assert not backend.calls


def test_order_check_is_classified_as_mutating_and_blocked_by_default():
    from sakhi_genai.genai.tool_registry import Access, OrderFeasibilityArguments
    backend = MockBackendClient()
    registry = ToolRegistry(backend)
    founder = AuthenticatedFounder(founder_id="f", session_id="s", access_token="token")
    assert registry.access("check_order_feasibility") is Access.MUTATING_READ
    with pytest.raises(PermissionError, match="creates a pending order"):
        registry.invoke("check_order_feasibility", OrderFeasibilityArguments(
            event=ExtractionResult(intent=Intent.ORDER_FEASIBILITY, item="jars", target_quantity=2)), founder)
    assert not backend.calls


def test_http_backend_does_not_send_founder_id_as_ownership_header():
    import httpx
    def handler(request):
        assert request.headers.get("Authorization") == "Bearer token"
        assert "X-Founder-Id" not in request.headers
        return httpx.Response(200, json={"ok": True})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    backend = HttpxBackendClient("https://backend.example", {
        "get_cash_position": EndpointContract("GET", "api/v1/summary")
    }, client=client)
    founder = AuthenticatedFounder(founder_id="local-key", session_id="s", access_token="token")
    assert backend.call("get_cash_position", founder, QueryArguments()) == {"ok": True}


def test_real_backend_adapter_refuses_unconfigured_operation():
    from sakhi_genai.genai.backend_client import BackendError
    import httpx
    backend = HttpxBackendClient("https://backend.example", {},
                                 client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))))
    founder = AuthenticatedFounder(founder_id="f", session_id="s", access_token="token")
    with pytest.raises(BackendError, match="No agreed endpoint"):
        backend.call("record_sale", founder, EventArguments(event=ExtractionResult(intent=Intent.SALE)))


def test_correction_or_reversal_intent_cannot_be_sent_as_stock_write():
    manager = ConversationManager()
    manager.begin_extraction("f", "s")
    event = ExtractionResult(intent=Intent.CORRECTION, correction_target="amount", correction_value="100")
    manager.submit_extraction("f", "s", event)
    service = ConfirmationService(manager)
    service.respond("f", "s", "yes")
    backend = MockBackendClient()
    registry = ToolRegistry(backend, service)
    founder = AuthenticatedFounder(founder_id="f", session_id="s", access_token="token")
    with pytest.raises(ValueError, match="not valid for a write"):
        registry.invoke("record_stock_event", EventArguments(event=event), founder, confirmed=True)
    assert not backend.calls
