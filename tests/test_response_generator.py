from sakhi_genai.genai.conversation import ConversationState
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent, Language
from sakhi_genai.genai.response_generator import ResponseGenerator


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
        backend_result={"feasibility_status": "conditional",
                        "conditions": ["produce 10 more jars"], "reason": "Current stock is short."})
    assert "conditional" in response
    assert "produce 10 more jars" in response
    assert "feasible" not in response.lower()


def test_insufficient_information_not_replaced_with_verdict():
    result = {"feasibility_status": "unknown"}
    response = ResponseGenerator().generate(status="completed", state=ConversationState.COMPLETED,
                                             event=ExtractionResult(intent=Intent.ORDER_FEASIBILITY),
                                             backend_result=result)
    assert "unknown" in response
    assert "known information" in response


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
    assert "\u0c2a\u0c42\u0c30\u0c4d\u0c24\u0c3f" in te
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


def test_documented_feasibility_status_and_readings_are_mapped():
    generator = ResponseGenerator()
    verdict = generator.generate(status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.ORDER_FEASIBILITY),
        backend_result={"feasibility_status": "conditional", "conditions": ["confirm capacity"]})
    assert "verdict: conditional" in verdict and "confirm capacity" in verdict
    summary = generator.generate(status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.CASH_QUERY),
        backend_result={"recorded_inventory": {"state": "confirmed", "value": "0.000"},
                        "available_cash": {"state": "unknown", "value": None},
                        "outstanding_receivables": {"state": "estimated", "value": "25.00"}})
    assert "recorded inventory: 0.000" in summary
    assert "Available cash: unknown" in summary
    assert "Estimated outstanding receivables: 25.00" in summary
    assert "Available cash: 0" not in summary


def test_unknown_reading_never_becomes_zero_and_invalid_verdict_is_not_invented():
    generator = ResponseGenerator()
    summary = generator.generate(status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.CASH_QUERY),
        backend_result={"available_cash": {"state": "unknown", "value": None}})
    assert "unknown" in summary and "0" not in summary
    response = generator.generate(status="completed", state=ConversationState.COMPLETED,
        event=ExtractionResult(intent=Intent.ORDER_FEASIBILITY), backend_result={"status": "feasible"})
    assert "did not return" in response


def test_generated_telugu_success_and_fallback_responses_are_utf8_text():
    generator = ResponseGenerator()
    event = ExtractionResult(intent=Intent.SALE, language=Language.TELUGU)
    outputs = [
        generator.generate(status="completed", state=ConversationState.COMPLETED,
                           event=event, backend_result={"recorded": True}),
        generator.generate(status="completed", state=ConversationState.COMPLETED,
                           event=event),
        generator.generate(status="temporary_failure", state=ConversationState.FAILED,
                           event=event),
        generator.generate(status="recovered", state=ConversationState.AWAITING_CONFIRMATION,
                           event=event),
        generator.generate(status="rejected", state=ConversationState.CANCELLED,
                           event=event),
    ]
    for text in outputs:
        assert text
        assert "\ufffd" not in text
        assert not any(marker in text for marker in ("à°", "à¤", "à®", "à²"))
        assert any(0x0C00 <= ord(char) <= 0x0C7F for char in text)
