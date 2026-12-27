"""Vision / OCR screenshot scanning routes."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from ...domain import Base64ImageRequest, VisionScanResponse
from ...engine import AppController
from ..deps import MAX_UPLOAD_IMAGE_BYTES, get_controller


def build_vision_router(lan_guard: Callable[[Any], None]) -> APIRouter:
    router = APIRouter(prefix="/api/vision", tags=["vision"])

    @router.post("/scan-now", response_model=VisionScanResponse, dependencies=[Depends(lan_guard)])
    def scan_screen_now(ctrl: AppController = Depends(get_controller)) -> dict[str, Any]:
        with ctrl._lock:
            mon_idx = ctrl.monitor_index
        res = ctrl.detector.scan_live_screen(
            monitor_index=mon_idx,
            fallback_to_monitor=True,
            force_full_scan=True,
        )
        matched = res.get("matched_ids") or []
        with ctrl._lock:
            ctrl.ocr_status["last_mode"] = res.get("mode", "manual")
            ctrl.ocr_status["source"] = res.get("source", "manual")
            ctrl.ocr_status["last_raw_texts"] = res.get("raw_texts") or []
        if matched:
            ctrl.ingest_detected_cards(matched)
        with ctrl._lock:
            ctrl.bump()
        ctrl.publish_state_changed("vision_scan")
        snap = ctrl.get_snapshot()
        return {"scan": res, "snapshot": snap}

    @router.post("/upload", response_model=VisionScanResponse)
    async def analyze_uploaded_screenshot(
        file: UploadFile = File(...),
        ctrl: AppController = Depends(get_controller),
    ) -> dict[str, Any]:
        raw = await file.read(MAX_UPLOAD_IMAGE_BYTES + 1)
        if len(raw) > MAX_UPLOAD_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Image too large (max 15 MB)")
        res = await asyncio.to_thread(ctrl.detector.analyze_image_bytes, raw)
        matched = res.get("matched_ids") or []
        with ctrl._lock:
            ctrl.ocr_status["last_mode"] = res.get("mode", "upload")
            ctrl.ocr_status["source"] = "uploaded_image"
            ctrl.ocr_status["last_raw_texts"] = res.get("raw_texts") or []
        if matched:
            ctrl.ingest_detected_cards(matched)
        with ctrl._lock:
            ctrl.bump()
        ctrl.publish_state_changed("vision_upload")
        snap = ctrl.get_snapshot()
        return {"scan": res, "snapshot": snap}

    @router.post("/paste", response_model=VisionScanResponse)
    async def analyze_pasted_screenshot(
        req: Base64ImageRequest,
        ctrl: AppController = Depends(get_controller),
    ) -> dict[str, Any]:
        b64 = req.image_base64.strip()
        if "," in b64 and b64.lower().startswith("data:"):
            b64 = b64.split(",", 1)[1]
        if len(b64) > int(MAX_UPLOAD_IMAGE_BYTES * 1.4):
            raise HTTPException(status_code=413, detail="Image too large (max 15 MB)")
        try:
            raw = base64.b64decode(b64)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 image: {exc}") from exc
        if len(raw) > MAX_UPLOAD_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Image too large (max 15 MB)")
        res = await asyncio.to_thread(ctrl.detector.analyze_image_bytes, raw)
        matched = res.get("matched_ids") or []
        with ctrl._lock:
            ctrl.ocr_status["last_mode"] = res.get("mode", "paste")
            ctrl.ocr_status["source"] = "pasted_image"
            ctrl.ocr_status["last_raw_texts"] = res.get("raw_texts") or []
        if matched:
            ctrl.ingest_detected_cards(matched)
        with ctrl._lock:
            ctrl.bump()
        ctrl.publish_state_changed("vision_paste")
        snap = ctrl.get_snapshot()
        return {"scan": res, "snapshot": snap}

    return router
