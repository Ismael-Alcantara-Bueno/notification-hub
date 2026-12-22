"""Core: routing (fan-out) + delivery workers. Depends only on abstractions."""
from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass

from app.channels.base import NotifierRegistry
from app.domain import DeliveryJob, DeliveryStatus, PermanentError, TransientError
from app.events.base import EventRegistry
from app.queue import DeadLetterQueue, JobQueue
from app.resilience import RetryPolicy, TokenBucket
from app.store import StatusStore

log = logging.getLogger(__name__)


class ValidationError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass
class DispatchResult:
    notification_id: str
    channels: list[str]
    duplicate: bool = False


class Dispatcher:
    def __init__(self, notifiers: NotifierRegistry, events: EventRegistry, queue: JobQueue,
                 dlq: DeadLetterQueue, store: StatusStore, retry: RetryPolicy | None = None):
        self.notifiers, self.events, self.queue = notifiers, events, queue
        self.dlq, self.store = dlq, store
        self.retry = retry or RetryPolicy()
        self._buckets: dict[str, TokenBucket] = {}
        self._workers: list[asyncio.Task] = []

    # ---------- ingress (sync part, inside the HTTP request) ----------
    async def dispatch(self, event_type: str, channels: list[str], payload: dict,
                       idempotency_key: str | None = None) -> DispatchResult:
        if idempotency_key and (existing := self.store.idempotent_lookup(idempotency_key)):
            rec = self.store.get(existing)
            return DispatchResult(existing, list(rec.channels), duplicate=True)

        errors = []
        if event_type not in self.events:
            errors.append(f"unknown event_type '{event_type}'. Known: {self.events.names()}")
        unknown = [c for c in channels if c not in self.notifiers]
        if unknown:
            errors.append(f"unknown channels {unknown}. Known: {self.notifiers.names()}")
        if errors:
            raise ValidationError(errors)

        try:
            message = self.events.render(event_type, payload)
        except KeyError as e:
            raise ValidationError([f"payload missing field {e} for {event_type}"]) from e

        for c in channels:
            missing = [f for f in self.notifiers.get(c).required_recipient_fields
                       if f not in message.recipient]
            if missing:
                errors.append(f"channel '{c}' requires payload fields {missing}")
        if errors:
            raise ValidationError(errors)

        notification_id = str(uuid.uuid4())
        self.store.create(notification_id, event_type, channels)
        if idempotency_key:
            self.store.remember(idempotency_key, notification_id)
        for c in channels:  # fan-out: one independent job per channel
            await self.queue.enqueue(DeliveryJob(notification_id, event_type, c, message))
        return DispatchResult(notification_id, channels)

    # ---------- delivery (async part, background workers) ----------
    def _bucket(self, channel: str) -> TokenBucket | None:
        rate = self.notifiers.get(channel).rate_per_second
        if rate is None:
            return None
        return self._buckets.setdefault(channel, TokenBucket(rate))

    async def process(self, job: DeliveryJob) -> None:
        job.attempt += 1
        notifier = self.notifiers.get(job.channel)
        try:
            if bucket := self._bucket(job.channel):
                await bucket.acquire()
            await notifier.send(job.message)
        except TransientError as e:
            job.last_error = str(e)
            if job.attempt >= self.retry.max_attempts:
                await self._dead_letter(job)
                return
            delay = max(e.retry_after or 0, self.retry.backoff(job.attempt))
            self.store.update(job.notification_id, job.channel, DeliveryStatus.RETRYING,
                              job.attempt, job.last_error)
            log.warning("retry %s/%s in %.2fs: %s", job.channel, job.attempt, delay, e)
            await self.queue.enqueue(job, delay=delay)
        except PermanentError as e:
            job.last_error = str(e)
            await self._dead_letter(job)
        except Exception as e:  # bug in a notifier must never kill the worker
            job.last_error = f"unexpected: {e!r}"
            log.exception("unexpected notifier error")
            await self._dead_letter(job)
        else:
            self.store.update(job.notification_id, job.channel, DeliveryStatus.SENT, job.attempt)

    async def _dead_letter(self, job: DeliveryJob) -> None:
        await self.dlq.put(job)
        self.store.update(job.notification_id, job.channel, DeliveryStatus.FAILED,
                          job.attempt, job.last_error)
        log.error("DLQ %s/%s: %s", job.channel, job.notification_id, job.last_error)

    async def _worker(self) -> None:
        while True:
            job = await self.queue.dequeue()
            try:
                await self.process(job)
            finally:
                self.queue.ack()

    def start(self, concurrency: int = 4) -> None:
        self._workers = [asyncio.create_task(self._worker()) for _ in range(concurrency)]

    async def stop(self) -> None:
        for w in self._workers:
            w.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
