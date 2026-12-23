import pytest

from app.genai.backend_client import BackendError, MockBackendClient
from app.genai.confirmation import ConfirmationService
from app.genai.conversation import ConversationManager
from app.genai.output_schemas import ExtractionResult, Intent
from app.genai.tool_registry import (Access, AuthenticatedFounder, EventArguments,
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
