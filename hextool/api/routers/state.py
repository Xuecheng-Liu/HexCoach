"""State, catalog, augment pick, and preset routes."""

from __future__ import annotations

from typing import Any

import mss
from fastapi import APIRouter, Depends, HTTPException

from ...domain import (
    CatalogResponse,
    PickAugmentRequest,
    StateSnapshotResponse,
    StateUnchangedResponse,
    UpdateStateRequest,
)
from ...engine import AppController
from ..deps import get_controller

router = APIRouter(prefix="/api", tags=["state"])


@router.get("/catalog", response_model=CatalogResponse)
def get_catalog(ctrl: AppController = Depends(get_controller)) -> dict[str, Any]:
    with ctrl._lock:
        cur_store = ctrl.store
        cat_ver = ctrl.catalog_version
    heroes_list = sorted(
        [
            {
                "id": h["id"],
                "alias": h["alias"],
                "name_en": h["name_en"],
                "name_cn": h["name_cn"],
                "name_my": h.get("name_my", h["name_cn"]),
                "name_tw": h.get("name_tw", h["name_cn"]),
                "title_cn": h["title_cn"],
                "icon": h["icon"],
                "damage_type": h["damage_type"],
                "is_tank": h["is_tank"],
                "win_rate": round(float(h["win_rate"]), 4),
                "keywords": h["keywords"],
            }
            for h in cur_store.heroes.values()
        ],
        key=lambda x: x["name_en"].lower(),
    )
    augments_list = sorted(
        [
            {
                "id": a["id"],
                "name_en": a["name_en"],
                "name_cn": a["name_cn"],
                "name_my": a.get("name_my", a["name_cn"]),
                "name_tw": a.get("name_tw", a["name_cn"]),
                "rarity": a["rarity"],
                "icon": a["icon"],
                "fallback_icon": a["fallback_icon"],
                "tag_labels": a["tag_labels"],
                "tag_labels_en": a.get("tag_labels_en") or a["tag_labels"],
                "in_current_stats": a["in_current_stats"],
            }
            for a in cur_store.augments.values()
        ],
        key=lambda x: (not x["in_current_stats"], x["name_en"].lower()),
    )
    monitors = []
    try:
        mss_cls = getattr(mss, "MSS", mss.mss)
        with mss_cls() as sct:
            for idx, m in enumerate(sct.monitors[1:], start=1):
                monitors.append({
                    "index": idx,
                    "label": f"显示器 #{idx} ({m['width']}x{m['height']})",
                })
    except Exception:
        monitors = [{"index": 1, "label": "显示器 #1"}]
    return {
        "catalog_version": cat_ver,
        "heroes": heroes_list,
        "augments": augments_list,
        "monitors": monitors,
    }


@router.get("/state", response_model=StateSnapshotResponse | StateUnchangedResponse)
def get_state(
    since_version: int = 0,
    ctrl: AppController = Depends(get_controller),
) -> dict[str, Any]:
    with ctrl._lock:
        if since_version and ctrl.version == since_version:
            return {"unchanged": True, "version": ctrl.version}
    return ctrl.get_snapshot()


