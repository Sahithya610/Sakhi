"""Channel-independent orchestration of Sakhi's extraction and tool pipeline."""

import re
from dataclasses import dataclass
from typing import Any

from sakhi_genai.genai.backend_client import BackendError
from sakhi_genai.genai.confirmation import ConfirmationService, REVIEW_TEXT
from sakhi_genai.genai.clarification import BASE
from sakhi_genai.genai.language_registry import regional_number
from sakhi_genai.genai.conversation import Conversation, ConversationManager, ConversationState
from sakhi_genai.genai.entity_extractor import EntityExtractor
from sakhi_genai.genai.language_registry import LANGUAGES, canonical_language, normalize_response
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent
from sakhi_genai.genai.response_generator import ResponseGenerator
from sakhi_genai.genai.tool_registry import (AuthenticatedFounder, EventArguments,
                                     OrderFeasibilityArguments, QueryArguments, ToolRegistry)
from sakhi_genai.genai.validators import ValidationResult, validate_extraction

_REGIONAL_NUMBERS = {
    "te": {"ఒకటి": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "ఆరు": 6, "ఏడు": 7, "ఎనిమిది": 8, "తొమ్మిది": 9, "పది": 10},
    "ta": {"ஒன்று": 1, "ஒரு": 1, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5, "ஆறு": 6, "ஏழு": 7, "எட்டு": 8, "ஒன்பது": 9, "பத்து": 10},
}


