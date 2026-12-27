"""Core thread-safe state controller coordinating Riot API, OCR, AI, voice, and SSE events."""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections import deque
from typing import Any

from .. import __version__
from ..ai_advisor import AIAdvisor
from ..data_store import DataStore
from ..item_recommender import recommend_items
from ..recommender import evaluate_choices, rank_bench_heroes
from ..riot_live import RiotLiveConnector
from ..vision_watcher import AugmentNameMatcher, AugmentVisionDetector, hit_test_card_slot
from ..voice_engine import VoiceManager
from . import ai_context
from .event_bus import EventBroker
from .metrics import RuntimeMetrics
from .presets import pick_demo_choices, resolve_preset
from .workers import WorkerManager

log = logging.getLogger(__name__)

BUSY_GAME_PHASES = frozenset({"InGame", "InProgress", "GameStart", "Reconnect"})

# Smart AI throttling & blip-tolerance constants
AI_ITEM_DEATH_COOLDOWN_SEC = 90.0
AI_ITEM_MAX_AUTO_CALLS_PER_MATCH = 8
AI_ITEM_GOLD_THRESHOLD = 2400
AI_AUG_DEBOUNCE_3CARDS_SEC = 0.35
AI_AUG_DEBOUNCE_2CARDS_SEC = 0.90
AI_AUG_MIN_COOLDOWN_SEC = 15.0
AI_AUG_LOW_SAMPLE_THRESHOLD = 300
LIVE_MISS_CLEAR_THRESHOLD = 3
OLLAMA_IDLE_UNLOAD_SEC = 600.0


