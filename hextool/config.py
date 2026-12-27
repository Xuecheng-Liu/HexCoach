"""Unified application settings (`CLI > Env > Defaults`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict


class HexCoachSettings(BaseSettings):
    """Typed runtime configuration loaded from `HEXCOACH_*` environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="HEXCOACH_",
        extra="ignore",
        case_sensitive=False,
    )

    host: str = "127.0.0.1"
    port: int = 8765
    lan_token: str | None = None
    cache_dir: Path | None = None
    log_level: str = "INFO"

    ai_enabled: bool | None = None
    ai_provider: str | None = None
    ai_base_url: str | None = None
    ai_model: str | None = None
    ai_api_key: str | None = None
    ai_timeout: float | None = None


def load_settings(**cli_overrides: Any) -> HexCoachSettings:
    """Load settings from environment variables and apply non-None CLI overrides."""
    base = HexCoachSettings()
    overrides = {k: v for k, v in cli_overrides.items() if v is not None}
    if not overrides:
        return base
    return base.model_copy(update=overrides)
