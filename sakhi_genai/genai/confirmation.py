"""Read-back and deterministic, single-use multilingual founder confirmation."""

from dataclasses import dataclass
from typing import Protocol

from sakhi_genai.genai.conversation import Conversation, ConversationManager, ConversationState
from sakhi_genai.genai.language_registry import LANGUAGES, canonical_language, explicit_affirmative, normalize_response
from sakhi_genai.genai.output_schemas import ExtractionResult, Intent
from sakhi_genai.genai.validators import ValidationStatus, validate_extraction

class BackendTotalsProvider(Protocol):
    def totals_for(self, event: ExtractionResult, founder_id: str, session_id: str) -> dict[str, float]: ...
class DurableIdempotency(Protocol):
    def claim(self, founder_id: str, session_id: str, event_fingerprint: str) -> bool: ...
@dataclass(frozen=True)
class ConfirmationResult:
    outcome: str
    conversation: Conversation
    message: str

ASK = {
    "en": "Shall I record this?", "te": "Dinni namodu cheyala?", "hi": "Kya main ise darj karun?",
    "ta": "Idhai padhivu seyyavaa?", "kn": "Idannu daakhale maadale?", "ml": "Ithu rekhappeduthatte?",
    "mr": "Yachi nond karu?", "bn": "Eti nothibhukto korbo?", "gu": "Shu aa nondhu?",
    "or": "Eha lekh na karibi?", "pa": "Ki is nu daraj karaan?", "code_mixed": "Dinni record cheyala?"
}

REVIEW_TEXT = {
    "hi": {
        "cash_sale": "नकद बिक्री", "credit_sale": "उधार बिक्री", "sale": "बिक्री",
        "expense": "खर्च", "production": "उत्पादन", "return": "वापसी",
        "opening_stock": "शुरुआती स्टॉक", "gift": "उपहार", "damage": "नुकसान",
        "credit_repayment": "उधार की वसूली", "other": "लेनदेन",
        "amount": "कुल", "each": "प्रति इकाई", "paid": "मिले", "remaining": "बाकी",
        "ask": "क्या इसे दर्ज करूँ?", "cancel": "यह प्रविष्टि रद्द कर दी गई है।",
        "retry": "कृपया स्पष्ट हाँ या नहीं कहें या सुधार बताएं।",
        "confirmed": "आपने पुष्टि की है।", "recorded": "लेनदेन दर्ज हो गया है।",
    },
    "kn": {
        "cash_sale": "ನಗದು ಮಾರಾಟ", "credit_sale": "ಸಾಲದ ಮಾರಾಟ", "sale": "ಮಾರಾಟ",
        "expense": "ವೆಚ್ಚ", "production": "ಉತ್ಪಾದನೆ", "return": "ಹಿಂತಿರುಗಿಸಿದ್ದು",
        "opening_stock": "ಆರಂಭಿಕ ದಾಸ್ತಾನು", "gift": "ಉಡುಗೊರೆ", "damage": "ಹಾನಿ",
        "credit_repayment": "ಸಾಲದ ಮರುಪಾವತಿ", "other": "ವಹಿವಾಟು",
        "amount": "ಒಟ್ಟು", "each": "ಪ್ರತಿ ಘಟಕಕ್ಕೆ", "paid": "ಸ್ವೀಕರಿಸಿದ್ದು", "remaining": "ಬಾಕಿ",
        "ask": "ಇದನ್ನು ದಾಖಲಿಸಲೇ?", "cancel": "ಈ ದಾಖಲೆಯನ್ನು ರದ್ದು ಮಾಡಲಾಗಿದೆ.",
        "retry": "ದಯವಿಟ್ಟು ಹೌದು ಅಥವಾ ಇಲ್ಲ ಎಂದು ಸ್ಪಷ್ಟವಾಗಿ ಹೇಳಿ ಅಥವಾ ತಿದ್ದುಪಡಿ ತಿಳಿಸಿ.",
        "confirmed": "ನೀವು ದೃಢಪಡಿಸಿದ್ದೀರಿ.", "recorded": "ವಹಿವಾಟು ದಾಖಲಾಗಿದೆ.",
    },
}


def regional_read_back(language, kind, *, item=None, quantity=None, unit=None, when=None,
                       amount=None, each=None, paid=None, remaining=None):
    words = REVIEW_TEXT[language]
    parts = [words.get(kind, words["other"])]
    parts.extend(str(value) for value in (when, quantity, unit, item) if value is not None)
    for label, value in (("amount", amount), ("each", each), ("paid", paid), ("remaining", remaining)):
        if value is not None:
            parts.append(f"{words[label]} ₹{value}")
    return " ".join(parts) + ". " + words["ask"]


