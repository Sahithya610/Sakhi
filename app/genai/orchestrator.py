"""Channel-independent orchestration of Sakhi's extraction and tool pipeline."""

import re
from dataclasses import dataclass
from typing import Any

from app.genai.backend_client import BackendError
from app.genai.confirmation import ConfirmationService
from app.genai.conversation import Conversation, ConversationManager, ConversationState
from app.genai.entity_extractor import EntityExtractor
from app.genai.output_schemas import ExtractionResult, Intent
from app.genai.response_generator import ResponseGenerator
from app.genai.tool_registry import (AuthenticatedFounder, EventArguments,
                                     OrderFeasibilityArguments, QueryArguments, ToolRegistry)
from app.genai.validators import ValidationResult, validate_extraction


@dataclass(frozen=True)
class OrchestrationResult:
    status: str
    state: ConversationState
    message: str
    conversation: Conversation
    validation: ValidationResult | None = None
    backend_result: Any = None


class SakhiOrchestrator:
    def __init__(self, extractor: EntityExtractor, conversations: ConversationManager,
                 confirmation: ConfirmationService, tools: ToolRegistry,
                 response_generator: ResponseGenerator | None = None):
        self.extractor, self.conversations = extractor, conversations
        self.confirmation, self.tools = confirmation, tools
        self.response_generator = response_generator or ResponseGenerator()

    def process_message(self, founder: AuthenticatedFounder, text: str) -> OrchestrationResult:
        if not isinstance(text, str) or not text.strip() or len(text) > 10_000:
            raise ValueError("text must be non-empty and within the message size limit")
        c = self.conversations.get(founder.founder_id, founder.session_id)
        try:
            if c.state in {ConversationState.AWAITING_CLARIFICATION, ConversationState.AWAITING_CONFIRMATION} and text.strip().lower() in {
                "cancel", "stop", "no", "వద్దు", "కాదు"
            }:
                c = self.conversations.cancel(founder.founder_id, founder.session_id)
                return self._result("rejected", "Okay, I cancelled this pending event.", c)
            if c.state == ConversationState.AWAITING_CLARIFICATION:
                return self._answer_clarification(founder, text, c)
            if c.state == ConversationState.AWAITING_CONFIRMATION:
                return self._confirmation_turn(founder, text, c)
            if c.state in {ConversationState.EXECUTING, ConversationState.VALIDATING,
                           ConversationState.EXTRACTING}:
                return self._result("busy", "The current operation is still in progress.", c)
            if c.state == ConversationState.FAILED:
                c = self.conversations.resume(founder.founder_id, founder.session_id)
                return self._result("recovered", "Your pending event is ready to review again.", c)
            if c.state == ConversationState.CANCELLED:
                # A new user message starts a fresh turn after cancellation.
                pass
            self.conversations.begin_extraction(founder.founder_id, founder.session_id)
            event = self.extractor.extract(text)
            c = self.conversations.submit_extraction(founder.founder_id, founder.session_id, event)
            validation = validate_extraction(event)
            if c.state == ConversationState.AWAITING_CLARIFICATION:
                return self._result("clarification", c.clarification_question or "Please clarify.", c, validation)
            if event.intent in {Intent.CASH_QUERY, Intent.INVENTORY_QUERY, Intent.BUSINESS_PROGRESS_RECORD}:
                return self._read(founder, event, c, validation)
            if event.intent == Intent.ORDER_FEASIBILITY:
                return self._feasibility(founder, event, c, validation)
            return self._result("confirmation_required", self.confirmation.read_back(founder.founder_id, founder.session_id), c, validation)
        except Exception as exc:
            current = self.conversations.get(founder.founder_id, founder.session_id)
            if current.state in {ConversationState.EXTRACTING, ConversationState.VALIDATING,
                                 ConversationState.EXECUTING}:
                try:
                    current = self.conversations.fail(founder.founder_id, founder.session_id, recoverable=True)
                except ValueError:
                    pass
            # Avoid returning raw exceptions, prompt text or backend response data.
            return self._result("temporary_failure", "I couldn't complete that step. Your pending details are saved for review.", current)

    def _answer_clarification(self, founder, text, c):
        field = c.clarification_field
        if field in {"ambiguous_product", "ambiguous_date", "intent"}:
            new = self.extractor.extract(text)
            if field == "ambiguous_product" and new.item:
                updated = c.pending_event.model_copy(update={"item": new.item, "ambiguities": []})
            elif field == "ambiguous_date" and new.date_reference:
                updated = c.pending_event.model_copy(update={"date_reference": new.date_reference, "ambiguities": []})
            elif field == "intent":
                updated = new
            else:
                return self._result("clarification", c.clarification_question or "Please clarify.", c)
            c.pending_event = updated
            self.conversations._validate(c)
        else:
            value: object = text.strip()
            if field in {"quantity", "amount", "paid_amount", "remaining_amount", "target_quantity", "available_quantity"}:
                match = re.search(r"\d+(?:\.\d+)?", text.replace(",", ""))
                if not match:
                    return self._result("clarification", c.clarification_question or "Please provide a number.", c)
                value = float(match.group())
            c = self.conversations.merge_clarification(founder.founder_id, founder.session_id, field, value)
        if c.state == ConversationState.AWAITING_CLARIFICATION:
            return self._result("clarification", c.clarification_question or "Please clarify.", c,
                                validate_extraction(c.pending_event))
        event = c.pending_event
        if event.intent == Intent.ORDER_FEASIBILITY:
            return self._feasibility(founder, event, c, validate_extraction(event))
        return self._result("confirmation_required", self.confirmation.read_back(founder.founder_id, founder.session_id), c,
                            validate_extraction(event))

    def _confirmation_turn(self, founder, text, c):
        if any(word in text.lower() for word in ("correct", "change", "actually", "సరిచె", "మార్చు")):
            correction = self.extractor.extract(text)
            field = correction.correction_target
            if field in ExtractionResult.model_fields and field not in {"intent", "language"}:
                value = correction.correction_value
                if field in {"quantity", "amount", "paid_amount", "remaining_amount", "target_quantity", "available_quantity"}:
                    match = re.search(r"\d+(?:\.\d+)?", value or "")
                    if match:
                        value = float(match.group())
                updated = self.conversations.correct(founder.founder_id, founder.session_id, field, value)
                return self._result("confirmation_required", self.confirmation.read_back(founder.founder_id, founder.session_id), updated,
                                    validate_extraction(updated.pending_event))
            return self._result("clarification_required", "Which detail should I correct?", c)
        # Explicit no clears pending event. An affirmative is authorized by the
        # ConfirmationService and only then routed to the allowlisted registry.
        response = self.confirmation.respond(founder.founder_id, founder.session_id, text)
        if response.outcome != "confirmed":
            return self._result(response.outcome, response.message, response.conversation)
        return self._execute_pending(founder, response.conversation)

    def _execute_pending(self, founder, c):
        event = c.pending_event
        operation = {
            Intent.SALE: "record_sale", Intent.EXPENSE: "record_expense",
            Intent.PRODUCTION: "record_production", Intent.STOCK: "record_stock_event",
            Intent.UDHAAR: "record_udhaar", Intent.PARTIAL_PAYMENT: "record_partial_payment",
            Intent.CUSTOMER_ADVANCE: "record_customer_advance", Intent.SUPPLIER_CREDIT: "record_supplier_credit",
            Intent.RETURN: "record_return", Intent.CORRECTION: "record_stock_event",
            Intent.CANCELLATION: "record_stock_event",
        }.get(event.intent)
        if not operation:
            return self._result("clarification_required", "This event has no approved write operation.", c)
        result = self.tools.invoke(operation, EventArguments(event=event), founder, confirmed=True)
        c = self.conversations.get(founder.founder_id, founder.session_id)
        c = self.conversations.complete(founder.founder_id, founder.session_id)
        return self._result("completed", "The backend confirmed that the event was recorded.", c,
                            backend_result=result)

    def _read(self, founder, event, c, validation):
        operation = {Intent.CASH_QUERY: "get_cash_position", Intent.INVENTORY_QUERY: "get_inventory",
                     Intent.BUSINESS_PROGRESS_RECORD: "get_business_progress_record"}[event.intent]
        result = self.tools.invoke(operation, QueryArguments(item=event.item, date_reference=event.date_reference), founder)
        c.state = ConversationState.COMPLETED
        return self._result("completed", "The backend returned the requested information.", c, validation, result)

    def _feasibility(self, founder, event, c, validation):
        result = self.tools.invoke("check_order_feasibility", OrderFeasibilityArguments(event=event), founder)
        c.state = ConversationState.COMPLETED
        return self._result("completed", "The backend returned the order feasibility result.", c, validation, result)

    def _result(self, status, message, conversation, validation=None, backend_result=None):
        generated = self.response_generator.generate(
            status=status, state=conversation.state, event=conversation.pending_event,
            backend_result=backend_result, fallback_message=message, validation=validation)
        return OrchestrationResult(status, conversation.state, generated, conversation, validation, backend_result)
