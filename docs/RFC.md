# RFC: Notification Hub

| Estado | Autor | Fecha |
|---|---|---|
| Propuesta | Ismael Alcantara | 2026-12 |

## 1. Overview

Hoy cada servicio integra por su cuenta Slack, Email, SMS, etc. Eso duplica código,
credenciales y manejo de errores. El **Notification Hub** centraliza el envío: los servicios
publican un evento en **un único endpoint** y el Hub decide cómo renderizarlo y a qué
canales despacharlo, con reintentos y trazabilidad.

**Objetivos**
- Un solo punto de entrada: `POST /v1/notifications/dispatch`.
- Agregar un canal o un tipo de evento sin tocar el núcleo (ruteo ni controlador).
- Entrega confiable: reintentos, rate limiting por proveedor, DLQ, idempotencia.

**No objetivos (fuera del PoC)**: preferencias de usuario / opt-out, plantillas editables
en BD, multi-tenant y autenticación (se asumen resueltos por el API Gateway).

## 2. Arquitectura

### 2.1 Componentes

```mermaid
flowchart LR
    S[Servicios internos] -->|POST /v1/notifications/dispatch| API[API Controller]
    API --> D[Dispatcher<br/>validación + fan-out]
    D --> ER[(EventRegistry<br/>renderers)]
    D --> NR[(NotifierRegistry<br/>canales)]
    D --> ST[(StatusStore<br/>estado + idempotencia)]
    D -->|1 job por canal| Q[[JobQueue]]
    Q --> W[Workers]
    W --> RL{TokenBucket<br/>por canal}
    RL --> N1[SlackNotifier]
    RL --> N2[EmailNotifier]
    RL --> N3[...TelegramNotifier]
    W -->|retry con backoff| Q
    W -->|permanente / agotado| DLQ[[Dead Letter Queue]]
    W --> ST
```

Responsabilidades (SRP):

| Componente | Responsabilidad | No sabe de |
|---|---|---|
| `main.py` (controller) | HTTP, status codes, contrato | canales, reintentos |
| `Dispatcher` | validar, renderizar, fan-out, procesar jobs | detalles de cada proveedor |
| `EventRegistry` | `event_type + payload → Message` | canales |
| `Notifier` (cada canal) | `Message → llamada al proveedor`, clasificar errores | eventos, colas |
| `JobQueue` / `DLQ` | transporte y re-entrega | lógica de negocio |

### 2.2 Secuencia (camino feliz + reintento)

```mermaid
sequenceDiagram
    participant C as Cliente
    participant A as API
    participant D as Dispatcher
    participant Q as JobQueue
    participant W as Worker
    participant P as Proveedor (Slack)
    C->>A: POST /dispatch {event_type, channels, payload}
    A->>D: dispatch()
    D->>D: validar evento, canales y campos requeridos
    D->>D: render(event_type, payload) → Message
    D->>Q: enqueue(job slack), enqueue(job email)
    A-->>C: 202 Accepted {notification_id, status_url}
    Q->>W: job slack (intento 1)
    W->>P: POST webhook
    P-->>W: 503
    W->>Q: enqueue(job, delay = backoff + jitter)
    Q->>W: job slack (intento 2)
    W->>P: POST webhook
    P-->>W: 200
    W->>W: store: slack = sent
    C->>A: GET /v1/notifications/{id}
    A-->>C: {slack: sent, email: sent}
```

### 2.3 Máquina de estados por canal

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> sent: OK
    queued --> retrying: TransientError
    retrying --> sent: OK
    retrying --> retrying: TransientError (intentos < max)
    retrying --> failed: intentos agotados
    queued --> failed: PermanentError
    failed --> [*]: en DLQ
    sent --> [*]
