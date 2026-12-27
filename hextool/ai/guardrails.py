"""Output parsing and anti-hallucination guardrails for AI tactical advice."""

from __future__ import annotations

import json
import re
from typing import Any

_VALID_TONES = frozenset({"good", "warn", "danger"})
_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

_PURE_AP_ITEM_PATTERNS: tuple[str, ...] = (
    "中娅沙漏", "金身", "灭世者的死亡之帽", "大帽", "虚空之杖", "法穿棒",
    "影焰", "兰德里的折磨", "卢登", "zhonya", "rabadon", "void staff",
    "shadowflame", "luden",
)
_AP_CONVERSION_MARKERS: tuple[str, ...] = (
    "法术强度", "转化为法", "法强", "ap conversion", "adapt",
)


def smart_trim(text: str, max_len: int) -> str:
    s = (text or "").strip()
    if len(s) <= max_len:
        return s
    half = max_len // 2
    window = s[:max_len]
    cut = -1
    for sep in ("。", "！", "？", "；", "，", ".", "!", "?", ";", ","):
        idx = window.rfind(sep)
        if idx >= half and idx > cut:
            cut = idx
    if cut >= half:
        return window[: cut + 1].strip()
    return window[: max(1, max_len - 1)].rstrip() + "…"


def is_pure_ad_context(context: dict[str, Any] | None) -> bool:
    if not isinstance(context, dict):
        return False
    if str(context.get("dmg") or "").strip().upper() != "AD":
        return False
    if "AP" in str(context.get("style") or "").upper():
        return False
    for p in context.get("picked") or []:
        if not isinstance(p, dict):
            continue
        blob = f"{p.get('name', '')} {p.get('desc', '')}".lower()
        if any(mk in blob for mk in _AP_CONVERSION_MARKERS):
            return False
    return True


def extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = (raw_text or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = _JSON_BLOCK_RE.search(text)
    if m:
        try:
            obj = json.loads(m.group(1))
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
    return None


def validate_item_advice(
    raw: dict[str, Any],
    legal_ids: set[str],
    context: dict[str, Any] | None = None,
    flags_out: list[str] | None = None,
) -> dict[str, Any]:
    rec_id = str(raw.get("recommended_item_id") or "").strip()
    override = bool(raw.get("override_statistical", False))
    if rec_id and rec_id not in legal_ids:
        if flags_out is not None:
            flags_out.append(f"blocked_illegal_item:{rec_id}")
        rec_id = ""
        override = False
    elif not rec_id:
        override = False

    headline = smart_trim(str(raw.get("headline") or ""), 48)
    reasoning = smart_trim(str(raw.get("reasoning") or ""), 220)
    macro_plan = smart_trim(str(raw.get("macro_plan") or ""), 100)

    if macro_plan and is_pure_ad_context(context):
        mp_low = macro_plan.lower()
        if any(pat in mp_low for pat in _PURE_AP_ITEM_PATTERNS):
            macro_plan = ""
            if flags_out is not None:
                flags_out.append("stripped_ap_macro_on_ad_hero")

    return {
        "recommended_item_id": rec_id or None,
        "override_statistical": override,
        "headline": headline,
        "reasoning": reasoning,
        "macro_plan": macro_plan,
    }


def validate_augment_advice(
    raw: dict[str, Any],
    legal_ids: set[str],
    context: dict[str, Any] | None = None,
    flags_out: list[str] | None = None,
) -> dict[str, Any]:
    cand_stats: dict[str, dict[str, Any]] = {}
    for c in (context or {}).get("candidates") or []:
        if isinstance(c, dict) and c.get("augment_id") is not None:
            cand_stats[str(c["augment_id"])] = c

    notes_out: list[dict[str, str]] = []
    for entry in raw.get("card_notes") or []:
        if not isinstance(entry, dict):
            continue
        aid = str(entry.get("augment_id") or "").strip()
        if aid not in legal_ids:
            if aid and flags_out is not None:
                flags_out.append(f"blocked_illegal_aug:{aid}")
            continue
        tone = str(entry.get("tone") or "warn").strip().lower()
        if tone not in _VALID_TONES:
            tone = "warn"
        meta = cand_stats.get(aid) or {}
        wr_val = meta.get("wr")
        try:
            wr_num = float(wr_val) if wr_val is not None else None
        except (TypeError, ValueError):
            wr_num = None
        try:
            games_num = int(meta.get("games") or 0)
        except (TypeError, ValueError):
            games_num = 0
        if (
            tone == "good"
            and not bool(meta.get("unseen"))
            and games_num >= 1000
            and wr_num is not None
            and wr_num < 0.48
        ):
            tone = "warn"
            if flags_out is not None:
                flags_out.append(f"downgraded_weak_good:{aid}")
        notes_out.append({
            "augment_id": aid,
            "badge": smart_trim(str(entry.get("badge") or "AI提示"), 16),
            "tone": tone,
            "note": smart_trim(str(entry.get("note") or ""), 90),
        })
    return {
        "summary": smart_trim(str(raw.get("summary") or ""), 140),
        "card_notes": notes_out,
    }