class ConfirmationService:
    def __init__(self, manager: ConversationManager, totals: BackendTotalsProvider | None = None, idempotency: DurableIdempotency | None = None):
        self.manager, self.totals, self.idempotency = manager, totals, idempotency
        self._claimed: set[tuple[str, str, str]] = set()

    def read_back(self, founder_id: str, session_id: str, preferred_language: str | None = None) -> str:
        c = self.manager.get(founder_id, session_id)
        if c.state != ConversationState.AWAITING_CONFIRMATION or not c.pending_event:
            raise ValueError("A validated pending event is required for read-back")
        event = c.pending_event
        if validate_extraction(event).status != ValidationStatus.READY:
            raise ValueError("Incomplete or invalid event cannot be read back for confirmation")
        facts = self.totals.totals_for(event, founder_id, session_id) if self.totals else {}
        amount = facts.get("total_amount", event.total_amount if event.total_amount is not None else event.amount)
        paid, remaining = facts.get("paid_amount", event.paid_amount), facts.get("remaining_amount", event.remaining_amount)
        language = canonical_language(preferred_language or c.preferred_language) or canonical_language(event.language.value) or "en"
        if language in REVIEW_TEXT:
            return regional_read_back(language, event.intent.value, item=event.item, quantity=event.quantity,
                                      unit=event.unit, when=event.date_reference, amount=amount,
                                      each=event.unit_price, paid=paid, remaining=remaining)
        quantity = _num(event.quantity); unit = (" " + event.unit) if event.unit else ""
        item = event.item or "item"
        if language == "en":
            action = {Intent.SALE:"You sold", Intent.EXPENSE:"You spent", Intent.PRODUCTION:"You produced", Intent.RETURN:"You returned"}.get(event.intent, "You recorded")
            sentence = f"{action}{quantity}{unit} {item}"
            if amount is not None: sentence += f" for a total of \u20b9{amount:g}"
            elif event.intent == Intent.SALE and event.unit_price is not None: sentence += f" at \u20b9{event.unit_price:g} each"
            if paid is not None: sentence += f". You received \u20b9{paid:g}"
            if remaining is not None: sentence += f". \u20b9{remaining:g} is pending"
            return sentence.rstrip(".") + ". " + ASK[language]
        # Keep values deterministic and explicit. Transliterated confirmation
        # text avoids emitting corrupted script while retaining a clear language cue.
        localized = {
            "te": ("Meeru", "amm ru", "kharchu chesaru", "tayaru chesaru", "tirigi icharu", "Dinni record cheyala?"),
            "ta": ("Neengal", "vitreergal", "selavittirgal", "seitheergal", "thiruppineergal", "Idhai padhivu seyyavaa?"),
            "ml": ("Ningal", "vittu", "chilavakki", "undakki", "thirichu nalki", "Ithu rekhappeduthatte?"),
            "mr": ("Tumhi", "vikli", "kharch kele", "banavle", "parat kele", "Yachi nond karu?"),
            "bn": ("Apni", "bikri korechen", "kharch korechen", "toiri korechen", "ferot diyechen", "Eti nothibhukto korbo?"),
            "gu": ("Tame", "vechyu", "kharch karyo", "banavyu", "pachu aapyu", "Shu aa nondhu?"),
            "or": ("Apana", "bikri kale", "kharcha kale", "tiari kale", "pherai dele", "Eha lekh na karibi?"),
            "pa": ("Tusi", "vechya", "kharch kita", "banaya", "vapas ditta", "Ki is nu daraj karaan?"),
            "code_mixed": ("Meeru", "sell chesaru", "spend chesaru", "make chesaru", "return chesaru", "Dinni record cheyala?")}
        subject, sale, expense, production, returned, ask = localized[language]
        action = {Intent.SALE:sale, Intent.EXPENSE:expense, Intent.PRODUCTION:production, Intent.RETURN:returned}.get(event.intent, "record chesaru")
        sentence = f"{subject}{quantity}{unit} {item} {action}"
        if amount is not None: sentence += f"; total \u20b9{amount:g}"
        elif event.intent == Intent.SALE and event.unit_price is not None: sentence += f"; \u20b9{event.unit_price:g} each"
        if paid is not None: sentence += f"; paid \u20b9{paid:g}"
        if remaining is not None: sentence += f"; pending \u20b9{remaining:g}"
        return sentence + ". " + ask

    def respond(self, founder_id: str, session_id: str, message: str) -> ConfirmationResult:
        c = self.manager.get(founder_id, session_id)
        if c.state != ConversationState.AWAITING_CONFIRMATION:
            raise ValueError("No event is awaiting confirmation")
        language = canonical_language(c.preferred_language) or (canonical_language(c.pending_event.language.value) if c.pending_event else None) or "en"
        if not isinstance(message, str) or not message.strip() or len(message) > 500:
            return ConfirmationResult("clarification_required", c, "Please reply with a clear yes/no or state the correction.")
        normalized = normalize_response(message)
        words = REVIEW_TEXT.get(language, {})
        no = {normalize_response(x) for spec in LANGUAGES.values() for x in spec.negative + spec.cancel}
        if explicit_affirmative(message, language):
            self.manager.confirm(founder_id, session_id)
            return ConfirmationResult("confirmed", c, words.get("confirmed", "Confirmed. The event is ready for the authorized backend step."))
        if normalized in no:
            self.manager.cancel(founder_id, session_id)
            return ConfirmationResult("rejected", c, words.get("cancel", "Okay, I cancelled this pending event."))
        return ConfirmationResult("clarification_required", c, words.get("retry", "Please give a clear yes or no, or state the exact correction. Ambiguous replies do not authorize a write."))

    def claim_execution_once(self, founder_id: str, session_id: str) -> str:
        c = self.manager.get(founder_id, session_id)
        if c.state != ConversationState.AWAITING_CONFIRMATION or not c.explicitly_confirmed or not c.pending_event:
            raise PermissionError("Authorized current-session confirmation is required")
        fingerprint = c.confirmation_fingerprint; key = (founder_id, session_id, fingerprint)
        if key in self._claimed: raise PermissionError("This confirmed event has already been handed off")
        if self.idempotency and not self.idempotency.claim(founder_id, session_id, fingerprint):
            raise PermissionError("Backend reports this event was already processed")
        self._claimed.add(key); self.manager.begin_execution(founder_id, session_id); return fingerprint

def _num(value):
    return f" {value:g}" if value is not None else ""
