"""In-memory typed conversation state machine; no transaction execution."""

from dataclasses import dataclass, field
from enum import Enum
from threading import RLock
from typing import Protocol

from sakhi_genai.genai.clarification import ClarificationResult, clarify
from sakhi_genai.genai.output_schemas import ExtractionResult
from sakhi_genai.genai.validators import ValidationStatus, validate_extraction


class ConversationState(str, Enum):
    IDLE = "idle"
    EXTRACTING = "extracting"
    VALIDATING = "validating"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    EXECUTING = "executing"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


@dataclass
class Conversation:
    founder_id: str
    session_id: str
    preferred_language: str | None = None
    state: ConversationState = ConversationState.IDLE
    pending_event: ExtractionResult | None = None
    clarification_field: str | None = None
    clarification_question: str | None = None
    confirmation_fingerprint: str | None = None
    spoken_readback_fingerprint: str | None = None
    error: str | None = None

    @property
    def explicitly_confirmed(self) -> bool:
        return bool(self.pending_event and self.confirmation_fingerprint == _fingerprint(self.pending_event))


class ConversationStore(Protocol):
    """Replaceable interface for a future authenticated backend store."""
    def get(self, founder_id: str, session_id: str) -> Conversation: ...
    def save(self, conversation: Conversation) -> None: ...


class InMemoryConversationStore:
    def __init__(self):
        self._items: dict[tuple[str, str], Conversation] = {}
        self._lock = RLock()

    def get(self, founder_id: str, session_id: str) -> Conversation:
        with self._lock:
            key = (founder_id, session_id)
            if key not in self._items:
                self._items[key] = Conversation(founder_id=founder_id, session_id=session_id)
            return self._items[key]

    def save(self, conversation: Conversation) -> None:
        with self._lock:
            self._items[(conversation.founder_id, conversation.session_id)] = conversation


def _fingerprint(event: ExtractionResult) -> str:
    return event.model_dump_json(exclude={"missing_information", "ambiguities"})


