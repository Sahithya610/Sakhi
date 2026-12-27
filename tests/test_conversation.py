import pytest

from sakhi_genai.genai.conversation import ConversationManager, ConversationState
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent


def start_sale(manager, founder="founder-a", session="session-a"):
    manager.begin_extraction(founder, session)
    return manager.submit_extraction(founder, session, ExtractionResult(
        intent=Intent.SALE, item="pickle jars", quantity=10))


def test_multiturn_clarification_confirmation_and_execution_gate():
    manager = ConversationManager()
    c = start_sale(manager)
    assert c.state is ConversationState.AWAITING_CLARIFICATION
    assert c.clarification_field == "total_amount"
    c = manager.merge_clarification("founder-a", "session-a", "total_amount", 150)
    assert c.state is ConversationState.AWAITING_CONFIRMATION
    with pytest.raises(ValueError, match="confirmation"):
        manager.begin_execution("founder-a", "session-a")
    manager.confirm("founder-a", "session-a")
    assert manager.begin_execution("founder-a", "session-a").state is ConversationState.EXECUTING
    assert manager.complete("founder-a", "session-a").state is ConversationState.COMPLETED


def test_correction_invalidates_confirmation():
    manager = ConversationManager()
    c = start_sale(manager)
    manager.merge_clarification("founder-a", "session-a", "total_amount", 150)
    manager.confirm("founder-a", "session-a")
    c = manager.correct("founder-a", "session-a", "quantity", 12)
    assert c.state is ConversationState.AWAITING_CONFIRMATION
    assert not c.explicitly_confirmed
    with pytest.raises(ValueError, match="confirmation"):
        manager.begin_execution("founder-a", "session-a")


def test_cancel_clears_pending_operation():
    manager = ConversationManager()
    start_sale(manager)
    c = manager.cancel("founder-a", "session-a")
    assert c.state is ConversationState.CANCELLED
    assert c.pending_event is None
    with pytest.raises(ValueError):
        manager.cancel("founder-a", "session-a")


def test_invalid_transitions_and_answer_fields_rejected():
    manager = ConversationManager()
    with pytest.raises(ValueError):
        manager.confirm("founder-a", "session-a")
    start_sale(manager)
    with pytest.raises(ValueError, match="does not match"):
        manager.merge_clarification("founder-a", "session-a", "quantity", 20)


def test_isolates_founder_and_session():
    manager = ConversationManager()
    a = start_sale(manager, "founder-a", "same-session")
    b = manager.get("founder-b", "same-session")
    d = manager.get("founder-a", "other-session")
    assert a.state is ConversationState.AWAITING_CLARIFICATION
    assert b.state is d.state is ConversationState.IDLE
    with pytest.raises(ValueError, match="founder_id"):
        manager.get("", "session")


def test_recoverable_failure_preserves_pending_but_confirmation_is_cleared():
    manager = ConversationManager()
    start_sale(manager)
    manager.merge_clarification("founder-a", "session-a", "total_amount", 150)
    manager.confirm("founder-a", "session-a")
    manager.begin_execution("founder-a", "session-a")
    failed = manager.fail("founder-a", "session-a")
    assert failed.state is ConversationState.FAILED
    assert failed.pending_event.total_amount == 150
    assert not failed.explicitly_confirmed
    resumed = manager.resume("founder-a", "session-a")
    assert resumed.state is ConversationState.AWAITING_CONFIRMATION


def test_unrelated_message_keeps_pending_state():
    manager = ConversationManager()
    start_sale(manager)
    before = manager.get("founder-a", "session-a").pending_event
    after = manager.handle_unrelated("founder-a", "session-a")
    assert after.state is ConversationState.AWAITING_CLARIFICATION
    assert after.pending_event == before
