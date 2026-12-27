"""Low-CPU NA English (and Bilingual) Augment Choice Screen Watcher.

Features:
- Finds the League of Legends game window (`RiotWindowClass`) on Windows with
  Per-Monitor DPI awareness so dual-monitor setups with mixed scaling work accurately.
- Single-threaded ONNX (`RapidOCR`) so background OCR never steals CPU frames from League.
- Two-tier screen analysis:
  1. Fast title-box thumbnail diff & recognition (~25-45ms only when pixels change; 0ms when static)
  2. Narrow horizontal band (`y = 0.24..0.62`) auto-discovery & calibration for 3-card or 4-card layouts
- Rejects Stat Anvils (`Tenacity Shard`, `Care Package`, etc.) automatically.
- Also exposes `analyze_image_bytes(raw_bytes)` so screenshots can be uploaded or pasted
  directly from Monitor #2 for instant testing or manual scan!
"""

from __future__ import annotations

import ctypes
import io
import logging
import re
import sys
import time
import unicodedata
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

import mss
import numpy as np
from PIL import Image
from rapidfuzz import fuzz, process

from .data_store import DataStore

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
GAME_CLASS = "RiotWindowClass"
GAME_TITLE = "League of Legends (TM) Client"

# Default 16:9 normalized card title boxes (x0, y0, x1, y1) calibrated from real 16:9 captures
DEFAULT_BOXES_3: list[tuple[float, float, float, float]] = [
    (0.2309, 0.3869, 0.3923, 0.4335),
    (0.4231, 0.3869, 0.5845, 0.4335),
    (0.6152, 0.3869, 0.7767, 0.4335),
]

BAND_REGION = (0.12, 0.24, 0.88, 0.62)  # x0, y0, x1, y1 of game client window
SHARD_SUFFIXES = ("shard", "shards", "碎片", "かけら")


def enable_dpi_awareness() -> None:
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


if IS_WINDOWS:
    enable_dpi_awareness()
    _u32 = ctypes.windll.user32
    _u32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    _u32.FindWindowW.restype = wintypes.HWND
    _u32.IsWindowVisible.argtypes = (wintypes.HWND,)
    _u32.IsWindowVisible.restype = wintypes.BOOL
    _u32.IsIconic.argtypes = (wintypes.HWND,)
    _u32.IsIconic.restype = wintypes.BOOL
    _u32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    _u32.GetClientRect.restype = wintypes.BOOL
    _u32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
    _u32.ClientToScreen.restype = wintypes.BOOL
    _u32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
    _u32.GetCursorPos.restype = wintypes.BOOL


@dataclass(frozen=True)
class WindowRect:
    left: int
    top: int
    width: int
    height: int


def get_league_game_rect() -> WindowRect | None:
    """Return physical screen coordinates of the League in-game client area, or None."""
    if not IS_WINDOWS:
        return None
    hwnd = _u32.FindWindowW(GAME_CLASS, None) or _u32.FindWindowW(None, GAME_TITLE)
    if not hwnd or not _u32.IsWindowVisible(hwnd) or _u32.IsIconic(hwnd):
        return None
    rc = wintypes.RECT()
    pt = wintypes.POINT(0, 0)
    if not _u32.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    if not _u32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    w = int(rc.right - rc.left)
    h = int(rc.bottom - rc.top)
    if w < 640 or h < 480:
        return None
    return WindowRect(left=int(pt.x), top=int(pt.y), width=w, height=h)


def get_cursor_rel_in_rect(rect: WindowRect | None) -> tuple[float, float] | None:
    """Read-only cursor coordinates normalized to [0..1] inside `rect`, or None if outside."""
    if not IS_WINDOWS or rect is None or rect.width <= 0 or rect.height <= 0:
        return None
    pt = wintypes.POINT(0, 0)
    if not _u32.GetCursorPos(ctypes.byref(pt)):
        return None
    rx = (int(pt.x) - rect.left) / float(rect.width)
    ry = (int(pt.y) - rect.top) / float(rect.height)
    if 0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0:
        return (rx, ry)
    return None