class ConversationManager:
    def __init__(self, store: ConversationStore | None = None):
        self.store = store or InMemoryConversationStore()

    def get(self, founder_id: str, session_id: str) -> Conversation:
        self._identity(founder_id, session_id)
        return self.store.get(founder_id, session_id)

    def begin_extraction(self, founder_id: str, session_id: str) -> Conversation:
        c = self.get(founder_id, session_id)
        if c.state not in {ConversationState.IDLE, ConversationState.COMPLETED,
                           ConversationState.CANCELLED, ConversationState.FAILED}:
            raise ValueError(f"Cannot start extraction from {c.state.value}")
        c.state, c.pending_event, c.error = ConversationState.EXTRACTING, None, None
        c.confirmation_fingerprint = None
        c.spoken_readback_fingerprint = None
        return c

    def submit_extraction(self, founder_id: str, session_id: str,
                          event: ExtractionResult) -> Conversation:
        c = self.get(founder_id, session_id)
        self._require(c, ConversationState.EXTRACTING)
        c.pending_event = event
        self._validate(c)
        return c

    def _validate(self, c: Conversation) -> None:
        c.state = ConversationState.VALIDATING
        result = clarify(c.pending_event, c.preferred_language)  # type: ignore[arg-type]
        c.confirmation_fingerprint = None
        if result.validation.status != ValidationStatus.READY:
            c.state = ConversationState.AWAITING_CLARIFICATION
            c.clarification_field, c.clarification_question = result.field, result.question
        else:
            c.state = ConversationState.AWAITING_CONFIRMATION
            c.clarification_field = c.clarification_question = None

    def merge_clarification(self, founder_id: str, session_id: str,
                            field_name: str, value: object, *, provenance: str | None = None) -> Conversation:
        c = self.get(founder_id, session_id)
        self._require(c, ConversationState.AWAITING_CLARIFICATION)
        if not c.pending_event or field_name != c.clarification_field:
            raise ValueError("Answer does not match the pending clarification")
        data = c.pending_event.model_dump()
        data[field_name] = value
        if provenance:
            data.setdefault("field_provenance", {})[field_name] = provenance
        data["missing_information"] = [x for x in data["missing_information"] if x != field_name]
        data["ambiguities"] = [] if field_name.startswith("ambiguous_") or field_name == "intent" else data["ambiguities"]
        updated = ExtractionResult.model_validate(data)
        self._replace_event(c, updated)
        self._validate(c)
        return c

    def correct(self, founder_id: str, session_id: str, field_name: str,
                value: object, *, provenance: str | None = None) -> Conversation:
        c = self.get(founder_id, session_id)
        if c.state not in {ConversationState.AWAITING_CLARIFICATION,
                           ConversationState.AWAITING_CONFIRMATION} or c.pending_event is None:
            raise ValueError("There is no editable pending event")
        if field_name not in ExtractionResult.model_fields or field_name in {"intent", "language"}:
            raise ValueError("Field cannot be corrected here")
        data = c.pending_event.model_dump()
        data[field_name] = value
        if provenance:
            data.setdefault("field_provenance", {})[field_name] = provenance
        data["missing_information"] = [x for x in data["missing_information"] if x != field_name]
        updated = ExtractionResult.model_validate(data)
        self._replace_event(c, updated)
        self._validate(c)
        return c

    def confirm(self, founder_id: str, session_id: str) -> Conversation:
        c = self.get(founder_id, session_id)
        self._require(c, ConversationState.AWAITING_CONFIRMATION)
        c.confirmation_fingerprint = _fingerprint(c.pending_event)  # explicit, session-scoped approval
        return c

    def mark_spoken_readback(self, founder_id: str, session_id: str) -> Conversation:
        """Record that the exact pending read-back was successfully synthesized."""
        c = self.get(founder_id, session_id)
        self._require(c, ConversationState.AWAITING_CONFIRMATION)
        if not c.pending_event:
            raise ValueError("No pending event to read back")
        c.spoken_readback_fingerprint = _fingerprint(c.pending_event)
        return c

    def spoken_readback_is_current(self, founder_id: str, session_id: str) -> bool:
        c = self.get(founder_id, session_id)
        return bool(c.pending_event and c.state == ConversationState.AWAITING_CONFIRMATION
                    and c.spoken_readback_fingerprint == _fingerprint(c.pending_event))

    def begin_execution(self, founder_id: str, session_id: str) -> Conversation:
        c = self.get(founder_id, session_id)
        self._require(c, ConversationState.AWAITING_CONFIRMATION)
        if not c.explicitly_confirmed:
            raise ValueError("Explicit founder confirmation is required")
        c.state = ConversationState.EXECUTING
        return c

    def complete(self, founder_id: str, session_id: str) -> Conversation:
        c = self.get(founder_id, session_id)
        self._require(c, ConversationState.EXECUTING)
        c.state = ConversationState.COMPLETED
        return c

    def fail(self, founder_id: str, session_id: str, *, recoverable: bool = True) -> Conversation:
        c = self.get(founder_id, session_id)
        if c.state not in {ConversationState.EXTRACTING, ConversationState.VALIDATING,
                           ConversationState.EXECUTING}:
            raise ValueError(f"Cannot fail from {c.state.value}")
        # Retain pending event for retry/review. Explicit confirmation is always
        # cleared after failures so a retry cannot inherit stale authorization.
        c.state, c.confirmation_fingerprint = ConversationState.FAILED, None
        c.error = "temporary_failure" if recoverable else "operation_failed"
        return c

    def resume(self, founder_id: str, session_id: str) -> Conversation:
        c = self.get(founder_id, session_id)
        self._require(c, ConversationState.FAILED)
        if c.pending_event is None:
            c.state = ConversationState.IDLE
        else:
            self._validate(c)
        c.error = None
        return c

    def cancel(self, founder_id: str, session_id: str) -> Conversation:
        c = self.get(founder_id, session_id)
        if c.state in {ConversationState.COMPLETED, ConversationState.CANCELLED}:
            raise ValueError(f"Cannot cancel from {c.state.value}")
        c.state, c.pending_event = ConversationState.CANCELLED, None
        c.confirmation_fingerprint = None
        c.clarification_field = c.clarification_question = None
        return c

    def handle_unrelated(self, founder_id: str, session_id: str) -> Conversation:
        """Preserve pending state; callers may route the unrelated turn separately."""
        return self.get(founder_id, session_id)

    @staticmethod
    def _identity(founder_id: str, session_id: str) -> None:
        if not founder_id or not session_id:
            raise ValueError("authenticated founder_id and session_id are required")

    @staticmethod
    def _require(c: Conversation, expected: ConversationState) -> None:
        if c.state != expected:
            raise ValueError(f"Invalid transition from {c.state.value}; expected {expected.value}")

    @staticmethod
    def _replace_event(c: Conversation, updated: ExtractionResult) -> None:
        if _fingerprint(updated) != _fingerprint(c.pending_event):
            c.confirmation_fingerprint = None
            c.spoken_readback_fingerprint = None
        c.pending_event = updated
