"""Optional Local Ollama / Cloud LLM API Asynchronous Tactical Advisor.

Architecture guarantees:
- Supports local Ollama native `/api/chat` (zero API key, `$0.0` cost, structured JSON schema)
  and cloud REST APIs (`gemini` Interactions API, `openai_compatible`) with zero heavy SDK deps.
- Grounded context only: model receives live match data, real tooltips, and a legal
  candidate pool; output IDs are strictly validated against allowlists to prevent hallucinations.
- Fast/slow dual track: runs on a background ThreadPoolExecutor and silently degrades
  to the deterministic statistical engine when disabled, unconfigured, offline, or timed out.
- Secrets stay strictly local in `data_cache/ai_config.json` (gitignored) or env vars.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)

DEFAULT_OLLAMA_BASE = "http://127.0.0.1:11434"
DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"

SUPPORTED_PROVIDERS = ("ollama", "gemini", "openai_compatible")

PROVIDER_PRESETS: dict[str, list[str]] = {
    "ollama": ["qwen3:8b", "qwen3.5:9b", "qwen2.5:7b"],
    "gemini": ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-neon"],
    "openai_compatible": ["deepseek-chat", "gpt-4o-mini"],
}

DEFAULT_MODEL_BY_PROVIDER: dict[str, str] = {
    "ollama": "qwen3:8b",
    "gemini": "gemini-3.5-flash-lite",
    "openai_compatible": "deepseek-chat",
}

_THINKING_MODEL_MARKERS = ("qwen3", "deepseek-r1", "qwq", "gpt-oss", "magistral", "cogito")


def _is_thinking_model(model: str) -> bool:
    m = (model or "").strip().lower()
    return any(marker in m for marker in _THINKING_MODEL_MARKERS)


def _is_local_base_url(base_url: str) -> bool:
    raw = (base_url or "").strip()
    if not raw:
        return False
    try:
        host = (urlparse(raw).hostname or "").strip().lower()
    except Exception:
        return False
    if host in {"127.0.0.1", "localhost", "::1"}:
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback
    except ValueError:
        return False


def _is_local_or_private_host(hostname: str) -> bool:
    host = (hostname or "").strip().lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def validate_ai_base_url(base_url: str, provider: str) -> str:
    """Validate custom LLM base URLs to block SSRF, metadata IPs, and unsafe schemes."""
    raw = (base_url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: {scheme or 'none'}")
    if parsed.username or parsed.password:
        raise ValueError("Base URL must not embed credentials")
    host = (parsed.hostname or "").strip()
    if not host:
        raise ValueError("Base URL must include a valid hostname")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None

    if ip is not None and (ip.is_link_local or ip.is_unspecified or ip.is_multicast):
        raise ValueError(f"Disallowed target IP address: {host}")

    is_local_lan = _is_local_or_private_host(host)
    prov = (provider or "gemini").strip().lower()
    if prov == "ollama":
        if not is_local_lan:
            raise ValueError("Ollama base URL must point to localhost or a private LAN address")
    elif scheme == "http" and not is_local_lan:
        raise ValueError("Remote AI base URLs must use HTTPS")

    return raw.rstrip("/")


def _normalize_ollama_base(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return DEFAULT_OLLAMA_BASE
    if base.lower().endswith("/v1"):
        base = base[:-3].rstrip("/")
    return base or DEFAULT_OLLAMA_BASE


def _requires_api_key(cfg: dict[str, Any]) -> bool:
    provider = str(cfg.get("provider") or "gemini").strip().lower()
    if provider == "ollama":
        return False
    if provider == "openai_compatible" and _is_local_base_url(str(cfg.get("base_url") or "")):
        return False
    return True

_VALID_TONES = frozenset({"good", "warn", "danger"})
_VALID_AUGMENT_MODES = frozenset({"smart", "once_per_round", "manual"})
_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_TRACE_MAX_BYTES = 5 * 1024 * 1024
_TRACE_KEEP_LINES = 200
_WARMUP_DEBOUNCE_SEC = 120.0
MAX_CACHE_ENTRIES = 128

_PURE_AP_ITEM_PATTERNS: tuple[str, ...] = (
    "中娅沙漏", "金身", "灭世者的死亡之帽", "大帽", "虚空之杖", "法穿棒",
    "影焰", "兰德里的折磨", "卢登", "zhonya", "rabadon", "void staff",
    "shadowflame", "luden",
)
_AP_CONVERSION_MARKERS: tuple[str, ...] = (
    "法术强度", "转化为法", "法强", "ap conversion", "adapt",
)


def _smart_trim(text: str, max_len: int) -> str:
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


def _is_pure_ad_context(context: dict[str, Any] | None) -> bool:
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


def _build_item_system_prompt(lang: str) -> str:
    if lang == "en":
        return (
            "You are a League of Legends ARAM: Mayhem tactical item build advisor.\n"
            "Strict grounding rules:\n"
            "1. Trust `my_profile`, `ally_frontline`, `enemy_frontline`, `fed_enemies`, and `candidates[].desc` as hard facts.\n"
            "2. NEVER invent item passives (e.g. do NOT claim Death's Dance grants a shield) and NEVER invert hero damage type (AD vs AP).\n"
            "3. NEVER recommend pure AP items (Zhonya's, Rabadon's, Void Staff, Luden's) for an AD hero.\n"
            "4. `recommended_item_id` must be from `candidates[].id` (or empty string). In `macro_plan`, mention only legal candidates or defensive stats.\n"
            "5. Stay concise within length limits and respond strictly in natural English JSON.\n"
            "Example:\n"
            '{"recommended_item_id":"6333","override_statistical":false,"headline":"Buy Death\'s Dance vs burst","reasoning":"As a melee AD bruiser with a fed AP enemy, Death\'s Dance delays incoming burst into bleed and heals on takedowns.","macro_plan":"Follow with MR defense (Maw or Spirit Visage)."}'
        )
    return (
        "你是《英雄联盟》海克斯大乱斗（ARAM: Mayhem）出装战术参谋。\n"
        "硬性事实规则：\n"
        "1. 严格以输入的 `my_profile`（己方定位与AD/AP）、`ally_frontline`（队友前排数）、`fed_enemies`（敌方超神点及实时出装类型）和 `candidates[].desc`（真实装备效果）为准。\n"
        "2. 严禁编造装备被动（例如死亡之舞是延迟伤害流血+击杀回血，没有护盾），严禁把AD英雄说成AP或把0前排说成多前排。\n"
        "3. 物理(AD)英雄的 `macro_plan` 严禁出现中娅沙漏、大帽、法穿棒、卢登等纯AP装，只允许提及候选池装备或防御属性方向。\n"
        "4. `recommended_item_id` 必须来自 `candidates[].id`（否则留空），只有确信需反制敌方超神点时才设 `override_statistical=true`。\n"
        "5. 精炼不啰嗦，严格输出合法中文 JSON：headline≤18字，reasoning≤70字，macro_plan≤32字。\n"
        "示例：\n"
        '{"recommended_item_id":"6333","override_statistical":false,"headline":"出死亡之舞稳住抗爆发","reasoning":"你是近战物理战士，敌方韦鲁斯发育极好。死亡之舞将瞬间伤害转为流血并在参与击杀后回血，显著提升容错。","macro_plan":"后续优先补魔抗防御方向，防敌方AP核心秒杀。"}'
    )


def _build_augment_system_prompt(lang: str) -> str:
    if lang == "en":
        return (
            "You are a League of Legends ARAM: Mayhem augment mechanics reviewer.\n"
            "Rules:\n"
            "1. Focus only on (a) true value of unseen/low-sample cards from tooltips, and (b) hidden synergies/traps with picked augments or `my_profile`.\n"
            "2. Ordinary high-sample cards with no special synergy/trap may be omitted (`card_notes` can be `[]`).\n"
            "3. Only output legal candidate `augment_id`s and never invent effects outside the provided tooltips.\n"
            "4. Keep concise (`summary` <= 55 words, each `note` <= 20 words). Respond strictly in English JSON.\n"
            "Example:\n"
            '{"summary":"Focus on survival tools fitting a melee AD frontline; avoid forcing filler badges.","card_notes":[{"augment_id":"2076","badge":"CC Resist","tone":"good","note":"Bonus Armor/MR helps melee bruiser survive heavy enemy crowd control."}]}'
        )
    return (
        "你是《英雄联盟》海克斯大乱斗（ARAM: Mayhem）海克斯机制复核参谋。\n"
        "硬性规则：\n"
        "1. 仅点评 (a) `unseen=true` 或低样本新卡的真实价值，(b) 与已拿海克斯或 `my_profile` 之间的隐藏联动/机制冲突。\n"
        "2. 普通高样本卡若无特殊联动或陷阱，直接跳过不要强行贴 `good` 标签（`card_notes` 可以为空数组 `[]`）。\n"
        "3. 只准输出合法候选 `augment_id`，严格依据提供的 `desc` 与 `my_profile`，严禁把AD英雄说成AP或编造不存在的效果。\n"
        "4. 严格控字防止截断：`summary`≤55字，`badge`≤8字，每条 `note`≤38字。输出合法中文 JSON。\n"
        "示例：\n"
        '{"summary":"你是近战物理前排，敌方控制多，优先关注抗压收益高的海克斯，其余普通卡无需强点评。","card_notes":[{"augment_id":"2076","badge":"抗压强化","tone":"good","note":"提供双抗加成，直接契合近战战士进场扛控制链的定位。"}]}'
    )

# Approximate USD per 1M tokens: (input_rate, output_rate)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-helium": (1.50, 7.50),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (5.00, 25.00),
    "deepseek-chat": (0.27, 1.10),
    "gpt-4o-mini": (0.15, 0.60),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate request cost in USD from model pricing table."""
    m = (model or "").strip().lower()
    rates = MODEL_PRICING_PER_1M.get(m)
    if rates is None:
        for k, v in MODEL_PRICING_PER_1M.items():
            if m.startswith(k) or k in m:
                rates = v
                break
    in_rate, out_rate = rates if rates is not None else (0.30, 2.50)
    cost = (max(0, int(input_tokens)) * in_rate + max(0, int(output_tokens)) * out_rate) / 1_000_000.0
    return round(cost, 6)


