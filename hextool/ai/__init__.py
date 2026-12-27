"""Pluggable AI Tactical Advisor package."""

from .advisor import MAX_CACHE_ENTRIES, AIAdvisor
from .guardrails import (
    extract_json_object,
    is_pure_ad_context,
    smart_trim,
    validate_augment_advice,
    validate_item_advice,
)
from .ledger import MODEL_PRICING_PER_1M, TraceLogger, UsageLedger, estimate_cost_usd
from .prompts import (
    AUGMENT_ADVICE_SCHEMA,
    ITEM_ADVICE_SCHEMA,
    PING_SCHEMA,
    build_augment_system_prompt,
    build_item_system_prompt,
)
from .providers import (
    PROVIDERS,
    GeminiProvider,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    OllamaProvider,
    OpenAICompatProvider,
    get_provider,
)
from .validation import (
    DEFAULT_GEMINI_BASE,
    DEFAULT_MODEL_BY_PROVIDER,
    DEFAULT_OLLAMA_BASE,
    DEFAULT_OPENAI_BASE,
    PROVIDER_PRESETS,
    SUPPORTED_PROVIDERS,
    validate_ai_base_url,
)

__all__ = [
    "AIAdvisor",
    "AUGMENT_ADVICE_SCHEMA",
    "DEFAULT_GEMINI_BASE",
    "DEFAULT_MODEL_BY_PROVIDER",
    "DEFAULT_OLLAMA_BASE",
    "DEFAULT_OPENAI_BASE",
    "GeminiProvider",
    "ITEM_ADVICE_SCHEMA",
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "MAX_CACHE_ENTRIES",
    "MODEL_PRICING_PER_1M",
    "OllamaProvider",
    "OpenAICompatProvider",
    "PING_SCHEMA",
    "PROVIDERS",
    "PROVIDER_PRESETS",
    "SUPPORTED_PROVIDERS",
    "TraceLogger",
    "UsageLedger",
    "build_augment_system_prompt",
    "build_item_system_prompt",
    "estimate_cost_usd",
    "extract_json_object",
    "get_provider",
    "is_pure_ad_context",
    "smart_trim",
    "validate_ai_base_url",
    "validate_augment_advice",
    "validate_item_advice",
]
