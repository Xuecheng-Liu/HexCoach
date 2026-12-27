"""FastAPI application factory wiring routers, OpenAPI contracts, SSE, and static assets."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import HexCoachSettings
from ..data_store import DataStore
from ..domain import ErrorResponse
from ..engine import AppController
from .deps import make_lan_guard
from .routers import data as data_router
from .routers import events as events_router
from .routers import state as state_router
from .routers.ai import build_ai_router
from .routers.health import build_health_router
from .routers.vision import build_vision_router
from .routers.voice import build_voice_router

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
DIST_DIR = STATIC_DIR / "dist"


def create_app(
    store: DataStore | None = None,
    start_workers: bool = True,
    lan_token: str | None = None,
    settings: HexCoachSettings | None = None,
) -> FastAPI:
    if store is not None:
        ds = store
    elif settings is not None and settings.cache_dir is not None:
        ds = DataStore(cache_dir=settings.cache_dir)
    else:
        ds = DataStore()
    ds.load_or_sync()
    ctrl = AppController(ds, start_workers=start_workers)

    raw_token = lan_token
    if raw_token is None and settings is not None:
        raw_token = settings.lan_token
    if raw_token is None:
        raw_token = os.getenv("HEXCOACH_LAN_TOKEN")
    effective_lan_token = raw_token or None
    lan_guard = make_lan_guard(effective_lan_token)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ctrl.start()
        try:
            yield
        finally:
            ctrl.stop()

    app = FastAPI(
        title="HexCoach ARAM: Mayhem Assistant",
        version=__version__,
        lifespan=lifespan,
        responses={
            400: {"model": ErrorResponse, "description": "Bad Request"},
            403: {"model": ErrorResponse, "description": "Forbidden"},
            413: {"model": ErrorResponse, "description": "Payload Too Large"},
        },
    )
    app.state.controller = ctrl
    app.state.store = ds

    @app.exception_handler(HTTPException)
    async def _http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        body = ErrorResponse(
            error_code=f"http_{exc.status_code}",
            detail=str(exc.detail),
            status_code=exc.status_code,
        ).model_dump()
        return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)

    @app.get("/")
    def index_page() -> FileResponse:
        dist_index = DIST_DIR / "index.html"
        if dist_index.is_file():
            return FileResponse(dist_index)
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/overlay")
    def overlay_page() -> FileResponse:
        dist_overlay = DIST_DIR / "overlay.html"
        if dist_overlay.is_file():
            return FileResponse(dist_overlay)
        raise HTTPException(status_code=404, detail="Overlay UI not built (run: npm --prefix frontend run build)")

    app.include_router(build_health_router(lan_guard))
    app.include_router(state_router.router)
    app.include_router(events_router.router)
    app.include_router(build_vision_router(lan_guard))
    app.include_router(build_voice_router(lan_guard))
    app.include_router(build_ai_router(lan_guard))
    app.include_router(data_router.router)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app
