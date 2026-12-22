import logging
import os

import httpx

from app.channels.base import Notifier, registry
from app.domain import Message, PermanentError, TransientError

log = logging.getLogger(__name__)


@registry.register
class SlackNotifier(Notifier):
    """Real Slack Incoming Webhook if SLACK_WEBHOOK_URL is set, simulated otherwise."""
    name = "slack"
    rate_per_second = 1.0  # Slack webhooks: ~1 msg/s

    def __init__(self, webhook_url: str | None = None, client: httpx.AsyncClient | None = None):
        self.webhook_url = webhook_url or os.getenv("SLACK_WEBHOOK_URL")
        self.client = client or httpx.AsyncClient(timeout=5.0)

    async def send(self, message: Message) -> None:
        text = f"*{message.title}*\n{message.body}"
        if not self.webhook_url:
            log.info("[slack:simulated] %s", text)
            return
        try:
            resp = await self.client.post(self.webhook_url, json={"text": text})
        except httpx.TransportError as e:  # timeouts, DNS, connection reset
            raise TransientError(f"slack transport error: {e}") from e
        if resp.status_code == 429:
            retry_after = float(resp.headers.get("Retry-After", "1"))
            raise TransientError("slack rate limited", retry_after=retry_after)
        if resp.status_code >= 500:
            raise TransientError(f"slack {resp.status_code}")
        if resp.status_code >= 400:
            raise PermanentError(f"slack {resp.status_code}: {resp.text}")
