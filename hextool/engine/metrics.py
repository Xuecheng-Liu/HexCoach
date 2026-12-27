"""Lightweight thread-safe runtime telemetry for HexCoach workers."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Any


class RuntimeMetrics:
    """Tracks count, errors, last latency, and rolling P95 latency for core operations."""

    def __init__(self, window_size: int = 64) -> None:
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self._window_size = max(1, int(window_size))
        self._series: dict[str, deque[float]] = {
            "riot_poll": deque(maxlen=self._window_size),
            "ocr_scan": deque(maxlen=self._window_size),
            "data_sync": deque(maxlen=self._window_size),
        }
        self._counts: dict[str, int] = {k: 0 for k in self._series}
        self._errors: dict[str, int] = {k: 0 for k in self._series}
        self._last_ms: dict[str, float] = {k: 0.0 for k in self._series}

    @property
    def uptime_sec(self) -> float:
        return round(max(0.0, time.monotonic() - self._started_at), 2)

    def record(self, name: str, elapsed_ms: float, error: bool = False) -> None:
        val = round(max(0.0, float(elapsed_ms)), 2)
        with self._lock:
            if name not in self._series:
                self._series[name] = deque(maxlen=self._window_size)
                self._counts[name] = 0
                self._errors[name] = 0
                self._last_ms[name] = 0.0
            self._series[name].append(val)
            self._counts[name] += 1
            self._last_ms[name] = val
            if error:
                self._errors[name] += 1

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            out: dict[str, dict[str, Any]] = {}
            for name, samples in self._series.items():
                if samples:
                    ordered = sorted(samples)
                    idx = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
                    p95 = round(ordered[idx], 2)
                else:
                    p95 = 0.0
                out[name] = {
                    "count": self._counts[name],
                    "errors": self._errors[name],
                    "last_ms": self._last_ms[name],
                    "p95_ms": p95,
                }
            return out
