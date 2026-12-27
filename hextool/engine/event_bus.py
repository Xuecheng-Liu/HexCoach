"""Thread-safe pub/sub EventBroker bridging background worker threads to async SSE streams."""

from __future__ import annotations

import asyncio
import threading
from typing import Any


class EventBroker:
    """Fan-out event broker with bounded queues and drop-oldest backpressure."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[asyncio.Queue[dict[str, Any]], asyncio.AbstractEventLoop] = {}
        self._total_published: int = 0

    def subscribe(
        self,
        loop: asyncio.AbstractEventLoop,
        maxsize: int = 32,
    ) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max(1, int(maxsize)))
        with self._lock:
            self._subscribers[queue] = loop
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.pop(queue, None)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    @property
    def total_published(self) -> int:
        with self._lock:
            return self._total_published

    def publish(self, event_type: str, payload: dict[str, Any]) -> int:
        """Broadcast an event to all active subscribers. Returns count notified."""
        message = {"event": event_type, "data": payload}
        with self._lock:
            self._total_published += 1
            subs = list(self._subscribers.items())

        delivered = 0
        dead_queues: list[asyncio.Queue[dict[str, Any]]] = []

        def _enqueue(q: asyncio.Queue[dict[str, Any]], item: dict[str, Any]) -> None:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(item)
            except asyncio.QueueFull:
                pass

        for queue, loop in subs:
            if loop.is_closed():
                dead_queues.append(queue)
                continue
            try:
                loop.call_soon_threadsafe(_enqueue, queue, message)
                delivered += 1
            except RuntimeError:
                dead_queues.append(queue)

        if dead_queues:
            with self._lock:
                for q in dead_queues:
                    self._subscribers.pop(q, None)

        return delivered

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "subscribers": len(self._subscribers),
                "total_published": self._total_published,
            }
