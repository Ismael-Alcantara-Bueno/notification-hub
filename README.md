# Notification Hub (PoC)

Microservicio que recibe eventos en **un solo endpoint** y los despacha a N canales
(Slack, Email, ...) de forma asíncrona, con reintentos, rate limiting y DLQ.
Diseño completo en [`docs/RFC.md`](docs/RFC.md).

## Ejecutar

```bash
# Docker
docker compose up --build                          # API en http://localhost:8000/docs
SLACK_WEBHOOK_URL=https://hooks.slack.com/... docker compose up --build   # Slack real
docker compose --profile test run --rm tests       # tests

# Local
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
pytest -q --cov=app   # cobertura actual: 98%
```

## Probar

```bash
curl -i -X POST localhost:8000/v1/notifications/dispatch \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-1' \
  -d '{"event_type":"USER_WELCOME","channels":["slack","email"],
       "payload":{"user_id":"12345","email":"dev@example.com","message":"Bienvenido a la plataforma"}}'
# -> 202 {"notification_id": "...", "status_url": "/v1/notifications/..."}
curl localhost:8000/v1/notifications/<id>   # estado por canal: queued|retrying|sent|failed
```

## Agregar un canal (ej. Telegram)

Crear `app/channels/telegram.py`. **Nada más cambia**: el paquete se autodescubre.

```python
@registry.register
class TelegramNotifier(Notifier):
    name = "telegram"
    required_recipient_fields = ("chat_id",)
    rate_per_second = 30

    async def send(self, message: Message) -> None:
        ...  # llamar a la API; lanzar TransientError (reintentable) o PermanentError
```

## Agregar un tipo de evento

Agregar una función en `app/events/catalog.py` (o un archivo nuevo en `app/events/`):

```python
@event("ORDER_SHIPPED")
def order_shipped(p: dict) -> Message:
    return Message("Pedido enviado", f"Tu pedido {p['order_id']} va en camino", recipient_from(p))
```

## Estructura

```
app/
  main.py          # controlador HTTP (FastAPI), sin lógica de canales
  schemas.py       # contrato de la API (Pydantic)
  dispatcher.py    # núcleo: validación, fan-out, workers, retries, DLQ
  domain.py        # Message, DeliveryJob, TransientError/PermanentError
  queue.py         # JobQueue (interfaz) + InMemoryQueue + DLQ
  resilience.py    # RetryPolicy (backoff exponencial + jitter), TokenBucket
  store.py         # estado por notificación + idempotencia
  channels/        # Strategy + Registry: base.py, slack.py, email.py
  events/          # renderers por event_type
tests/             # unit + integración + extensibilidad (24 tests)
```