def hit_test_card_slot(
    rx: float,
    ry: float,
    boxes: list[tuple[float, float, float, float]],
) -> int | None:
    """Map normalized window cursor (rx, ry) to augment card body slot index (0..N-1).

    Excludes the reroll dice button area below each card (`ry > y1 + 0.28`) so
    clicking Reroll is not confused with clicking the card body itself.
    """
    if not boxes:
        return None
    centers = [(b[0] + b[2]) / 2.0 for b in boxes]
    if len(centers) >= 2:
        spacing = (centers[-1] - centers[0]) / float(len(centers) - 1)
    else:
        spacing = 0.192
    half_card_w = max(0.055, 0.43 * spacing)

    y0_mean = sum(b[1] for b in boxes) / len(boxes)
    y1_mean = sum(b[3] for b in boxes) / len(boxes)
    card_top = max(0.10, y0_mean - 0.21)
    card_bottom = min(0.76, y1_mean + 0.28)

    if not (card_top <= ry <= card_bottom):
        return None

    best_idx: int | None = None
    best_dist = half_card_w
    for idx, cx in enumerate(centers):
        dist = abs(rx - cx)
        if dist <= best_dist:
            best_dist = dist
            best_idx = idx
    return best_idx


_VARIANT_TRANS = str.maketrans("內別戶吳眞", "内别户吴真")


def _norm_ocr_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", text or "").translate(_VARIANT_TRANS).lower().strip()
    # Keep letters, digits, CJK; strip punctuation/spaces for robust matching
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s)


class AugmentNameMatcher:
    """Multilingual matcher mapping zh_MY / zh_TW / zh_CN / en_US OCR strings -> Augment ID."""

    def __init__(self, store: DataStore) -> None:
        self.store = store
        self.exact_map: dict[str, list[tuple[str, bool]]] = {}
        self.keys: list[str] = []
        self.key_meta: list[tuple[str, bool]] = []  # (aid, has_bang)
        self.shard_norms: set[str] = set()
        self._trad_trans = str.maketrans(store.trad_map or {})
        self.folded_exact: dict[str, str] = {}

        for sh in store.shards_all:
            ns = _norm_ocr_text(sh)
            if ns:
                self.shard_norms.add(ns)
                self.shard_norms.add(ns.translate(self._trad_trans))

        folded_owners: dict[str, set[str]] = {}
        active_folded_owners: dict[str, set[str]] = {}
        ordered_augs = sorted(
            store.augments.items(),
            key=lambda kv: (not bool(kv[1].get("in_current_stats")), int(kv[0]) if str(kv[0]).isdigit() else 99999),
        )
        for aid, aug in ordered_augs:
            is_active = bool(aug.get("in_current_stats"))
            names_for_aug = [
                aug.get("name_my", ""),
                aug.get("name_tw", ""),
                aug.get("name_cn", ""),
                aug.get("name_en", ""),
                *(aug.get("ocr_aliases") or []),
            ]
            seen_local: set[tuple[str, bool]] = set()
            for raw_name in names_for_aug:
                if not raw_name:
                    continue
                nk = _norm_ocr_text(raw_name)
                if not nk:
                    continue
                has_bang = ("!" in unicodedata.normalize("NFKC", raw_name))
                if (nk, has_bang) in seen_local:
                    continue
                seen_local.add((nk, has_bang))
                self.exact_map.setdefault(nk, []).append((aid, has_bang))
                self.keys.append(nk)
                self.key_meta.append((aid, has_bang))
                folded = nk.translate(self._trad_trans)
                folded_owners.setdefault(folded, set()).add(aid)
                if is_active:
                    active_folded_owners.setdefault(folded, set()).add(aid)

        skip_folded = {_norm_ocr_text(s).translate(self._trad_trans) for s in (store.trad_skip or [])}
        for fk, owners in folded_owners.items():
            if len(fk) < 2 or fk in skip_folded:
                continue
            if len(owners) == 1:
                self.folded_exact[fk] = next(iter(owners))
            elif len(active_folded_owners.get(fk) or ()) == 1:
                self.folded_exact[fk] = next(iter(active_folded_owners[fk]))
        for aid, exact_list in (store.augment_exact_aliases or {}).items():
            if aid not in store.augments:
                continue
            for alias in exact_list:
                fk = _norm_ocr_text(alias).translate(self._trad_trans)
                if len(fk) >= 2 and fk not in folded_owners and fk not in skip_folded:
                    self.folded_exact[fk] = aid

    def is_shard(self, text: str) -> bool:
        raw_low = (text or "").strip().lower()
        if any(raw_low.endswith(suf) for suf in SHARD_SUFFIXES):
            return True
        nk = _norm_ocr_text(text)
        if not nk:
            return False
        if nk in self.shard_norms:
            return True
        if len(nk) >= 6 and self.shard_norms:
            hit = process.extractOne(nk, self.shard_norms, scorer=fuzz.ratio)
            if hit and hit[1] >= 86:
                return True
        return False

    def match(self, text: str) -> tuple[str | None, float]:
        if not text or self.is_shard(text):
            return None, 0.0
        nk = _norm_ocr_text(text)
        if not nk:
            return None, 0.0
        has_bang = "!" in unicodedata.normalize("NFKC", text)

        if nk in self.exact_map:
            candidates = self.exact_map[nk]
            for aid, b in candidates:
                if b == has_bang:
                    return aid, 100.0
            return candidates[0][0], 100.0

        if len(nk) < 2 or not self.keys:
            return None, 0.0

        hit = process.extractOne(nk, self.keys, scorer=fuzz.ratio)
        if not hit:
            return None, 0.0
        matched_key, score, idx = hit

        # Allow OCR prefix/suffix noise on longer titles (e.g. "棱彩阶恶趣味" or "| Giant Slayer")
        if score < 76 and len(nk) > 3:
            hit_p = process.extractOne(nk, self.keys, scorer=fuzz.partial_ratio)
            if hit_p and hit_p[1] >= 90 and len(hit_p[0]) >= 3 and abs(len(hit_p[0]) - len(nk)) <= 3:
                matched_key, score, idx = hit_p

        min_req = 88.0 if (matched_key.isascii() and len(matched_key) <= 6) else 72.0
        if score < min_req:
            # Traditional-to-Simplified exact folded fallback (e.g. OCR read one trad char as simp)
            folded_hit = self.folded_exact.get(nk.translate(self._trad_trans))
            if folded_hit:
                return folded_hit, 100.0
            return None, float(score)

        aid, _ = self.key_meta[idx]
        if matched_key in self.exact_map and len(self.exact_map[matched_key]) > 1:
            for c_aid, c_bang in self.exact_map[matched_key]:
                if c_bang == has_bang:
                    return c_aid, float(score)
        return aid, float(score)