```

## 3. Contrato de API

### `POST /v1/notifications/dispatch`

Headers: `Content-Type: application/json`, `Idempotency-Key: <string>` (opcional, recomendado).

```json
{
  "event_type": "USER_WELCOME",
  "channels": ["slack", "email"],
  "payload": {
    "user_id": "12345",
    "email": "dev@example.com",
    "message": "Bienvenido a la plataforma"
  }
}
```

| Campo | Tipo | Regla |
|---|---|---|
| `event_type` | string | Requerido. Debe existir en el `EventRegistry`. |
| `channels` | string[] | Requerido, mínimo 1. Se normaliza (minúsculas) y deduplica. Cada uno debe existir. |
| `payload` | object | Datos del evento. Cada renderer exige sus campos; cada canal exige los de destinatario (`email` para email, `chat_id` para telegram). |

**Respuestas**

| Código | Cuándo | Cuerpo |
|---|---|---|
| `202 Accepted` | Aceptado y encolado | `{"notification_id": "...", "status": "accepted", "channels": ["..."], "status_url": "..."}` |
| `200 OK` | Reenvío con la misma `Idempotency-Key` | El mismo cuerpo que la primera vez, sin reencolar |
| `422` | Evento/canal desconocido, falta un campo, `channels` vacío | `{"detail": ["unknown channels ['fax']. Known: [...]"]}` |

Ejemplo `202`:
```json
{
  "notification_id": "6f1c…",
  "status": "accepted",
  "channels": ["slack", "email"],
  "status_url": "/v1/notifications/6f1c…"
}
```

### `GET /v1/notifications/{id}`

```json
{
  "notification_id": "6f1c…",
  "event_type": "USER_WELCOME",
  "channels": {
    "slack": {"status": "sent", "attempts": 2, "error": null},
    "email": {"status": "failed", "attempts": 1, "error": "invalid email recipient"}
  }
}
```

### Evento interno (mensaje en la cola)

```json
{
  "job_id": "uuid",
  "notification_id": "uuid",
  "event_type": "USER_WELCOME",
  "channel": "slack",
  "attempt": 1,
  "message": {"title": "¡Bienvenido!", "body": "…", "recipient": {"email": "…"}},
  "created_at": "2026-12-21T19:00:00Z",
  "last_error": null
}
```

## 4. Decisiones y trade-offs

### 4.1 Asíncrono (202 + cola) vs síncrono (200 al terminar)
**Elegido: asíncrono.**
- ✅ La latencia del cliente no depende del proveedor más lento; un Slack caído no tumba al llamador.
- ✅ Permite reintentos con backoff sin mantener la conexión HTTP abierta.
- ✅ Absorbe picos (la cola hace de buffer).
- ❌ El cliente no sabe en el momento si se entregó → se compensa con `status_url` (y a futuro un webhook de callback).
- ❌ Más piezas operativas (broker, workers).

### 4.2 Un job por canal (fan-out) vs un job por notificación
**Elegido: un job por canal.** Si Slack falla, Email no se reintenta ni se bloquea
(aislamiento de fallos). Cada canal tiene su propio estado, reintentos y rate limit.
Costo: más mensajes en la cola.

### 4.3 Patrones de diseño
- **Strategy** (`Notifier`): cada canal implementa `send(Message)`. El núcleo depende de la abstracción (DIP).
- **Registry + auto-discovery**: los canales y eventos se registran con decoradores y los paquetes se importan solos con `pkgutil`. Es lo que cumple **Open/Closed**: agregar Telegram = agregar un archivo. Alternativa descartada: `if/elif` o `switch` sobre el nombre del canal (obliga a tocar el núcleo). Alternativa válida para prod: *entry points* de Python para plugins en paquetes separados.
- **Factory perezosa** en el registry: el notifier se instancia al primer uso (no abre clientes HTTP de canales que no se usan) y facilita inyectar dobles en tests.
- **Template/Renderer por evento**: separa *qué se dice* (evento) de *por dónde se envía* (canal). Sin esto habría una explosión N eventos × M canales.
- **Producer/Consumer** con workers.

Trade-off del auto-discovery: es "mágico" (un archivo mal escrito rompe el arranque). Se mitiga
fallando rápido al iniciar (fail-fast) y con el test `test_builtin_channels_autodiscovered`.

### 4.4 Concurrencia
`asyncio` con N workers (`WORKERS`, default 4). Las notificaciones son I/O-bound, así que
corutinas rinden mucho más que hilos con menos memoria. Un bug en un notifier (excepción
inesperada) se captura y manda el job a la DLQ: **nunca mata al worker**.

### 4.5 Cola en memoria (PoC) vs broker
El PoC usa `InMemoryQueue` detrás de la interfaz `JobQueue`. Si el proceso muere, se pierden
los jobs pendientes, aceptable para un PoC. En producción: **SQS** (DLQ nativa, visibility
timeout = delay de reintento) o **RabbitMQ** (dead-letter exchange). Kafka solo si se necesita
replay/orden y alto throughput; para notificaciones suele ser más de lo necesario.

### 4.6 Semántica de entrega
**At-least-once.** Si el worker se cae después de enviar pero antes de hacer ack, el mensaje
se reenviará. Exactamente-una-vez no es alcanzable de forma general con proveedores externos;
se mitiga con idempotencia en la entrada (`Idempotency-Key`) y, cuando el proveedor lo permite,
pasando `job_id` como clave de deduplicación.

## 5. Extensibilidad

**Nuevo canal (Telegram):** crear `app/channels/telegram.py`:
```python
@registry.register
class TelegramNotifier(Notifier):
    name = "telegram"
    required_recipient_fields = ("chat_id",)
    rate_per_second = 30
    async def send(self, message: Message) -> None: ...
