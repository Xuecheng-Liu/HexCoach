"""Compatibility facade exposing `AppController`, `create_app`, and API DTOs."""

from __future__ import annotations

from .api import MAX_UPLOAD_IMAGE_BYTES, STATIC_DIR, create_app
from .domain import (
    AIAnalyzeRequest,
    AIConfigUpdateRequest,
    AITestRequest,
    Base64ImageRequest,
    BuildVoicePackRequest,
    PickAugmentRequest,
    SyncDataRequest,
    UpdateStateRequest,
)
from .engine import AppController

__all__ = [
    "AIAnalyzeRequest",
    "AIConfigUpdateRequest",
    "AITestRequest",
    "AppController",
    "Base64ImageRequest",
    "BuildVoicePackRequest",
    "MAX_UPLOAD_IMAGE_BYTES",
    "PickAugmentRequest",
    "STATIC_DIR",
    "SyncDataRequest",
    "UpdateStateRequest",
    "create_app",
]
