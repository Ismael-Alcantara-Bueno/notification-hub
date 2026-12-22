"""Status + idempotency store. In-memory for PoC (Redis/Postgres in prod)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain import DeliveryStatus


@dataclass
class NotificationRecord:
    notification_id: str
    event_type: str
    channels: dict[str, dict[str, Any]] = field(default_factory=dict)


class StatusStore:
    def __init__(self) -> None:
        self._records: dict[str, NotificationRecord] = {}
        self._idempotency: dict[str, str] = {}

    def create(self, notification_id: str, event_type: str, channels: list[str]) -> NotificationRecord:
        rec = NotificationRecord(notification_id, event_type,
                                 {c: {"status": DeliveryStatus.QUEUED.value, "attempts": 0,
                                      "error": None} for c in channels})
        self._records[notification_id] = rec
        return rec

    def update(self, notification_id: str, channel: str, status: DeliveryStatus,
               attempts: int, error: str | None = None) -> None:
        self._records[notification_id].channels[channel] = {
            "status": status.value, "attempts": attempts, "error": error}

    def get(self, notification_id: str) -> NotificationRecord | None:
        return self._records.get(notification_id)

    def idempotent_lookup(self, key: str) -> str | None:
        return self._idempotency.get(key)

    def remember(self, key: str, notification_id: str) -> None:
        self._idempotency[key] = notification_id
