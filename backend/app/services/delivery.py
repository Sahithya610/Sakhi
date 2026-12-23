"""The local inbox has no HTTP interface. Codes never enter the logger."""
from datetime import UTC, datetime
from threading import Lock
from typing import Literal, Protocol
from uuid import UUID

Channel = Literal["sms", "whatsapp"]


class Delivery(Protocol):
    def send(self, channel: Channel, phone: str, challenge_id: UUID,
             code: str, expires_at: datetime) -> bool: ...


class SimulatedDelivery:
    def __init__(self):
        self._lock = Lock()
        self._inbox = {}

    def _purge(self):
        now = datetime.now(UTC)
        self._inbox = {key: entry for key, entry in self._inbox.items() if entry[1] > now}

    def send(self, channel: Channel, phone: str, challenge_id: UUID,
             code: str, expires_at: datetime) -> bool:
        with self._lock:
            self._purge()
            self._inbox[challenge_id] = (code, expires_at)
        return True

    def take(self, challenge_id: UUID) -> str | None:
        with self._lock:
            self._purge()
            entry = self._inbox.pop(challenge_id, None)
            return entry[0] if entry else None
