"""Strategy + Registry: every channel implements Notifier and registers itself."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, ClassVar

from app.domain import Message


class Notifier(ABC):
    name: ClassVar[str]
    # Fields the payload must contain for this channel (validated at the edge).
    required_recipient_fields: ClassVar[tuple[str, ...]] = ()
    # Provider rate limit (messages per second). None = unlimited.
    rate_per_second: ClassVar[float | None] = None

    @abstractmethod
    async def send(self, message: Message) -> None:
        """Deliver the message. Raise TransientError or PermanentError on failure."""


class NotifierRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, Callable[[], Notifier]] = {}
        self._instances: dict[str, Notifier] = {}

    def register(self, cls: type[Notifier]) -> type[Notifier]:
        """Class decorator: @registry.register"""
        if cls.name in self._factories:
            raise ValueError(f"Channel '{cls.name}' already registered")
        self._factories[cls.name] = cls
        return cls

    def add(self, name: str, factory: Callable[[], Notifier]) -> None:
        """Register by factory (useful for tests / DI)."""
        self._factories[name] = factory
        self._instances.pop(name, None)

    def get(self, name: str) -> Notifier:
        if name not in self._factories:
            raise KeyError(name)
        if name not in self._instances:
            self._instances[name] = self._factories[name]()
        return self._instances[name]

    def __contains__(self, name: str) -> bool:
        return name in self._factories

    def names(self) -> list[str]:
        return sorted(self._factories)


registry = NotifierRegistry()
