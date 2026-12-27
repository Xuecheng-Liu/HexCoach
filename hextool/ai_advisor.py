"""Compatibility facade re-exporting symbols from `hextool.ai`."""

from __future__ import annotations

from .ai import (
    AUGMENT_ADVICE_SCHEMA,
    DEFAULT_GEMINI_BASE,
    DEFAULT_MODEL_BY_PROVIDER,
    DEFAULT_OLLAMA_BASE,
    DEFAULT_OPENAI_BASE,
    ITEM_ADVICE_SCHEMA,
    MAX_CACHE_ENTRIES,
    MODEL_PRICING_PER_1M,
    PING_SCHEMA,
    PROVIDER_PRESETS,
    SUPPORTED_PROVIDERS,
    AIAdvisor,
    estimate_cost_usd,
    validate_ai_base_url,
)
from .ai.guardrails import (
    extract_json_object as _extract_json_object,
)
from .ai.guardrails import (
    is_pure_ad_context as _is_pure_ad_context,
)
from .ai.guardrails import (
    smart_trim as _smart_trim,
)
from .ai.prompts import (
    build_augment_system_prompt as _build_augment_system_prompt,
)
from .ai.prompts import (
    build_item_system_prompt as _build_item_system_prompt,
)
from .ai.providers import _extract_gemini_text
from .ai.validation import (
    fingerprint as _fingerprint,
)
from .ai.validation import (
    is_local_base_url as _is_local_base_url,
)
from .ai.validation import (
    is_local_or_private_host as _is_local_or_private_host,
)
from .ai.validation import (
    is_thinking_model as _is_thinking_model,
)
from .ai.validation import (
    mask_key as _mask_key,
)
from .ai.validation import (
    normalize_ollama_base as _normalize_ollama_base,
)
from .ai.validation import (
    requires_api_key as _requires_api_key,
)

__all__ = [
    "AIAdvisor",
    "AUGMENT_ADVICE_SCHEMA",
    "DEFAULT_GEMINI_BASE",
    "DEFAULT_MODEL_BY_PROVIDER",
    "DEFAULT_OLLAMA_BASE",
    "DEFAULT_OPENAI_BASE",
    "ITEM_ADVICE_SCHEMA",
    "MAX_CACHE_ENTRIES",
    "MODEL_PRICING_PER_1M",
    "PING_SCHEMA",
    "PROVIDER_PRESETS",
    "SUPPORTED_PROVIDERS",
    "estimate_cost_usd",
    "validate_ai_base_url",
    "_build_augment_system_prompt",
    "_build_item_system_prompt",
    "_extract_gemini_text",
    "_extract_json_object",
    "_fingerprint",
    "_is_local_base_url",
    "_is_local_or_private_host",
    "_is_pure_ad_context",
    "_is_thinking_model",
    "_mask_key",
    "_normalize_ollama_base",
    "_requires_api_key",
    "_smart_trim",
]
