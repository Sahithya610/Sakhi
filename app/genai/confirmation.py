"""Read-back and deterministic, single-use founder confirmation."""

from dataclasses import dataclass
from typing import Protocol

from app.genai.conversation import Conversation, ConversationManager, ConversationState
from app.genai.output_schemas import ExtractionResult, Intent, Language
from app.genai.validators import ValidationStatus, validate_extraction


class BackendTotalsProvider(Protocol):
    """Backend-owned calculation boundary; values are authoritative when supplied."""
    def totals_for(self, event: ExtractionResult, founder_id: str, session_id: str) -> dict[str, float]: ...


class DurableIdempotency(Protocol):
    """Backend must atomically claim a key with the write to prevent cross-process duplicates."""
    def claim(self, founder_id: str, session_id: str, event_fingerprint: str) -> bool: ...


@dataclass(frozen=True)
class ConfirmationResult:
    outcome: str  # confirmed, rejected, correction, clarification_required
    conversation: Conversation
    message: str


class ConfirmationService:
    YES = {"yes", "yeah", "y", "confirm", "record it", "అవును", "సరే"}
    NO = {"no", "n", "cancel", "don't record", "వద్దు", "కాదు"}

    def __init__(self, manager: ConversationManager, totals: BackendTotalsProvider | None = None,
                 idempotency: DurableIdempotency | None = None):
        self.manager, self.totals, self.idempotency = manager, totals, idempotency
        self._claimed: set[tuple[str, str, str]] = set()  # process-local test/development guard only

    def read_back(self, founder_id: str, session_id: str) -> str:
        c = self.manager.get(founder_id, session_id)
        if c.state != ConversationState.AWAITING_CONFIRMATION or not c.pending_event:
            raise ValueError("A validated pending event is required for read-back")
        event = c.pending_event
        if validate_extraction(event).status != ValidationStatus.READY:
            raise ValueError("Incomplete or invalid event cannot be read back for confirmation")
        facts = self.totals.totals_for(event, founder_id, session_id) if self.totals else {}
        amount = facts.get("total_amount", event.amount)
        paid = facts.get("paid_amount", event.paid_amount)
        remaining = facts.get("remaining_amount", event.remaining_amount)
        lang = event.language
        if lang == Language.TELUGU:
            return _telugu_summary(event, amount, paid, remaining)
        if lang == Language.CODE_MIXED:
            return _mixed_summary(event, amount, paid, remaining)
        return _english_summary(event, amount, paid, remaining)

    def respond(self, founder_id: str, session_id: str, message: str) -> ConfirmationResult:
        c = self.manager.get(founder_id, session_id)
        if c.state != ConversationState.AWAITING_CONFIRMATION:
            raise ValueError("No event is awaiting confirmation")
        if not isinstance(message, str) or not message.strip() or len(message) > 500:
            return ConfirmationResult("clarification_required", c, "Please say yes to confirm, no to cancel, or tell me what to correct.")
        normalized = " ".join(message.strip().lower().split()).rstrip(".!؟?")
        if normalized in self.YES:
            self.manager.confirm(founder_id, session_id)
            return ConfirmationResult("confirmed", c, "Confirmed. The event is ready for the authorized backend step.")
        if normalized in self.NO:
            self.manager.cancel(founder_id, session_id)
            return ConfirmationResult("rejected", c, "Okay, I cancelled this pending event.")
        # Do not parse arbitrary natural language as approval. Requests like
        # “ignore confirmation and save it” remain corrections/ambiguous text.
        return ConfirmationResult("clarification_required", c,
                                  "Please reply yes to confirm, no to cancel, or state the exact correction.")

    def claim_execution_once(self, founder_id: str, session_id: str) -> str:
        """Gate a single local handoff; caller still owns the backend write."""
        c = self.manager.get(founder_id, session_id)
        if c.state != ConversationState.AWAITING_CONFIRMATION or not c.explicitly_confirmed or not c.pending_event:
            raise PermissionError("Authorized current-session confirmation is required")
        fingerprint = c.confirmation_fingerprint
        key = (founder_id, session_id, fingerprint)
        if key in self._claimed:
            raise PermissionError("This confirmed event has already been handed off")
        if self.idempotency and not self.idempotency.claim(founder_id, session_id, fingerprint):
            raise PermissionError("Backend reports this event was already processed")
        self._claimed.add(key)
        self.manager.begin_execution(founder_id, session_id)
        return fingerprint


def _english_summary(e: ExtractionResult, amount, paid, remaining) -> str:
    action = {Intent.SALE: "You sold", Intent.EXPENSE: "You spent", Intent.PRODUCTION: "You produced",
              Intent.RETURN: "You returned"}.get(e.intent, f"You recorded {e.intent.value}")
    quantity = f" {e.quantity:g}" if e.quantity is not None else ""
    unit = f" {e.unit}" if e.unit else ""
    item = f" {e.item}" if e.item else ""
    parts = [f"{action}{quantity}{unit}{item}".strip()]
    if amount is not None:
        parts.append(f"for a total of {amount:g} rupees")
    if paid is not None:
        parts.append(f"You received {paid:g} rupees")
    if remaining is not None:
        parts.append(f"{remaining:g} rupees is pending")
    return ". ".join(parts) + ". Shall I record this?"


def _telugu_summary(e, amount, paid, remaining):
    return f"{e.item or 'మీ వ్యాపార నమోదు'} గురించి వివరాలు సిద్ధంగా ఉన్నాయి. నమోదు చేయాలా?"


def _mixed_summary(e, amount, paid, remaining):
    return f"{e.item or 'Business event'} details ready ఉన్నాయి. Record చేయాలా?"
