"""Voice pack listing, audio playback, and pack build routes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from ...domain import BuildVoicePackRequest, VoiceBuildResponse
from ...engine import AppController
from ...voice_engine import is_safe_augment_id
from ..deps import get_controller


def build_voice_router(lan_guard: Callable[[Any], None]) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["voice"])

    @router.get("/voices")
    def list_voices(ctrl: AppController = Depends(get_controller)) -> dict[str, Any]:
        with ctrl._lock:
            vid = ctrl.voice_id
            live_fb = ctrl.live_tts_fallback
            cur_store = ctrl.store
        return ctrl.voice_mgr.get_status(
            selected_voice_id=vid,
            live_tts_fallback=live_fb,
            store=cur_store,
        )

    @router.get("/voice/audio")
    async def get_voice_audio(
        voice_id: str = "",
        text: str = "",
        action_text: str = "",
        augment_id: str = "",
        augment_name: str = "",
        allow_live: bool | None = None,
        ctrl: AppController = Depends(get_controller),
    ) -> Response:
        clean_aug_id = augment_id.strip()
        if clean_aug_id and not is_safe_augment_id(clean_aug_id):
            raise HTTPException(status_code=400, detail="Invalid augment_id")
        with ctrl._lock:
            vid = ctrl.voice_mgr.get_valid_voice_id(voice_id or ctrl.voice_id)
            use_live = ctrl.live_tts_fallback if allow_live is None else bool(allow_live)
        if vid == "browser":
            return Response(status_code=204)
        wav_bytes = await asyncio.to_thread(
            ctrl.voice_mgr.resolve_audio,
            vid,
            text,
            action_text,
            clean_aug_id,
            augment_name,
            use_live,
        )
        if not wav_bytes:
            return Response(status_code=204)
        return Response(content=wav_bytes, media_type="audio/wav")

    @router.post("/voice/build-pack", response_model=VoiceBuildResponse, dependencies=[Depends(lan_guard)])
    def build_voice_pack(
        req: BuildVoicePackRequest,
        ctrl: AppController = Depends(get_controller),
    ) -> dict[str, Any]:
        with ctrl._lock:
            cur_store = ctrl.store
            locale = ctrl.client_locale
        try:
            job = ctrl.voice_mgr.start_pack_build(
                voice_id=req.voice_id,
                store=cur_store,
                client_locale=locale,
                mode=req.mode,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        with ctrl._lock:
            ctrl.bump()
        ctrl.publish_state_changed("voice_build_started")
        snap = ctrl.get_snapshot()
        return {"job": job, "snapshot": snap}

    @router.post("/voice/stop-build", response_model=VoiceBuildResponse, dependencies=[Depends(lan_guard)])
    def stop_voice_pack_build(ctrl: AppController = Depends(get_controller)) -> dict[str, Any]:
        job = ctrl.voice_mgr.stop_pack_build()
        with ctrl._lock:
            ctrl.bump()
        ctrl.publish_state_changed("voice_build_stopped")
        snap = ctrl.get_snapshot()
        return {"job": job, "snapshot": snap}

    return router