def _current_month_key() -> str:
    return time.strftime("%Y-%m")


def _mask_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "****"
    return f"{k[:4]}...{k[-4:]}"


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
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


def _extract_gemini_text(payload: dict[str, Any]) -> str:
    """Extract output text from Gemini Interactions API REST response."""
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()

    # Primary REST shape: `steps` array with trailing `model_output` entries
    steps = payload.get("steps")
    if isinstance(steps, list):
        chunks: list[str] = []
        for step in reversed(steps):
            if not isinstance(step, dict):
                continue
            stype = step.get("type")
            if stype != "model_output":
                if chunks:
                    break
                continue
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                    chunks.append(part["text"])
            if chunks:
                break
        if chunks:
            return "".join(reversed(chunks)).strip()

    # Fallback shape: `outputs` list
    outputs = payload.get("outputs")
    if isinstance(outputs, list):
        texts = [
            str(o.get("text"))
            for o in outputs
            if isinstance(o, dict) and o.get("type") == "text" and o.get("text")
        ]
        if texts:
            return "".join(texts).strip()

    return ""


def _fingerprint(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


ITEM_ADVICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "recommended_item_id": {
            "type": "string",
            "description": "Must be one of the legal candidate item IDs, or empty string if no override.",
        },
        "override_statistical": {
            "type": "boolean",
            "description": "True only if you strongly recommend switching away from the #1 statistical candidate.",
        },
        "headline": {
            "type": "string",
            "description": "Short Chinese tactical headline (<= 18 chars).",
        },
        "reasoning": {
            "type": "string",
            "description": "Concise Chinese tactical reason grounded strictly in provided data (<= 70 chars).",
        },
        "macro_plan": {
            "type": "string",
            "description": "Brief next-step build direction in Chinese (<= 32 chars, no off-role AP items for AD heroes).",
        },
    },
    "required": ["recommended_item_id", "override_statistical", "headline", "reasoning", "macro_plan"],
}

