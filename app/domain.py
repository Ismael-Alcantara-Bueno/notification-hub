"""Core domain objects. The core knows nothing about Slack, Email, etc."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class DeliveryStatus(str, Enum):
    QUEUED = "queued"
    SENT = "sent"
    RETRYING = "retrying"
    FAILED = "failed"  # moved to DLQ


@dataclass(frozen=True)
class Message:
    """Channel-agnostic message produced by an event renderer."""
    title: str
    body: str
    recipient: dict[str, Any] = field(default_factory=dict)  # email, user_id, phone...
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DeliveryJob:
    """One unit of work: one notification to one channel."""
    notification_id: str
    event_type: str
    channel: str
    message: Message
    attempt: int = 0
    job_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_error: str | None = None


class NotifierError(Exception):
    """Base error a notifier may raise."""


class TransientError(NotifierError):
    """Temporary failure (timeout, 5xx, 429): worth retrying."""

    def __init__(self, msg: str, retry_after: float | None = None):
        super().__init__(msg)
        self.retry_after = retry_after


class PermanentError(NotifierError):
    """Non-recoverable failure (4xx, invalid recipient): go straight to DLQ."""
