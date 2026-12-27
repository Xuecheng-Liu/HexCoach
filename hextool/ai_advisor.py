"""Optional Cloud LLM API Asynchronous Tactical Advisor.

Architecture guarantees:
- Zero local VRAM usage (cloud REST only via `requests`, zero heavy SDK dependencies).
- Grounded context only: model receives live match data, real tooltips, and a legal
  candidate pool; output IDs are strictly validated against allowlists to prevent hallucinations.
- Fast/slow dual track: runs on a background ThreadPoolExecutor and silently degrades
  to the deterministic statistical engine when disabled, unconfigured, offline, or timed out.
- Secrets stay strictly local in `data_cache/ai_config.json` (gitignored) or env vars.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

import requests

log = logging.getLogger(__name__)

DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"

PROVIDER_PRESETS: dict[str, list[str]] = {
    "gemini": ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-neon"],
    "openai_compatible": ["deepseek-chat", "gpt-4o-mini"],
}

DEFAULT_MODEL_BY_PROVIDER: dict[str, str] = {
    "gemini": "gemini-3.5-flash-lite",
    "openai_compatible": "deepseek-chat",
}

_VALID_TONES = frozenset({"good", "warn", "danger"})
_VALID_AUGMENT_MODES = frozenset({"smart", "once_per_round", "manual"})
_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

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
            "description": "Short Chinese tactical headline (<= 24 chars).",
        },
        "reasoning": {
            "type": "string",
            "description": "Concise Chinese tactical reason grounded in the provided data (1-2 sentences).",
        },
        "macro_plan": {
            "type": "string",
            "description": "Brief next-step build direction in Chinese (<= 40 chars).",
        },
    },
    "required": ["recommended_item_id", "override_statistical", "headline", "reasoning", "macro_plan"],
}

AUGMENT_ADVICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "Concise Chinese note highlighting any hidden synergy, trap, or Day-1 new card insight (<= 60 chars).",
        },
        "card_notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "augment_id": {"type": "string"},
                    "badge": {"type": "string", "description": "Short Chinese label (<= 10 chars)."},
                    "tone": {"type": "string", "enum": ["good", "warn", "danger"]},
                    "note": {"type": "string", "description": "One-line Chinese mechanism insight (<= 36 chars)."},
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
        self._on_update = on_update
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ai-advisor")
        self._config = self._load_config()

        self._item_cache: dict[str, dict[str, Any]] = {}
        self._augment_cache: dict[str, dict[str, Any]] = {}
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
        base = {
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
        if provider not in ("gemini", "openai_compatible"):
            provider = "gemini"
        base["provider"] = provider
        base["model"] = str(base.get("model") or DEFAULT_MODEL_BY_PROVIDER[provider]).strip()
        base["base_url"] = str(base.get("base_url") or "").strip()
        base["api_key"] = str(base.get("api_key") or "").strip()
        base["enabled"] = bool(base.get("enabled"))
        aug_mode = str(base.get("augment_auto_mode") or "smart").strip().lower()
        base["augment_auto_mode"] = aug_mode if aug_mode in _VALID_AUGMENT_MODES else "smart"
        try:
            base["timeout_sec"] = max(2.0, min(20.0, float(base.get("timeout_sec") or 12.0)))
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
            if p in ("gemini", "openai_compatible"):
                cfg["provider"] = p
        if os.getenv("HEXCOACH_AI_BASE_URL"):
            cfg["base_url"] = os.getenv("HEXCOACH_AI_BASE_URL", "").strip()
        if os.getenv("HEXCOACH_AI_MODEL"):
            cfg["model"] = os.getenv("HEXCOACH_AI_MODEL", "").strip()
        if os.getenv("HEXCOACH_AI_API_KEY"):
            cfg["api_key"] = os.getenv("HEXCOACH_AI_API_KEY", "").strip()
        if os.getenv("HEXCOACH_AI_TIMEOUT"):
            try:
                cfg["timeout_sec"] = max(2.0, min(20.0, float(os.getenv("HEXCOACH_AI_TIMEOUT", "12.0"))))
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
            cfg["provider"] = p if p in ("gemini", "openai_compatible") else "gemini"
            if not str(cfg.get("model") or "").strip():
                cfg["model"] = DEFAULT_MODEL_BY_PROVIDER[cfg["provider"]]
            am = str(cfg.get("augment_auto_mode") or "smart").strip().lower()
            cfg["augment_auto_mode"] = am if am in _VALID_AUGMENT_MODES else "smart"
        return cfg

    def is_ready(self) -> bool:
        cfg = self._effective_config()
        return bool(cfg["enabled"] and cfg["api_key"])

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
        try:
            self.usage_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.usage_path.with_name(f".{self.usage_path.name}.part")
            tmp.write_text(json.dumps(self._monthly_store, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.usage_path)
        except Exception as exc:
            log.debug("Failed saving AI usage %s: %s", self.usage_path, exc)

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
            "api_key_masked": _mask_key(cfg.get("api_key") or ""),
            "ready": bool(cfg["enabled"] and has_key),
            "presets": PROVIDER_PRESETS,
            "usage": usage,
            "monthly_usage": monthly_usage,
        }

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = dict(self._config)
            if "provider" in patch and patch["provider"] is not None:
                p = str(patch["provider"]).strip().lower()
                if p not in ("gemini", "openai_compatible"):
                    raise ValueError(f"Unsupported AI provider: {p}")
                cur["provider"] = p
            if "enabled" in patch and patch["enabled"] is not None:
                cur["enabled"] = bool(patch["enabled"])
            if "model" in patch and patch["model"] is not None:
                m = str(patch["model"]).strip()
                cur["model"] = m or DEFAULT_MODEL_BY_PROVIDER[cur["provider"]]
            if "base_url" in patch and patch["base_url"] is not None:
                cur["base_url"] = str(patch["base_url"]).strip()
            if "timeout_sec" in patch and patch["timeout_sec"] is not None:
                cur["timeout_sec"] = max(2.0, min(20.0, float(patch["timeout_sec"])))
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
            tmp = self.config_path.with_name(f".{self.config_path.name}.part")
            tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.config_path)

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

    def _record_usage(self, provider: str, model: str, body_json: Any) -> None:
        in_tok = 0
        out_tok = 0
        if isinstance(body_json, dict):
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
        cost_usd = estimate_cost_usd(model, in_tok, out_tok)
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
        api_key = str(cfg.get("api_key") or "").strip()
        if not api_key:
            raise RuntimeError("未配置 API Key")
        provider = cfg.get("provider", "gemini")
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER[provider]).strip()
        timeout = float(cfg.get("timeout_sec") or 12.0)
        base_url = str(cfg.get("base_url") or "").strip().rstrip("/")

        resp_status = ""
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
            resp = requests.post(endpoint, headers=headers, json=payload, timeout=max(timeout, 10.0))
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
        else:
            endpoint = f"{base_url or DEFAULT_OPENAI_BASE}/chat/completions"
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_instruction},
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
        self._record_usage(provider, model, body_json)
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
    def _validate_item_advice(raw: dict[str, Any], legal_ids: set[str]) -> dict[str, Any]:
        rec_id = str(raw.get("recommended_item_id") or "").strip()
        override = bool(raw.get("override_statistical", False))
        if not rec_id or rec_id not in legal_ids:
            rec_id = ""
            override = False
        return {
            "recommended_item_id": rec_id or None,
            "override_statistical": override,
            "headline": str(raw.get("headline") or "").strip()[:48],
            "reasoning": str(raw.get("reasoning") or "").strip()[:220],
            "macro_plan": str(raw.get("macro_plan") or "").strip()[:100],
        }

    @staticmethod
    def _validate_augment_advice(raw: dict[str, Any], legal_ids: set[str]) -> dict[str, Any]:
        notes_out: list[dict[str, str]] = []
        for entry in raw.get("card_notes") or []:
            if not isinstance(entry, dict):
                continue
            aid = str(entry.get("augment_id") or "").strip()
            if aid not in legal_ids:
                continue
            tone = str(entry.get("tone") or "warn").strip().lower()
            if tone not in _VALID_TONES:
                tone = "warn"
            notes_out.append({
                "augment_id": aid,
                "badge": str(entry.get("badge") or "AI提示").strip()[:16],
                "tone": tone,
                "note": str(entry.get("note") or "").strip()[:90],
            })
        return {
            "summary": str(raw.get("summary") or "").strip()[:140],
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
        if not cfg["enabled"] or not cfg["api_key"]:
            return False
        legal_set = {str(x) for x in legal_item_ids if x}
        if not legal_set:
            return False

        lang = "en" if ui_lang == "en" else "zh"
        fp_source = cache_key if cache_key is not None else context
        fp = _fingerprint({"kind": "item", "model": cfg["model"], "lang": lang, "ctx": fp_source, "legal": sorted(legal_set)})
        with self._lock:
            if not force and fp in self._item_cache:
                self._usage["cache_hits"] += 1
                _, bucket = self._ensure_month_bucket()
                bucket["cache_hits"] += 1
                self._save_monthly_usage()
                self._item_state = dict(self._item_cache[fp])
                self._notify()
                return False
            if not force and self._item_state.get("status") == "loading" and self._item_state.get("fingerprint") == fp:
                return False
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

        if lang == "en":
            sys_prompt = (
                "You are a League of Legends ARAM: Mayhem tactical item build advisor. "
                "Base your analysis strictly on the provided live match data, picked augment tooltips, and legal candidate items. "
                "Never invent item IDs or stats. `recommended_item_id` must be from `candidates[].id` (or empty string). "
                "Respond strictly in concise, natural English JSON."
            )
        else:
            sys_prompt = (
                "你是《英雄联盟》海克斯大乱斗（ARAM: Mayhem）出装战术参谋。"
                "严格只根据输入中的真实战局数据、已拿海克斯描述与合法候选装备池进行推理，严禁编造不存在的装备ID或虚构数值。"
                "你的 recommended_item_id 必须来自 candidates 中的 id（否则留空）。用精炼、接地气的中文给出 JSON。"
            )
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
                validated = self._validate_item_advice(raw, legal_set)
                result_state = {
                    "status": "ready",
                    "fingerprint": fp,
                    "updated_at": time.time(),
                    "latency_ms": latency_ms,
                    "model": cfg["model"],
                    "error": "",
                    "data": validated,
                }
                with self._lock:
                    self._item_cache[fp] = result_state
                    if self._item_state.get("fingerprint") == fp:
                        self._item_state = result_state
            except Exception as exc:
                log.warning("AI item advice skipped: %s", exc)
                with self._lock:
                    if self._item_state.get("fingerprint") == fp:
                        self._item_state = {
                            "status": "error",
                            "fingerprint": fp,
                            "updated_at": time.time(),
                            "latency_ms": 0,
                            "model": cfg["model"],
                            "error": str(exc)[:140],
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
        if not cfg["enabled"] or not cfg["api_key"]:
            return False
        legal_set = {str(x) for x in legal_augment_ids if x}
        if not legal_set:
            return False

        lang = "en" if ui_lang == "en" else "zh"
        fp_source = cache_key if cache_key is not None else context
        fp = _fingerprint({"kind": "augment", "model": cfg["model"], "lang": lang, "ctx": fp_source, "legal": sorted(legal_set)})
        with self._lock:
            if not force and fp in self._augment_cache:
                self._usage["cache_hits"] += 1
                _, bucket = self._ensure_month_bucket()
                bucket["cache_hits"] += 1
                self._save_monthly_usage()
                self._augment_state = dict(self._augment_cache[fp])
                self._notify()
                return False
            if not force and self._augment_state.get("status") == "loading" and self._augment_state.get("fingerprint") == fp:
                return False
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

        if lang == "en":
            sys_prompt = (
                "You are a League of Legends ARAM: Mayhem augment mechanics reviewer. "
                "Spot blind-spots missed by static stats: (1) true value of unseen/low-sample new augments from their tooltips; "
                "(2) hidden synergies or mechanical conflicts with picked augments or champion kit. "
                "Only output legal candidate `augment_id`s and never invent effects outside the provided tooltips. "
                "Respond strictly in concise English JSON (`summary`, `card_notes` with short `badge` and 1-line `note`)."
            )
        else:
            sys_prompt = (
                "你是《英雄联盟》海克斯大乱斗（ARAM: Mayhem）海克斯机制复核参谋。"
                "你的任务是补足统计数据的盲区：重点识别 (1) 样本极低或首日新卡（unseen=true）的真实实战价值；"
                "(2) 候选卡与已拿海克斯/英雄技能之间未写进规则表的隐藏联动或机制冲突。"
                "只准输出合法候选 augment_id，严禁脱离提供的 tooltip 瞎编效果。只对真正有价值的发现输出 card_notes。输出 JSON。"
            )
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
                validated = self._validate_augment_advice(raw, legal_set)
                result_state = {
                    "status": "ready",
                    "fingerprint": fp,
                    "updated_at": time.time(),
                    "latency_ms": latency_ms,
                    "model": cfg["model"],
                    "error": "",
                    "data": validated,
                }
                with self._lock:
                    self._augment_cache[fp] = result_state
                    if self._augment_state.get("fingerprint") == fp:
                        self._augment_state = result_state
            except Exception as exc:
                log.warning("AI augment advice skipped: %s", exc)
                with self._lock:
                    if self._augment_state.get("fingerprint") == fp:
                        self._augment_state = {
                            "status": "error",
                            "fingerprint": fp,
                            "updated_at": time.time(),
                            "latency_ms": 0,
                            "model": cfg["model"],
                            "error": str(exc)[:140],
                            "data": None,
                        }
            self._notify()

        self._executor.submit(_worker)
        return True

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False)
