from app.domain import Message
from app.events.base import event, recipient_from


@event("USER_WELCOME")
def user_welcome(p: dict) -> Message:
    return Message(title="¡Bienvenido!", body=p.get("message", "Bienvenido a la plataforma"),
                   recipient=recipient_from(p))


@event("PASSWORD_RESET")
def password_reset(p: dict) -> Message:
    return Message(title="Restablece tu contraseña",
                   body=f"Usa este enlace: {p['reset_url']}", recipient=recipient_from(p))


@event("GENERIC")
def generic(p: dict) -> Message:
    return Message(title=p.get("title", "Notificación"), body=p["message"],
                   recipient=recipient_from(p))
