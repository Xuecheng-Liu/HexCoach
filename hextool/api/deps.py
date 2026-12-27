"""Shared FastAPI dependencies and security guards."""

from __future__ import annotations

import secrets
from collections.abc import Callable

from fastapi import HTTPException, Request

from ..engine import AppController

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
MAX_UPLOAD_IMAGE_BYTES = 15 * 1024 * 1024


def get_controller(request: Request) -> AppController:
    return request.app.state.controller


def make_lan_guard(effective_lan_token: str | None) -> Callable[[Request], None]:
    """Allow localhost/testclient unconditionally; require `X-HexCoach-Token` for LAN admin calls."""

    def _require_local_or_lan_token(request: Request) -> None:
        client = request.client
        if client is None or client.host in LOOPBACK_HOSTS:
            return
        provided = request.headers.get("X-HexCoach-Token", "")
        if effective_lan_token and provided and secrets.compare_digest(provided, effective_lan_token):
            return
        raise HTTPException(
            status_code=403,
            detail="Admin endpoint restricted to localhost (configure HEXCOACH_LAN_TOKEN for LAN access)",
        )

    return _require_local_or_lan_token
