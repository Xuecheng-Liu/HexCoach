"""Managed background worker threads for Riot polling, OCR, cursor sampling, and data sync."""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

from ..vision_watcher import get_cursor_rel_in_rect, get_league_game_rect

if TYPE_CHECKING:
    from .controller import AppController

log = logging.getLogger(__name__)

STARTUP_CHECK_AGE_SEC = 1800.0
NORMAL_AUTO_SYNC_INTERVAL_SEC = 6 * 3600.0
PATCH_GAP_AUTO_SYNC_INTERVAL_SEC = 3600.0


class WorkerManager:
    """Owns lifecycle and liveness reporting for HexCoach background daemon threads."""

    def __init__(self, ctrl: AppController) -> None:
        self._ctrl = ctrl
        self._threads: dict[str, threading.Thread] = {}
        self._startup_check_done = False

    def start(self) -> None:
        if self._threads:
            return
        targets = {
            "riot-poller": self._riot_loop,
            "ocr-watcher": self._ocr_loop,
            "cursor-sampler": self._cursor_loop,
            "data-auto-sync": self._data_sync_loop,
        }
        for name, target in targets.items():
            t = threading.Thread(target=target, name=name, daemon=True)
            self._threads[name] = t
            t.start()

    def stop(self) -> None:
        self._ctrl._stop_event.set()

    def worker_status(self) -> dict[str, bool]:
        return {name: t.is_alive() for name, t in self._threads.items()}

    def _data_sync_loop(self) -> None:
        ctrl = self._ctrl
        if ctrl._stop_event.wait(3.0):
            return
        while not ctrl._stop_event.is_set():
            try:
                now = time.time()
                with ctrl._lock:
                    last_chk = ctrl.store.last_checked_at
                    gap_active = ctrl.store.is_patch_gap_active(ctrl.client_version)
                interval = PATCH_GAP_AUTO_SYNC_INTERVAL_SEC if gap_active else NORMAL_AUTO_SYNC_INTERVAL_SEC

                due = False
                if not self._startup_check_done:
                    self._startup_check_done = True
                    if last_chk <= 0.0 or (now - last_chk) >= STARTUP_CHECK_AGE_SEC:
                        due = True
                elif (now - last_chk) >= interval:
                    due = True

                if due and not ctrl.is_busy_in_game():
                    log.info("Running background incremental data check (patch_gap=%s)...", gap_active)
                    res = ctrl.perform_data_sync(force=False, blocking=False)
                    if res.get("summary"):
                        log.info("Background data check complete: %s", res["summary"])
            except Exception as exc:
                log.debug("Auto data sync loop error: %s", exc)
            ctrl._stop_event.wait(60.0)

    def _riot_loop(self) -> None:
        ctrl = self._ctrl
        while not ctrl._stop_event.is_set():
            t0 = time.perf_counter()
            had_error = False
            try:
                info = ctrl.riot.poll()
                ctrl._process_riot_poll(info)
                ctrl.flush_pending_ai_augments()
            except Exception as exc:
                had_error = True
                log.debug("Riot poll error: %s", exc)
            finally:
                ctrl.metrics.record("riot_poll", (time.perf_counter() - t0) * 1000.0, error=had_error)
            ctrl._stop_event.wait(1.8)

    def _cursor_loop(self) -> None:
        """Sample read-only cursor coordinates at 25Hz ONLY while augment cards are open."""
        ctrl = self._ctrl
        while not ctrl._stop_event.is_set():
            with ctrl._lock:
                active = ctrl.selection_active and ctrl.auto_record_pick
            if not active:
                ctrl._stop_event.wait(0.25)
                continue
            try:
                rect = get_league_game_rect()
                pos = get_cursor_rel_in_rect(rect)
                if pos is not None and rect is not None:
                    ctrl.record_cursor_sample(
                        rx=pos[0],
                        ry=pos[1],
                        window_size=(rect.width, rect.height),
                    )
            except Exception:
                pass
            ctrl._stop_event.wait(0.04)

    def _ocr_loop(self) -> None:
        ctrl = self._ctrl
        while not ctrl._stop_event.is_set():
            sleep_s = 1.4
            try:
                rect = get_league_game_rect()
                win_found = rect is not None
                new_rect = (
                    {
                        "left": rect.left,
                        "top": rect.top,
                        "width": rect.width,
                        "height": rect.height,
                    }
                    if rect is not None
                    else None
                )
                new_boxes = (
                    [list(b) for b in ctrl.detector.get_active_boxes(rect.width, rect.height)]
                    if rect is not None
                    else []
                )
                win_changed = False
                with ctrl._lock:
                    auto_on = ctrl.auto_ocr
                    mon_idx = ctrl.monitor_index
                    fallback = ctrl.scan_monitor_fallback
                    ctrl.window_rect = new_rect
                    ctrl.card_boxes = new_boxes
                    if ctrl.ocr_status["window_found"] != win_found:
                        ctrl.ocr_status["window_found"] = win_found
                        ctrl.version += 1
                        win_changed = True
                if win_changed:
                    ctrl.publish_state_changed("ocr_window")

                if auto_on and (win_found or fallback):
                    sleep_s = 0.45
                    t0 = time.perf_counter()
                    had_error = False
                    try:
                        res = ctrl.detector.scan_live_screen(
                            monitor_index=mon_idx,
                            fallback_to_monitor=fallback,
                            force_full_scan=False,
                        )
                    except Exception:
                        had_error = True
                        raise
                    finally:
                        ctrl.metrics.record("ocr_scan", (time.perf_counter() - t0) * 1000.0, error=had_error)
                    matched = res.get("matched_ids") or []
                    mode = res.get("mode", "idle")
                    with ctrl._lock:
                        ctrl.ocr_status["last_mode"] = mode
                        ctrl.ocr_status["source"] = res.get("source", "none")
                        if res.get("raw_texts"):
                            ctrl.ocr_status["last_raw_texts"] = res["raw_texts"]

                    if mode != "throttled":
                        ctrl.ingest_detected_cards(matched)
                ctrl.flush_pending_ai_augments()
            except Exception as exc:
                log.debug("OCR watcher error: %s", exc)
            ctrl._stop_event.wait(sleep_s)
