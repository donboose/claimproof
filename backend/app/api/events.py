"""Server-sent events so the coordinator desk updates live when the doctor answers in another tab."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..services.events import broadcaster

router = APIRouter(prefix="/api", tags=["events"])


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    sub = broadcaster.subscribe()
    _, queue = sub

    async def stream():
        try:
            yield "retry: 2000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"data: {message}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            broadcaster.unsubscribe(sub)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
