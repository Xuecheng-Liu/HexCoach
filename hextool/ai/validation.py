"""AI provider constants, URL SSRF guards, key masking, and cache fingerprinting."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from typing import Any
from urllib.parse import urlparse

DEFAULT_OLLAMA_BASE = "http://127.0.0.1:11434"
DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"

SUPPORTED_PROVIDERS = ("ollama", "gemini", "openai_compatible")

PROVIDER_PRESETS: dict[str, list[str]] = {
    "ollama": ["qwen3:8b", "qwen3.5:9b", "qwen2.5:7b"],
    "gemini": [
        "gemini-3.5-flash-lite",
        "gemini-3.6-flash",
        "gemini-3.8-flash",
        "gemini-2.5-flash-lite",
        "gemini-4-hydrogen",
        "gemini-4-neon",
    ],
    "openai_compatible": ["deepseek-chat", "gpt-4o-mini"],
}

DEFAULT_MODEL_BY_PROVIDER: dict[str, str] = {
    "ollama": "qwen3:8b",
    "gemini": "gemini-3.5-flash-lite",
    "openai_compatible": "deepseek-chat",
}

_THINKING_MODEL_MARKERS = ("qwen3", "deepseek-r1", "qwq", "gpt-oss", "magistral", "cogito")
VALID_AUGMENT_MODES = frozenset({"smart", "once_per_round", "manual"})


def is_thinking_model(model: str) -> bool:
    m = (model or "").strip().lower()
    return any(marker in m for marker in _THINKING_MODEL_MARKERS)


def is_local_base_url(base_url: str) -> bool:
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


def is_local_or_private_host(hostname: str) -> bool:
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

    is_local_lan = is_local_or_private_host(host)
    prov = (provider or "gemini").strip().lower()
    if prov == "ollama":
        if not is_local_lan:
            raise ValueError("Ollama base URL must point to localhost or a private LAN address")
    elif scheme == "http" and not is_local_lan:
        raise ValueError("Remote AI base URLs must use HTTPS")

    return raw.rstrip("/")


def normalize_ollama_base(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return DEFAULT_OLLAMA_BASE
    if base.lower().endswith("/v1"):
        base = base[:-3].rstrip("/")
    return base or DEFAULT_OLLAMA_BASE


def normalize_gemini_endpoint(base_url: str) -> str:
    """Normalize Gemini base URL into a valid `/v1beta/interactions` endpoint."""
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return f"{DEFAULT_GEMINI_BASE}/interactions"
    low = base.lower()
    if low.endswith("/interactions"):
        return base
    if low.endswith("generativelanguage.googleapis.com"):
        return f"{base}/v1beta/interactions"
    return f"{base}/interactions"


def requires_api_key(cfg: dict[str, Any]) -> bool:
    provider = str(cfg.get("provider") or "gemini").strip().lower()
    if provider == "ollama":
        return False
    if provider == "openai_compatible" and is_local_base_url(str(cfg.get("base_url") or "")):
        return False
    return True


def mask_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "****"
    return f"{k[:4]}...{k[-4:]}"


def fingerprint(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]
