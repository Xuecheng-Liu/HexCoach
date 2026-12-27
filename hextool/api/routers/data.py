"""Dataset incremental sync route."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from ...domain import DataSyncResponse, SyncDataRequest
from ...engine import AppController
from ..deps import get_controller

router = APIRouter(prefix="/api/data", tags=["data"])


@router.post("/sync", response_model=DataSyncResponse)
async def trigger_data_sync(
    request: Request,
    req: SyncDataRequest | None = Body(default=None),
    ctrl: AppController = Depends(get_controller),
) -> dict[str, Any]:
    force = bool(req.force) if req is not None else False
    info = await asyncio.to_thread(ctrl.perform_data_sync, force, True)
    request.app.state.store = ctrl.store
    snap = ctrl.get_snapshot()
    return {"sync": info, "snapshot": snap}
