"""AI cost estimation, persistent monthly usage ledger, and rotating JSONL trace logger."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Approximate USD per 1M tokens: (input_rate, output_rate)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-helium": (1.50, 7.50),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (5.00, 25.00),
    "deepseek-chat": (0.27, 1.10),
    "gpt-4o-mini": (0.15, 0.60),
}

DEFAULT_TRACE_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_TRACE_BACKUP_COUNT = 2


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


def _empty_usage() -> dict[str, Any]:
    return {
        "requests": 0,
        "cache_hits": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_usd": 0.0,
    }


class UsageLedger:
    """Thread-safe session and persistent monthly token/cost ledger."""

    def __init__(self, usage_path: Path) -> None:
        self.usage_path = Path(usage_path)
        self._lock = threading.Lock()
        self._session: dict[str, Any] = _empty_usage()
        self._monthly_store: dict[str, dict[str, Any]] = self._load_monthly()

    def _load_monthly(self) -> dict[str, dict[str, Any]]:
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

    def _save_monthly_locked(self) -> None:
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

    def _ensure_month_locked(self) -> dict[str, Any]:
        ym = _current_month_key()
        bucket = self._monthly_store.get(ym)
        if bucket is None:
            bucket = _empty_usage()
            self._monthly_store[ym] = bucket
        return bucket

    def record_request(self, model: str, input_tokens: int, output_tokens: int, is_local: bool = False) -> None:
        in_tok = max(0, int(input_tokens))
        out_tok = max(0, int(output_tokens))
        cost_usd = 0.0 if is_local else estimate_cost_usd(model, in_tok, out_tok)
        with self._lock:
            self._session["requests"] += 1
            self._session["input_tokens"] += in_tok
            self._session["output_tokens"] += out_tok
            self._session["estimated_usd"] = round(float(self._session.get("estimated_usd") or 0.0) + cost_usd, 6)
            bucket = self._ensure_month_locked()
            bucket["requests"] += 1
            bucket["input_tokens"] += in_tok
            bucket["output_tokens"] += out_tok
            bucket["estimated_usd"] = round(float(bucket.get("estimated_usd") or 0.0) + cost_usd, 6)
            self._save_monthly_locked()

    def record_cache_hit(self) -> None:
        with self._lock:
            self._session["cache_hits"] += 1
            bucket = self._ensure_month_locked()
            bucket["cache_hits"] += 1
            self._save_monthly_locked()

    def get_snapshot(self) -> tuple[dict[str, Any], dict[str, Any]]:
        ym = _current_month_key()
        with self._lock:
            usage = {
                **self._session,
                "estimated_usd": round(float(self._session.get("estimated_usd") or 0.0), 6),
            }
            bucket = self._monthly_store.get(ym) or {}
            monthly = {
                "month": ym,
                "requests": int(bucket.get("requests") or 0),
                "cache_hits": int(bucket.get("cache_hits") or 0),
                "input_tokens": int(bucket.get("input_tokens") or 0),
                "output_tokens": int(bucket.get("output_tokens") or 0),
                "estimated_usd": round(float(bucket.get("estimated_usd") or 0.0), 6),
            }
            return usage, monthly


class TraceLogger:
    """Rotating JSONL trace writer backed by stdlib RotatingFileHandler."""

    def __init__(
        self,
        trace_path: Path,
        max_bytes: int = DEFAULT_TRACE_MAX_BYTES,
        backup_count: int = DEFAULT_TRACE_BACKUP_COUNT,
    ) -> None:
        self.trace_path = Path(trace_path)
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self._lock = threading.Lock()
        self._handler: RotatingFileHandler | None = None

    def _ensure_handler_locked(self) -> RotatingFileHandler:
        if self._handler is None:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(
                str(self.trace_path),
                maxBytes=self.max_bytes,
                backupCount=self.backup_count,
                encoding="utf-8",
                delay=True,
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._handler = handler
        return self._handler

    def append(self, record: dict[str, Any]) -> None:
        """Append one anonymized JSONL trace record without blocking the advisor lock."""
        try:
            line = json.dumps(record, ensure_ascii=False)
            log_rec = logging.LogRecord(
                name="hexcoach.ai_trace",
                level=logging.INFO,
                pathname="",
                lineno=0,
                msg=line,
                args=(),
                exc_info=None,
            )
            with self._lock:
                handler = self._ensure_handler_locked()
                handler.emit(log_rec)
        except Exception as exc:
            log.debug("Failed writing AI trace %s: %s", self.trace_path, exc)

    def close(self) -> None:
        with self._lock:
            if self._handler is not None:
                try:
                    self._handler.close()
                except Exception:
                    pass
                self._handler = None
