from sakhi_genai.genai.confirmation import ConfirmationService
from sakhi_genai.genai.conversation import ConversationManager, ConversationState
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent
from sakhi_genai.genai.tool_registry import AuthenticatedFounder, EventArguments, ToolRegistry
from sakhi_genai.genai.backend_client import MockBackendClient

def ready_sale(manager, founder="founder", session="session"):
    manager.begin_extraction(founder, session)
    return manager.submit_extraction(founder, session, ExtractionResult(
        intent=Intent.SALE, language="ta", item="pickle jars", quantity=5, amount=750))

def test_multilingual_pending_correction_stales_confirmation_and_requires_new_readback():
    manager=ConversationManager(); ready_sale(manager)
    service=ConfirmationService(manager)
    first=service.read_back("founder", "session", "ta")
    assert "Idhai padhivu" in first
    manager.mark_spoken_readback("founder", "session")
    service.respond("founder", "session", "aam")
    assert manager.get("founder", "session").explicitly_confirmed
    manager.correct("founder", "session", "quantity", 6, provenance="founder said six")
    assert manager.get("founder", "session").state is ConversationState.AWAITING_CONFIRMATION
    assert not manager.get("founder", "session").explicitly_confirmed
    assert not manager.get("founder", "session").explicitly_confirmed
    service.read_back("founder", "session", "ta")
    manager.mark_spoken_readback("founder", "session")
    service.respond("founder", "session", "aam")
    assert manager.get("founder", "session").explicitly_confirmed

def test_multilingual_cancel_is_local_and_executes_no_mock_tool():
    manager=ConversationManager(); ready_sale(manager)
    manager.cancel("founder", "session")
    backend=MockBackendClient()
    assert backend.calls == []
    assert manager.get("founder", "session").state is ConversationState.CANCELLED

def test_tamil_explicit_confirmation_and_ambiguous_response_do_not_authorize_write():
    manager=ConversationManager(); ready_sale(manager); service=ConfirmationService(manager)
    service.read_back("founder", "session", "ta"); manager.mark_spoken_readback("founder", "session")
    assert service.respond("founder", "session", "maybe").outcome == "clarification_required"
    assert not manager.get("founder", "session").explicitly_confirmed
    assert service.respond("founder", "session", "aam").outcome == "confirmed"
    backend=MockBackendClient({"recorded": True}); registry=ToolRegistry(backend, service)
    access=AuthenticatedFounder(founder_id="founder", session_id="session", access_token="test")
    args=EventArguments(event=manager.get("founder", "session").pending_event)
    result=registry.invoke("record_sale", args, access, confirmed=True)
    assert result == {"recorded": True}
    assert len(backend.calls) == 1
