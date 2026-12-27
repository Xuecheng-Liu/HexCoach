"""AI advisor configuration, Ollama discovery, connection test, and trigger routes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from ...ai_advisor import validate_ai_base_url
from ...domain import (
    AIAnalyzeRequest,
    AIAnalyzeResponse,
    AIConfigUpdateRequest,
    AIConfigUpdateResponse,
    AIPublicConfigModel,
    AITestRequest,
    AITestResponse,
    OllamaModelsResponse,
)
from ...engine import AppController
from ..deps import get_controller


def build_ai_router(lan_guard: Callable[[Any], None]) -> APIRouter:
    router = APIRouter(prefix="/api/ai", tags=["ai"])

    @router.get("/config", response_model=AIPublicConfigModel)
    def get_ai_config(ctrl: AppController = Depends(get_controller)) -> dict[str, Any]:
        return ctrl.ai_advisor.get_public_config()

    @router.get("/ollama/models", response_model=OllamaModelsResponse, dependencies=[Depends(lan_guard)])
    async def list_ollama_models(
        base_url: str = "",
        ctrl: AppController = Depends(get_controller),
    ) -> dict[str, Any]:
        try:
            models = await asyncio.to_thread(ctrl.ai_advisor.list_ollama_models, base_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"models": models}

    @router.post("/config", response_model=AIConfigUpdateResponse, dependencies=[Depends(lan_guard)])
    def update_ai_config(
        req: AIConfigUpdateRequest,
        ctrl: AppController = Depends(get_controller),
    ) -> dict[str, Any]:
        try:
            cfg = ctrl.ai_advisor.update_config(req.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snap = ctrl.get_snapshot()
        return {"config": cfg, "snapshot": snap}

    @router.post("/test", response_model=AITestResponse, dependencies=[Depends(lan_guard)])
    async def test_ai_connection(
        req: AITestRequest | None = Body(default=None),
        ctrl: AppController = Depends(get_controller),
    ) -> dict[str, Any]:
        ov = req.model_dump(exclude_none=True) if req is not None else None
        if ov and ov.get("base_url"):
            try:
                validate_ai_base_url(
                    str(ov["base_url"]),
                    str(ov.get("provider") or ctrl.ai_advisor.get_public_config().get("provider") or "gemini"),
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            return await asyncio.to_thread(ctrl.ai_advisor.test_connection, ov, ctrl.ui_lang)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/analyze", response_model=AIAnalyzeResponse)
    def analyze_with_ai(
        req: AIAnalyzeRequest | None = Body(default=None),
        ctrl: AppController = Depends(get_controller),
    ) -> dict[str, Any]:
        if not ctrl.ai_advisor.is_ready():
            raise HTTPException(status_code=400, detail="请先在「AI 参谋」设置中启用 AI（云端模式需填写 API Key）")
        scope = req.scope if req is not None else "items"
        force = bool(req.force) if req is not None else True
        submitted = {"items": False, "augments": False}
        if scope in ("items", "both"):
            submitted["items"] = ctrl.trigger_ai_item_review(force=force)
        if scope in ("augments", "both"):
            submitted["augments"] = ctrl.trigger_ai_augment_review(force=force)
        snap = ctrl.get_snapshot()
        return {"submitted": submitted, "snapshot": snap}

    return router
