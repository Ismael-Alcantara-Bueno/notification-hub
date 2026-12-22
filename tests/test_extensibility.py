"""Proves a new channel and a new event type plug in without touching the core."""
from app.channels.base import Notifier
from app.domain import Message


class TelegramNotifier(Notifier):
    name = "telegram"
    required_recipient_fields = ("chat_id",)

    def __init__(self):
        self.sent = []

    async def send(self, message: Message) -> None:
        self.sent.append((message.recipient["chat_id"], message.body))


async def test_new_channel_plugs_in(make_hub):
    tg = TelegramNotifier()
    hub = make_hub(telegram=tg)
    await hub.dispatch("PING", ["telegram"], {"chat_id": "42", "message": "hola"})
    await hub.queue.join()
    assert tg.sent == [("42", "hola")]


async def test_channel_required_fields_validated(make_hub):
    import pytest
    from app.dispatcher import ValidationError
    hub = make_hub(telegram=TelegramNotifier())
    with pytest.raises(ValidationError, match="chat_id"):
        await hub.dispatch("PING", ["telegram"], {"message": "sin chat_id"})


async def test_new_event_type_plugs_in(make_hub):
    tg = TelegramNotifier()
    hub = make_hub(telegram=tg)
    hub.events.register("ORDER_SHIPPED")(
        lambda p: Message("Pedido enviado", f"Tu pedido {p['order_id']} va en camino",
                          {"chat_id": p["chat_id"]}))
    await hub.dispatch("ORDER_SHIPPED", ["telegram"], {"order_id": "A1", "chat_id": "7"})
    await hub.queue.join()
    assert tg.sent == [("7", "Tu pedido A1 va en camino")]


def test_builtin_channels_autodiscovered():
    from app.channels import registry
    assert {"slack", "email"} <= set(registry.names())