@router.post("/state", response_model=StateSnapshotResponse)
def update_state(
    req: UpdateStateRequest,
    ctrl: AppController = Depends(get_controller),
) -> dict[str, Any]:
    with ctrl._lock:
        cur_store = ctrl.store
        if req.my_hero_id is not None:
            hid = cur_store.resolve_hero_id(req.my_hero_id)
            if not hid:
                raise HTTPException(status_code=400, detail=f"Unknown hero: {req.my_hero_id}")
            ctrl.my_hero_id = hid
        if req.ally_ids is not None:
            resolved = []
            for x in req.ally_ids[:4]:
                hid = cur_store.resolve_hero_id(x)
                if hid and hid != ctrl.my_hero_id and hid not in resolved:
                    resolved.append(hid)
            ctrl.ally_ids = resolved
        if req.enemy_ids is not None:
            resolved_e = []
            for x in req.enemy_ids[:5]:
                hid = cur_store.resolve_hero_id(x)
                if hid and hid not in resolved_e:
                    resolved_e.append(hid)
            ctrl.enemy_ids = resolved_e
        if req.choice_augment_ids is not None:
            new_choices = [str(a) for a in req.choice_augment_ids[:4] if str(a) in cur_store.augments]
            ctrl.choice_augment_ids = new_choices
            if req.slot_rerolled is None:
                ctrl.slot_rerolled = [False] * len(new_choices)
                ctrl.rerolls_left = len(new_choices)
            ctrl.round_seen_augments = list(new_choices)
        if req.slot_rerolled is not None:
            ctrl.slot_rerolled = [bool(x) for x in req.slot_rerolled[: len(ctrl.choice_augment_ids)]]
            ctrl.rerolls_left = sum(1 for u in ctrl.slot_rerolled if not u)
        if req.picked_augment_ids is not None:
            seen_p: list[str] = []
            for a in req.picked_augment_ids[:6]:
                sa = str(a)
                if sa in cur_store.augments and sa not in seen_p:
                    seen_p.append(sa)
            ctrl.picked_augment_ids = seen_p
        if req.rerolls_left is not None:
            ctrl.rerolls_left = max(0, min(10, int(req.rerolls_left)))
            if req.slot_rerolled is None and req.rerolls_left == 0:
                ctrl.slot_rerolled = [True] * len(ctrl.choice_augment_ids)
            elif req.slot_rerolled is None and req.rerolls_left >= len(ctrl.choice_augment_ids):
                ctrl.slot_rerolled = [False] * len(ctrl.choice_augment_ids)
        if req.band is not None and req.band in ("all", "high", "mid", "casual"):
            ctrl.band = req.band
        if req.client_locale is not None and req.client_locale in ("zh_MY", "zh_TW", "zh_CN", "en_US"):
            ctrl.client_locale = req.client_locale
        if req.ui_lang is not None and req.ui_lang in ("zh", "en"):
            ctrl.ui_lang = req.ui_lang
            ctrl._ui_lang_explicit = True
            ctrl._save_user_prefs()
        if req.auto_sync_game is not None:
            ctrl.auto_sync_game = bool(req.auto_sync_game)
        if req.auto_ocr is not None:
            ctrl.auto_ocr = bool(req.auto_ocr)
        if req.auto_record_pick is not None:
            ctrl.auto_record_pick = bool(req.auto_record_pick)
        if req.scan_monitor_fallback is not None:
            ctrl.scan_monitor_fallback = bool(req.scan_monitor_fallback)
        if req.monitor_index is not None:
            ctrl.monitor_index = max(1, int(req.monitor_index))
        prefs_dirty = False
        if req.voice_id is not None:
            ctrl.voice_id = ctrl.voice_mgr.get_valid_voice_id(req.voice_id)
            prefs_dirty = True
        if req.voice_speed is not None:
            ctrl.voice_speed = max(0.75, min(1.35, float(req.voice_speed)))
            prefs_dirty = True
        if req.live_tts_fallback is not None:
            ctrl.live_tts_fallback = bool(req.live_tts_fallback)
            prefs_dirty = True
        if prefs_dirty:
            ctrl._save_user_prefs()
        ctrl.bump()
    ctrl.publish_state_changed("state_changed")
    return ctrl.get_snapshot()


@router.post("/pick", response_model=StateSnapshotResponse)
def pick_augment(
    req: PickAugmentRequest,
    ctrl: AppController = Depends(get_controller),
) -> dict[str, Any]:
    aid = str(req.augment_id)
    with ctrl._lock:
        if aid not in ctrl.store.augments:
            raise HTTPException(status_code=400, detail=f"Unknown augment: {aid}")
        if aid not in ctrl.picked_augment_ids and len(ctrl.picked_augment_ids) < 6:
            ctrl.picked_augment_ids.append(aid)
        if req.clear_choices:
            ctrl.choice_augment_ids = []
        ctrl.bump()
    ctrl.publish_state_changed("augment_picked")
    snap = ctrl.get_snapshot()
    if ctrl.ai_advisor.is_ready():
        ctrl.trigger_ai_item_review(force=False, auto_reason="augment_pick")
    return snap


@router.post("/preset/{preset_key}", response_model=StateSnapshotResponse)
def apply_preset(
    preset_key: str,
    ctrl: AppController = Depends(get_controller),
) -> dict[str, Any]:
    try:
        return ctrl.load_preset(preset_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
