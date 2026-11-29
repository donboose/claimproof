"""In-process pub/sub for server-sent events. Safe to publish from sync (threadpool) request handlers."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any


class Broadcaster:
    def __init__(self) -> None:
        self._subs: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]] = set()
        self._lock = threading.Lock()

    def subscribe(self) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]:
        sub = (asyncio.get_running_loop(), asyncio.Queue(maxsize=200))
        with self._lock:
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]) -> None:
        with self._lock:
            self._subs.discard(sub)

    def publish(self, event_type: str, **data: Any) -> None:
        message = json.dumps({"type": event_type, **data}, default=str)
        with self._lock:
            subs = list(self._subs)
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(_put_nowait, queue, message)
            except RuntimeError:  # loop closed
                self.unsubscribe((loop, queue))


def _put_nowait(queue: asyncio.Queue[str], message: str) -> None:
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
    queue.put_nowait(message)


broadcaster = Broadcaster()