def parse_regional_number(text: str, language: str | None) -> float | None:
    """Parse only a small unambiguous set; otherwise ask again."""
    key = canonical_language(language)
    if key in {"hi", "kn"}:
        phrase = normalize_response(text).removeprefix("₹").strip()
        phrase = re.sub(r"\s+(?:रुपये|रुपए|ರೂಪಾಯಿ|rupees|rupaye|jars|जार|ಜಾರ್)$", "", phrase)
        if re.fullmatch(r"\d+(?:\.\d+)?", phrase):
            return float(phrase)
        return regional_number(phrase, key)
    match = re.search(r"\d+(?:\.\d+)?", text.replace(",", ""))
    if match:
        return float(match.group())
    key = canonical_language(language)
    words = _REGIONAL_NUMBERS.get(key or "", {})
    for token in text.split():
        normalized = normalize_response(token).strip(".,:;!?।")
        if normalized in words:
            return float(words[normalized])
    return None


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

    def process_message(self, founder: AuthenticatedFounder, text: str, *, preferred_language: str | None = None) -> OrchestrationResult:
        if not isinstance(text, str) or not text.strip() or len(text) > 10_000:
            raise ValueError("text must be non-empty and within the message size limit")
        c = self.conversations.get(founder.founder_id, founder.session_id)
        if preferred_language is not None:
            selected = canonical_language(preferred_language)
            if selected is None:
                return self._result("language_unavailable", "That language is not available yet. Please choose one of the supported languages.", c)
            if selected != "code_mixed" or not c.preferred_language:
                c.preferred_language = selected
        try:
            cancel_words = {normalize_response(word) for spec in LANGUAGES.values() for word in spec.cancel + spec.negative}
            normalized_text = normalize_response(text)
            if c.state in {ConversationState.AWAITING_CLARIFICATION, ConversationState.AWAITING_CONFIRMATION} and any(normalized_text == word or normalized_text.startswith(word + " ") for word in cancel_words):
                c = self.conversations.cancel(founder.founder_id, founder.session_id)
                words = REVIEW_TEXT.get(c.preferred_language, {})
                return self._result("rejected", words.get("cancel", "Okay, I cancelled this pending event."), c)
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
            event = self._extract(text, c.preferred_language)
            c = self.conversations.submit_extraction(founder.founder_id, founder.session_id, event)
            validation = validate_extraction(event)
            if event.intent in {Intent.CORRECTION, Intent.CANCELLATION}:
                return self._result("unsupported_operation",
                                    "This request needs an existing pending event or an agreed backend correction/reversal flow.",
                                    c, validation)
            if c.state == ConversationState.AWAITING_CLARIFICATION:
                return self._result("clarification", c.clarification_question or "Please clarify.", c, validation)
            if event.intent in {Intent.CASH_QUERY, Intent.INVENTORY_QUERY, Intent.BUSINESS_PROGRESS_RECORD}:
                return self._read(founder, event, c, validation)
            if event.intent == Intent.ORDER_FEASIBILITY:
                return self._feasibility(founder, event, c, validation)
            return self._result("confirmation_required", self.confirmation.read_back(founder.founder_id, founder.session_id, c.preferred_language), c, validation)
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

    def _extract(self, text, preferred_language=None):
        return (self.extractor.extract(text, preferred_language=preferred_language)
                if preferred_language and preferred_language != "unknown"
                else self.extractor.extract(text))

    def _answer_clarification(self, founder, text, c):
        field = c.clarification_field
        if field in {"ambiguous_product", "ambiguous_date", "intent"}:
            new = self._extract(text, c.preferred_language)
            if field == "ambiguous_product" and new.item:
                provenance = dict(c.pending_event.field_provenance)
                provenance["item"] = new.field_provenance.get("item", text)
                updated = c.pending_event.model_copy(update={"item": new.item, "ambiguities": [],
                    "original_utterance": c.pending_event.original_utterance, "field_provenance": provenance})
            elif field == "ambiguous_date" and new.date_reference:
                provenance = dict(c.pending_event.field_provenance)
                provenance["date_reference"] = new.field_provenance.get("date_reference", text)
                updated = c.pending_event.model_copy(update={"date_reference": new.date_reference, "ambiguities": [],
                    "original_utterance": c.pending_event.original_utterance, "field_provenance": provenance})
            elif field == "intent":
                data = new.model_dump()
                data["original_utterance"] = c.pending_event.original_utterance
                data["field_provenance"] = {**c.pending_event.field_provenance,
                    **new.field_provenance, "intent": new.field_provenance.get("intent", text)}
                updated = ExtractionResult.model_validate(data)
            else:
                return self._result("clarification", c.clarification_question or "Please clarify.", c)
            c.pending_event = updated
            self.conversations._validate(c)
        else:
            value: object = text.strip()
            if field == "price_basis":
                basis_text = text.lower()
                if any(term in basis_text for term in ("each", "per", "item", "ఒక్కో", "प्रति", "हर एक", "ಪ್ರತಿ")):
                    target_field = "unit_price"
                elif any(term in basis_text for term in ("total", "whole", "altogether", "మొత్తం", "कुल", "ಒಟ್ಟು")):
                    target_field = "total_amount"
                else:
                    return self._result("clarification", c.clarification_question or "Please clarify.", c)
                data = c.pending_event.model_dump()
                data[target_field] = c.pending_event.stated_price
                data["stated_price"] = None
                data["price_basis"] = "unit" if target_field == "unit_price" else "total"
                data["ambiguities"] = []
                data["field_provenance"] = {**data.get("field_provenance", {}),
                    target_field: text.strip(), "price_basis": text.strip()}
                c.pending_event = ExtractionResult.model_validate(data)
                self.conversations._validate(c)
                return self._after_validation(founder, c)
            if field in {"quantity", "amount", "total_amount", "unit_price", "paid_amount", "remaining_amount", "target_quantity", "available_quantity"}:
                value = parse_regional_number(text, c.preferred_language or c.pending_event.language.value)
                if value is None:
                    return self._result("clarification", c.clarification_question or "Please provide a number.", c)
            c = self.conversations.merge_clarification(founder.founder_id, founder.session_id, field, value, provenance=text)
        return self._after_validation(founder, c)

    def _after_validation(self, founder, c):
        if c.state == ConversationState.AWAITING_CLARIFICATION:
            return self._result("clarification", c.clarification_question or "Please clarify.", c,
                                validate_extraction(c.pending_event))
        event = c.pending_event
        if event.intent == Intent.ORDER_FEASIBILITY:
            return self._feasibility(founder, event, c, validate_extraction(event))
        return self._result("confirmation_required", self.confirmation.read_back(founder.founder_id, founder.session_id, c.preferred_language), c,
                            validate_extraction(event))

    def _confirmation_turn(self, founder, text, c):
        correction_words = {normalize_response(word) for spec in LANGUAGES.values() for word in spec.correction}
        normalized = normalize_response(text)
        if any(normalized == word or normalized.startswith(word + " ") or normalized.startswith(word + ",") for word in correction_words):
            correction = self._extract(text, c.preferred_language or (c.pending_event.language.value if c.pending_event else None))
            field = correction.correction_target
            if field in ExtractionResult.model_fields and field not in {"intent", "language"}:
                value = correction.correction_value
                if field in {"quantity", "amount", "unit_price", "total_amount", "stated_price",
                             "paid_amount", "remaining_amount", "target_quantity", "available_quantity"}:
                    parsed = parse_regional_number(value or "", c.preferred_language or (c.pending_event.language.value if c.pending_event else None))
                    if parsed is None:
                        return self._result("clarification_required", "Please provide the corrected number clearly.", c)
                    value = parsed
                updated = self.conversations.correct(founder.founder_id, founder.session_id, field, value, provenance=text)
                return self._result("confirmation_required", self.confirmation.read_back(founder.founder_id, founder.session_id, c.preferred_language), updated,
                                    validate_extraction(updated.pending_event))
            return self._result("clarification_required", BASE.get(c.preferred_language, BASE["en"])["correction_target"], c)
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
            Intent.RETURN: "record_return",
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
            backend_result=backend_result, fallback_message=message, validation=validation,
            preferred_language=conversation.preferred_language)
        return OrchestrationResult(status, conversation.state, generated, conversation, validation, backend_result)
