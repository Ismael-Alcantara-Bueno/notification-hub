import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Response, status

from app.channels import registry as notifiers
from app.dispatcher import Dispatcher, ValidationError
from app.events import events
from app.queue import DeadLetterQueue, InMemoryQueue
from app.schemas import DispatchAccepted, DispatchRequest
from app.store import StatusStore

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))


def build_dispatcher() -> Dispatcher:
    return Dispatcher(notifiers, events, InMemoryQueue(), DeadLetterQueue(), StatusStore())


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.dispatcher = build_dispatcher()
    app.state.dispatcher.start(int(os.getenv("WORKERS", "4")))
    yield
    await app.state.dispatcher.stop()


app = FastAPI(title="Notification Hub", version="1.0.0", lifespan=lifespan)


@app.post("/v1/notifications/dispatch", status_code=status.HTTP_202_ACCEPTED,
          response_model=DispatchAccepted)
async def dispatch(req: DispatchRequest, response: Response,
                   idempotency_key: str | None = Header(default=None)):
    d: Dispatcher = app.state.dispatcher
    try:
        r = await d.dispatch(req.event_type, req.channels, req.payload, idempotency_key)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors)
    if r.duplicate:
        response.status_code = status.HTTP_200_OK
    return DispatchAccepted(notification_id=r.notification_id, channels=r.channels,
                            status_url=f"/v1/notifications/{r.notification_id}")


@app.get("/v1/notifications/{notification_id}")
async def get_status(notification_id: str):
    rec = app.state.dispatcher.store.get(notification_id)
    if not rec:
        raise HTTPException(404, "notification not found")
    return {"notification_id": rec.notification_id, "event_type": rec.event_type,
            "channels": rec.channels}


@app.get("/health")
async def health():
    return {"status": "ok", "channels": notifiers.names(), "event_types": events.names()}
