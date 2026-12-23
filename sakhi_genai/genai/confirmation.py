"""Read-back and deterministic, single-use multilingual founder confirmation."""

from dataclasses import dataclass
from typing import Protocol

from sakhi_genai.genai.conversation import Conversation, ConversationManager, ConversationState
from sakhi_genai.genai.language_registry import LANGUAGES, canonical_language, normalize_response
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
        language = canonical_language(preferred_language) or canonical_language(event.language.value) or "en"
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
            "hi": ("Aapne", "becha", "kharch kiya", "banaya", "lautaya", "Kya main ise darj karun?"),
            "ta": ("Neengal", "vitreergal", "selavittirgal", "seitheergal", "thiruppineergal", "Idhai padhivu seyyavaa?"),
            "kn": ("Neevu", "maariddiri", "karchu maadiddiri", "tayaarisiddiri", "maralisiddiri", "Idannu daakhale maadale?"),
            "ml": ("Ningal", "vittu", "chilavakki", "undakki", "thirichu nalki", "Ithu rekhappeduthatte?"),
            "mr": ("Tumhi", "vikli", "kharch kele", "banavle", "parat kele", "Yachi nond karu?"),
            "bn": ("Apni", "bikri korechen", "kharch korechen", "toiri korechen", "ferot diyechen", "Eti nothibhukto korbo?"),
            "gu": ("Tame", "vechyu", "kharch karyo", "banavyu", "pachu aapyu", "Shu aa nondhu?"),
            "or": ("Apana", "bikri kale", "kharcha kale", "tiari kale", "pherai dele", "Eha lekh na karibi?"),
            "pa": ("Tusi", "vechya", "kharch kita", "banaya", "vapas ditta", "Ki is nu daraj karaan?"),
            "code_mixed": ("Meeru", "sell chesaru", "spend chesaru", "make chesaru", "return chesaru", "Dinni record cheyala?")}
        subject, sale, expense, production, returned, ask = localized.get(language, localized["en"] if "en" in localized else localized["hi"])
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