class AppController:
    """Thread-safe zero-touch state manager coordinating Riot API, OCR, AI, and round state."""

    def __init__(self, store: DataStore, start_workers: bool = True) -> None:
        self.store = store
        self.riot = RiotLiveConnector(store)
        self.detector = AugmentVisionDetector(store)
        self.voice_mgr = VoiceManager()
        self.events = EventBroker()
        self.metrics = RuntimeMetrics()
        self.user_prefs_path = self.store.cache_dir / "user_prefs.json"
        self.ai_advisor = AIAdvisor(
            config_path=self.store.cache_dir / "ai_config.json",
            on_update=self._on_ai_update,
        )
        self._lock = threading.RLock()
        self._sync_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._start_workers = start_workers
        self.workers = WorkerManager(self)
        self.syncing: bool = False
        self.catalog_version: int = 1

        jinx = store.resolve_hero_id("Jinx") or "222"
        default_allies = [
            hid for hid in (
                store.resolve_hero_id("Zed"),
                store.resolve_hero_id("Jayce"),
                store.resolve_hero_id("Talon"),
                store.resolve_hero_id("Pyke"),
            ) if hid
        ]
        default_enemies = [
            hid for hid in (
                store.resolve_hero_id("Sion"),
                store.resolve_hero_id("Ornn"),
                store.resolve_hero_id("Leona"),
                store.resolve_hero_id("DrMundo"),
                store.resolve_hero_id("Swain"),
            ) if hid
        ]
        default_choices = pick_demo_choices(store, jinx)

        self.my_hero_id: str = jinx
        self.ally_ids: list[str] = default_allies
        self.enemy_ids: list[str] = default_enemies
        self.bench_hero_ids: list[str] = []
        self.choice_augment_ids: list[str] = default_choices
        self.picked_augment_ids: list[str] = []

        # Per-round automation tracking
        self.selection_active: bool = False
        self.round_number: int = 1
        self.slot_rerolled: list[bool] = [False] * len(default_choices)
        self.rerolls_left: int = len(default_choices)
        self.round_seen_augments: list[str] = list(default_choices)
        self.last_cards_seen_at: float = 0.0
        self.last_auto_picked_id: str | None = None
        self.last_auto_pick_method: str = ""
        self.announce_seq: int = 0

        # Passive read-only cursor trace sampled ONLY while selection_active is True
        self._cursor_trace: deque[tuple[float, float, float, int | None]] = deque(maxlen=100)
        self._pending_close_slot: int | None = None
        self._close_started_at: float = 0.0

        self.band: str = "all"
        self.client_locale: str = "zh_MY"
        self.client_region: str = "NA"
        self.client_version: str = ""
        self.auto_sync_game: bool = True
        self.auto_ocr: bool = True
        self.auto_record_pick: bool = True
        self.scan_monitor_fallback: bool = False
        self.monitor_index: int = 1
        self.voice_id: str = self._load_initial_voice_id()
        self.voice_speed: float = max(0.75, min(1.35, float(self._load_pref("voice_speed", 1.0))))
        self.live_tts_fallback: bool = self._load_pref("live_tts_fallback", False)
        saved_lang = self._load_pref("ui_lang", None)
        self._ui_lang_explicit: bool = saved_lang in ("zh", "en")
        self.ui_lang: str = str(saved_lang) if saved_lang in ("zh", "en") else "zh"

        self.game_status: dict[str, Any] = {
            "connected": False,
            "phase": "Offline",
            "source": "demo",
            "active_player": "",
        }
        self.ocr_status: dict[str, Any] = {
            "window_found": False,
            "last_mode": "idle",
            "last_raw_texts": [],
            "last_detected_at": 0.0,
            "source": "demo",
        }
        self.window_rect: dict[str, int] | None = None
        self.card_boxes: list[list[float]] = []
        self._last_live_match_sig: tuple[Any, ...] | None = None
        self.live_match: dict[str, Any] | None = None
        self._last_live_items_sig: tuple[Any, ...] | None = None
        self._prev_is_dead: bool = False
        self._live_miss_streak: int = 0
        self._last_ai_item_call_at: float = 0.0
        self._last_ai_item_completed_sig: tuple[Any, ...] | None = None
        self._ai_item_match_calls: int = 0
        self._pending_aug_ai: dict[str, Any] | None = None
        self._aug_ai_round_calls: dict[int, int] = {}
        self._last_aug_ai_call_at: float = 0.0
        self._idle_since: float = 0.0
        self._ollama_unloaded: bool = False
        self.version: int = 1
        self._cached_eval: dict[str, Any] | None = None

    def publish_state_changed(self, reason: str = "state_changed") -> None:
        """Broadcast a state event to SSE subscribers strictly outside `self._lock`."""
        with self._lock:
            payload = {
                "event": reason,
                "version": self.version,
                "announce_seq": self.announce_seq,
                "selection_active": self.selection_active,
                "phase": str(self.game_status.get("phase") or "Offline"),
                "ts": round(time.time(), 3),
            }
        self.events.publish(reason, payload)

    def _on_ai_update(self) -> None:
        with self._lock:
            self.version += 1
        self.publish_state_changed("ai_updated")

    def _read_user_prefs(self) -> dict[str, Any]:
        if not self.user_prefs_path.is_file():
            return {}
        try:
            data = json.loads(self.user_prefs_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_user_prefs(self) -> None:
        try:
            self.user_prefs_path.parent.mkdir(parents=True, exist_ok=True)
            data = self._read_user_prefs()
            data["voice_id"] = self.voice_id
            data["voice_speed"] = round(float(self.voice_speed), 2)
            data["live_tts_fallback"] = bool(self.live_tts_fallback)
            if self._ui_lang_explicit:
                data["ui_lang"] = self.ui_lang
            tmp = self.user_prefs_path.with_name(f".{self.user_prefs_path.name}.part")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.user_prefs_path)
        except Exception as exc:
            log.debug("Failed saving user_prefs.json: %s", exc)

    def _load_pref(self, key: str, default: Any) -> Any:
        return self._read_user_prefs().get(key, default)

    def _load_initial_voice_id(self) -> str:
        saved = self._load_pref("voice_id", None)
        if saved is not None:
            return self.voice_mgr.get_valid_voice_id(str(saved))
        for candidate in ("taffy", "azuma", "nana7mi"):
            if self.voice_mgr.has_any_ready_clip(candidate):
                return candidate
        return "browser"

    def bump(self) -> None:
        self._cached_eval = None
        self.version += 1

    def start(self) -> None:
        if not self._start_workers:
            return
        self.workers.start()

    def stop(self) -> None:
        self.workers.stop()
        self.ai_advisor.shutdown()
        self.riot.close()

    # ------------------------------------------------------------------
    # AI Context & Throttled Triggers
    # ------------------------------------------------------------------

    def _build_completed_match_sig(self) -> tuple[Any, ...]:
        live = self.live_match
        if live and live.get("in_game"):
            me_items = ai_context.completed_item_ids(self.store, live.get("self"), include_boots=True)
            allies_items = tuple(
                sorted(
                    (str(p.get("hero_id") or ""), ai_context.completed_item_ids(self.store, p, include_boots=False))
                    for p in (live.get("allies") or [])
                )
            )
            enemies_items = tuple(
                sorted(
                    (str(p.get("hero_id") or ""), ai_context.completed_item_ids(self.store, p, include_boots=False))
                    for p in (live.get("enemies") or [])
                )
            )
        else:
            me_items = ()
            allies_items = ()
            enemies_items = ()
        return (
            self.my_hero_id,
            tuple(self.picked_augment_ids),
            me_items,
            allies_items,
            enemies_items,
        )

    def build_ai_item_payload(self) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
        with self._lock:
            snap = self.get_snapshot()
            cur_store = self.store
            live = self.live_match
            my_hero_id = self.my_hero_id
            ally_ids = list(self.ally_ids)
            enemy_ids = list(self.enemy_ids)
            picked_ids = list(self.picked_augment_ids)
            is_en = self.ui_lang == "en"
            eff_loc = "en_US" if is_en else self.client_locale
        return ai_context.build_ai_item_payload(
            store=cur_store,
            snap=snap,
            live=live,
            my_hero_id=my_hero_id,
            ally_ids=ally_ids,
            enemy_ids=enemy_ids,
            picked_ids=picked_ids,
            is_en=is_en,
            eff_loc=eff_loc,
        )

    def build_ai_augment_payload(self) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
        with self._lock:
            snap = self.get_snapshot()
            cur_store = self.store
            my_hero_id = self.my_hero_id
            ally_ids = list(self.ally_ids)
            enemy_ids = list(self.enemy_ids)
            picked_ids = list(self.picked_augment_ids)
            is_en = self.ui_lang == "en"
        return ai_context.build_ai_augment_payload(
            store=cur_store,
            snap=snap,
            my_hero_id=my_hero_id,
            ally_ids=ally_ids,
            enemy_ids=enemy_ids,
            picked_ids=picked_ids,
            is_en=is_en,
        )

    def trigger_ai_item_review(
        self,
        force: bool = False,
        auto_reason: str = "manual",
        now: float | None = None,
    ) -> bool:
        if not self.ai_advisor.is_ready():
            return False
        ts = time.time() if now is None else now
        is_auto = (not force) and (auto_reason != "manual")

        with self._lock:
            comp_sig = self._build_completed_match_sig()
            current_gold = int((self.live_match or {}).get("current_gold") or 0)
            if is_auto:
                if self._ai_item_match_calls >= AI_ITEM_MAX_AUTO_CALLS_PER_MATCH:
                    return False
                if auto_reason == "match_start":
                    if self._ai_item_match_calls > 0:
                        return False
                elif auto_reason == "death":
                    if (ts - self._last_ai_item_call_at) < AI_ITEM_DEATH_COOLDOWN_SEC:
                        return False
                    if (
                        comp_sig == self._last_ai_item_completed_sig
                        and current_gold < AI_ITEM_GOLD_THRESHOLD
                    ):
                        return False

        ctx, legal_ids, cache_key = self.build_ai_item_payload()
        submitted = self.ai_advisor.request_item_advice(
            ctx,
            legal_ids,
            force=force,
            ui_lang=self.ui_lang,
            cache_key=cache_key,
        )
        if submitted and is_auto:
            with self._lock:
                self._last_ai_item_call_at = ts
                self._last_ai_item_completed_sig = comp_sig
                self._ai_item_match_calls += 1
        return submitted

    def trigger_ai_augment_review(self, force: bool = False) -> bool:
        if not self.ai_advisor.is_ready():
            return False
        ctx, legal_ids, cache_key = self.build_ai_augment_payload()
        return self.ai_advisor.request_augment_advice(
            ctx,
            legal_ids,
            force=force,
            ui_lang=self.ui_lang,
            cache_key=cache_key,
        )

    def flush_pending_ai_augments(self, now: float | None = None) -> bool:
        """Execute debounced augment AI review if due and allowed by augment_auto_mode."""
        ts = time.time() if now is None else now
        with self._lock:
            pending = self._pending_aug_ai
            if pending is None or ts < float(pending.get("due_at", 0.0)):
                return False
            self._pending_aug_ai = None
            if not self.ai_advisor.is_ready():
                return False
            mode = self.ai_advisor.get_public_config().get("augment_auto_mode", "smart")
            if mode == "manual":
                return False
            round_no = int(pending.get("round_number", self.round_number))
            round_calls = self._aug_ai_round_calls.get(round_no, 0)
            if mode == "once_per_round" and round_calls >= 1:
                return False
            if mode == "smart":
                if round_calls >= 2:
                    return False
                if round_calls >= 1 and (ts - self._last_aug_ai_call_at) < AI_AUG_MIN_COOLDOWN_SEC:
                    return False
                snap = self.get_snapshot()
                cards = ((snap.get("evaluation") or {}).get("cards")) or []
                has_blindspot = any(
                    bool(c.get("unseen")) or int(c.get("games") or 0) < AI_AUG_LOW_SAMPLE_THRESHOLD
                    for c in cards
                )
                has_synergy_need = len(self.picked_augment_ids) >= 1 and round_calls == 0
                if not (has_blindspot or has_synergy_need):
                    return False

        submitted = self.trigger_ai_augment_review(force=False)
        if submitted:
            with self._lock:
                self._aug_ai_round_calls[round_no] = round_calls + 1
                self._last_aug_ai_call_at = ts
        return submitted

    # ------------------------------------------------------------------
    # Data Hot-Sync
    # ------------------------------------------------------------------

    def is_busy_in_game(self) -> bool:
        with self._lock:
            phase = str(self.game_status.get("phase") or "")
            return bool(self.selection_active or phase in BUSY_GAME_PHASES)

    def perform_data_sync(self, force: bool = False, blocking: bool = True) -> dict[str, Any]:
        """Download/check upstream updates into a shadow DataStore and atomically hot-swap if changed."""
        if not self._sync_lock.acquire(blocking=blocking):
            return {"skipped": True, "reason": "sync_in_progress"}
        t0 = time.perf_counter()
        had_error = False
        try:
            with self._lock:
                self.syncing = True
                cache_dir = self.store.cache_dir
                self.bump()
            self.publish_state_changed("data_sync_started")

            fresh_store = DataStore(cache_dir=cache_dir)
            info = fresh_store.sync(force=force)
            should_swap = bool(info.get("changed") or force)
            fresh_matcher = AugmentNameMatcher(fresh_store) if should_swap else None

            with self._lock:
                if should_swap:
                    self.store = fresh_store
                    self.riot.store = fresh_store
                    self.detector.store = fresh_store
                    if fresh_matcher is not None:
                        self.detector.matcher = fresh_matcher
                    self.catalog_version += 1
                else:
                    self.store.last_checked_at = fresh_store.last_checked_at
                    self.store.last_updated_at = fresh_store.last_updated_at
                    self.store.last_check_result = fresh_store.last_check_result
                    self.store.last_summary = fresh_store.last_summary
                    self.store.last_error = fresh_store.last_error

                info["patch_gap"] = self.store.get_patch_gap_info(self.client_version)
                self.syncing = False
                self.bump()
            self.publish_state_changed("data_sync_done")
            return info
        except Exception as exc:
            had_error = True
            with self._lock:
                self.store.last_checked_at = time.time()
                self.store.last_check_result = "error"
                self.store.last_error = str(exc)
                self.syncing = False
                self.bump()
            self.publish_state_changed("data_sync_error")
            if blocking:
                raise
            log.warning("Background data sync failed: %s", exc)
            return {"changed": False, "result": "error", "error": str(exc)}
        finally:
            self.metrics.record("data_sync", (time.perf_counter() - t0) * 1000.0, error=had_error)
            self._sync_lock.release()

    # ------------------------------------------------------------------
    # Zero-touch Round & Per-Slot Reroll State Machine
    # ------------------------------------------------------------------

    def record_cursor_sample(
        self,
        rx: float,
        ry: float,
        now: float | None = None,
        window_size: tuple[int, int] = (1920, 1080),
    ) -> int | None:
        ts = time.time() if now is None else now
        boxes = self.detector.get_active_boxes(window_size[0], window_size[1])
        n_cards = len(self.choice_augment_ids)
        if n_cards in (3, 4) and len(boxes) != n_cards:
            from ..vision_watcher import _aspect_adjusted_boxes
            boxes = _aspect_adjusted_boxes(window_size[0], window_size[1])
        slot = hit_test_card_slot(rx, ry, boxes)
        with self._lock:
            self._cursor_trace.append((ts, rx, ry, slot))
        return slot

    def infer_clicked_slot(self, window_start: float, window_end: float) -> int | None:
        with self._lock:
            samples = list(self._cursor_trace)
        if not samples:
            return None

        slot_weights: dict[int, float] = {}
        prev_sample: tuple[float, float, float, int | None] | None = None
        for samp in samples:
            ts, rx, ry, slot = samp
            speed = 0.0
            if prev_sample is not None:
                dt = max(0.01, ts - prev_sample[0])
                dist = math.hypot(rx - prev_sample[1], ry - prev_sample[2])
                speed = dist / dt
            prev_sample = samp

            if not (window_start <= ts <= window_end) or slot is None:
                continue
            recency = 1.0 + 0.35 * max(0.0, (ts - window_start) / max(0.05, window_end - window_start))
            weight = recency / (1.0 + speed * 3.5)
            slot_weights[slot] = slot_weights.get(slot, 0.0) + weight

        if not slot_weights:
            return None
        best_slot, best_w = max(slot_weights.items(), key=lambda kv: kv[1])
        return best_slot if best_w >= 0.35 else None

    def ingest_detected_cards(self, matched_ids: list[str], now: float | None = None) -> bool:
        """Process live OCR card observation; returns True if UI state changed."""
        ts = time.time() if now is None else now
        clean = [str(a) for a in matched_ids if str(a) in self.store.augments]
        picked_new_aug = False
        changed = False

        with self._lock:
            if len(clean) >= 2:
                self.last_cards_seen_at = ts
                self.ocr_status["last_detected_at"] = ts
                self._pending_close_slot = None
                self._close_started_at = 0.0

                if not self.selection_active:
                    self.selection_active = True
                    self._cursor_trace.clear()
                    if clean != self.choice_augment_ids or any(self.slot_rerolled):
                        self.round_number += 1
                    self.choice_augment_ids = list(clean)
                    self.slot_rerolled = [False] * len(clean)
                    self.rerolls_left = len(clean)
                    self.round_seen_augments = list(clean)
                    self.announce_seq += 1
                    self.bump()
                    if self.ai_advisor.is_ready():
                        delay = AI_AUG_DEBOUNCE_3CARDS_SEC if len(clean) >= 3 else AI_AUG_DEBOUNCE_2CARDS_SEC
                        self._pending_aug_ai = {
                            "due_at": ts + delay,
                            "cards": tuple(clean),
                            "round_number": self.round_number,
                        }
                    changed = True
                elif clean != self.choice_augment_ids:
                    # Guard against partial OCR dropout (e.g. hover/animation hiding 1 card)
                    # downgrading an active 3-card selection to a 2-card subset.
                    if len(clean) < len(self.choice_augment_ids) and set(clean).issubset(set(self.choice_augment_ids)):
                        return False
                    if len(clean) == len(self.choice_augment_ids):
                        diff_slots = [
                            idx for idx, (old_a, new_a) in enumerate(zip(self.choice_augment_ids, clean, strict=True))
                            if old_a != new_a
                        ]
                        if 1 <= len(diff_slots) < len(clean):
                            while len(self.slot_rerolled) < len(clean):
                                self.slot_rerolled.append(False)
                            for idx in diff_slots:
                                self.slot_rerolled[idx] = True
                        else:
                            self.round_number += 1
                            self.slot_rerolled = [False] * len(clean)
                            self.round_seen_augments = []
                            self._cursor_trace.clear()
                    else:
                        self.slot_rerolled = [False] * len(clean)

                    self.choice_augment_ids = list(clean)
                    for aid in clean:
                        if aid not in self.round_seen_augments:
                            self.round_seen_augments.append(aid)
                    self.rerolls_left = sum(1 for used in self.slot_rerolled if not used)
                    self.announce_seq += 1
                    self.bump()
                    if self.ai_advisor.is_ready():
                        delay = AI_AUG_DEBOUNCE_3CARDS_SEC if len(clean) >= 3 else AI_AUG_DEBOUNCE_2CARDS_SEC
                        self._pending_aug_ai = {
                            "due_at": ts + delay,
                            "cards": tuple(clean),
                            "round_number": self.round_number,
                        }
                    changed = True
                else:
                    return False
            elif self.selection_active:
                self._pending_aug_ai = None
                if self._close_started_at == 0.0:
                    self._close_started_at = ts
                    self._pending_close_slot = self.infer_clicked_slot(
                        window_start=self.last_cards_seen_at - 0.55,
                        window_end=ts + 0.05,
                    )

                if (ts - self.last_cards_seen_at) >= 2.0:
                    self.selection_active = False
                    clicked_slot = self._pending_close_slot
                    self._pending_close_slot = None
                    self._close_started_at = 0.0

                    if self.auto_record_pick and self.choice_augment_ids:
                        chosen_id: str | None = None
                        method = ""
                        if clicked_slot is not None and 0 <= clicked_slot < len(self.choice_augment_ids):
                            chosen_id = self.choice_augment_ids[clicked_slot]
                            method = "cursor"
                        else:
                            ev = evaluate_choices(
                                store=self.store,
                                my_hero_id=self.my_hero_id,
                                choice_augment_ids=self.choice_augment_ids,
                                ally_ids=self.ally_ids,
                                enemy_ids=self.enemy_ids,
                                picked_augment_ids=self.picked_augment_ids,
                                rerolls_left=self.rerolls_left,
                                slot_rerolled=self.slot_rerolled,
                                seen_augment_ids=self.round_seen_augments,
                                band=self.band,
                                client_locale=self.client_locale,
                            )
                            cards = ev.get("cards") or []
                            if cards:
                                winner = min(cards, key=lambda c: c.get("choice_rank", 99))
                                chosen_id = winner["id"]
                                method = "recommend_fallback"

                        if chosen_id and chosen_id not in self.picked_augment_ids and len(self.picked_augment_ids) < 6:
                            self.picked_augment_ids.append(chosen_id)
                            self.last_auto_picked_id = chosen_id
                            self.last_auto_pick_method = method
                            picked_new_aug = True
                    self._cursor_trace.clear()
                    self._pending_aug_ai = None
                    self.bump()
                    changed = True

        if changed:
            self.publish_state_changed("ocr_update")
        if picked_new_aug and self.ai_advisor.is_ready():
            self.trigger_ai_item_review(force=False, auto_reason="augment_pick", now=ts)
        return changed

    # ------------------------------------------------------------------
    # Riot Poll State Update
    # ------------------------------------------------------------------

    def _process_riot_poll(self, info: dict[str, Any], now: float | None = None) -> None:
        ts = time.time() if now is None else now
        changed = False
        with self._lock:
            prev_conn = self.game_status.get("connected")
            prev_phase = self.game_status.get("phase")
            det_loc = info.get("locale") or ""
            det_reg = info.get("region") or ""
            det_ver = info.get("client_version") or ""
            loc_changed = False
            if det_loc and det_loc != self.client_locale:
                self.client_locale = det_loc
                if not self._ui_lang_explicit and det_loc == "en_US" and self.ui_lang != "en":
                    self.ui_lang = "en"
                loc_changed = True
            if det_reg:
                self.client_region = det_reg
            if det_ver and det_ver != self.client_version:
                self.client_version = det_ver
                loc_changed = True
            phase = str(info.get("phase") or "Offline")
            connected = bool(info.get("connected"))
            self.game_status = {
                "connected": connected,
                "phase": phase,
                "source": info.get("source", "none"),
                "active_player": info.get("active_player", ""),
                "locale": self.client_locale,
                "region": self.client_region,
                "client_version": self.client_version,
            }
            changed = (
                (prev_conn != connected)
                or (prev_phase != phase)
                or loc_changed
            )

            live_match_payload = info.get("live_match")
            trigger_reason = ""
            if self.auto_sync_game and connected:
                live_hero = info.get("my_hero_id")
                live_allies = info.get("ally_ids") or []
                live_enemies = info.get("enemy_ids") or []
                live_bench = info.get("bench_hero_ids") or []

                if live_bench != self.bench_hero_ids:
                    self.bench_hero_ids = live_bench
                    changed = True

                if live_hero and live_hero in self.store.heroes:
                    norm_phase = "ActiveMatch" if phase in ("InGame", "InProgress") else phase
                    sig = (norm_phase, live_hero, tuple(sorted(live_allies)), tuple(sorted(live_enemies)))
                    if sig != self._last_live_match_sig:
                        is_new_match = (
                            self._last_live_match_sig is None
                            or self._last_live_match_sig[1] != live_hero
                        )
                        if is_new_match:
                            self.picked_augment_ids = []
                            self.round_number = 0
                            self.selection_active = False
                            self.last_auto_picked_id = None
                            self.last_auto_pick_method = ""
                            self._prev_is_dead = False
                            self._last_live_items_sig = None
                            self._live_miss_streak = 0
                            self._ai_item_match_calls = 0
                            self._last_ai_item_call_at = 0.0
                            self._last_ai_item_completed_sig = None
                            self._aug_ai_round_calls.clear()
                            self._last_aug_ai_call_at = 0.0
                            self._pending_aug_ai = None
                        self._last_live_match_sig = sig
                        self.my_hero_id = live_hero
                        self.ally_ids = live_allies
                        if live_enemies or phase == "ChampSelect":
                            self.enemy_ids = live_enemies
                        if live_match_payload and live_enemies and self._ai_item_match_calls == 0:
                            trigger_reason = "match_start"
                        changed = True

                if live_match_payload and live_match_payload.get("in_game"):
                    self._live_miss_streak = 0
                    self.live_match = live_match_payload
                    me_live = live_match_payload.get("self") or {}
                    curr_dead = bool(me_live.get("is_dead"))
                    if curr_dead and not self._prev_is_dead and not trigger_reason:
                        trigger_reason = "death"
                    self._prev_is_dead = curr_dead

                    gold_bucket = int(live_match_payload.get("current_gold") or 0) // 50
                    all_p = [me_live] + list(live_match_payload.get("allies") or []) + list(live_match_payload.get("enemies") or [])
                    items_sig = (
                        gold_bucket,
                        curr_dead,
                        tuple(
                            (
                                p.get("hero_id"),
                                (p.get("scores") or {}).get("kills", 0),
                                (p.get("scores") or {}).get("deaths", 0),
                                tuple(it.get("id") for it in (p.get("items") or [])),
                            )
                            for p in all_p
                        ),
                    )
                    if items_sig != self._last_live_items_sig:
                        self._last_live_items_sig = items_sig
                        changed = True
                elif phase in ("InGame", "InProgress"):
                    self._live_miss_streak += 1
                    if self._live_miss_streak >= LIVE_MISS_CLEAR_THRESHOLD and self.live_match is not None:
                        self.live_match = None
                        self._last_live_items_sig = None
                        self._prev_is_dead = False
                        changed = True
                else:
                    self._live_miss_streak = 0
                    if self.live_match is not None:
                        self.live_match = None
                        self._last_live_items_sig = None
                        self._prev_is_dead = False
                        changed = True
            else:
                self._live_miss_streak = 0
                if self.live_match is not None:
                    self.live_match = None
                    self._last_live_items_sig = None
                    self._prev_is_dead = False
                    changed = True

            if changed:
                self.bump()

            warmup_ollama = False
            unload_ollama = False
            if connected and phase == "ChampSelect" and prev_phase != "ChampSelect":
                warmup_ollama = True
            if phase in ("ChampSelect", "InGame", "InProgress", "GameStart", "Reconnect"):
                self._idle_since = 0.0
                self._ollama_unloaded = False
            elif phase in ("None", "Lobby", "EndOfGame", "Offline"):
                if self._idle_since <= 0.0:
                    self._idle_since = ts
                elif (
                    (ts - self._idle_since) >= OLLAMA_IDLE_UNLOAD_SEC
                    and not self._ollama_unloaded
                    and self._ai_item_match_calls > 0
                ):
                    self._ollama_unloaded = True
                    unload_ollama = True

        if changed:
            self.publish_state_changed("riot_poll")
        if warmup_ollama and self.ai_advisor.is_ready():
            self.ai_advisor.warmup_ollama(keep_alive="25m")
        if unload_ollama:
            self.ai_advisor.unload_ollama()
        if trigger_reason and self.ai_advisor.is_ready():
            self.trigger_ai_item_review(force=False, auto_reason=trigger_reason, now=ts)

    # ------------------------------------------------------------------
    # Presets, Snapshot & Diagnostics
    # ------------------------------------------------------------------

    def load_preset(self, preset_key: str) -> dict[str, Any]:
        with self._lock:
            preset = resolve_preset(self.store, preset_key)
            self.my_hero_id = preset["my_hero_id"]
            self.ally_ids = preset["ally_ids"]
            self.enemy_ids = preset["enemy_ids"]
            self.picked_augment_ids = preset["picked_augment_ids"]
            self.choice_augment_ids = preset["choice_augment_ids"]
            self.slot_rerolled = preset["slot_rerolled"]
            self.rerolls_left = preset["rerolls_left"]
            self.round_seen_augments = list(self.choice_augment_ids)
            self.announce_seq += 1
            self.bump()
        self.publish_state_changed("preset_loaded")
        return self.get_snapshot()

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            cur_store = self.store
            ui_lang = self.ui_lang
            eff_locale = "en_US" if ui_lang == "en" else self.client_locale
            if self._cached_eval is None:
                eval_data = evaluate_choices(
                    store=cur_store,
                    my_hero_id=self.my_hero_id,
                    choice_augment_ids=self.choice_augment_ids,
                    ally_ids=self.ally_ids,
                    enemy_ids=self.enemy_ids,
                    picked_augment_ids=self.picked_augment_ids,
                    rerolls_left=self.rerolls_left,
                    slot_rerolled=self.slot_rerolled,
                    seen_augment_ids=self.round_seen_augments,
                    band=self.band,
                    client_locale=eff_locale,
                    ui_lang=ui_lang,
                )
                bench_candidates = ([self.my_hero_id] if self.my_hero_id else []) + list(self.bench_hero_ids)
                bench_ranked = (
                    rank_bench_heroes(cur_store, bench_candidates, self.ally_ids, band=self.band, ui_lang=ui_lang)
                    if self.bench_hero_ids
                    else []
                )
                item_advice = recommend_items(
                    store=cur_store,
                    my_hero_id=self.my_hero_id,
                    ally_ids=self.ally_ids,
                    enemy_ids=self.enemy_ids,
                    picked_augment_ids=self.picked_augment_ids,
                    live_match=self.live_match,
                    band=self.band,
                    client_locale=eff_locale,
                    ui_lang=ui_lang,
                )
                self._cached_eval = {
                    "evaluation": eval_data,
                    "bench_ranked": bench_ranked,
                    "item_advice": item_advice,
                }

            cached_eval = dict(self._cached_eval)
            ev_obj = dict(cached_eval["evaluation"])
            version = self.version
            announce_seq = self.announce_seq
            voice_id = self.voice_id
            voice_speed = round(float(self.voice_speed), 2)
            live_tts_fallback = self.live_tts_fallback
            round_state = {
                "selection_active": self.selection_active,
                "round_number": self.round_number,
                "slot_rerolled": list(self.slot_rerolled),
                "last_auto_picked_id": self.last_auto_picked_id,
                "last_auto_pick_method": self.last_auto_pick_method,
            }
            settings = {
                "band": self.band,
                "client_locale": self.client_locale,
                "ui_lang": ui_lang,
                "rerolls_left": self.rerolls_left,
                "auto_sync_game": self.auto_sync_game,
                "auto_ocr": self.auto_ocr,
                "auto_record_pick": self.auto_record_pick,
                "scan_monitor_fallback": self.scan_monitor_fallback,
                "monitor_index": self.monitor_index,
                "voice_id": voice_id,
                "voice_speed": voice_speed,
                "live_tts_fallback": live_tts_fallback,
            }
            dataset = {
                "patch": cur_store.latest.get("patch", ""),
                "seq": cur_store.latest.get("seq", 0),
                "matches": cur_store.latest.get("matches", 0),
                "snapshot_at": cur_store.latest.get("snapshot_at", ""),
                "ddragon_version": cur_store.ddragon_version,
                "catalog_version": self.catalog_version,
                "syncing": self.syncing,
                "last_checked_at": cur_store.last_checked_at,
                "last_updated_at": cur_store.last_updated_at,
                "last_check_result": cur_store.last_check_result,
                "last_summary": cur_store.last_summary,
                "last_error": cur_store.last_error,
                "auto_interval_hours": 1 if cur_store.is_patch_gap_active(self.client_version) else 6,
                "patch_gap": cur_store.get_patch_gap_info(self.client_version),
            }
            game_status = dict(self.game_status)
            ocr_status = dict(self.ocr_status)
            overlay_geometry = {
                "window_rect": dict(self.window_rect) if self.window_rect is not None else None,
                "card_boxes": [list(b) for b in self.card_boxes],
            }
            ctrl_state = {
                "my_hero_id": self.my_hero_id,
                "ally_ids": list(self.ally_ids),
                "enemy_ids": list(self.enemy_ids),
                "choice_augment_ids": list(self.choice_augment_ids),
                "picked_augment_ids": list(self.picked_augment_ids),
            }

        # Call external managers strictly outside ctrl._lock to guarantee lock hierarchy safety
        vp = ev_obj.get("voice_parts") or {}
        ev_obj["styled_voice_cue"] = self.voice_mgr.style_full_cue(
            voice_id,
            ev_obj.get("voice_cue") or "",
            action_text=str(vp.get("action_text") or ""),
            augment_name=str(vp.get("augment_name") or ""),
        )
        cached_eval["evaluation"] = ev_obj

        voice_status = {
            **self.voice_mgr.get_status(
                selected_voice_id=voice_id,
                live_tts_fallback=live_tts_fallback,
                store=cur_store,
            ),
            "voice_speed": voice_speed,
        }

        ai_advice = ai_context.enrich_ai_item_advice(
            ai_advice=self.ai_advisor.get_snapshot_payload(),
            item_advice=cached_eval.get("item_advice") or {},
            store=cur_store,
            eff_locale=eff_locale,
            ui_lang=ui_lang,
        )

        return {
            "version": version,
            "announce_seq": announce_seq,
            "round_state": round_state,
            "settings": settings,
            "voice_status": voice_status,
            "dataset": dataset,
            "game_status": game_status,
            "ocr_status": ocr_status,
            "overlay_geometry": overlay_geometry,
            "ai_advice": ai_advice,
            "state": ctrl_state,
            **cached_eval,
        }

    def get_diagnostics(self) -> dict[str, Any]:
        with self._lock:
            cur_store = self.store
            cat_ver = self.catalog_version
            voice_id = self.voice_id
            live_fb = self.live_tts_fallback
            syncing = self.syncing
            dataset = {
                "patch": cur_store.latest.get("patch", ""),
                "seq": cur_store.latest.get("seq", 0),
                "catalog_version": cat_ver,
                "syncing": syncing,
                "last_check_result": cur_store.last_check_result,
            }
        ai_cfg = self.ai_advisor.get_public_config()
        voice_st = self.voice_mgr.get_status(
            selected_voice_id=voice_id,
            live_tts_fallback=live_fb,
            store=cur_store,
        )
        return {
            "status": "ok",
            "version": __version__,
            "uptime_sec": self.metrics.uptime_sec,
            "metrics": self.metrics.snapshot(),
            "workers": self.workers.worker_status(),
            "event_broker": self.events.stats(),
            "dataset": dataset,
            "ai": {
                "enabled": ai_cfg["enabled"],
                "ready": ai_cfg["ready"],
                "provider": ai_cfg["provider"],
                "model": ai_cfg["model"],
                "usage": ai_cfg["usage"],
            },
            "voice": {
                "selected": voice_id,
                "live_tts_fallback": live_fb,
                "engine_available": bool(voice_st.get("engine_available", False)),
            },
        }
