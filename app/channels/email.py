import logging

from app.channels.base import Notifier, registry
from app.domain import Message, PermanentError

log = logging.getLogger(__name__)


@registry.register
class EmailNotifier(Notifier):
    """Simulated email provider: keeps an in-memory outbox (swap for SES/SendGrid)."""
    name = "email"
    required_recipient_fields = ("email",)

    def __init__(self) -> None:
        self.outbox: list[dict] = []

    async def send(self, message: Message) -> None:
        to = message.recipient.get("email")
        if not to or "@" not in to:
            raise PermanentError(f"invalid email recipient: {to!r}")
        self.outbox.append({"to": to, "subject": message.title, "body": message.body})
        log.info("[email:simulated] to=%s subject=%s", to, message.title)
