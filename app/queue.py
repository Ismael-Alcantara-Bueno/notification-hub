"""Queue abstraction. In-memory for the PoC; swap for SQS/RabbitMQ/Kafka in prod
by implementing the same interface."""
from __future__ import annotations

import asyncio
from typing import Protocol

from app.domain import DeliveryJob


class JobQueue(Protocol):
    async def enqueue(self, job: DeliveryJob, delay: float = 0) -> None: ...
    async def dequeue(self) -> DeliveryJob: ...
    def ack(self) -> None: ...
    async def join(self) -> None: ...


class InMemoryQueue:
    """asyncio queue + delayed re-delivery (like SQS visibility timeout).
    `join()` waits until every job, including scheduled retries, is acked."""

    def __init__(self) -> None:
        self._q: asyncio.Queue[DeliveryJob] = asyncio.Queue()
        self._pending = 0
        self._idle = asyncio.Event()
        self._idle.set()
        self._timers: set[asyncio.Task] = set()

    def _inc(self) -> None:
        self._pending += 1
        self._idle.clear()

    async def enqueue(self, job: DeliveryJob, delay: float = 0) -> None:
        self._inc()
        if delay <= 0:
            await self._q.put(job)
            return

        async def later() -> None:
            await asyncio.sleep(delay)
            await self._q.put(job)

        t = asyncio.create_task(later())
        self._timers.add(t)
        t.add_done_callback(self._timers.discard)

    async def dequeue(self) -> DeliveryJob:
        return await self._q.get()

    def ack(self) -> None:
        self._pending -= 1
        if self._pending == 0:
            self._idle.set()

    async def join(self) -> None:
        await self._idle.wait()


class DeadLetterQueue:
    def __init__(self) -> None:
        self.items: list[DeliveryJob] = []

    async def put(self, job: DeliveryJob) -> None:
        self.items.append(job)
