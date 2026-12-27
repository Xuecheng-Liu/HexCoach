"""Pydantic request, response, and domain contract models for HexCoach API & OpenAPI."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _ExtensibleModel(BaseModel):
    """Base contract model preserving forward-compatible nested fields."""

    model_config = ConfigDict(extra="allow")


# ------------------------------------------------------------------
# Request DTOs
# ------------------------------------------------------------------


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


# ------------------------------------------------------------------
# Shared Error Envelope
# ------------------------------------------------------------------


class ErrorResponse(BaseModel):
    error_code: str
    detail: str
    status_code: int


# ------------------------------------------------------------------
# State & Event Contracts
# ------------------------------------------------------------------


class RoundStateModel(_ExtensibleModel):
    selection_active: bool
    round_number: int
    slot_rerolled: list[bool]
    last_auto_picked_id: str | None = None
    last_auto_pick_method: str = ""


class SettingsModel(_ExtensibleModel):
    band: str
    client_locale: str
    ui_lang: str
    rerolls_left: int
    auto_sync_game: bool
    auto_ocr: bool
    auto_record_pick: bool
    scan_monitor_fallback: bool
    monitor_index: int
    voice_id: str
    voice_speed: float
    live_tts_fallback: bool


class DatasetStatusModel(_ExtensibleModel):
    patch: str = ""
    seq: int = 0
    matches: int = 0
    snapshot_at: str = ""
    ddragon_version: str = ""
    catalog_version: int = 1
    syncing: bool = False
    last_checked_at: float = 0.0
    last_updated_at: float = 0.0
    last_check_result: str = ""
    last_summary: str = ""
    last_error: str = ""
    auto_interval_hours: int = 6
    patch_gap: dict[str, Any] = Field(default_factory=dict)


class GameStatusModel(_ExtensibleModel):
    connected: bool
    phase: str
    source: str
    active_player: str = ""
    locale: str | None = None
    region: str | None = None
    client_version: str | None = None


class OcrStatusModel(_ExtensibleModel):
    window_found: bool
    last_mode: str
    last_raw_texts: list[str] = Field(default_factory=list)
    last_detected_at: float = 0.0
    source: str = "demo"


class ControlStateModel(_ExtensibleModel):
    my_hero_id: str
    ally_ids: list[str]
    enemy_ids: list[str]
    choice_augment_ids: list[str]
    picked_augment_ids: list[str]


# ------------------------------------------------------------------
# AI Contracts
# ------------------------------------------------------------------


class AIUsageModel(_ExtensibleModel):
    requests: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_usd: float = 0.0


class AIMonthlyUsageModel(AIUsageModel):
    month: str = ""


class AISlotStateModel(_ExtensibleModel):
    status: str = "idle"
    fingerprint: str = ""
    updated_at: float = 0.0
    latency_ms: int = 0
    model: str = ""
    error: str = ""
    data: dict[str, Any] | None = None


class AIAdviceSnapshotModel(_ExtensibleModel):
    enabled: bool = False
    ready: bool = False
    provider: str = "gemini"
    model: str = ""
    augment_auto_mode: str = "smart"
    has_api_key: bool = False
    usage: AIUsageModel = Field(default_factory=AIUsageModel)
    monthly_usage: AIMonthlyUsageModel = Field(default_factory=AIMonthlyUsageModel)
    item: AISlotStateModel = Field(default_factory=AISlotStateModel)
    augment: AISlotStateModel = Field(default_factory=AISlotStateModel)


class AIPublicConfigModel(_ExtensibleModel):
    enabled: bool
    provider: str
    model: str
    base_url: str
    timeout_sec: float
    augment_auto_mode: str
    has_api_key: bool
    requires_api_key: bool
    api_key_masked: str
    ready: bool
    presets: dict[str, list[str]]
    usage: AIUsageModel
    monthly_usage: AIMonthlyUsageModel


class AITestResponse(_ExtensibleModel):
    ok: bool
    latency_ms: int
    provider: str
    model: str
    message: str


class OllamaModelsResponse(BaseModel):
    models: list[str]


class StateSnapshotResponse(_ExtensibleModel):
    version: int
    announce_seq: int
    round_state: RoundStateModel
    settings: SettingsModel
    voice_status: dict[str, Any]
    dataset: DatasetStatusModel
    game_status: GameStatusModel
    ocr_status: OcrStatusModel
    ai_advice: AIAdviceSnapshotModel
    state: ControlStateModel
    evaluation: dict[str, Any]
    bench_ranked: list[dict[str, Any]] = Field(default_factory=list)
    item_advice: dict[str, Any] = Field(default_factory=dict)
    overlay_geometry: dict[str, Any] = Field(default_factory=dict)


class StateUnchangedResponse(BaseModel):
    unchanged: Literal[True]
    version: int


class StateEventPayload(BaseModel):
    event: str
    version: int
    announce_seq: int
    selection_active: bool
    phase: str
    ts: float
    snapshot: dict[str, Any] | None = None


class CatalogResponse(_ExtensibleModel):
    catalog_version: int
    heroes: list[dict[str, Any]]
    augments: list[dict[str, Any]]
    monitors: list[dict[str, Any]]


class VisionScanResponse(BaseModel):
    scan: dict[str, Any]
    snapshot: StateSnapshotResponse


class VoiceBuildResponse(BaseModel):
    job: dict[str, Any]
    snapshot: StateSnapshotResponse


class DataSyncResponse(BaseModel):
    sync: dict[str, Any]
    snapshot: StateSnapshotResponse


class AIConfigUpdateResponse(BaseModel):
    config: AIPublicConfigModel
    snapshot: StateSnapshotResponse


class AIAnalyzeResponse(BaseModel):
    submitted: dict[str, bool]
    snapshot: StateSnapshotResponse


# ------------------------------------------------------------------
# Health & Diagnostics Contracts
# ------------------------------------------------------------------


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    uptime_sec: float
    catalog_version: int
    dataset_patch: str


class WorkerMetricModel(BaseModel):
    count: int = 0
    errors: int = 0
    last_ms: float = 0.0
    p95_ms: float = 0.0


class DiagnosticsResponse(_ExtensibleModel):
    status: Literal["ok"] = "ok"
    version: str
    uptime_sec: float
    metrics: dict[str, WorkerMetricModel]
    workers: dict[str, bool]
    event_broker: dict[str, Any]
    dataset: dict[str, Any]
    ai: dict[str, Any]
    voice: dict[str, Any]
