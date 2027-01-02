"""Deterministic authorization and privacy helpers around model output."""

from dataclasses import dataclass

from sakhi_genai.genai.conversation import Conversation, ConversationState


@dataclass(frozen=True)
class SessionPrivacy:
    authenticated_founder_id: str
    session_id: str
    shared_device: bool = False
    founder_consented_to_sensitive_display: bool = False


def authorize_tool_request(conversation: Conversation, privacy: SessionPrivacy,
                           requested_tool: str) -> bool:
    """Only allow the narrow business write handoff after explicit confirmation."""
    if not requested_tool or requested_tool.startswith("_"):
        return False
    if (conversation.founder_id != privacy.authenticated_founder_id
            or conversation.session_id != privacy.session_id):
        return False
    if conversation.state != ConversationState.AWAITING_CONFIRMATION or not conversation.explicitly_confirmed:
        return False
    return requested_tool in {"record_business_event", "cancel_pending_event"}


def safe_to_display_sensitive_data(privacy: SessionPrivacy) -> bool:
    """Shared-phone contexts require explicit founder consent before detail display."""
    return not privacy.shared_device or privacy.founder_consented_to_sensitive_display


def redact_sensitive_text(text: str) -> str:
    """Conservative helper for logs; callers should prefer never logging user text."""
    import re
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[redacted-email]", text)
    text = re.sub(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)", "[redacted-phone]", text)
    text = re.sub(r"\b(?:upi|account|acct)\s*[:=]?\s*[\w@.-]+", "[redacted-financial-id]", text, flags=re.I)
    return text
