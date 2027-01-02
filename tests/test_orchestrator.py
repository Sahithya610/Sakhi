import pytest

from sakhi_genai.genai.confirmation import ConfirmationService
from sakhi_genai.genai.conversation import ConversationManager, ConversationState
from sakhi_genai.genai.orchestrator import SakhiOrchestrator
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent
from sakhi_genai.genai.backend_client import MockBackendClient
from sakhi_genai.genai.tool_registry import AuthenticatedFounder, ToolRegistry


class MockExtractor:
    def __init__(self, *events):
        self.events = list(events)
        self.calls = []

    def extract(self, message):
        self.calls.append(message)
        item = self.events.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def setup(*events, backend=None):
    manager = ConversationManager()
    confirmation = ConfirmationService(manager)
    backend = backend or MockBackendClient({"ok": True, "result": 7})
    founder = AuthenticatedFounder(founder_id="f", session_id="s", access_token="test-token")
    orchestrator = SakhiOrchestrator(MockExtractor(*events), manager, confirmation,
                                     ToolRegistry(backend, confirmation))
    return orchestrator, manager, backend, founder


def test_multiturn_unit_price_readback_does_not_execute_without_total():
    event = ExtractionResult(intent=Intent.SALE, item="pickle jars", quantity=10, unit_price=150)
    orchestrator, manager, backend, founder = setup(event)
    result = orchestrator.process_message(founder, "I sold 10 pickle jars")
    assert result.status == "clarification"
    assert "total sale amount" in result.message.lower()
    result = orchestrator.process_message(founder, "1500")
    assert result.status == "confirmation_required"
    assert "1500" in result.message
    result = orchestrator.process_message(founder, "yes")
    assert result.status == "completed"
    assert backend.calls[0][0] == "record_sale"


def test_read_only_cash_query_does_not_confirm():
    event = ExtractionResult(intent=Intent.CASH_QUERY)
    orchestrator, _, backend, founder = setup(event)
    result = orchestrator.process_message(founder, "How much cash do I have?")
    assert result.status == "completed"
    assert result.backend_result["result"] == 7
    assert backend.calls[0][0] == "get_cash_position"


def test_order_feasibility_is_backend_authoritative():
    event = ExtractionResult(intent=Intent.ORDER_FEASIBILITY, item="jars", target_quantity=30)
    orchestrator, _, backend, founder = setup(event)
    result = orchestrator.process_message(founder, "Can I take 30 jars?")
    assert result.status == "temporary_failure"
    assert not backend.calls


def test_rejection_and_ambiguous_confirmation_do_not_write():
    event = ExtractionResult(intent=Intent.EXPENSE, item="mangoes", amount=300)
    orchestrator, _, backend, founder = setup(event)
    assert orchestrator.process_message(founder, "spent 300 on mangoes").status == "confirmation_required"
    assert orchestrator.process_message(founder, "maybe").status == "clarification_required"
    assert not backend.calls
    assert orchestrator.process_message(founder, "no").status == "rejected"
    assert not backend.calls


def test_temporary_llm_failure_returns_safe_result():
    orchestrator, manager, _, founder = setup(RuntimeError("private prompt/body"))
    result = orchestrator.process_message(founder, "record sale")
    assert result.status == "temporary_failure"
    assert "private prompt" not in result.message
    assert manager.get("f", "s").state is ConversationState.FAILED


def test_backend_failure_never_reports_success_and_preserves_event():
    event = ExtractionResult(intent=Intent.SALE, item="jars", quantity=3, amount=90)
    orchestrator, manager, _, founder = setup(event, backend=MockBackendClient(fail=True))
    orchestrator.process_message(founder, "sold 3 jars for 90")
    result = orchestrator.process_message(founder, "yes")
    assert result.status == "temporary_failure"
    assert result.state is ConversationState.FAILED
    assert result.conversation.pending_event.item == "jars"


def test_wrong_session_cannot_access_another_pending_event():
    orchestrator, _, backend, founder = setup(
        ExtractionResult(intent=Intent.EXPENSE, item="mango", amount=10),
        ExtractionResult(intent=Intent.AMBIGUOUS, ambiguities=["unclear request"]))
    orchestrator.process_message(founder, "spent 10 on mango")
    other = AuthenticatedFounder(founder_id="f", session_id="s2", access_token="token")
    result = orchestrator.process_message(other, "yes")
    assert result.status == "clarification"
    assert not backend.calls


def test_cancellation_clears_pending_event_without_backend_write():
    event = ExtractionResult(intent=Intent.EXPENSE, item="mangoes", amount=300)
    orchestrator, manager, backend, founder = setup(event)
    orchestrator.process_message(founder, "spent 300 on mangoes")
    result = orchestrator.process_message(founder, "cancel this")
    assert result.status == "rejected"
    assert manager.get("f", "s").pending_event is None
    assert not backend.calls


def test_new_correction_or_reversal_intent_fails_safely():
    event = ExtractionResult(intent=Intent.CORRECTION, correction_target="amount",
                             correction_value="100")
    orchestrator, _, backend, founder = setup(event)
    result = orchestrator.process_message(founder, "correct my old sale to 100")
    assert result.status == "unsupported_operation"
    assert not backend.calls


def test_correction_of_pending_event_is_local_and_requires_new_confirmation():
    sale = ExtractionResult(intent=Intent.SALE, item="jars", quantity=3, amount=90)
    correction = ExtractionResult(intent=Intent.CORRECTION, correction_target="amount",
                                  correction_value="120")
    orchestrator, manager, backend, founder = setup(sale, correction)
    orchestrator.process_message(founder, "sold 3 jars for 90")
    orchestrator.process_message(founder, "actually correct amount")
    c = manager.get("f", "s")
    assert c.pending_event.amount == 120
    assert not c.explicitly_confirmed
    assert not backend.calls
