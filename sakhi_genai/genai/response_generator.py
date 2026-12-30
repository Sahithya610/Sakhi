"""Grounded, deterministic founder-facing responses.

Critical amounts, verdicts and success claims are rendered from validated data
without asking an LLM to restate them.
"""

from typing import Any

from sakhi_genai.genai.conversation import ConversationState
from sakhi_genai.genai.confirmation import REVIEW_TEXT
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent, Language
from sakhi_genai.genai.language_registry import canonical_language


class ResponseGenerator:
    def generate(self, *, status: str, state: ConversationState,
                 event: ExtractionResult | None = None, backend_result: Any = None,
                 fallback_message: str = "", validation=None, preferred_language: str | None = None) -> str:
        language_key = canonical_language(preferred_language) or (canonical_language(event.language.value) if event else None) or "en"
        language = event.language if event else Language.ENGLISH
        localized = {
            "temporary_failure": {"en":"I couldn't complete that step. Your pending details are saved for review.", "te":"\u0c08 \u0c2a\u0c28\u0c3f \u0c2a\u0c42\u0c30\u0c4d\u0c24\u0c3f \u0c15\u0c3e\u0c32\u0c47\u0c26\u0c41. \u0c2e\u0c40 \u0c35\u0c3f\u0c35\u0c30\u0c3e\u0c32\u0c41 \u0c38\u0c2e\u0c40\u0c15\u0c4d\u0c37 \u0c15\u0c4b\u0c38\u0c02 \u0c09\u0c28\u0c4d\u0c28\u0c3e\u0c2f\u0c3f.", "hi":"Yeh kaam poora nahi hua. Aapki jaankari samiksha ke liye surakshit hai.", "ta":"Indha seyalai mudikka mudiyavillai. Ungal vivarangal parisilanaiyil ullana."},
            "rejected": {"en":"Okay, I cancelled this pending event.", "te":"\u0c38\u0c30\u0c47, \u0c08 \u0c2a\u0c46\u0c02\u0c21\u0c3f\u0c02\u0c17\u0c4d \u0c35\u0c3f\u0c35\u0c30\u0c3e\u0c28\u0c4d\u0c28\u0c3f \u0c30\u0c26\u0c4d\u0c26\u0c41 \u0c1a\u0c47\u0c36\u0c3e\u0c28\u0c41.", "hi":"Theek hai, yeh lambit vivaran radd kiya.", "ta":"Sari, indha niluvai vivarathai rathu seithen."},
            "completed": {"en":"Recorded. The backend confirmed the event.", "te":"\u0c28\u0c2e\u0c4b\u0c26\u0c48\u0c02\u0c26\u0c3f. Backend \u0c27\u0c4d\u0c30\u0c41\u0c35\u0c40\u0c15\u0c30\u0c3f\u0c02\u0c1a\u0c3f\u0c02\u0c26\u0c3f.", "hi":"Darj hua. Backend ne pushti ki.", "ta":"Padhivu seiyyappattadhu. Backend urudhippaduthiyadhu."}}
        if status == "rejected" and language_key in REVIEW_TEXT:
            return REVIEW_TEXT[language_key]["cancel"]
        if status in localized and status != "completed":
            return localized[status].get(language_key, localized[status]["en"])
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
                return self._feasibility(backend_result, language_key)
            if event and event.intent in {Intent.CASH_QUERY, Intent.INVENTORY_QUERY}:
                return self._summary(backend_result, language_key)
            if event and event.intent == Intent.BUSINESS_PROGRESS_RECORD:
                return self._progress_localized(backend_result, language_key)
            if state == ConversationState.COMPLETED:
                if language_key in REVIEW_TEXT:
                    return REVIEW_TEXT[language_key]["recorded"]
                return "Recorded. The backend confirmed the event." if language != Language.TELUGU else "నమోదైంది. బ్యాకెండ్ నిర్ధారించింది."
        if status == "completed":
            return localized["completed"].get(language_key, localized["completed"]["en"]) if language != Language.TELUGU else "బ్యాకెండ్ అభ్యర్థనను పూర్తి చేసింది."
        if status == "recovered":
            return "Your pending event is ready to review again." if language != Language.TELUGU else "మీ పెండింగ్ నమోదు మళ్లీ సమీక్షకు సిద్ధంగా ఉంది."
        return fallback_message

    @staticmethod
    def _summary(payload: Any, language: str) -> str:
        if not isinstance(payload, dict):
            return "The backend returned information, but not in a displayable format."
        # Provisional backend API returns Reading objects: {state, value}.
        # Preserve unknown and estimated states; never coerce null to zero.
        labels_by_language = {
            "en": {"recorded_inventory":"Recorded inventory", "available_cash":"Available cash", "outstanding_receivables":"Outstanding receivables", "net_cash_movement":"Net cash movement"},
            "te": {"recorded_inventory":"\u0c28\u0c2e\u0c4b\u0c26\u0c48\u0c28 \u0c28\u0c3f\u0c32\u0c4d\u0c35", "available_cash":"\u0c05\u0c02\u0c26\u0c41\u0c2c\u0c3e\u0c1f\u0c41\u0c32\u0c4b \u0c28\u0c17\u0c26\u0c41", "outstanding_receivables":"\u0c30\u0c3e\u0c35\u0c3e\u0c32\u0c4d\u0c38\u0c3f\u0c28 \u0c2e\u0c4a\u0c24\u0c4d\u0c24\u0c02", "net_cash_movement":"\u0c28\u0c17\u0c26\u0c41 \u0c2e\u0c3e\u0c30\u0c4d\u0c2a\u0c41"},
            "hi": {"recorded_inventory":"\u0926\u0930\u094d\u091c \u092d\u0902\u0921\u093e\u0930", "available_cash":"\u0909\u092a\u0932\u092c\u094d\u0927 \u0928\u0915\u0926", "outstanding_receivables":"\u092c\u0915\u093e\u092f\u093e \u092a\u094d\u0930\u093e\u092a\u094d\u0924\u093f", "net_cash_movement":"\u0928\u0915\u0926 \u092c\u0926\u0932\u093e\u0935"},
            "ta": {"recorded_inventory":"\u0baa\u0ba4\u0bbf\u0bb5\u0bbe\u0ba9 \u0b87\u0bb0\u0bc1\u0baa\u0bcd\u0baa\u0bc1", "available_cash":"\u0b95\u0bbf\u0b9f\u0bc8\u0b95\u0bcd\u0b95\u0bc1\u0bae\u0bcd \u0baa\u0ba3\u0bae\u0bcd", "outstanding_receivables":"\u0bb5\u0bb0\u0bb5\u0bc7\u0ba3\u0bcd\u0b9f\u0bbf\u0baf \u0ba4\u0bca\u0b95\u0bc8", "net_cash_movement":"\u0baa\u0ba3 \u0bae\u0bbe\u0bb1\u0bcd\u0bb1\u0bae\u0bcd"},
            "kn": {"recorded_inventory":"\u0ca6\u0cbe\u0c96\u0cb2\u0cbe\u0ca6 \u0ca6\u0cbe\u0cb8\u0ccd\u0ca4\u0cbe\u0ca8\u0cc1", "available_cash":"\u0cb2\u0cad\u0ccd\u0caf \u0ca8\u0c97\u0ca6\u0cc1", "outstanding_receivables":"\u0cac\u0cbe\u0c95\u0cbf \u0cac\u0cb0\u0cac\u0cc7\u0c95\u0cbe\u0ca6 \u0cae\u0cca\u0ca4\u0ccd\u0ca4", "net_cash_movement":"\u0ca8\u0c97\u0ca6\u0cc1 \u0cac\u0ca6\u0cb2\u0cbe\u0cb5\u0ca3\u0cc6"},
            "ml": {"recorded_inventory":"\u0d30\u0d47\u0d16\u0d2a\u0d4d\u0d2a\u0d46\u0d1f\u0d41\u0d24\u0d4d\u0d24\u0d3f\u0d2f \u0d38\u0d4d\u0d31\u0d4d\u0d31\u0d4b\u0d15\u0d4d\u0d15\u0d4d", "available_cash":"\u0d32\u0d2d\u0d4d\u0d2f\u0d2e\u0d3e\u0d2f \u0d2a\u0d23\u0d02", "outstanding_receivables":"\u0d32\u0d2d\u0d3f\u0d15\u0d4d\u0d15\u0d3e\u0d28\u0d41\u0d33\u0d4d\u0d33 \u0d24\u0d41\u0d15", "net_cash_movement":"\u0d2a\u0d23\u0d24\u0d4d\u0d24\u0d3f\u0d32\u0d46 \u0d2e\u0d3e\u0d31\u0d4d\u0d31\u0d02"},
            "mr": {"recorded_inventory":"\u0928\u094b\u0902\u0926\u0935\u0932\u0947\u0932\u093e \u0938\u093e\u0920\u093e", "available_cash":"\u0909\u092a\u0932\u092c\u094d\u0927 \u0930\u094b\u0916", "outstanding_receivables":"\u092f\u0947\u0923\u0947 \u092c\u093e\u0915\u0940", "net_cash_movement":"\u0930\u094b\u0916 \u092c\u0926\u0932"},
            "bn": {"recorded_inventory":"\u09a8\u09a5\u09bf\u09ad\u09c1\u0995\u09cd\u09a4 \u09ae\u099c\u09c1\u09a4", "available_cash":"\u0989\u09aa\u09b2\u09ad\u09cd\u09af \u09a8\u0997\u09a6", "outstanding_receivables":"\u09ac\u0995\u09c7\u09af\u09bc\u09be \u09aa\u09be\u0993\u09a8\u09be", "net_cash_movement":"\u09a8\u0997\u09a6 \u09aa\u09b0\u09bf\u09ac\u09b0\u09cd\u09a4\u09a8"},
            "gu": {"recorded_inventory":"\u0aa8\u0acb\u0a82\u0aa7\u0abe\u0aaf\u0ac7\u0ab2 \u0a9c\u0aa5\u0acd\u0aa5\u0acb", "available_cash":"\u0a89\u0aaa\u0ab2\u0aac\u0acd\u0aa7 \u0ab0\u0acb\u0a95\u0aa1", "outstanding_receivables":"\u0aac\u0abe\u0a95\u0ac0 \u0ab2\u0ac7\u0ab5\u0abe\u0aa8\u0ac0 \u0ab0\u0a95\u0aae", "net_cash_movement":"\u0ab0\u0acb\u0a95\u0aa1\u0aae\u0abe\u0a82 \u0aab\u0ac7\u0ab0\u0aab\u0abe\u0ab0"},
            "or": {"recorded_inventory":"\u0b30\u0b47\u0b15\u0b30\u0b4d\u0b21 \u0b38\u0b4d\u0b1f\u0b15\u0b4d", "available_cash":"\u0b09\u0b2a\u0b32\u0b2c\u0b4d\u0b27 \u0b28\u0b17\u0b26", "outstanding_receivables":"\u0b2c\u0b3e\u0b15\u0b3f \u0b2a\u0b3e\u0b07\u0b2c\u0b3e\u0b15\u0b41 \u0b25\u0b3f\u0b2c\u0b3e \u0b30\u0b3e\u0b36\u0b3f", "net_cash_movement":"\u0b28\u0b17\u0b26 \u0b2a\u0b30\u0b3f\u0b2c\u0b30\u0b4d\u0b24\u0b4d\u0b24\u0b28"},
            "pa": {"recorded_inventory":"\u0a26\u0a30\u0a1c \u0a2d\u0a70\u0a21\u0a3e\u0a30", "available_cash":"\u0a09\u0a2a\u0a32\u0a2c\u0a27 \u0a28\u0a15\u0a26", "outstanding_receivables":"\u0a2c\u0a15\u0a3e\u0a07\u0a06 \u0a32\u0a48\u0a23\u0a40 \u0a30\u0a15\u0a2e", "net_cash_movement":"\u0a28\u0a15\u0a26 \u0a24\u0a2c\u0a26\u0a40\u0a32\u0a40"},
        }
        labels = labels_by_language.get(language, labels_by_language["en"])
        parts = []
        for key, label in labels.items():
            if key not in payload:
                continue
            reading = payload[key]
            if isinstance(reading, dict) and reading.get("state") in {"unknown", "estimated", "confirmed"}:
                state, value = reading["state"], reading.get("value")
                if state == "unknown" or value is None:
                    parts.append(f"{label}: unknown")
                else:
                    prefix = "Estimated " if state == "estimated" else ""
                    parts.append(f"{prefix}{label.lower()}: {value}")
            elif key in {"recorded_inventory", "available_cash", "outstanding_receivables", "net_cash_movement"}:
                parts.append(f"{label}: unknown")
        # Legacy flat mock keys remain supported during contract migration.
        legacy = {"cash_balance": "Cash balance", "cash": "Cash", "inventory_quantity": "Inventory",
                  "quantity": "Quantity", "unit": "Unit", "as_of": "As of"}
        parts.extend(f"{legacy[key]}: {value}" for key, value in payload.items()
                     if key in legacy and value is not None)
        if not parts:
            return "The backend did not provide a summary value."
        return ". ".join(parts) + "."

    @staticmethod
    def _feasibility(payload: Any, language: str) -> str:
        if not isinstance(payload, dict):
            return "The backend did not return an order feasibility verdict."
        # Contract names this `feasibility_status`; legacy `verdict` is accepted
        # for the earlier mocked integration, while values are never inferred.
        verdict = payload.get("feasibility_status", payload.get("verdict"))
        if verdict not in {"feasible", "conditional", "infeasible", "unknown"}:
            return "The backend did not return a recognized order feasibility verdict."
        headings = {"en":"Backend feasibility verdict", "te":"\u0cac\u0ccd\u0caf\u0cbe\u0c95\u0cc6\u0c82\u0ca1\u0ccd \u0c86\u0cb0\u0ccd\u0ca1\u0cb0\u0ccd \u0cb8\u0cbe\u0ca7\u0ccd\u0caf\u0ca4\u0cc6", "hi":"\u092c\u0948\u0915\u090f\u0902\u0921 \u0911\u0930\u094d\u0921\u0930 \u0935\u094d\u092f\u0935\u0939\u093e\u0930\u094d\u092f\u0924\u093e", "ta":"\u0baa\u0bbf\u0ba9\u0bcd\u0ba4\u0bb3 \u0b86\u0bb0\u0bcd\u0b9f\u0bb0\u0bcd \u0b9a\u0bbe\u0ba4\u0bcd\u0ba4\u0bbf\u0baf\u0bae\u0bcd", "kn":"\u0cac\u0ccd\u0caf\u0cbe\u0c95\u0cc6\u0c82\u0ca1\u0ccd \u0c86\u0cb0\u0ccd\u0ca1\u0cb0\u0ccd \u0cb8\u0cbe\u0ca7\u0ccd\u0caf\u0ca4\u0cc6", "ml":"\u0d2c\u0d3e\u0d15\u0d4d\u0d15\u0d46\u0d7b\u0d21\u0d4d \u0d14\u0d7c\u0d21\u0d7c \u0d38\u0d3e\u0d27\u0d4d\u0d2f\u0d24", "mr":"\u092c\u0945\u0915\u090f\u0902\u0921 \u0911\u0930\u094d\u0921\u0930 \u0936\u0915\u094d\u092f\u0924\u093e", "bn":"\u09ac\u09cd\u09af\u09be\u0995\u098f\u09a8\u09cd\u09a1 \u0985\u09b0\u09cd\u09a1\u09be\u09b0 \u09b8\u09ae\u09cd\u09ad\u09be\u09ac\u09cd\u09af\u09a4\u09be", "gu":"\u0aac\u0ac7\u0a95\u0a8f\u0aa8\u0acd\u0aa1 \u0a91\u0ab0\u0acd\u0aa1\u0ab0 \u0ab6\u0a95\u0acd\u0aaf\u0aa4\u0abe", "or":"\u0b2c\u0b4d\u0b5f\u0b3e\u0b15\u0b0f\u0b23\u0b4d\u0b21 \u0b06\u0b30\u0b4d\u0b21\u0b30\u0b4d \u0b38\u0b2e\u0b4d\u0b2d\u0b3e\u0b2c\u0b28\u0b3e", "pa":"\u0a2c\u0a48\u0a15\u0a10\u0a02\u0a21 \u0a06\u0a30\u0a21\u0a30 \u0a38\u0a70\u0a2d\u0a3e\u0a35\u0a28\u0a3e"}
        response = f"{headings.get(language, headings['en'])}: {verdict}."
        conditions = payload.get("conditions")
        if isinstance(conditions, list) and conditions:
            response += " Conditions: " + "; ".join(str(value) for value in conditions) + "."
        alternatives = payload.get("alternatives")
        if isinstance(alternatives, list) and alternatives:
            response += " Alternatives: " + "; ".join(str(value) for value in alternatives) + "."
        if verdict == "unknown":
            response += " The backend could not determine feasibility from known information."
        return response

    @staticmethod
    def _progress_localized(payload: Any, language: str) -> str:
        if not isinstance(payload, dict):
            return "The backend did not provide a business progress record."
        entries = payload.get("entries")
        count = len(entries) if isinstance(entries, list) else payload.get("entry_count")
        count = count if count is not None else "the available"
        reviewed = payload.get("shg_reviewed") is True
        source = "SHG-reviewed evidence" if reviewed else "founder-reported information"
        if language == "te":
            return f"Ee record lo {count} entries unnayi. Aadharam: {source}. SHG review loan approval ki haami kaadu."
        if language == "hi":
            return f"Is record mein {count} entries hain. Aadhar: {source}. SHG review loan approval ki guarantee nahi hai."
        if language == "ta":
            return f"Indha recordil {count} entries ullana. Aadharam: {source}. SHG review kadan opputhalukku urudhi alla."
        return f"This record contains {count} entries. Based on {source}. SHG review does not guarantee creditworthiness or loan approval."