AUGMENT_ADVICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "Concise Chinese note highlighting any hidden synergy, trap, or Day-1 new card insight (<= 55 chars).",
        },
        "card_notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "augment_id": {"type": "string"},
                    "badge": {"type": "string", "description": "Short Chinese label (<= 8 chars)."},
                    "tone": {"type": "string", "enum": ["good", "warn", "danger"]},
                    "note": {"type": "string", "description": "One-line Chinese mechanism insight (<= 38 chars)."},
                },
                "required": ["augment_id", "badge", "tone", "note"],
            },
        },
    },
    "required": ["summary", "card_notes"],
}

PING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"},
        "message": {"type": "string"},
    },
    "required": ["ok", "message"],
}


class AIAdvisor:
    """Thread-safe async Cloud LLM advisor for HexCoach item builds and augment blind-spots."""

    def __init__(
        self,
        config_path: Path,
        on_update: Callable[[], None] | None = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.usage_path = self.config_path.with_name("ai_usage.json")
        self.trace_path = self.config_path.with_name("ai_traces.jsonl")
        self._on_update = on_update
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ai-advisor")
        self._maint_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-maint")
        self._config = self._load_config()
        self._last_warmup_at: float = 0.0

        self._item_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._augment_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._item_state: dict[str, Any] = self._empty_slot_state()
        self._augment_state: dict[str, Any] = self._empty_slot_state()
        self._usage: dict[str, Any] = {
            "requests": 0,
            "cache_hits": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "estimated_usd": 0.0,
        }
        self._monthly_store: dict[str, dict[str, Any]] = self._load_monthly_usage()

    @staticmethod
    def _empty_slot_state() -> dict[str, Any]:
        return {
            "status": "idle",  # idle | loading | ready | error | disabled
            "fingerprint": "",
            "updated_at": 0.0,
            "latency_ms": 0,
            "model": "",
            "error": "",
            "data": None,
        }

    # ------------------------------------------------------------------
    # Config Management
    # ------------------------------------------------------------------

    def _load_config(self) -> dict[str, Any]:
        base: dict[str, Any] = {
            "enabled": False,
            "provider": "gemini",
            "model": "gemini-3.5-flash-lite",
            "base_url": "",
            "api_key": "",
            "timeout_sec": 12.0,
            "augment_auto_mode": "smart",
        }
        if self.config_path.is_file():
            try:
                loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for k in base:
                        if k in loaded and loaded[k] is not None:
                            base[k] = loaded[k]
            except Exception as exc:
                log.warning("Failed reading AI config %s: %s", self.config_path, exc)

        # Normalize
        provider = str(base.get("provider") or "gemini").strip().lower()
        if provider not in SUPPORTED_PROVIDERS:
            provider = "gemini"
        base["provider"] = provider
        base["model"] = str(base.get("model") or DEFAULT_MODEL_BY_PROVIDER[provider]).strip()
        base["base_url"] = str(base.get("base_url") or "").strip()
        base["api_key"] = str(base.get("api_key") or "").strip()
        base["enabled"] = bool(base.get("enabled"))
        aug_mode = str(base.get("augment_auto_mode") or "smart").strip().lower()
        base["augment_auto_mode"] = aug_mode if aug_mode in _VALID_AUGMENT_MODES else "smart"
        try:
            base["timeout_sec"] = max(2.0, min(60.0, float(base.get("timeout_sec") or 12.0)))
        except (TypeError, ValueError):
            base["timeout_sec"] = 12.0
        return base

    def _effective_config(self, override: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            cfg = dict(self._config)
        # Apply environment variable overrides
        env_enabled = os.getenv("HEXCOACH_AI_ENABLED")
        if env_enabled is not None and env_enabled.strip() != "":
            cfg["enabled"] = env_enabled.strip().lower() in ("1", "true", "yes", "on")
        if os.getenv("HEXCOACH_AI_PROVIDER"):
            p = os.getenv("HEXCOACH_AI_PROVIDER", "").strip().lower()
            if p in SUPPORTED_PROVIDERS:
                cfg["provider"] = p
        if os.getenv("HEXCOACH_AI_BASE_URL"):
            cfg["base_url"] = os.getenv("HEXCOACH_AI_BASE_URL", "").strip()
        if os.getenv("HEXCOACH_AI_MODEL"):
            cfg["model"] = os.getenv("HEXCOACH_AI_MODEL", "").strip()
        if os.getenv("HEXCOACH_AI_API_KEY"):
            cfg["api_key"] = os.getenv("HEXCOACH_AI_API_KEY", "").strip()
        if os.getenv("HEXCOACH_AI_TIMEOUT"):
            try:
                cfg["timeout_sec"] = max(2.0, min(60.0, float(os.getenv("HEXCOACH_AI_TIMEOUT", "12.0"))))
            except ValueError:
                pass

        if override:
            for k in ("enabled", "provider", "model", "base_url", "timeout_sec", "augment_auto_mode"):
                if k in override and override[k] is not None:
                    cfg[k] = override[k]
            ov_key = override.get("api_key")
            if isinstance(ov_key, str) and ov_key.strip():
                cfg["api_key"] = ov_key.strip()
            p = str(cfg.get("provider") or "gemini").strip().lower()
            cfg["provider"] = p if p in SUPPORTED_PROVIDERS else "gemini"
            if not str(cfg.get("model") or "").strip():
                cfg["model"] = DEFAULT_MODEL_BY_PROVIDER[cfg["provider"]]
            am = str(cfg.get("augment_auto_mode") or "smart").strip().lower()
            cfg["augment_auto_mode"] = am if am in _VALID_AUGMENT_MODES else "smart"
        return cfg

    def is_ready(self) -> bool:
        cfg = self._effective_config()
        return bool(cfg["enabled"] and (cfg["api_key"] or not _requires_api_key(cfg)))

    @staticmethod
    def _lru_put(cache: OrderedDict[str, dict[str, Any]], key: str, value: dict[str, Any]) -> None:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > MAX_CACHE_ENTRIES:
            cache.popitem(last=False)

    def list_ollama_models(self, base_url: str = "") -> list[str]:
        safe_base = validate_ai_base_url(base_url, "ollama")
        endpoint = f"{_normalize_ollama_base(safe_base)}/api/tags"
        try:
            resp = requests.get(endpoint, timeout=1.5)
            if not resp.ok:
                return []
            body = resp.json()
            models = body.get("models") if isinstance(body, dict) else None
            if not isinstance(models, list):
                return []
            return [str(m.get("name")).strip() for m in models if isinstance(m, dict) and m.get("name")]
        except Exception:
            return []

    def warmup_ollama(self, keep_alive: str = "25m") -> bool:
        """Non-blocking Ollama model preload into VRAM (e.g. on ChampSelect entry)."""
        cfg = self._effective_config()
        if not cfg["enabled"] or cfg.get("provider") != "ollama":
            return False
        now = time.time()
        with self._lock:
            if (now - self._last_warmup_at) < _WARMUP_DEBOUNCE_SEC:
                return False
            self._last_warmup_at = now
        safe_base = validate_ai_base_url(str(cfg.get("base_url") or ""), "ollama")
        endpoint = f"{_normalize_ollama_base(safe_base)}/api/generate"
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER["ollama"]).strip()

        def _do_warmup() -> None:
            try:
                requests.post(
                    endpoint,
                    json={
                        "model": model,
                        "prompt": "",
                        "stream": False,
                        "keep_alive": keep_alive,
                        "options": {"num_ctx": 4096},
                    },
                    timeout=35.0,
                )
            except Exception as exc:
                log.debug("Ollama warmup skipped: %s", exc)

        self._maint_executor.submit(_do_warmup)
        return True

    def unload_ollama(self) -> bool:
        """Non-blocking Ollama model unload (keep_alive=0) to reclaim VRAM when idle."""
        cfg = self._effective_config()
        if cfg.get("provider") != "ollama":
            return False
        safe_base = validate_ai_base_url(str(cfg.get("base_url") or ""), "ollama")
        endpoint = f"{_normalize_ollama_base(safe_base)}/api/generate"
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER["ollama"]).strip()

        def _do_unload() -> None:
            try:
                requests.post(
                    endpoint,
                    json={
                        "model": model,
                        "prompt": "",
                        "stream": False,
                        "keep_alive": 0,
                    },
                    timeout=10.0,
                )
            except Exception as exc:
                log.debug("Ollama unload skipped: %s", exc)

        self._maint_executor.submit(_do_unload)
        return True

    def _append_trace(self, record: dict[str, Any]) -> None:
        """Append one anonymized AI interaction trace to `ai_traces.jsonl` (max 5 MB)."""
        try:
            line = json.dumps(record, ensure_ascii=False) + "\n"
            with self._lock:
                self.trace_path.parent.mkdir(parents=True, exist_ok=True)
                if self.trace_path.is_file() and self.trace_path.stat().st_size > _TRACE_MAX_BYTES:
                    existing = self.trace_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                    kept = "\n".join(existing[-(_TRACE_KEEP_LINES - 1):]) + "\n" if existing else ""
                    self.trace_path.write_text(kept + line, encoding="utf-8")
                else:
                    with self.trace_path.open("a", encoding="utf-8") as fh:
                        fh.write(line)
        except Exception as exc:
            log.debug("Failed writing AI trace %s: %s", self.trace_path, exc)

    def _load_monthly_usage(self) -> dict[str, dict[str, Any]]:
        if not self.usage_path.is_file():
            return {}
        try:
            raw = json.loads(self.usage_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                out: dict[str, dict[str, Any]] = {}
                for ym, entry in raw.items():
                    if isinstance(entry, dict):
                        out[str(ym)] = {
                            "requests": int(entry.get("requests") or 0),
                            "cache_hits": int(entry.get("cache_hits") or 0),
                            "input_tokens": int(entry.get("input_tokens") or 0),
                            "output_tokens": int(entry.get("output_tokens") or 0),
                            "estimated_usd": float(entry.get("estimated_usd") or 0.0),
                        }
                return out
        except Exception as exc:
            log.warning("Failed reading AI usage %s: %s", self.usage_path, exc)
        return {}

    def _save_monthly_usage(self) -> None:
        tmp = self.usage_path.with_name(f".{self.usage_path.name}.{os.getpid()}.{threading.get_ident()}.part")
        try:
            self.usage_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self._monthly_store, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.usage_path)
        except Exception as exc:
            log.debug("Failed saving AI usage %s: %s", self.usage_path, exc)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def _ensure_month_bucket(self) -> tuple[str, dict[str, Any]]:
        ym = _current_month_key()
        bucket = self._monthly_store.get(ym)
        if bucket is None:
            bucket = {
                "requests": 0,
                "cache_hits": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "estimated_usd": 0.0,
            }
            self._monthly_store[ym] = bucket
        return ym, bucket

    def _get_current_month_usage(self) -> dict[str, Any]:
        ym = _current_month_key()
        bucket = self._monthly_store.get(ym) or {}
        return {
            "month": ym,
            "requests": int(bucket.get("requests") or 0),
            "cache_hits": int(bucket.get("cache_hits") or 0),
            "input_tokens": int(bucket.get("input_tokens") or 0),
            "output_tokens": int(bucket.get("output_tokens") or 0),
            "estimated_usd": round(float(bucket.get("estimated_usd") or 0.0), 6),
        }

    def get_public_config(self) -> dict[str, Any]:
        cfg = self._effective_config()
        has_key = bool(cfg.get("api_key"))
        req_key = _requires_api_key(cfg)
        with self._lock:
            usage = {
                **self._usage,
                "estimated_usd": round(float(self._usage.get("estimated_usd") or 0.0), 6),
            }
            monthly_usage = self._get_current_month_usage()
        return {
            "enabled": bool(cfg["enabled"]),
            "provider": cfg["provider"],
            "model": cfg["model"],
            "base_url": cfg["base_url"],
            "timeout_sec": float(cfg["timeout_sec"]),
            "augment_auto_mode": cfg.get("augment_auto_mode", "smart"),
            "has_api_key": has_key,
            "requires_api_key": req_key,
            "api_key_masked": _mask_key(cfg.get("api_key") or ""),
            "ready": bool(cfg["enabled"] and (has_key or not req_key)),
            "presets": PROVIDER_PRESETS,
            "usage": usage,
            "monthly_usage": monthly_usage,
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = dict(self._config)
            if "provider" in patch and patch["provider"] is not None:
                p = str(patch["provider"]).strip().lower()
                if p not in SUPPORTED_PROVIDERS:
                    raise ValueError(f"Unsupported AI provider: {p}")
                cur["provider"] = p
            if "enabled" in patch and patch["enabled"] is not None:
                cur["enabled"] = bool(patch["enabled"])
            if "model" in patch and patch["model"] is not None:
                m = str(patch["model"]).strip()
                cur["model"] = m or DEFAULT_MODEL_BY_PROVIDER[cur["provider"]]
            if "base_url" in patch and patch["base_url"] is not None:
                cur["base_url"] = str(patch["base_url"]).strip()
            if cur["base_url"]:
                cur["base_url"] = validate_ai_base_url(cur["base_url"], cur["provider"])
            if "timeout_sec" in patch and patch["timeout_sec"] is not None:
                cur["timeout_sec"] = max(2.0, min(60.0, float(patch["timeout_sec"])))
            if "augment_auto_mode" in patch and patch["augment_auto_mode"] is not None:
                am = str(patch["augment_auto_mode"]).strip().lower()
                if am not in _VALID_AUGMENT_MODES:
                    raise ValueError(f"Unsupported augment_auto_mode: {am}")
                cur["augment_auto_mode"] = am
            if patch.get("clear_api_key"):
                cur["api_key"] = ""
            elif isinstance(patch.get("api_key"), str) and patch["api_key"].strip():
                cur["api_key"] = patch["api_key"].strip()

            self._config = cur
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_path.with_name(f".{self.config_path.name}.{os.getpid()}.{threading.get_ident()}.part")
            try:
                tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
                if os.name != "nt":
                    os.chmod(tmp, 0o600)
                tmp.replace(self.config_path)
            finally:
                if tmp.exists():
                    try:
                        tmp.unlink()
                    except OSError:
                        pass

            if not cur["enabled"]:
                self._item_state["status"] = "disabled"
                self._augment_state["status"] = "disabled"
            elif self._item_state["status"] == "disabled":
                self._item_state["status"] = "idle"
                self._augment_state["status"] = "idle"

        self._notify()
        return self.get_public_config()

    def get_snapshot_payload(self) -> dict[str, Any]:
        cfg = self.get_public_config()
        with self._lock:
            usage = {
                **self._usage,
                "estimated_usd": round(float(self._usage.get("estimated_usd") or 0.0), 6),
            }
            monthly_usage = self._get_current_month_usage()
            return {
                "enabled": cfg["enabled"],
                "ready": cfg["ready"],
                "provider": cfg["provider"],
                "model": cfg["model"],
                "augment_auto_mode": cfg["augment_auto_mode"],
                "has_api_key": cfg["has_api_key"],
                "usage": usage,
                "monthly_usage": monthly_usage,
                "item": dict(self._item_state),
                "augment": dict(self._augment_state),
            }

    def _notify(self) -> None:
        if self._on_update is not None:
            try:
                self._on_update()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # HTTP Backends (Gemini Interactions API & OpenAI-compatible)
    # ------------------------------------------------------------------

    def _record_usage(self, provider: str, model: str, body_json: Any, is_local: bool = False) -> None:
        in_tok = 0
        out_tok = 0
        if isinstance(body_json, dict):
            if provider == "ollama":
                in_tok = int(body_json.get("prompt_eval_count") or 0)
                out_tok = int(body_json.get("eval_count") or 0)
            else:
                usage = body_json.get("usage")
                if isinstance(usage, dict):
                    if provider == "gemini":
                        in_tok = int(
                            usage.get("total_input_tokens")
                            or usage.get("input_tokens")
                            or usage.get("prompt_token_count")
                            or 0
                        )
                        out_raw = int(
                            usage.get("total_output_tokens")
                            or usage.get("output_tokens")
                            or usage.get("candidates_token_count")
                            or 0
                        )
                        thought_tok = int(
                            usage.get("total_thought_tokens")
                            or usage.get("thought_tokens")
                            or usage.get("thoughts_token_count")
                            or 0
                        )
                        # Only add thought_tok if total_output_tokens wasn't reported
                        if usage.get("total_output_tokens"):
                            out_tok = out_raw
                        else:
                            out_tok = out_raw + thought_tok
                    else:
                        in_tok = int(usage.get("prompt_tokens") or 0)
                        out_tok = int(usage.get("completion_tokens") or 0)
        in_tok = max(0, in_tok)
        out_tok = max(0, out_tok)
        cost_usd = 0.0 if (is_local or provider == "ollama") else estimate_cost_usd(model, in_tok, out_tok)
        with self._lock:
            self._usage["requests"] += 1
            self._usage["input_tokens"] += in_tok
            self._usage["output_tokens"] += out_tok
            self._usage["estimated_usd"] = round(float(self._usage.get("estimated_usd") or 0.0) + cost_usd, 6)
            _, bucket = self._ensure_month_bucket()
            bucket["requests"] += 1
            bucket["input_tokens"] += in_tok
            bucket["output_tokens"] += out_tok
            bucket["estimated_usd"] = round(float(bucket.get("estimated_usd") or 0.0) + cost_usd, 6)
            self._save_monthly_usage()

    def _call_llm_json(
        self,
        cfg: dict[str, Any],
        system_instruction: str,
        user_prompt: str,
        schema: dict[str, Any],
        max_output_tokens: int = 1024,
        thinking_level: str | None = "low",
    ) -> tuple[dict[str, Any], int]:
        provider = cfg.get("provider", "gemini")
        api_key = str(cfg.get("api_key") or "").strip()
        if _requires_api_key(cfg) and not api_key:
            raise RuntimeError("未配置 API Key")
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER[provider]).strip()
        timeout = float(cfg.get("timeout_sec") or 12.0)
        base_url = validate_ai_base_url(str(cfg.get("base_url") or ""), provider)

        resp_status = ""
        is_local = provider == "ollama"
        t0 = time.perf_counter()
        if provider == "gemini":
            endpoint = f"{base_url or DEFAULT_GEMINI_BASE}/interactions"
            headers = {
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            }
            gen_cfg: dict[str, Any] = {
                "max_output_tokens": max_output_tokens,
            }
            if thinking_level:
                gen_cfg["thinking_level"] = thinking_level
            payload = {
                "model": model,
                "system_instruction": system_instruction,
                "input": user_prompt,
                "store": False,
                "response_format": {
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": schema,
                },
                "generation_config": gen_cfg,
            }
            resp = requests.post(
                endpoint, headers=headers, json=payload, timeout=max(timeout, 10.0)
            )  # nosec B113
            if not resp.ok:
                err_detail = ""
                try:
                    err_obj = resp.json().get("error") or {}
                    err_detail = str(err_obj.get("message") or "")
                except Exception:
                    err_detail = ""
                if not err_detail:
                    err_detail = (resp.text or "")[:260]
                raise RuntimeError(f"HTTP {resp.status_code}: {err_detail}")
            body_json = resp.json()
            if isinstance(body_json, dict):
                resp_status = str(body_json.get("status") or "")
            raw_text = _extract_gemini_text(body_json)
        elif provider == "ollama":
            endpoint = f"{_normalize_ollama_base(base_url)}/api/chat"
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_instruction},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
                "format": schema,
                "keep_alive": "15m",
                "options": {
                    "num_ctx": 4096,
                    "num_predict": max_output_tokens,
                    "temperature": 0.2,
                },
            }
            if _is_thinking_model(model):
                payload["think"] = False
            eff_timeout = max(timeout, 25.0)
            try:
                resp = requests.post(endpoint, json=payload, timeout=eff_timeout)
                if not resp.ok and resp.status_code == 400 and "think" in payload and "think" in (resp.text or "").lower():
                    payload.pop("think", None)
                    resp = requests.post(endpoint, json=payload, timeout=eff_timeout)
            except requests.ConnectionError as exc:
                raise RuntimeError(f"无法连接本地 Ollama ({endpoint})，请先启动 Ollama") from exc
            if not resp.ok:
                if resp.status_code == 404:
                    raise RuntimeError(f"本地未找到模型 {model}，请先运行 ollama pull {model}")
                err_detail = ""
                try:
                    err_body = resp.json()
                    if isinstance(err_body, dict):
                        err_detail = str(err_body.get("error") or "")
                except Exception:
                    err_detail = ""
                if not err_detail:
                    err_detail = (resp.text or "")[:260]
                raise RuntimeError(f"HTTP {resp.status_code}: {err_detail}")
            body_json = resp.json()
            raw_text = str((((body_json or {}).get("message") or {}).get("content")) or "") if isinstance(body_json, dict) else ""
        else:
            endpoint = f"{base_url or DEFAULT_OPENAI_BASE}/chat/completions"
            is_local = _is_local_base_url(base_url)
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            schema_sys = (
                f"{system_instruction}\n\n"
                f"Return strictly a JSON object matching this schema:\n"
                f"{json.dumps(schema, ensure_ascii=False)}"
            )
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": schema_sys},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "max_tokens": max_output_tokens,
            }
            resp = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
            if not resp.ok:
                err_detail = ""
                try:
                    err_obj = resp.json().get("error") or {}
                    err_detail = str(err_obj.get("message") or "")
                except Exception:
                    err_detail = ""
                if not err_detail:
                    err_detail = (resp.text or "")[:260]
                raise RuntimeError(f"HTTP {resp.status_code}: {err_detail}")
            body_json = resp.json()
            choices = body_json.get("choices") or []
            raw_text = str(((choices[0] or {}).get("message") or {}).get("content") or "") if choices else ""

        latency_ms = int((time.perf_counter() - t0) * 1000)
        self._record_usage(provider, model, body_json, is_local=is_local)
        parsed = _extract_json_object(raw_text)
        if parsed is None:
            snippet = (raw_text or "").replace("\n", " ")[:120]
            status_part = f"status={resp_status}, " if resp_status else ""
            raise ValueError(f"模型未返回合法 JSON ({status_part}text={snippet!r})")
        return parsed, latency_ms

    def test_connection(
        self,
        override_cfg: dict[str, Any] | None = None,
        ui_lang: str = "zh",
    ) -> dict[str, Any]:
        is_en = ui_lang == "en"
        ok_msg = "Connected" if is_en else "连接成功"
        cfg = self._effective_config(override_cfg)
        validate_ai_base_url(str(cfg.get("base_url") or ""), str(cfg.get("provider") or "gemini"))
        ping_thinking = "minimal" if "flash-lite" in str(cfg.get("model") or "").lower() else "low"
        try:
            data, latency_ms = self._call_llm_json(
                cfg=cfg,
                system_instruction="Return strictly JSON matching the schema.",
                user_prompt=f'Reply with {{"ok": true, "message": "{ok_msg}"}}',
                schema=PING_SCHEMA,
                max_output_tokens=512,
                thinking_level=ping_thinking,
            )
            return {
                "ok": bool(data.get("ok", True)),
                "latency_ms": latency_ms,
                "provider": cfg["provider"],
                "model": cfg["model"],
                "message": str(data.get("message") or ok_msg),
            }
        except Exception as exc:
            return {
                "ok": False,
                "latency_ms": 0,
                "provider": cfg["provider"],
                "model": cfg["model"],
                "message": (f"Connection failed: {exc}" if is_en else f"连接失败: {exc}"),
            }

    # ------------------------------------------------------------------
    # Grounded Async Tactical Requests
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_item_advice(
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

        headline = _smart_trim(str(raw.get("headline") or ""), 48)
        reasoning = _smart_trim(str(raw.get("reasoning") or ""), 220)
        macro_plan = _smart_trim(str(raw.get("macro_plan") or ""), 100)

        if macro_plan and _is_pure_ad_context(context):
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

    @staticmethod
    def _validate_augment_advice(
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
                "badge": _smart_trim(str(entry.get("badge") or "AI提示"), 16),
                "tone": tone,
                "note": _smart_trim(str(entry.get("note") or ""), 90),
            })
        return {
            "summary": _smart_trim(str(raw.get("summary") or ""), 140),
            "card_notes": notes_out,
        }

    def request_item_advice(
        self,
        context: dict[str, Any],
        legal_item_ids: list[str] | set[str],
        force: bool = False,
        ui_lang: str = "zh",
        cache_key: Any | None = None,
    ) -> bool:
        """Queue async item-build review. Returns True if a new job was submitted."""
        cfg = self._effective_config()
        if not cfg["enabled"] or (_requires_api_key(cfg) and not cfg["api_key"]):
            return False
        legal_set = {str(x) for x in legal_item_ids if x}
        if not legal_set:
            return False

        lang = "en" if ui_lang == "en" else "zh"
        fp_source = cache_key if cache_key is not None else context
        fp = _fingerprint({"kind": "item", "model": cfg["model"], "lang": lang, "ctx": fp_source, "legal": sorted(legal_set)})
        cache_hit = False
        with self._lock:
            if not force and fp in self._item_cache:
                self._item_cache.move_to_end(fp)
                self._usage["cache_hits"] += 1
                _, bucket = self._ensure_month_bucket()
                bucket["cache_hits"] += 1
                self._save_monthly_usage()
                self._item_state = dict(self._item_cache[fp])
                cache_hit = True
            elif not force and self._item_state.get("status") == "loading" and self._item_state.get("fingerprint") == fp:
                return False
            else:
                self._item_state = {
                    "status": "loading",
                    "fingerprint": fp,
                    "updated_at": time.time(),
                    "latency_ms": 0,
                    "model": cfg["model"],
                    "error": "",
                    "data": self._item_state.get("data"),
                }
        self._notify()
        if cache_hit:
            return False

        sys_prompt = _build_item_system_prompt(lang)
        user_prompt = json.dumps(context, ensure_ascii=False)

        def _worker() -> None:
            try:
                raw, latency_ms = self._call_llm_json(
                    cfg=cfg,
                    system_instruction=sys_prompt,
                    user_prompt=user_prompt,
                    schema=ITEM_ADVICE_SCHEMA,
                    max_output_tokens=1024,
                    thinking_level="low",
                )
                guardrails: list[str] = []
                validated = self._validate_item_advice(raw, legal_set, context=context, flags_out=guardrails)
                now_ts = time.time()
                result_state = {
                    "status": "ready",
                    "fingerprint": fp,
                    "updated_at": now_ts,
                    "latency_ms": latency_ms,
                    "model": cfg["model"],
                    "error": "",
                    "data": validated,
                }
                self._append_trace({
                    "ts": round(now_ts, 3),
                    "scope": "items",
                    "provider": cfg["provider"],
                    "model": cfg["model"],
                    "ui_lang": lang,
                    "latency_ms": latency_ms,
                    "status": "ready",
                    "context": context,
                    "legal_ids": sorted(legal_set),
                    "raw": raw,
                    "validated": validated,
                    "guardrails": guardrails,
                    "error": "",
                })
                with self._lock:
                    self._lru_put(self._item_cache, fp, result_state)
                    if self._item_state.get("fingerprint") == fp:
                        self._item_state = result_state
            except Exception as exc:
                log.warning("AI item advice skipped: %s", exc)
                now_ts = time.time()
                err_msg = str(exc)[:140]
                self._append_trace({
                    "ts": round(now_ts, 3),
                    "scope": "items",
                    "provider": cfg["provider"],
                    "model": cfg["model"],
                    "ui_lang": lang,
                    "latency_ms": 0,
                    "status": "error",
                    "context": context,
                    "legal_ids": sorted(legal_set),
                    "raw": None,
                    "validated": None,
                    "guardrails": [],
                    "error": err_msg,
                })
                with self._lock:
                    if self._item_state.get("fingerprint") == fp:
                        self._item_state = {
                            "status": "error",
                            "fingerprint": fp,
                            "updated_at": now_ts,
                            "latency_ms": 0,
                            "model": cfg["model"],
                            "error": err_msg,
                            "data": self._item_state.get("data"),
                        }
            self._notify()

        self._executor.submit(_worker)
        return True

    def request_augment_advice(
        self,
        context: dict[str, Any],
        legal_augment_ids: list[str] | set[str],
        force: bool = False,
        ui_lang: str = "zh",
        cache_key: Any | None = None,
    ) -> bool:
        """Queue async slow-track augment blind-spot review. Returns True if submitted."""
        cfg = self._effective_config()
        if not cfg["enabled"] or (_requires_api_key(cfg) and not cfg["api_key"]):
            return False
        legal_set = {str(x) for x in legal_augment_ids if x}
        if not legal_set:
            return False

        lang = "en" if ui_lang == "en" else "zh"
        fp_source = cache_key if cache_key is not None else context
        fp = _fingerprint({"kind": "augment", "model": cfg["model"], "lang": lang, "ctx": fp_source, "legal": sorted(legal_set)})
        cache_hit = False
        with self._lock:
            if not force and fp in self._augment_cache:
                self._augment_cache.move_to_end(fp)
                self._usage["cache_hits"] += 1
                _, bucket = self._ensure_month_bucket()
                bucket["cache_hits"] += 1
                self._save_monthly_usage()
                self._augment_state = dict(self._augment_cache[fp])
                cache_hit = True
            elif not force and self._augment_state.get("status") == "loading" and self._augment_state.get("fingerprint") == fp:
                return False
            else:
                self._augment_state = {
                    "status": "loading",
                    "fingerprint": fp,
                    "updated_at": time.time(),
                    "latency_ms": 0,
                    "model": cfg["model"],
                    "error": "",
                    "data": None,
                }
        self._notify()
        if cache_hit:
            return False

        sys_prompt = _build_augment_system_prompt(lang)
        user_prompt = json.dumps(context, ensure_ascii=False)

        def _worker() -> None:
            try:
                raw, latency_ms = self._call_llm_json(
                    cfg=cfg,
                    system_instruction=sys_prompt,
                    user_prompt=user_prompt,
                    schema=AUGMENT_ADVICE_SCHEMA,
                    max_output_tokens=1024,
                    thinking_level="low",
                )
                guardrails: list[str] = []
                validated = self._validate_augment_advice(raw, legal_set, context=context, flags_out=guardrails)
                now_ts = time.time()
                result_state = {
                    "status": "ready",
                    "fingerprint": fp,
                    "updated_at": now_ts,
                    "latency_ms": latency_ms,
                    "model": cfg["model"],
                    "error": "",
                    "data": validated,
                }
                self._append_trace({
                    "ts": round(now_ts, 3),
                    "scope": "augments",
                    "provider": cfg["provider"],
                    "model": cfg["model"],
                    "ui_lang": lang,
                    "latency_ms": latency_ms,
                    "status": "ready",
                    "context": context,
                    "legal_ids": sorted(legal_set),
                    "raw": raw,
                    "validated": validated,
                    "guardrails": guardrails,
                    "error": "",
                })
                with self._lock:
                    self._lru_put(self._augment_cache, fp, result_state)
                    if self._augment_state.get("fingerprint") == fp:
                        self._augment_state = result_state
            except Exception as exc:
                log.warning("AI augment advice skipped: %s", exc)
                now_ts = time.time()
                err_msg = str(exc)[:140]
                self._append_trace({
                    "ts": round(now_ts, 3),
                    "scope": "augments",
                    "provider": cfg["provider"],
                    "model": cfg["model"],
                    "ui_lang": lang,
                    "latency_ms": 0,
                    "status": "error",
                    "context": context,
                    "legal_ids": sorted(legal_set),
                    "raw": None,
                    "validated": None,
                    "guardrails": [],
                    "error": err_msg,
                })
                with self._lock:
                    if self._augment_state.get("fingerprint") == fp:
                        self._augment_state = {
                            "status": "error",
                            "fingerprint": fp,
                            "updated_at": now_ts,
                            "latency_ms": 0,
                            "model": cfg["model"],
                            "error": err_msg,
                            "data": None,
                        }
            self._notify()

        self._executor.submit(_worker)
        return True

    def shutdown(self) -> None:
        self._maint_executor.shutdown(wait=False, cancel_futures=True)
        self._executor.shutdown(wait=False, cancel_futures=True)