def _aspect_adjusted_boxes(width: int, height: int) -> list[tuple[float, float, float, float]]:
    k = (16.0 / 9.0) * height / max(1, width)
    return [
        (0.5 + (x0 - 0.5) * k, y0, 0.5 + (x1 - 0.5) * k, y1)
        for x0, y0, x1, y1 in DEFAULT_BOXES_3
    ]


class AugmentVisionDetector:
    """Stateful low-overhead detector for 3-card / 4-card augment choices."""

    def __init__(self, store: DataStore) -> None:
        self.store = store
        self.matcher = AugmentNameMatcher(store)
        self._ocr: Any = None
        self._calibrated_boxes: list[tuple[float, float, float, float]] | None = None
        self._calibrated_size: tuple[int, int] | None = None
        self._last_thumb: np.ndarray | None = None
        self._last_band_scan_at: float = 0.0
        self.last_detection: list[str] = []
        self.last_raw_texts: list[str] = []
        self.last_detected_at: float = 0.0

    def _get_ocr(self) -> Any:
        if self._ocr is None:
            from rapidocr import RapidOCR
            self._ocr = RapidOCR(
                params={
                    "EngineConfig.onnxruntime.intra_op_num_threads": 1,
                    "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                }
            )
        return self._ocr

    def rebuild_matcher(self) -> None:
        self.matcher = AugmentNameMatcher(self.store)

    def get_active_boxes(self, width: int = 1920, height: int = 1080) -> list[tuple[float, float, float, float]]:
        """Return calibrated normalized title boxes if available, else aspect-adjusted defaults."""
        if self._calibrated_boxes and self._calibrated_size == (width, height):
            return list(self._calibrated_boxes)
        if self._calibrated_boxes and self._calibrated_size:
            return list(self._calibrated_boxes)
        return _aspect_adjusted_boxes(width, height)

    def analyze_rgb_frame(self, rgb: np.ndarray, force_full_scan: bool = False) -> dict[str, Any]:
        """Analyze a full game window RGB numpy array and return matched augment IDs."""
        h, w = rgb.shape[:2]
        if w < 400 or h < 300:
            return {"matched_ids": [], "raw_texts": [], "mode": "too_small"}
        # Exclusive fullscreen often captures pure black frames via GDI
        if float(rgb[::4, ::4].std()) < 1.8:
            return {"matched_ids": [], "raw_texts": [], "mode": "black_fullscreen"}

        if self._calibrated_size != (w, h):
            self._calibrated_boxes = None
            self._calibrated_size = (w, h)
            self._last_thumb = None

        boxes = self._calibrated_boxes or _aspect_adjusted_boxes(w, h)

        # 1. Fast thumbnail diff check on title boxes (skip if static & not forced)
        crops: list[np.ndarray] = []
        for x0, y0, x1, y1 in boxes:
            px0, py0 = max(0, int(x0 * w)), max(0, int(y0 * h))
            px1, py1 = min(w, int(x1 * w)), min(h, int(y1 * h))
            if px1 > px0 + 10 and py1 > py0 + 6:
                crops.append(rgb[py0:py1, px0:px1])

        if len(crops) == len(boxes) and not force_full_scan:
            thumb = np.concatenate(
                [np.asarray(Image.fromarray(c).convert("L").resize((24, 8))) for c in crops],
                axis=1,
            ).astype(np.int16)
            if self._last_thumb is not None and self._last_thumb.shape == thumb.shape:
                diff = float(np.abs(thumb - self._last_thumb).mean())
                if diff < 2.2 and not (0 < len(self.last_detection) < 3):
                    return {
                        "matched_ids": list(self.last_detection),
                        "raw_texts": list(self.last_raw_texts),
                        "mode": "cached_unchanged",
                    }
            self._last_thumb = thumb

        ocr = self._get_ocr()

        # 2. Fast rec-only on calibrated / default title boxes
        fast_ids: list[str] = []
        fast_texts: list[str] = []
        shard_hits = 0
        for crop in crops:
            # Upscale/normalize height to ~48px for crisp recognition
            ch, cw = crop.shape[:2]
            if ch != 48 and ch > 4:
                new_w = max(32, int(round(cw * (48.0 / ch))))
                crop_in = np.asarray(Image.fromarray(crop).resize((new_w, 48), Image.Resampling.BILINEAR))
            else:
                crop_in = crop
            out = ocr(crop_in, use_det=False, use_cls=False, use_rec=True)
            txts = getattr(out, "txts", None) or ()
            scores = getattr(out, "scores", None) or ()
            txt = str(txts[0]).strip() if txts else ""
            conf = float(scores[0]) if scores else 0.0
            if txt and conf >= 0.55:
                fast_texts.append(txt)
                if self.matcher.is_shard(txt):
                    shard_hits += 1
                    continue
                aid, _ = self.matcher.match(txt)
                if aid and aid not in fast_ids:
                    fast_ids.append(aid)

        if shard_hits >= 2:
            self.last_detection = []
            self.last_raw_texts = fast_texts
            return {"matched_ids": [], "raw_texts": fast_texts, "mode": "stat_shard_ignored"}

        if len(fast_ids) >= 3:
            self.last_detection = fast_ids
            self.last_raw_texts = fast_texts
            self.last_detected_at = time.time()
            return {"matched_ids": fast_ids, "raw_texts": fast_texts, "mode": "fast_boxes"}

        # 3. Full horizontal band detection & auto-calibration
        now = time.time()
        if not force_full_scan and (now - self._last_band_scan_at) < 1.8:
            if not fast_ids:
                self.last_detection = []
            return {"matched_ids": fast_ids, "raw_texts": fast_texts, "mode": "throttled"}

        self._last_band_scan_at = now
        bx0, by0, bx1, by1 = BAND_REGION
        px0, py0, px1, py1 = int(bx0 * w), int(by0 * h), int(bx1 * w), int(by1 * h)
        band_img = rgb[py0:py1, px0:px1]
        bh, bw = band_img.shape[:2]
        scale = 1.0
        if bw > 1440:
            scale = 1440.0 / bw
            band_in = np.asarray(
                Image.fromarray(band_img).resize((1440, max(32, int(bh * scale))), Image.Resampling.BILINEAR)
            )
        else:
            band_in = band_img

        det_out = ocr(band_in, use_det=True, use_cls=False, use_rec=True)
        det_boxes = getattr(det_out, "boxes", None)
        det_txts = getattr(det_out, "txts", None)
        det_scores = getattr(det_out, "scores", None)
        if det_boxes is None or det_txts is None:
            self.last_detection = []
            return {"matched_ids": [], "raw_texts": fast_texts, "mode": "band_empty"}

        candidates: list[dict[str, Any]] = []
        raw_found: list[str] = []
        band_shards = 0
        for box, txt, sc in zip(det_boxes, det_txts, det_scores or [1.0] * len(det_txts), strict=False):
            t_str = str(txt).strip()
            if not t_str or float(sc) < 0.55:
                continue
            raw_found.append(t_str)
            if self.matcher.is_shard(t_str):
                band_shards += 1
                continue
            aid, m_score = self.matcher.match(t_str)
            if not aid:
                continue
            arr = np.asarray(box, dtype=np.float32) / scale
            x_min = float(np.min(arr[:, 0])) + px0
            y_min = float(np.min(arr[:, 1])) + py0
            x_max = float(np.max(arr[:, 0])) + px0
            y_max = float(np.max(arr[:, 1])) + py0
            candidates.append({
                "aid": aid,
                "text": t_str,
                "score": m_score,
                "cx": (x_min + x_max) / 2.0,
                "cy": (y_min + y_max) / 2.0,
                "rect": (x_min, y_min, x_max, y_max),
            })

        if band_shards >= 2:
            self.last_detection = []
            return {"matched_ids": [], "raw_texts": raw_found, "mode": "stat_shard_ignored"}

        # Group horizontally aligned augment titles (same row within 4.5% of window height)
        best_row: list[dict[str, Any]] = []
        for anchor in candidates:
            row = [c for c in candidates if abs(c["cy"] - anchor["cy"]) <= 0.045 * h]
            row.sort(key=lambda c: c["cx"])
            # Deduplicate overlapping boxes or duplicate IDs
            dedup: list[dict[str, Any]] = []
            seen_aids: set[str] = set()
            for c in row:
                if c["aid"] in seen_aids:
                    continue
                if dedup and abs(c["cx"] - dedup[-1]["cx"]) < 0.10 * h:
                    continue
                seen_aids.add(c["aid"])
                dedup.append(c)
            if len(dedup) > len(best_row):
                best_row = dedup

        if len(best_row) >= 2:
            matched_ids = [c["aid"] for c in best_row[:4]]
            matched_txts = [c["text"] for c in best_row[:4]]
            # Auto-calibrate boxes if we cleanly saw 3 or 4 cards!
            if len(best_row) in (3, 4):
                pad_x = 0.035 * w
                pad_y = 0.008 * h
                cal: list[tuple[float, float, float, float]] = []
                for c in best_row[:4]:
                    rx0, ry0, rx1, ry1 = c["rect"]
                    cal.append((
                        max(0.0, (rx0 - pad_x) / w),
                        max(0.0, (ry0 - pad_y) / h),
                        min(1.0, (rx1 + pad_x) / w),
                        min(1.0, (ry1 + pad_y) / h),
                    ))
                self._calibrated_boxes = cal
            self.last_detection = matched_ids
            self.last_raw_texts = matched_txts
            self.last_detected_at = time.time()
            return {"matched_ids": matched_ids, "raw_texts": matched_txts, "mode": "band_calibrated"}

        self.last_detection = []
        self.last_raw_texts = raw_found
        return {"matched_ids": [], "raw_texts": raw_found, "mode": "no_cards"}

    def scan_live_screen(self, monitor_index: int = 1, fallback_to_monitor: bool = False,
                         force_full_scan: bool = False) -> dict[str, Any]:
        """Capture League window (or selected monitor if fallback_to_monitor=True) and run detection."""
        rect = get_league_game_rect()
        target_source = "league_window"
        mss_cls = getattr(mss, "MSS", mss.mss)
        with mss_cls() as sct:
            if rect is not None:
                region = {"left": rect.left, "top": rect.top, "width": rect.width, "height": rect.height}
            elif fallback_to_monitor:
                monitors = sct.monitors
                idx = monitor_index if 1 <= monitor_index < len(monitors) else 1
                region = monitors[idx]
                target_source = f"monitor_{idx}"
            else:
                return {"matched_ids": [], "raw_texts": [], "mode": "window_not_found", "source": "none"}

            shot = sct.grab(region)
            # mss returns BGRA -> convert to RGB
            bgra = np.asarray(shot, dtype=np.uint8)
            rgb = bgra[:, :, [2, 1, 0]]

        res = self.analyze_rgb_frame(rgb, force_full_scan=force_full_scan)
        res["source"] = target_source
        return res

    def analyze_image_bytes(self, data: bytes) -> dict[str, Any]:
        """Analyze an uploaded or pasted screenshot (PNG/JPG/WebP)."""
        img = Image.open(io.BytesIO(data)).convert("RGB")
        rgb = np.asarray(img, dtype=np.uint8)
        res = self.analyze_rgb_frame(rgb, force_full_scan=True)
        res["source"] = "uploaded_image"
        return res