```
No se toca `main.py`, `dispatcher.py` ni el contrato: `"channels": ["telegram"]` ya funciona,
`/health` lo lista y la validación de `chat_id` es automática.

**Nuevo evento:** una función `@event("ORDER_SHIPPED")` que devuelve un `Message`.

**Contrato que debe cumplir un canal:** clasificar sus errores en `TransientError`
(timeout, 5xx, 429 con `retry_after`) o `PermanentError` (4xx, destinatario inválido).
Esa es la única regla para que reintentos y DLQ funcionen sin cambios.

Ambos casos están probados en `tests/test_extensibility.py` sin modificar código de `app/`.

## 6. Errores y resiliencia

| Falla | Tratamiento |
|---|---|
| Payload inválido / canal o evento desconocido | `422` síncrono, nada se encola (fail fast). |
| Timeout, error de red, 5xx | `TransientError` → reintento con **backoff exponencial + full jitter** (`random(0, min(max, base·2^(n-1)))`), máx. 5 intentos. |
| 429 del proveedor | `TransientError(retry_after)`; se espera `max(Retry-After, backoff)`. |
| 4xx, destinatario inválido | `PermanentError` → DLQ inmediata, sin reintentos (reintentar no lo arregla). |
| Reintentos agotados | DLQ con `last_error` y `attempts`; estado `failed`. |
| Excepción inesperada en un canal | Se captura, va a DLQ, el worker sigue vivo. |
| Proveedor saturado | **TokenBucket por canal** (`rate_per_second`, ej. Slack 1/s) antes de enviar. |
| Petición duplicada (reintento del cliente) | `Idempotency-Key` → misma `notification_id`, `200`, sin reenviar. |

**Mejoras para producción**
- **Circuit breaker** por canal: tras X fallos seguidos, dejar de llamar durante un tiempo y
  reencolar con delay, en vez de quemar intentos.
- **Reprocesar la DLQ**: endpoint/herramienta de *redrive* tras corregir la causa.
- **Rate limiting de entrada** por servicio llamador (en el API Gateway) para que un productor
  ruidoso no acapare la cola; colas separadas por prioridad (OTP > marketing).
- **Persistencia** de estado e idempotencia en Redis (TTL 24 h) / Postgres.
- **Observabilidad**: métricas por canal (enviados, reintentos, DLQ, latencia p95),
  `notification_id` como correlation id en logs y trazas.
- **Seguridad**: secretos de proveedores en un vault, no en cada servicio; no loguear PII.

## 7. Casos de borde considerados

- `channels` vacío → 422; duplicados (`["slack","SLACK"]`) → se deduplican.
- Un canal falla y otro no → estados independientes (`test_one_channel_failing_does_not_affect_others`).
- Falta un campo que el evento necesita (`reset_url` en `PASSWORD_RESET`) → 422 con el campo.
- Falta el destinatario del canal (`email` para email) → 422 antes de encolar.
- Mismo `Idempotency-Key` dos veces → una sola entrega.
- Reinicio del proceso → se pierden jobs en memoria (limitación conocida del PoC; se resuelve con broker).

## 8. Testing

24 tests, **98 % de cobertura** (`pytest -q --cov=app`): fan-out, reintento y éxito, reintentos agotados → DLQ, error permanente
sin reintento, aislamiento entre canales, worker resistente a bugs, validaciones, idempotencia,
mapeo de códigos HTTP de Slack (con `httpx.MockTransport`, sin red), backoff y token bucket,
extensibilidad (Telegram y evento nuevo sin tocar el núcleo) y API end-to-end.
