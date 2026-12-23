from app.genai.conversation import ConversationState
from app.genai.output_schemas import ExtractionResult, Intent, Language
from app.genai.response_generator import ResponseGenerator


def test_financial_summary_uses_backend_numbers_only():
    generator = ResponseGenerator()
    response = generator.generate(status="completed", state=ConversationState.COMPLETED,
                                  event=ExtractionResult(intent=Intent.CASH_QUERY),
                                  backend_result={"cash_balance": 1250, "as_of": "today", "profit": 99999})
    assert "1250" in response
    assert "99999" not in response


def test_feasibility_verdict_is_preserved_and_conditional():
    response = ResponseGenerator().generate(
        status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.ORDER_FEASIBILITY),
        backend_result={"verdict": "CONDITIONAL", "conditional": True,
                        "condition": "produce 10 more jars", "reason": "Current stock is short."})
    assert "CONDITIONAL" in response
    assert "produce 10 more jars" in response
    assert "Current stock is short." in response
    assert "feasible" not in response.lower()


def test_insufficient_information_not_replaced_with_verdict():
    result = {"verdict": "INSUFFICIENT_INFORMATION", "insufficient_information": True}
    response = ResponseGenerator().generate(status="completed", state=ConversationState.COMPLETED,
                                             event=ExtractionResult(intent=Intent.ORDER_FEASIBILITY),
                                             backend_result=result)
    assert "INSUFFICIENT_INFORMATION" in response
    assert "not enough information" in response


def test_confirmation_readback_is_kept_deterministic():
    text = "You sold 10 jars for 1500 rupees. Shall I record this?"
    result = ResponseGenerator().generate(status="confirmation_required",
        state=ConversationState.AWAITING_CONFIRMATION,
        event=ExtractionResult(intent=Intent.SALE), fallback_message=text)
    assert result == text


def test_transaction_ack_requires_backend_confirmed_completed_status():
    generator = ResponseGenerator()
    assert "Recorded" in generator.generate(status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.SALE), backend_result={"recorded": True})
    failure = generator.generate(status="temporary_failure", state=ConversationState.FAILED,
        event=ExtractionResult(intent=Intent.SALE), backend_result={"recorded": True})
    assert "couldn't complete" in failure
    assert "Recorded" not in failure


def test_language_selection_and_progress_evidence_language():
    generator = ResponseGenerator()
    te = generator.generate(status="temporary_failure", state=ConversationState.FAILED,
                            event=ExtractionResult(intent=Intent.SALE, language=Language.TELUGU))
    assert "పూర్తికాలేదు" in te
    self_reported = generator.generate(status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.BUSINESS_PROGRESS_RECORD),
        backend_result={"entries": [{"date": "today"}], "shg_reviewed": False})
    reviewed = generator.generate(status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.BUSINESS_PROGRESS_RECORD),
        backend_result={"entries": [], "shg_reviewed": True})
    assert "founder-reported information" in self_reported
    assert "SHG-reviewed evidence" in reviewed
    assert "does not guarantee" in reviewed


def test_backend_failure_and_missing_verdict_are_conservative():
    generator = ResponseGenerator()
    assert "did not return" in generator.generate(status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.ORDER_FEASIBILITY), backend_result={"ok": True})
    assert "pending details" in generator.generate(status="temporary_failure", state=ConversationState.FAILED)
