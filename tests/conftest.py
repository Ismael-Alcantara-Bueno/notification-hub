import pytest

from app.channels.base import Notifier, NotifierRegistry
from app.dispatcher import Dispatcher
from app.domain import Message, PermanentError, TransientError
from app.events.base import EventRegistry, recipient_from
from app.queue import DeadLetterQueue, InMemoryQueue
from app.resilience import RetryPolicy
from app.store import StatusStore


class FakeNotifier(Notifier):
    """Configurable test double: fails N times with a given error, then succeeds."""
    name = "fake"

    def __init__(self, fail_times: int = 0, error: Exception | None = None):
        self.fail_times, self.error = fail_times, error
        self.calls: list[Message] = []

    async def send(self, message: Message) -> None:
        self.calls.append(message)
        if len(self.calls) <= self.fail_times:
            raise self.error


@pytest.fixture
def make_hub():
    """Build an isolated hub with its own registries (no global state)."""
    created = []

    def _make(**notifiers: Notifier):
        reg = NotifierRegistry()
        for name, n in notifiers.items():
            reg.add(name, lambda n=n: n)
        evs = EventRegistry()
        evs.register("PING")(lambda p: Message("ping", p.get("message", "pong"), recipient_from(p)))
        d = Dispatcher(reg, evs, InMemoryQueue(), DeadLetterQueue(), StatusStore(),
                       RetryPolicy(max_attempts=3, base_delay=0.001, max_delay=0.01))
        d.start(concurrency=2)
        created.append(d)
        return d

    yield _make
    # workers are cancelled by the event loop teardown


__all__ = ["FakeNotifier", "TransientError", "PermanentError"]
