"""Grounded, deterministic founder-facing responses.

Critical amounts, verdicts and success claims are rendered from validated data
without asking an LLM to restate them.
"""

from typing import Any

from app.genai.conversation import ConversationState
from app.genai.output_schemas import ExtractionResult, Intent, Language


class ResponseGenerator:
    def generate(self, *, status: str, state: ConversationState,
                 event: ExtractionResult | None = None, backend_result: Any = None,
                 fallback_message: str = "", validation=None) -> str:
        language = event.language if event else Language.ENGLISH
        if status == "temporary_failure":
            return "I couldn't complete that step. Your pending details are saved for review." if language != Language.TELUGU else "ఆ పని పూర్తికాలేదు. మీ పెండింగ్ వివరాలు సమీక్ష కోసం అలాగే ఉన్నాయి."
        if status == "clarification":
            return fallback_message
        if status == "clarification_required":
            return fallback_message
        if status == "confirmation_required":
            # This is already the deterministic confirmation read-back.
            return fallback_message
        if status == "rejected":
            return "Okay, I cancelled this pending event." if language != Language.TELUGU else "సరే, ఈ పెండింగ్ నమోదును రద్దు చేశాను."
        if status == "completed" and backend_result is not None:
            if event and event.intent == Intent.ORDER_FEASIBILITY:
                return self._feasibility(backend_result, language)
            if event and event.intent in {Intent.CASH_QUERY, Intent.INVENTORY_QUERY}:
                return self._summary(backend_result, language)
            if event and event.intent == Intent.BUSINESS_PROGRESS_RECORD:
                return self._progress(backend_result, language)
            if state == ConversationState.COMPLETED:
                return "Recorded. The backend confirmed the event." if language != Language.TELUGU else "నమోదైంది. బ్యాకెండ్ నిర్ధారించింది."
        if status == "completed":
            return "The backend completed the request." if language != Language.TELUGU else "బ్యాకెండ్ అభ్యర్థనను పూర్తి చేసింది."
        if status == "recovered":
            return "Your pending event is ready to review again." if language != Language.TELUGU else "మీ పెండింగ్ నమోదు మళ్లీ సమీక్షకు సిద్ధంగా ఉంది."
        return fallback_message

    @staticmethod
    def _summary(payload: Any, language: Language) -> str:
        if not isinstance(payload, dict):
            return "The backend returned information, but not in a displayable format."
        # Only render known numeric fields directly supplied by the backend.
        labels = {"cash_balance": "Cash balance", "cash": "Cash", "inventory_quantity": "Inventory",
                  "quantity": "Quantity", "unit": "Unit", "as_of": "As of"}
        parts = [f"{labels[key]}: {value}" for key, value in payload.items() if key in labels and value is not None]
        if not parts:
            return "The backend did not provide a summary value."
        return ". ".join(parts) + "." if language != Language.TELUGU else "బ్యాకెండ్ వివరాలు: " + ", ".join(parts) + "."

    @staticmethod
    def _feasibility(payload: Any, language: Language) -> str:
        if not isinstance(payload, dict) or "verdict" not in payload:
            return "The backend did not return an order feasibility verdict."
        verdict = payload["verdict"]
        detail = payload.get("reason")
        # Verdict is quoted verbatim; explanation cannot reverse it.
        response = f"Backend feasibility verdict: {verdict}."
        if detail:
            response += f" {detail}"
        if payload.get("conditional") is True:
            condition = payload.get("condition")
            response += f" This is conditional{f' on {condition}' if condition else ''}."
        elif payload.get("insufficient_information") is True:
            response += " The backend says there is not enough information to decide."
        return response

    @staticmethod
    def _progress(payload: Any, language: Language) -> str:
        if not isinstance(payload, dict):
            return "The backend did not provide a business progress record."
        entries = payload.get("entries", [])
        reviewed = payload.get("shg_reviewed", False)
        count = len(entries) if isinstance(entries, list) else payload.get("entry_count")
        source = "SHG-reviewed evidence" if reviewed else "founder-reported information"
        return f"This progress record contains {count if count is not None else 'the available'} entries. It is based on {source}. SHG review does not guarantee creditworthiness or loan approval."
