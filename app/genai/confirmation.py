"""Read-back and deterministic, single-use multilingual founder confirmation."""

from dataclasses import dataclass
from typing import Protocol

from app.genai.conversation import Conversation, ConversationManager, ConversationState
from app.genai.language_registry import LANGUAGES, canonical_language, normalize_response
from app.genai.output_schemas import ExtractionResult, Intent
from app.genai.validators import ValidationStatus, validate_extraction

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
'en':'Shall I record this?', 'te':'?????? ????? ???????', 'hi':'???? ??? ??? ???? ?????', 'ta':'????? ????? ????????',
'kn':'?????? ???????????', 'ml':'??? ?????????????????', 'mr':'???? ???? ??? ???', 'bn':'??? ???????? ????',
'gu':'??? ? ???????', 'or':'??? ?????? ???', 'pa':'?? ????? ??? ?????', 'code_mixed':'?????? record ???????'}
ASK.update({"te":"దీన్ని నమోదు చేయాలా?", "hi":"क्या मैं इसे दर्ज करूँ?", "ta":"இதைப் பதிவு செய்யவா?", "kn":"ಇದನ್ನು ದಾಖಲಿಸಬೇಕೇ?", "ml":"ഇത് രേഖപ്പെടുത്തട്ടേ?", "mr":"याची नोंद करू का?", "bn":"এটি নথিভুক্ত করব?", "gu":"શું આ નોંધું?", "or":"ଏହା ଲେଖିବି କି?", "pa":"ਕੀ ਇਸਨੂੰ ਦਰਜ ਕਰਾਂ?", "code_mixed":"దీన్ని record చేయాలా?"})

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
        # Backend values take precedence; absent values remain unknown.
        amount = facts.get("total_amount", event.total_amount if event.total_amount is not None else event.amount)
        paid, remaining = facts.get("paid_amount", event.paid_amount), facts.get("remaining_amount", event.remaining_amount)
        language = canonical_language(preferred_language) or canonical_language(event.language.value) or "en"
        quantity = _num(event.quantity); unit = (" " + event.unit) if event.unit else ""
        item = event.item or {"te":"వస్తువు", "hi":"वस्तु", "ta":"பொருள்", "kn":"ವಸ್ತು", "ml":"വസ്തു", "mr":"वस्तू", "bn":"পণ্য", "gu":"વસ્તુ", "or":"ଦ୍ରବ୍ୟ", "pa":"ਚੀਜ਼"}.get(language, "item")
        if language == "en":
            action = {Intent.SALE:"You sold", Intent.EXPENSE:"You spent", Intent.PRODUCTION:"You produced", Intent.RETURN:"You returned"}.get(event.intent, "You recorded")
            sentence = f"{action}{quantity}{unit} {item}"
            if amount is not None: sentence += f" for a total of ₹{amount:g}"
            elif event.intent == Intent.SALE and event.unit_price is not None: sentence += f" at ₹{event.unit_price:g} each"
            if paid is not None: sentence += f". You received ₹{paid:g}"
            if remaining is not None: sentence += f". ₹{remaining:g} is pending"
            return sentence.rstrip(".") + ". " + ASK[language]
        actions = {"te":"మీరు", "hi":"आपने", "ta":"நீங்கள்", "kn":"ನೀವು", "ml":"നിങ്ങൾ", "mr":"तुम्ही", "bn":"আপনি", "gu":"તમે", "or":"ଆପଣ", "pa":"ਤੁਸੀਂ", "code_mixed":"మీరు"}
        verbs = {"te":"అమ్మారు", "hi":"बेचे", "ta":"விற்றீர்கள்", "kn":"ಮಾರಿದಿರಿ", "ml":"വിറ്റു", "mr":"विकले", "bn":"বিক্রি করেছেন", "gu":"વેચ્યાં", "or":"ବିକ୍ରି କଲେ", "pa":"ਵੇਚੇ", "code_mixed":"అమ్మారు"}
        sentence = f"{actions.get(language, 'You')} {quantity}{unit} {item} {verbs.get(language, event.intent.value)}"
        if amount is not None: sentence += f"; మొత్తం ₹{amount:g}" if language in {"te", "code_mixed"} else f"; कुल ₹{amount:g}" if language == "hi" else f"; மொத்தம் ₹{amount:g}" if language == "ta" else f"; कुल ₹{amount:g}" if language == "mr" else f"; ₹{amount:g} total"
        elif event.intent == Intent.SALE and event.unit_price is not None: sentence += f"; ఒక్కొక్కటి ₹{event.unit_price:g}" if language in {"te", "code_mixed"} else f"; प्रति वस्तु ₹{event.unit_price:g}" if language == "hi" else f"; ஒவ்வொன்றும் ₹{event.unit_price:g}" if language == "ta" else f"; ₹{event.unit_price:g} each"
        if paid is not None: sentence += f"; చెల్లించినది ₹{paid:g}" if language in {"te", "code_mixed"} else f"; செலுத்தியது ₹{paid:g}" if language == "ta" else f"; मिला ₹{paid:g}" if language == "hi" else f"; paid ₹{paid:g}"
        if remaining is not None: sentence += f"; బాకీ ₹{remaining:g}" if language in {"te", "code_mixed"} else f"; நிலுவை ₹{remaining:g}" if language == "ta" else f"; बाकी ₹{remaining:g}" if language == "hi" else f"; pending ₹{remaining:g}"
        return sentence + ". " + ASK[language]

    def respond(self, founder_id: str, session_id: str, message: str) -> ConfirmationResult:
        c = self.manager.get(founder_id, session_id)
        if c.state != ConversationState.AWAITING_CONFIRMATION:
            raise ValueError("No event is awaiting confirmation")
        language = canonical_language(c.preferred_language) or (canonical_language(c.pending_event.language.value) if c.pending_event else None) or "en"
        if not isinstance(message, str) or not message.strip() or len(message) > 500:
            return ConfirmationResult("clarification_required", c, "Please reply with a clear yes/no or state the correction.")
        normalized = normalize_response(message)
        yes = {normalize_response(x) for spec in LANGUAGES.values() for x in spec.affirmative}
        no = {normalize_response(x) for spec in LANGUAGES.values() for x in spec.negative}
        if normalized in yes:
            self.manager.confirm(founder_id, session_id)
            return ConfirmationResult("confirmed", c, "Confirmed. The event is ready for the authorized backend step.")
        if normalized in no:
            self.manager.cancel(founder_id, session_id)
            return ConfirmationResult("rejected", c, "Okay, I cancelled this pending event.")
        return ConfirmationResult("clarification_required", c, "Please give a clear yes or no, or state the exact correction. Ambiguous replies do not authorize a write.")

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
