"""Thread-safe async LLM advisor orchestrating providers, LRU caches, ledger, and guardrails."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from .guardrails import validate_augment_advice, validate_item_advice
from .ledger import TraceLogger, UsageLedger
from .prompts import (
    AUGMENT_ADVICE_SCHEMA,
    ITEM_ADVICE_SCHEMA,
    PING_SCHEMA,
    build_augment_system_prompt,
    build_item_system_prompt,
)
from .providers import OLLAMA_PROVIDER, LLMRequest, get_provider
from .validation import (
    DEFAULT_MODEL_BY_PROVIDER,
    PROVIDER_PRESETS,
    SUPPORTED_PROVIDERS,
    VALID_AUGMENT_MODES,
    fingerprint,
    mask_key,
    requires_api_key,
    validate_ai_base_url,
)

log = logging.getLogger(__name__)

_WARMUP_DEBOUNCE_SEC = 120.0
MAX_CACHE_ENTRIES = 128


class AIAdvisor:
    """Thread-safe async Local/Cloud LLM advisor for HexCoach item builds and augment blind-spots."""

    def __init__(
        self,
        config_path: Path,
        on_update: Callable[[], None] | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.config_path = Path(config_path)
        self.usage_path = self.config_path.with_name("ai_usage.json")
        self.trace_path = self.config_path.with_name("ai_traces.jsonl")
        self._on_update = on_update
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ai-advisor")
        self._maint_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-maint")
        self._owns_client = http_client is None
        self._http_client = http_client or httpx.Client(
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
            timeout=httpx.Timeout(connect=5.0, read=35.0, write=10.0, pool=5.0),
        )
        self._ledger = UsageLedger(self.usage_path)
        self._trace = TraceLogger(self.trace_path)
        self._config = self._load_config()
        self._last_warmup_at: float = 0.0

        self._item_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._augment_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._item_state: dict[str, Any] = self._empty_slot_state()
        self._augment_state: dict[str, Any] = self._empty_slot_state()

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

        provider = str(base.get("provider") or "gemini").strip().lower()
        if provider not in SUPPORTED_PROVIDERS:
            provider = "gemini"
        base["provider"] = provider
        base["model"] = str(base.get("model") or DEFAULT_MODEL_BY_PROVIDER[provider]).strip()
        base["base_url"] = str(base.get("base_url") or "").strip()
        base["api_key"] = str(base.get("api_key") or "").strip()
        base["enabled"] = bool(base.get("enabled"))
        aug_mode = str(base.get("augment_auto_mode") or "smart").strip().lower()
        base["augment_auto_mode"] = aug_mode if aug_mode in VALID_AUGMENT_MODES else "smart"
        try:
            base["timeout_sec"] = max(2.0, min(60.0, float(base.get("timeout_sec") or 12.0)))
        except (TypeError, ValueError):
            base["timeout_sec"] = 12.0
        return base

    def _effective_config(self, override: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            cfg = dict(self._config)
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
            cfg["augment_auto_mode"] = am if am in VALID_AUGMENT_MODES else "smart"
        return cfg

    def is_ready(self) -> bool:
        cfg = self._effective_config()
        return bool(cfg["enabled"] and (cfg["api_key"] or not requires_api_key(cfg)))

    @staticmethod
    def _lru_put(cache: OrderedDict[str, dict[str, Any]], key: str, value: dict[str, Any]) -> None:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > MAX_CACHE_ENTRIES:
            cache.popitem(last=False)

    # ------------------------------------------------------------------
    # Ollama Helpers
    # ------------------------------------------------------------------

    def list_ollama_models(self, base_url: str = "") -> list[str]:
        return OLLAMA_PROVIDER.list_models(self._http_client, base_url)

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
        base_url = str(cfg.get("base_url") or "")
        validate_ai_base_url(base_url, "ollama")
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER["ollama"]).strip()

        def _do_warmup() -> None:
            try:
                OLLAMA_PROVIDER.warmup(self._http_client, base_url, model, keep_alive=keep_alive)
            except Exception as exc:
                log.debug("Ollama warmup skipped: %s", exc)

        self._maint_executor.submit(_do_warmup)
        return True

    def unload_ollama(self) -> bool:
        """Non-blocking Ollama model unload (keep_alive=0) to reclaim VRAM when idle."""
        cfg = self._effective_config()
        if cfg.get("provider") != "ollama":
            return False
        base_url = str(cfg.get("base_url") or "")
        validate_ai_base_url(base_url, "ollama")
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER["ollama"]).strip()

        def _do_unload() -> None:
            try:
                OLLAMA_PROVIDER.unload(self._http_client, base_url, model)
            except Exception as exc:
                log.debug("Ollama unload skipped: %s", exc)

        self._maint_executor.submit(_do_unload)
        return True

    # ------------------------------------------------------------------
    # Public Config & Snapshot
    # ------------------------------------------------------------------

    def get_public_config(self) -> dict[str, Any]:
        cfg = self._effective_config()
        has_key = bool(cfg.get("api_key"))
        req_key = requires_api_key(cfg)
        usage, monthly_usage = self._ledger.get_snapshot()
        return {
            "enabled": bool(cfg["enabled"]),
            "provider": cfg["provider"],
            "model": cfg["model"],
            "base_url": cfg["base_url"],
            "timeout_sec": float(cfg["timeout_sec"]),
            "augment_auto_mode": cfg.get("augment_auto_mode", "smart"),
            "has_api_key": has_key,
            "requires_api_key": req_key,
            "api_key_masked": mask_key(cfg.get("api_key") or ""),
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
                if am not in VALID_AUGMENT_MODES:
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
            return {
                "enabled": cfg["enabled"],
                "ready": cfg["ready"],
                "provider": cfg["provider"],
                "model": cfg["model"],
                "augment_auto_mode": cfg["augment_auto_mode"],
                "has_api_key": cfg["has_api_key"],
                "usage": cfg["usage"],
                "monthly_usage": cfg["monthly_usage"],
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
    # Provider Dispatch & Test Connection
    # ------------------------------------------------------------------

    def _call_llm_json(
        self,
        cfg: dict[str, Any],
        system_instruction: str,
        user_prompt: str,
        schema: dict[str, Any],
        max_output_tokens: int = 1024,
        thinking_level: str | None = "low",
    ) -> tuple[dict[str, Any], int]:
        provider_name = str(cfg.get("provider") or "gemini")
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER.get(provider_name, "gemini-3.5-flash-lite")).strip()
        provider = get_provider(provider_name)
        resp = provider.call_json(
            self._http_client,
            cfg,
            LLMRequest(
                system_instruction=system_instruction,
                user_prompt=user_prompt,
                schema=schema,
                max_output_tokens=max_output_tokens,
                thinking_level=thinking_level,
            ),
        )
        self._ledger.record_request(
            model=model,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            is_local=resp.is_local,
        )
        return resp.parsed, resp.latency_ms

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
    # Guardrail wrappers (kept as staticmethods for compatibility)
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_item_advice(
        raw: dict[str, Any],
        legal_ids: set[str],
        context: dict[str, Any] | None = None,
        flags_out: list[str] | None = None,
    ) -> dict[str, Any]:
        return validate_item_advice(raw, legal_ids, context=context, flags_out=flags_out)

    @staticmethod
    def _validate_augment_advice(
        raw: dict[str, Any],
        legal_ids: set[str],
        context: dict[str, Any] | None = None,
        flags_out: list[str] | None = None,
    ) -> dict[str, Any]:
        return validate_augment_advice(raw, legal_ids, context=context, flags_out=flags_out)

    # ------------------------------------------------------------------
    # Grounded Async Tactical Requests
    # ------------------------------------------------------------------

    def _submit_advice_job(
        self,
        *,
        kind: str,
        scope: str,
        context: dict[str, Any],
        legal_ids: list[str] | set[str],
        force: bool,
        ui_lang: str,
        cache_key: Any | None,
        schema: dict[str, Any],
        sys_prompt: str,
        validator: Callable[..., dict[str, Any]],
        preserve_data_on_pending: bool,
    ) -> bool:
        cfg = self._effective_config()
        if not cfg["enabled"] or (requires_api_key(cfg) and not cfg["api_key"]):
            return False
        legal_set = {str(x) for x in legal_ids if x}
        if not legal_set:
            return False

        lang = "en" if ui_lang == "en" else "zh"
        fp_source = cache_key if cache_key is not None else context
        fp = fingerprint({"kind": kind, "model": cfg["model"], "lang": lang, "ctx": fp_source, "legal": sorted(legal_set)})

        cache = self._item_cache if kind == "item" else self._augment_cache
        cache_hit = False
        with self._lock:
            state = self._item_state if kind == "item" else self._augment_state
            if not force and fp in cache:
                cache.move_to_end(fp)
                self._ledger.record_cache_hit()
                new_state = dict(cache[fp])
                cache_hit = True
            elif not force and state.get("status") == "loading" and state.get("fingerprint") == fp:
                return False
            else:
                new_state = {
                    "status": "loading",
                    "fingerprint": fp,
                    "updated_at": time.time(),
                    "latency_ms": 0,
                    "model": cfg["model"],
                    "error": "",
                    "data": state.get("data") if preserve_data_on_pending else None,
                }
            if kind == "item":
                self._item_state = new_state
            else:
                self._augment_state = new_state

        self._notify()
        if cache_hit:
            return False

        user_prompt = json.dumps(context, ensure_ascii=False)

        def _worker() -> None:
            try:
                raw, latency_ms = self._call_llm_json(
                    cfg=cfg,
                    system_instruction=sys_prompt,
                    user_prompt=user_prompt,
                    schema=schema,
                    max_output_tokens=1024,
                    thinking_level="low",
                )
                guardrails: list[str] = []
                validated = validator(raw, legal_set, context=context, flags_out=guardrails)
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
                self._trace.append({
                    "ts": round(now_ts, 3),
                    "scope": scope,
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
                    self._lru_put(cache, fp, result_state)
                    cur_state = self._item_state if kind == "item" else self._augment_state
                    if cur_state.get("fingerprint") == fp:
                        if kind == "item":
                            self._item_state = result_state
                        else:
                            self._augment_state = result_state
            except Exception as exc:
                log.warning("AI %s advice skipped: %s", kind, exc)
                now_ts = time.time()
                err_msg = str(exc)[:140]
                self._trace.append({
                    "ts": round(now_ts, 3),
                    "scope": scope,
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
                    cur_state = self._item_state if kind == "item" else self._augment_state
                    if cur_state.get("fingerprint") == fp:
                        err_state = {
                            "status": "error",
                            "fingerprint": fp,
                            "updated_at": now_ts,
                            "latency_ms": 0,
                            "model": cfg["model"],
                            "error": err_msg,
                            "data": cur_state.get("data") if preserve_data_on_pending else None,
                        }
                        if kind == "item":
                            self._item_state = err_state
                        else:
                            self._augment_state = err_state
            self._notify()

        self._executor.submit(_worker)
        return True

    def request_item_advice(
        self,
        context: dict[str, Any],
        legal_item_ids: list[str] | set[str],
        force: bool = False,
        ui_lang: str = "zh",
        cache_key: Any | None = None,
    ) -> bool:
        """Queue async item-build review. Returns True if a new job was submitted."""
        lang = "en" if ui_lang == "en" else "zh"
        return self._submit_advice_job(
            kind="item",
            scope="items",
            context=context,
            legal_ids=legal_item_ids,
            force=force,
            ui_lang=lang,
            cache_key=cache_key,
            schema=ITEM_ADVICE_SCHEMA,
            sys_prompt=build_item_system_prompt(lang),
            validator=self._validate_item_advice,
            preserve_data_on_pending=True,
        )

    def request_augment_advice(
        self,
        context: dict[str, Any],
        legal_augment_ids: list[str] | set[str],
        force: bool = False,
        ui_lang: str = "zh",
        cache_key: Any | None = None,
    ) -> bool:
        """Queue async slow-track augment blind-spot review. Returns True if submitted."""
        lang = "en" if ui_lang == "en" else "zh"
        return self._submit_advice_job(
            kind="augment",
            scope="augments",
            context=context,
            legal_ids=legal_augment_ids,
            force=force,
            ui_lang=lang,
            cache_key=cache_key,
            schema=AUGMENT_ADVICE_SCHEMA,
            sys_prompt=build_augment_system_prompt(lang),
            validator=self._validate_augment_advice,
            preserve_data_on_pending=False,
        )

    def shutdown(self) -> None:
        self._maint_executor.shutdown(wait=False, cancel_futures=True)
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._trace.close()
        if self._owns_client:
            try:
                self._http_client.close()
            except Exception:
                pass
