"""Server-Sent Events (SSE) stream pushing real-time state updates to Dashboard & Overlay."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from ...domain import StateEventPayload
from ...engine import AppController
from ..deps import get_controller

router = APIRouter(prefix="/api", tags=["events"])


def _format_sse(event_type: str, data: dict[str, Any]) -> str:
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event_type}\ndata: {body}\n\n"


@router.get("/events")
async def stream_events(
    request: Request,
    include_snapshot: bool = True,
    heartbeat_sec: float = 15.0,
    max_events: int | None = None,
    ctrl: AppController = Depends(get_controller),
) -> StreamingResponse:
    """Stream real-time `snapshot` and state change events over SSE."""
    hb = max(1.0, min(60.0, float(heartbeat_sec)))
    limit = max(1, int(max_events)) if max_events is not None else None
    loop = asyncio.get_running_loop()
    queue = ctrl.events.subscribe(loop)

    async def _gen() -> AsyncIterator[str]:
        sent = 0
        try:
            snap = await asyncio.to_thread(ctrl.get_snapshot)
            initial = StateEventPayload(
                event="snapshot",
                version=int(snap["version"]),
                announce_seq=int(snap["announce_seq"]),
                selection_active=bool((snap.get("round_state") or {}).get("selection_active")),
                phase=str((snap.get("game_status") or {}).get("phase") or "Offline"),
                ts=round(time.time(), 3),
                snapshot=snap if include_snapshot else None,
            ).model_dump()
            yield _format_sse("snapshot", initial)
            sent += 1
            if limit is not None and sent >= limit:
                return

            while not ctrl._stop_event.is_set():
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=hb)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue

                evt_type = str(msg.get("event") or "state_changed")
                meta = dict(msg.get("data") or {})
                snap_data = await asyncio.to_thread(ctrl.get_snapshot) if include_snapshot else None
                payload = StateEventPayload(
                    event=evt_type,
                    version=int(meta.get("version") or (snap_data["version"] if snap_data else 0)),
                    announce_seq=int(meta.get("announce_seq") or (snap_data["announce_seq"] if snap_data else 0)),
                    selection_active=bool(
                        meta.get("selection_active")
                        if "selection_active" in meta
                        else ((snap_data or {}).get("round_state") or {}).get("selection_active", False)
                    ),
                    phase=str(
                        meta.get("phase")
                        or ((snap_data or {}).get("game_status") or {}).get("phase")
                        or "Offline"
                    ),
                    ts=float(meta.get("ts") or round(time.time(), 3)),
                    snapshot=snap_data,
                ).model_dump()
                yield _format_sse(evt_type, payload)
                sent += 1
                if limit is not None and sent >= limit:
                    break
        finally:
            ctrl.events.unsubscribe(queue)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
