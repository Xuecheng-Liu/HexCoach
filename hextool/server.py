"""FastAPI backend for HexCoach Second-Monitor Fully Automated Dashboard."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import secrets
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import mss
from fastapi import Body, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .ai_advisor import AIAdvisor, validate_ai_base_url
from .data_store import DataStore
from .item_recommender import recommend_items
from .item_tags import classify_item_tags, estimate_item_profile
from .recommender import evaluate_choices, rank_bench_heroes
from .riot_live import RiotLiveConnector
from .vision_watcher import (
    AugmentNameMatcher,
    AugmentVisionDetector,
    get_cursor_rel_in_rect,
    get_league_game_rect,
    hit_test_card_slot,
)
from .voice_engine import VoiceManager, is_safe_augment_id

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

STARTUP_CHECK_AGE_SEC = 1800.0
NORMAL_AUTO_SYNC_INTERVAL_SEC = 6 * 3600.0
PATCH_GAP_AUTO_SYNC_INTERVAL_SEC = 3600.0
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
MAX_UPLOAD_IMAGE_BYTES = 15 * 1024 * 1024
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})

_ITEM_TAG_ZH: dict[str, str] = {
    "grievous_wounds": "重伤",
    "anti_shield": "破盾",
    "armor_pen_pct": "百分比护穿",
    "magic_pen_pct": "百分比法穿",
    "anti_tank_hp": "打坦",
    "defense_armor": "护甲",
    "defense_mr": "魔抗",
    "anti_burst": "抗爆发",
    "hp_stack": "生命值",
    "sustain_shield": "续航/护盾",
    "enchanter": "辅助增益",
    "crit": "暴击",
    "on_hit": "特效",
    "ad_offense": "物理",
    "ap_offense": "法强",
    "lethality": "穿甲",
    "tank": "坦克",
}
_ITEM_TAG_EN: dict[str, str] = {
    "grievous_wounds": "GW",
    "anti_shield": "Anti-Shield",
    "armor_pen_pct": "%ArmorPen",
    "magic_pen_pct": "%MagicPen",
    "anti_tank_hp": "Anti-Tank",
    "defense_armor": "Armor",
    "defense_mr": "MR",
    "anti_burst": "Anti-Burst",
    "hp_stack": "HP",
    "sustain_shield": "Sustain/Shield",
    "enchanter": "Enchanter",
    "crit": "Crit",
    "on_hit": "On-Hit",
    "ad_offense": "AD",
    "ap_offense": "AP",
    "lethality": "Lethality",
    "tank": "Tank",
}
_ITEM_TAG_PRIORITY: tuple[str, ...] = (
    "anti_burst", "grievous_wounds", "anti_shield", "armor_pen_pct", "magic_pen_pct",
    "anti_tank_hp", "defense_mr", "defense_armor", "sustain_shield", "crit", "on_hit",
    "lethality", "tank", "hp_stack", "enchanter", "ad_offense", "ap_offense",
)


class UpdateStateRequest(BaseModel):
    my_hero_id: str | None = None
    ally_ids: list[str] | None = None
    enemy_ids: list[str] | None = None
    choice_augment_ids: list[str] | None = None
    picked_augment_ids: list[str] | None = None
    rerolls_left: int | None = None
    slot_rerolled: list[bool] | None = None
    band: str | None = None
    client_locale: str | None = None
    ui_lang: str | None = None
    auto_sync_game: bool | None = None
    auto_ocr: bool | None = None
    auto_record_pick: bool | None = None
    scan_monitor_fallback: bool | None = None
    monitor_index: int | None = None
    voice_id: str | None = None
    voice_speed: float | None = None
    live_tts_fallback: bool | None = None


class BuildVoicePackRequest(BaseModel):
    voice_id: str
    mode: str = Field(default="full", pattern="^(core|full)$")


class PickAugmentRequest(BaseModel):
    augment_id: str
    clear_choices: bool = False


class Base64ImageRequest(BaseModel):
    image_base64: str = Field(..., description="Data URL or raw base64 PNG/JPEG")


class SyncDataRequest(BaseModel):
    force: bool = False


class AIConfigUpdateRequest(BaseModel):
    enabled: bool | None = None
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    timeout_sec: float | None = None
    augment_auto_mode: str | None = None


class AITestRequest(BaseModel):
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    timeout_sec: float | None = None


class AIAnalyzeRequest(BaseModel):
    scope: str = Field(default="items", pattern="^(items|augments|both)$")
    force: bool = True


class AppController:
    """Thread-safe zero-touch state manager coordinating Riot API, OCR, and round state."""

    def __init__(self, store: DataStore, start_workers: bool = True) -> None:
        self.store = store
        self.riot = RiotLiveConnector(store)
        self.detector = AugmentVisionDetector(store)
        self.voice_mgr = VoiceManager()
        self.user_prefs_path = self.store.cache_dir / "user_prefs.json"
        self.ai_advisor = AIAdvisor(
            config_path=self.store.cache_dir / "ai_config.json",
            on_update=self._on_ai_update,
        )
        self._lock = threading.RLock()
        self._sync_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._start_workers = start_workers
        self._startup_check_done = False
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
        default_choices = self._pick_demo_choices(jinx)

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

        # Passive read-only cursor trace sampled ONLY while selection_active is True:
        # entries of (timestamp, rx, ry, slot_or_None)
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

    def _on_ai_update(self) -> None:
        with self._lock:
            self.version += 1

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
        # Default to `taffy` if core pack clips already exist; else browser TTS
        for candidate in ("taffy", "azuma", "nana7mi"):
            if self.voice_mgr.has_any_ready_clip(candidate):
                return candidate
        return "browser"

    def _pick_demo_choices(self, hero_id: str) -> list[str]:
        _, ha, _ = self.store.get_hero_band_stats(hero_id, "all")
        golds = sorted(
            [
                (aid, row["win_rate"])
                for aid, row in ha.items()
                if aid in self.store.augments
                and self.store.augments[aid]["rarity"] == "gold"
                and row.get("games", 0) > 4000
            ],
            key=lambda x: x[1],
            reverse=True,
        )
        if len(golds) >= 20:
            return [golds[15][0], golds[len(golds) // 2][0], golds[-3][0]]
        return [a for a in list(self.store.augments.keys())[:3]]

    def bump(self) -> None:
        self._cached_eval = None
        self.version += 1

    def start(self) -> None:
        if not self._start_workers:
            return
        threading.Thread(target=self._riot_loop, name="riot-poller", daemon=True).start()
        threading.Thread(target=self._ocr_loop, name="ocr-watcher", daemon=True).start()
        threading.Thread(target=self._cursor_loop, name="cursor-sampler", daemon=True).start()
        threading.Thread(target=self._data_sync_loop, name="data-auto-sync", daemon=True).start()

    def stop(self) -> None:
        self._stop_event.set()
        self.ai_advisor.shutdown()

    def _completed_item_ids(self, player: dict[str, Any] | None, include_boots: bool = False) -> tuple[str, ...]:
        """Return sorted IDs of completed items (and optionally boots) for a player."""
        if not player:
            return ()
        out: list[str] = []
        for it in player.get("items") or []:
            iid = str(it.get("id") or "").strip()
            if not iid:
                continue
            meta = self.store.resolve_item(iid)
            price = int(meta.get("price_total") or 0)
            is_comp = bool(meta.get("is_completed")) or price >= 2000
            is_major_boot = include_boots and bool(meta.get("is_boot")) and price >= 900
            if is_comp or is_major_boot:
                out.append(iid)
        out.sort()
        return tuple(out)

    def _build_completed_match_sig(self) -> tuple[Any, ...]:
        """Build a stable match signature sensitive only to hero, picked augments, and completed items."""
        live = self.live_match
        if live and live.get("in_game"):
            me_items = self._completed_item_ids(live.get("self"), include_boots=True)
            allies_items = tuple(
                sorted(
                    (str(p.get("hero_id") or ""), self._completed_item_ids(p, include_boots=False))
                    for p in (live.get("allies") or [])
                )
            )
            enemies_items = tuple(
                sorted(
                    (str(p.get("hero_id") or ""), self._completed_item_ids(p, include_boots=False))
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

    @staticmethod
    def _format_hero_profile(hero: dict[str, Any], is_en: bool) -> str:
        tags = set(hero.get("tags") or [])
        dmg_raw = str(hero.get("damage_type") or "Mixed")
        is_melee = bool(hero.get("is_melee"))
        if is_en:
            range_lbl = "Melee" if is_melee else "Ranged"
            dmg_lbl = {"AD": "Physical(AD)", "AP": "Magic(AP)", "Mixed": "Mixed"}.get(dmg_raw, dmg_raw)
            role_order = (("tank", "Tank"), ("bruiser", "Bruiser"), ("marksman", "Marksman"), ("assassin", "Assassin"), ("mage", "Mage"), ("enchanter", "Enchanter"))
            roles = [lbl for k, lbl in role_order if k in tags]
            if not roles and "squishy" in tags:
                roles.append("Squishy")
            return f"{range_lbl} · {dmg_lbl}" + (f" · {'/'.join(roles[:2])}" if roles else "")
        range_lbl = "近战" if is_melee else "远程"
        dmg_lbl = {"AD": "物理(AD)", "AP": "魔法(AP)", "Mixed": "混合"}.get(dmg_raw, dmg_raw)
        role_order = (("tank", "坦克"), ("bruiser", "战士"), ("marksman", "射手"), ("assassin", "刺客"), ("mage", "法师"), ("enchanter", "软辅"))
        roles = [lbl for k, lbl in role_order if k in tags]
        if "frontline" in tags and len(roles) < 2:
            roles.append("前排")
        elif "squishy" in tags and len(roles) < 2:
            roles.append("脆皮")
        return f"{range_lbl} · {dmg_lbl}" + (f" · {'/'.join(roles[:2])}" if roles else "")

    def _infer_live_player_build(self, player: dict[str, Any], hero: dict[str, Any]) -> str:
        ad = ap = armor = mr = hp = 0.0
        for raw in player.get("items") or []:
            iid = str(raw.get("id") or "")
            if not iid:
                continue
            prof = estimate_item_profile(self.store.resolve_item(iid))
            ad += prof["ad"]
            ap += prof["ap"]
            armor += prof["armor"]
            mr += prof["mr"]
            hp += prof["hp"]
        if ap >= ad + 0.8 and ap >= 1.2:
            return "AP"
        if ad >= ap + 0.8 and ad >= 1.2:
            return "AD"
        if (armor + mr + hp) >= 2.2 and max(ad, ap) < 1.2:
            return "Tank"
        return str(hero.get("damage_type") or "Mixed")

    def _count_frontline(self, hero_ids: list[str]) -> int:
        count = 0
        for hid in hero_ids:
            h = self.store.heroes.get(str(hid)) or {}
            if "frontline" in (h.get("tags") or ()):
                count += 1
        return count

    @staticmethod
    def _format_item_tags(item_meta: dict[str, Any], is_en: bool) -> list[str]:
        raw_tags = classify_item_tags(item_meta)
        labels = _ITEM_TAG_EN if is_en else _ITEM_TAG_ZH
        out: list[str] = []
        for k in _ITEM_TAG_PRIORITY:
            if k in raw_tags and k in labels:
                out.append(labels[k])
                if len(out) >= 4:
                    break
        return out

    def build_ai_item_payload(self) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
        """Assemble compact grounded match context, legal IDs, and stable cache key for AI item review."""
        with self._lock:
            snap = self.get_snapshot()
            ev = snap.get("evaluation") or {}
            ia = snap.get("item_advice") or {}
            hero = ev.get("hero") or {}
            allies = (ev.get("comp") or {}).get("allies") or []
            enemies = (ev.get("comp") or {}).get("enemies") or []
            picked = (ev.get("comp") or {}).get("picked_augments") or []
            raw_candidates = ia.get("ai_candidates") or []
            live = self.live_match
            my_hero_id = self.my_hero_id
            ally_ids = list(self.ally_ids)
            enemy_ids = list(self.enemy_ids)
            picked_ids = list(self.picked_augment_ids)
            is_en = self.ui_lang == "en"
            eff_loc = "en_US" if is_en else self.client_locale

        def _fmt_major_items(p: dict[str, Any] | None) -> list[str]:
            if not p:
                return []
            out = []
            for iid in self._completed_item_ids(p, include_boots=True):
                out.append(self.store.get_localized_item_name(iid, eff_loc)[0])
            return out

        candidates: list[dict[str, Any]] = []
        for c in raw_candidates[:5]:
            cid = c.get("id")
            if not cid:
                continue
            item_meta = self.store.resolve_item(str(cid))
            item_entry: dict[str, Any] = {
                "id": str(cid),
                "name": c.get("name") or "",
                "price": c.get("price") or 0,
                "wr": c.get("win_rate"),
            }
            item_tags = self._format_item_tags(item_meta, is_en)
            if item_tags:
                item_entry["tags"] = item_tags
            item_desc = (
                (item_meta.get("desc_en") or item_meta.get("desc_cn") or "")
                if is_en
                else (item_meta.get("desc_cn") or item_meta.get("desc_en") or "")
            )[:120]
            if item_desc:
                item_entry["desc"] = item_desc
            if c.get("is_destiny"):
                item_entry["destiny"] = c.get("destiny_augment") or True
            reasons = list(c.get("reasons") or [])[:2]
            if reasons:
                item_entry["reasons"] = reasons
            candidates.append(item_entry)

        live_allies_summary = []
        live_enemies_summary = []
        fed_candidates: list[tuple[float, dict[str, Any]]] = []
        my_completed: tuple[str, ...] = ()
        ally_key_items: list[tuple[str, list[str]]] = []
        enemy_key_items: list[tuple[str, list[str]]] = []
        if live and live.get("in_game"):
            my_completed = self._completed_item_ids(live.get("self"), include_boots=True)
            for p in live.get("allies") or []:
                h = self.store.heroes.get(str(p.get("hero_id"))) or {}
                sc = p.get("scores") or {}
                entry: dict[str, Any] = {
                    "hero": (h.get("name_en") if is_en else h.get("name_cn")) or p.get("hero_id"),
                    "items": _fmt_major_items(p),
                }
                if (sc.get("kills", 0) + sc.get("deaths", 0) + sc.get("assists", 0)) > 0:
                    entry["kda"] = f"{sc.get('kills', 0)}-{sc.get('deaths', 0)}-{sc.get('assists', 0)}"
                live_allies_summary.append(entry)
                ally_key_items.append((str(p.get("hero_id") or ""), list(self._completed_item_ids(p, include_boots=False))))
            for p in live.get("enemies") or []:
                h = self.store.heroes.get(str(p.get("hero_id"))) or {}
                sc = p.get("scores") or {}
                kills = int(sc.get("kills") or 0)
                deaths = int(sc.get("deaths") or 0)
                assists = int(sc.get("assists") or 0)
                build_type = self._infer_live_player_build(p, h)
                items_fmt = _fmt_major_items(p)
                entry = {
                    "hero": (h.get("name_en") if is_en else h.get("name_cn")) or p.get("hero_id"),
                    "build": build_type,
                    "items": items_fmt,
                }
                if (kills + deaths + assists) > 0:
                    kda_str = f"{kills}-{deaths}-{assists}"
                    entry["kda"] = kda_str
                    if kills >= 6 or (kills - deaths) >= 4:
                        fed_candidates.append((
                            kills - 0.5 * deaths,
                            {
                                "hero": entry["hero"],
                                "kda": kda_str,
                                "build": build_type,
                                "items": items_fmt,
                            },
                        ))
                live_enemies_summary.append(entry)
                enemy_key_items.append((str(p.get("hero_id") or ""), list(self._completed_item_ids(p, include_boots=False))))

        fed_candidates.sort(key=lambda x: x[0], reverse=True)
        fed_enemies = [x[1] for x in fed_candidates[:2]]

        raw_gold = ia.get("current_gold")
        gold_bucket = (int(raw_gold) // 500) * 500 if raw_gold is not None else None
        my_inv_major = _fmt_major_items(live.get("self")) if (live and live.get("in_game")) else [
            x.get("display_name") for x in (ia.get("inventory") or [])
        ]

        ctx = {
            "mode": ia.get("mode", "offline_sim"),
            "my_hero": hero.get("name_en", "") if is_en else f"{hero.get('name_cn', '')} ({hero.get('name_en', '')})",
            "dmg": hero.get("damage_type", ""),
            "my_profile": self._format_hero_profile(hero, is_en),
            "ally_frontline": self._count_frontline(ally_ids),
            "enemy_frontline": self._count_frontline(enemy_ids),
            "style": ia.get("locked_style", ""),
            "gold": gold_bucket,
            "my_items": my_inv_major,
            "picked": [
                {
                    "name": (a.get("name_en") if is_en else (a.get("name_my") or a.get("name_cn") or a.get("name_en"))),
                    "desc": ((a.get("desc_en") or a.get("desc_cn") or "") if is_en else (a.get("desc_cn") or a.get("desc_en") or ""))[:90],
                }
                for a in picked
            ],
            "allies": live_allies_summary if live_allies_summary else [(a.get("name_en") if is_en else a.get("name_cn")) for a in allies],
            "enemies": live_enemies_summary if live_enemies_summary else [(e.get("name_en") if is_en else e.get("name_cn")) for e in enemies],
            "threats": ia.get("threat_profile") or {},
            "diagnostics": [d.get("title") for d in (ia.get("diagnostics") or [])],
            "stat_top": (ia.get("next_primary") or {}).get("id"),
            "candidates": candidates,
        }
        if fed_enemies:
            ctx["fed_enemies"] = fed_enemies
        if live and live.get("in_game"):
            game_time_sec = float(live.get("game_time_sec") or 0.0)
            if game_time_sec > 0:
                ctx["game_min"] = int(round(game_time_sec / 60.0))
            me_sc = (live.get("self") or {}).get("scores") or {}
            if (me_sc.get("kills", 0) + me_sc.get("deaths", 0) + me_sc.get("assists", 0)) > 0:
                ctx["self_kda"] = f"{me_sc.get('kills', 0)}-{me_sc.get('deaths', 0)}-{me_sc.get('assists', 0)}"
        cache_key = {
            "mode": ia.get("mode", "offline_sim"),
            "hero": my_hero_id,
            "style": ia.get("locked_style", ""),
            "picked": picked_ids,
            "my_items": list(my_completed),
            "allies": sorted(ally_key_items) if ally_key_items else sorted(str(a.get("id") or "") for a in allies),
            "enemies": sorted(enemy_key_items) if enemy_key_items else sorted(str(e.get("id") or "") for e in enemies),
            "threats": ia.get("threat_profile") or {},
            "stat_top": (ia.get("next_primary") or {}).get("id"),
        }
        legal_ids = [str(c["id"]) for c in candidates if c.get("id")]
        return ctx, legal_ids, cache_key

    def build_ai_augment_payload(self) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
        """Assemble compact grounded augment context, legal IDs, and stable cache key."""
        with self._lock:
            snap = self.get_snapshot()
            ev = snap.get("evaluation") or {}
            hero = ev.get("hero") or {}
            picked = (ev.get("comp") or {}).get("picked_augments") or []
            cards = ev.get("cards") or []
            diags = (ev.get("comp") or {}).get("diagnostics") or []
            my_hero_id = self.my_hero_id
            ally_ids = list(self.ally_ids)
            enemy_ids = list(self.enemy_ids)
            picked_ids = list(self.picked_augment_ids)
            is_en = self.ui_lang == "en"

        ctx = {
            "my_hero": hero.get("name_en", "") if is_en else f"{hero.get('name_cn', '')} ({hero.get('name_en', '')})",
            "dmg": hero.get("damage_type", ""),
            "my_profile": self._format_hero_profile(hero, is_en),
            "ally_frontline": self._count_frontline(ally_ids),
            "enemy_frontline": self._count_frontline(enemy_ids),
            "tags": hero.get("tags", []),
            "diags": [d.get("title") for d in diags],
            "picked": [
                {
                    "id": a.get("id"),
                    "name": (a.get("name_en") if is_en else (a.get("name_my") or a.get("name_cn") or a.get("name_en"))),
                    "desc": ((a.get("desc_en") or a.get("desc_cn") or "") if is_en else (a.get("desc_cn") or a.get("desc_en") or ""))[:90],
                }
                for a in picked
            ],
            "candidates": [
                {
                    "augment_id": c.get("id"),
                    "name": c.get("display_name") or (c.get("name_en") if is_en else c.get("name_cn")),
                    "rarity": c.get("rarity"),
                    "wr": c.get("final_score"),
                    "games": c.get("games"),
                    "unseen": bool(c.get("unseen")),
                    "desc": ((c.get("desc_en") or c.get("desc_cn") or "") if is_en else (c.get("desc_cn") or c.get("desc_en") or ""))[:110],
                }
                for c in cards
            ],
        }
        legal_ids = [str(c["id"]) for c in cards if c.get("id")]
        cache_key = {
            "hero": my_hero_id,
            "picked": picked_ids,
            "cards": sorted(legal_ids),
        }
        return ctx, legal_ids, cache_key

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

    def is_busy_in_game(self) -> bool:
        """Return True while an active match or augment selection is running (defer background sync)."""
        with self._lock:
            phase = str(self.game_status.get("phase") or "")
            return bool(self.selection_active or phase in BUSY_GAME_PHASES)

    def perform_data_sync(self, force: bool = False, blocking: bool = True) -> dict[str, Any]:
        """Download/check upstream updates into a shadow DataStore and atomically hot-swap if changed."""
        if not self._sync_lock.acquire(blocking=blocking):
            return {"skipped": True, "reason": "sync_in_progress"}
        try:
            with self._lock:
                self.syncing = True
                cache_dir = self.store.cache_dir
                self.bump()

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
            return info
        except Exception as exc:
            with self._lock:
                self.store.last_checked_at = time.time()
                self.store.last_check_result = "error"
                self.store.last_error = str(exc)
                self.syncing = False
                self.bump()
            if blocking:
                raise
            log.warning("Background data sync failed: %s", exc)
            return {"changed": False, "result": "error", "error": str(exc)}
        finally:
            self._sync_lock.release()

    def _data_sync_loop(self) -> None:
        """Startup zero-wait async check + periodic 6h (or 1h during NA patch gap) idle hot-update."""
        if self._stop_event.wait(3.0):
            return
        while not self._stop_event.is_set():
            try:
                now = time.time()
                with self._lock:
                    last_chk = self.store.last_checked_at
                    gap_active = self.store.is_patch_gap_active(self.client_version)
                interval = PATCH_GAP_AUTO_SYNC_INTERVAL_SEC if gap_active else NORMAL_AUTO_SYNC_INTERVAL_SEC

                due = False
                if not self._startup_check_done:
                    self._startup_check_done = True
                    if last_chk <= 0.0 or (now - last_chk) >= STARTUP_CHECK_AGE_SEC:
                        due = True
                elif (now - last_chk) >= interval:
                    due = True

                if due and not self.is_busy_in_game():
                    log.info("Running background incremental data check (patch_gap=%s)...", gap_active)
                    res = self.perform_data_sync(force=False, blocking=False)
                    if res.get("summary"):
                        log.info("Background data check complete: %s", res["summary"])
            except Exception as exc:
                log.debug("Auto data sync loop error: %s", exc)
            self._stop_event.wait(60.0)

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
        """Record a normalized read-only cursor sample and return hovered card slot (if any)."""
        ts = time.time() if now is None else now
        boxes = self.detector.get_active_boxes(window_size[0], window_size[1])
        # Match current card count if calibrated boxes differ
        n_cards = len(self.choice_augment_ids)
        if n_cards in (3, 4) and len(boxes) != n_cards:
            from .vision_watcher import _aspect_adjusted_boxes
            boxes = _aspect_adjusted_boxes(window_size[0], window_size[1])
        slot = hit_test_card_slot(rx, ry, boxes)
        with self._lock:
            self._cursor_trace.append((ts, rx, ry, slot))
        return slot

    def infer_clicked_slot(self, window_start: float, window_end: float) -> int | None:
        """Infer which card slot was clicked right before the selection screen vanished.

        Weights samples inside `[window_start, window_end]` inversely by cursor speed
        so stationary clicks dominate over post-click mouse flicks across other cards.
        """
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
                speed = dist / dt  # normalized screen widths per second
            prev_sample = samp

            if not (window_start <= ts <= window_end) or slot is None:
                continue
            # Stationary hover/click (speed ~ 0) -> weight ~ 1.0; fast flick (speed > 2.0/s) -> weight < 0.15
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

        with self._lock:
            if len(clean) >= 2:
                self.last_cards_seen_at = ts
                self.ocr_status["last_detected_at"] = ts
                self._pending_close_slot = None
                self._close_started_at = 0.0

                if not self.selection_active:
                    # Brand-new augment selection round opened on screen!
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
                    result_flag = True
                elif clean != self.choice_augment_ids:
                    # Selection screen is already open -> check which slots were rerolled!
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
                            # All slots changed simultaneously (back-to-back augment round!)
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
                    result_flag = True
                else:
                    return False

                return result_flag

            # No cards currently on screen: snapshot cursor slot right when cards first disappear!
            if self.selection_active:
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
                        else:
                            picked_new_aug = False
                    else:
                        picked_new_aug = False
                    self._cursor_trace.clear()
                    self._pending_aug_ai = None
                    self.bump()
                    if picked_new_aug and self.ai_advisor.is_ready():
                        self.trigger_ai_item_review(force=False, auto_reason="augment_pick", now=ts)
                    return True

            return False

    # ------------------------------------------------------------------
    # Background Workers
    # ------------------------------------------------------------------

    def _process_riot_poll(self, info: dict[str, Any], now: float | None = None) -> None:
        ts = time.time() if now is None else now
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
                    # Tolerate brief 2999 timeout blips without wiping live state or _prev_is_dead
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
        if warmup_ollama and self.ai_advisor.is_ready():
            self.ai_advisor.warmup_ollama(keep_alive="25m")
        if unload_ollama:
            self.ai_advisor.unload_ollama()
        if trigger_reason and self.ai_advisor.is_ready():
            self.trigger_ai_item_review(force=False, auto_reason=trigger_reason, now=ts)

    def _riot_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                info = self.riot.poll()
                self._process_riot_poll(info)
                self.flush_pending_ai_augments()
            except Exception as exc:
                log.debug("Riot poll error: %s", exc)
            self._stop_event.wait(1.8)

    def _cursor_loop(self) -> None:
        """Sample read-only cursor coordinates at 25Hz ONLY while augment cards are open."""
        while not self._stop_event.is_set():
            with self._lock:
                active = self.selection_active and self.auto_record_pick
            if not active:
                self._stop_event.wait(0.25)
                continue
            try:
                rect = get_league_game_rect()
                pos = get_cursor_rel_in_rect(rect)
                if pos is not None and rect is not None:
                    self.record_cursor_sample(
                        rx=pos[0],
                        ry=pos[1],
                        window_size=(rect.width, rect.height),
                    )
            except Exception:
                pass
            self._stop_event.wait(0.04)

    def _ocr_loop(self) -> None:
        while not self._stop_event.is_set():
            sleep_s = 1.4
            try:
                rect = get_league_game_rect()
                win_found = rect is not None
                with self._lock:
                    auto_on = self.auto_ocr
                    mon_idx = self.monitor_index
                    fallback = self.scan_monitor_fallback
                    if self.ocr_status["window_found"] != win_found:
                        self.ocr_status["window_found"] = win_found
                        self.version += 1

                if auto_on and (win_found or fallback):
                    sleep_s = 0.45  # Sub-0.5s reaction when game window is live!
                    res = self.detector.scan_live_screen(
                        monitor_index=mon_idx,
                        fallback_to_monitor=fallback,
                        force_full_scan=False,
                    )
                    matched = res.get("matched_ids") or []
                    mode = res.get("mode", "idle")
                    with self._lock:
                        self.ocr_status["last_mode"] = mode
                        self.ocr_status["source"] = res.get("source", "none")
                        if res.get("raw_texts"):
                            self.ocr_status["last_raw_texts"] = res["raw_texts"]

                    if mode != "throttled":
                        self.ingest_detected_cards(matched)
                self.flush_pending_ai_augments()
            except Exception as exc:
                log.debug("OCR watcher error: %s", exc)
            self._stop_event.wait(sleep_s)

    def load_preset(self, preset_key: str) -> dict[str, Any]:
        h = self.store.resolve_hero_id
        with self._lock:
            if preset_key == "jinx_vs_tanks":
                hero = h("Jinx") or "222"
                self.my_hero_id = hero
                self.ally_ids = [x for x in (h("Zed"), h("Jayce"), h("Talon"), h("Pyke")) if x]
                self.enemy_ids = [x for x in (h("Sion"), h("Ornn"), h("Leona"), h("DrMundo"), h("Swain")) if x]
                self.picked_augment_ids = []
                self.choice_augment_ids = self._pick_demo_choices(hero)
                self.slot_rerolled = [False] * len(self.choice_augment_ids)
                self.rerolls_left = len(self.choice_augment_ids)
            elif preset_key == "katarina_vs_cc":
                hero = h("Katarina") or "55"
                self.my_hero_id = hero
                self.ally_ids = [x for x in (h("Lux"), h("Xerath"), h("Ezreal"), h("Janna")) if x]
                self.enemy_ids = [x for x in (h("Leona"), h("Nautilus"), h("Lissandra"), h("Malzahar"), h("Vi")) if x]
                self.picked_augment_ids = []
                _, ha, _ = self.store.get_hero_band_stats(hero, "all")
                pris = sorted(
                    [
                        (aid, r["win_rate"])
                        for aid, r in ha.items()
                        if aid in self.store.augments
                        and self.store.augments[aid]["rarity"] == "prismatic"
                        and r.get("games", 0) > 2500
                    ],
                    key=lambda x: x[1],
                    reverse=True,
                )
                self.choice_augment_ids = (
                    [pris[8][0], pris[len(pris) // 2][0], pris[-4][0]]
                    if len(pris) >= 15
                    else self._pick_demo_choices(hero)
                )
                self.slot_rerolled = [False] * len(self.choice_augment_ids)
                self.rerolls_left = len(self.choice_augment_ids)
            elif preset_key == "bad_roll_salvage":
                hero = h("Ezreal") or "81"
                self.my_hero_id = hero
                self.ally_ids = [x for x in (h("Nautilus"), h("Viktor"), h("Ashe"), h("Karma")) if x]
                self.enemy_ids = [x for x in (h("Zed"), h("KhaZix"), h("Fizz"), h("Jhin"), h("Pyke")) if x]
                self.picked_augment_ids = []
                _, ha, _ = self.store.get_hero_band_stats(hero, "all")
                silvers = sorted(
                    [
                        (aid, r["win_rate"])
                        for aid, r in ha.items()
                        if aid in self.store.augments
                        and self.store.augments[aid]["rarity"] == "silver"
                        and r.get("games", 0) > 3000
                    ],
                    key=lambda x: x[1],
                    reverse=True,
                )
                self.choice_augment_ids = (
                    [silvers[-12][0], silvers[-6][0], silvers[-2][0]]
                    if len(silvers) >= 15
                    else self._pick_demo_choices(hero)
                )
                # Simulate mid-round where slots 2 & 3 already bricked so only slot 1 has a roll left!
                self.slot_rerolled = [False, True, True]
                self.rerolls_left = 1
            else:
                raise ValueError(f"Unknown preset: {preset_key}")

            self.round_seen_augments = list(self.choice_augment_ids)
            self.announce_seq += 1
            self.bump()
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

        ai_advice = self.ai_advisor.get_snapshot_payload()
        ai_item_slot = ai_advice.get("item")
        if isinstance(ai_item_slot, dict) and isinstance(ai_item_slot.get("data"), dict):
            rec_id = str(ai_item_slot["data"].get("recommended_item_id") or "").strip()
            if rec_id:
                ia_obj = cached_eval.get("item_advice") or {}
                meta = cur_store.resolve_item(rec_id)
                disp_name = cur_store.get_localized_item_name(rec_id, eff_locale)[0]
                price_total = int(meta.get("price_total") or 0)
                gold_hint = ""
                affordable_now = False
                matched_entry = None
                np_entry = ia_obj.get("next_primary")
                if isinstance(np_entry, dict) and str(np_entry.get("id") or "") == rec_id:
                    matched_entry = np_entry
                else:
                    for alt in ia_obj.get("situational") or []:
                        if isinstance(alt, dict) and str(alt.get("id") or "") == rec_id:
                            matched_entry = alt
                            break
                if matched_entry and isinstance(matched_entry.get("gold"), dict):
                    gold_hint = str(matched_entry["gold"].get("gold_hint") or "")
                    affordable_now = bool(matched_entry["gold"].get("affordable_now"))
                elif ia_obj.get("mode") == "live" and ia_obj.get("current_gold") is not None and price_total > 0:
                    curr_g = int(ia_obj["current_gold"])
                    if curr_g >= price_total:
                        affordable_now = True
                        gold_hint = "Can buy now" if ui_lang == "en" else "可直买"
                    else:
                        diff = price_total - curr_g
                        gold_hint = f"Need {diff}g" if ui_lang == "en" else f"差 {diff}g"
                item_copy = dict(ai_item_slot)
                data_copy = dict(ai_item_slot["data"])
                data_copy["recommended_item"] = {
                    "id": rec_id,
                    "display_name": disp_name,
                    "icon": meta.get("icon", ""),
                    "fallback_icon": meta.get("fallback_icon", ""),
                    "price_total": price_total,
                    "gold_hint": gold_hint,
                    "affordable_now": affordable_now,
                }
                item_copy["data"] = data_copy
                ai_advice = dict(ai_advice)
                ai_advice["item"] = item_copy

        return {
            "version": version,
            "announce_seq": announce_seq,
            "round_state": round_state,
            "settings": settings,
            "voice_status": voice_status,
            "dataset": dataset,
            "game_status": game_status,
            "ocr_status": ocr_status,
            "ai_advice": ai_advice,
            "state": ctrl_state,
            **cached_eval,
        }


def create_app(
    store: DataStore | None = None,
    start_workers: bool = True,
    lan_token: str | None = None,
) -> FastAPI:
    ds = store or DataStore()
    ds.load_or_sync()
    ctrl = AppController(ds, start_workers=start_workers)
    effective_lan_token = (lan_token if lan_token is not None else os.getenv("HEXCOACH_LAN_TOKEN")) or None

    def _require_local_or_lan_token(request: Request) -> None:
        client = request.client
        if client is None or client.host in _LOOPBACK_HOSTS:
            return
        provided = request.headers.get("X-HexCoach-Token", "")
        if effective_lan_token and provided and secrets.compare_digest(provided, effective_lan_token):
            return
        raise HTTPException(
            status_code=403,
            detail="Admin endpoint restricted to localhost (configure HEXCOACH_LAN_TOKEN for LAN access)",
        )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ctrl.start()
        try:
            yield
        finally:
            ctrl.stop()

    app = FastAPI(title="HexCoach ARAM: Mayhem Assistant", lifespan=lifespan)
    app.state.controller = ctrl
    app.state.store = ds

    @app.get("/")
    def index_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/catalog")
    def get_catalog() -> dict[str, Any]:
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

    @app.get("/api/state")
    def get_state(since_version: int = 0) -> dict[str, Any]:
        with ctrl._lock:
            if since_version and ctrl.version == since_version:
                return {"unchanged": True, "version": ctrl.version}
        return ctrl.get_snapshot()

    @app.post("/api/state")
    def update_state(req: UpdateStateRequest) -> dict[str, Any]:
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
            return ctrl.get_snapshot()

    @app.post("/api/pick")
    def pick_augment(req: PickAugmentRequest) -> dict[str, Any]:
        aid = str(req.augment_id)
        with ctrl._lock:
            if aid not in ctrl.store.augments:
                raise HTTPException(status_code=400, detail=f"Unknown augment: {aid}")
            if aid not in ctrl.picked_augment_ids and len(ctrl.picked_augment_ids) < 6:
                ctrl.picked_augment_ids.append(aid)
            if req.clear_choices:
                ctrl.choice_augment_ids = []
            ctrl.bump()
            snap = ctrl.get_snapshot()
        if ctrl.ai_advisor.is_ready():
            ctrl.trigger_ai_item_review(force=False, auto_reason="augment_pick")
        return snap

    @app.post("/api/preset/{preset_key}")
    def apply_preset(preset_key: str) -> dict[str, Any]:
        try:
            return ctrl.load_preset(preset_key)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/vision/scan-now", dependencies=[Depends(_require_local_or_lan_token)])
    def scan_screen_now() -> dict[str, Any]:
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
        snap = ctrl.get_snapshot()
        return {"scan": res, "snapshot": snap}

    @app.post("/api/vision/upload")
    async def analyze_uploaded_screenshot(file: UploadFile = File(...)) -> dict[str, Any]:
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
        snap = ctrl.get_snapshot()
        return {"scan": res, "snapshot": snap}

    @app.post("/api/vision/paste")
    async def analyze_pasted_screenshot(req: Base64ImageRequest) -> dict[str, Any]:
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
        snap = ctrl.get_snapshot()
        return {"scan": res, "snapshot": snap}

    @app.get("/api/voices")
    def list_voices() -> dict[str, Any]:
        with ctrl._lock:
            vid = ctrl.voice_id
            live_fb = ctrl.live_tts_fallback
            cur_store = ctrl.store
        return ctrl.voice_mgr.get_status(
            selected_voice_id=vid,
            live_tts_fallback=live_fb,
            store=cur_store,
        )

    @app.get("/api/voice/audio")
    async def get_voice_audio(
        voice_id: str = "",
        text: str = "",
        action_text: str = "",
        augment_id: str = "",
        augment_name: str = "",
        allow_live: bool | None = None,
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

    @app.post("/api/voice/build-pack", dependencies=[Depends(_require_local_or_lan_token)])
    def build_voice_pack(req: BuildVoicePackRequest) -> dict[str, Any]:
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
        snap = ctrl.get_snapshot()
        return {"job": job, "snapshot": snap}

    @app.post("/api/voice/stop-build", dependencies=[Depends(_require_local_or_lan_token)])
    def stop_voice_pack_build() -> dict[str, Any]:
        job = ctrl.voice_mgr.stop_pack_build()
        with ctrl._lock:
            ctrl.bump()
        snap = ctrl.get_snapshot()
        return {"job": job, "snapshot": snap}

    @app.post("/api/data/sync")
    async def trigger_data_sync(req: SyncDataRequest | None = Body(default=None)) -> dict[str, Any]:
        force = bool(req.force) if req is not None else False
        info = await asyncio.to_thread(ctrl.perform_data_sync, force, True)
        app.state.store = ctrl.store
        snap = ctrl.get_snapshot()
        return {"sync": info, "snapshot": snap}

    @app.get("/api/ai/config")
    def get_ai_config() -> dict[str, Any]:
        return ctrl.ai_advisor.get_public_config()

    @app.get("/api/ai/ollama/models", dependencies=[Depends(_require_local_or_lan_token)])
    async def list_ollama_models(base_url: str = "") -> dict[str, Any]:
        try:
            models = await asyncio.to_thread(ctrl.ai_advisor.list_ollama_models, base_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"models": models}

    @app.post("/api/ai/config", dependencies=[Depends(_require_local_or_lan_token)])
    def update_ai_config(req: AIConfigUpdateRequest) -> dict[str, Any]:
        try:
            cfg = ctrl.ai_advisor.update_config(req.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        snap = ctrl.get_snapshot()
        return {"config": cfg, "snapshot": snap}

    @app.post("/api/ai/test", dependencies=[Depends(_require_local_or_lan_token)])
    async def test_ai_connection(req: AITestRequest | None = Body(default=None)) -> dict[str, Any]:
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

    @app.post("/api/ai/analyze")
    def analyze_with_ai(req: AIAnalyzeRequest | None = Body(default=None)) -> dict[str, Any]:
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

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app
