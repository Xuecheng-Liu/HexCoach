"""Health probe (`/healthz`) and LAN-guarded runtime diagnostics routes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends

from ... import __version__
from ...domain import DiagnosticsResponse, HealthResponse
from ...engine import AppController
from ..deps import get_controller


def build_health_router(lan_guard: Callable[[Any], None]) -> APIRouter:
    router = APIRouter(tags=["health"])

    @router.get("/healthz", response_model=HealthResponse)
    def healthz(ctrl: AppController = Depends(get_controller)) -> dict[str, Any]:
        with ctrl._lock:
            cat_ver = ctrl.catalog_version
            patch = str(ctrl.store.latest.get("patch", ""))
        return {
            "status": "ok",
            "version": __version__,
            "uptime_sec": ctrl.metrics.uptime_sec,
            "catalog_version": cat_ver,
            "dataset_patch": patch,
        }

    @router.get("/api/diagnostics", response_model=DiagnosticsResponse, dependencies=[Depends(lan_guard)])
    def diagnostics(ctrl: AppController = Depends(get_controller)) -> dict[str, Any]:
        return ctrl.get_diagnostics()

    return router
