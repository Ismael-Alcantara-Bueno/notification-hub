"""Event renderers: turn an event_type + payload into a channel-agnostic Message.
New event type = new function decorated with @event("TYPE"). Core untouched."""
from __future__ import annotations

from typing import Any, Callable

from app.domain import Message

Renderer = Callable[[dict[str, Any]], Message]


class EventRegistry:
    def __init__(self) -> None:
        self._renderers: dict[str, Renderer] = {}

    def register(self, event_type: str) -> Callable[[Renderer], Renderer]:
        def deco(fn: Renderer) -> Renderer:
            self._renderers[event_type] = fn
            return fn
        return deco

    def render(self, event_type: str, payload: dict[str, Any]) -> Message:
        return self._renderers[event_type](payload)

    def __contains__(self, event_type: str) -> bool:
        return event_type in self._renderers

    def names(self) -> list[str]:
        return sorted(self._renderers)


events = EventRegistry()
event = events.register


def recipient_from(payload: dict[str, Any]) -> dict[str, Any]:
    keys = ("user_id", "email", "phone", "device_token", "chat_id")
    return {k: payload[k] for k in keys if k in payload}
