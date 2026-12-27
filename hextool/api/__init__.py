"""FastAPI HTTP & SSE surface package."""

from .app import STATIC_DIR, create_app
from .deps import LOOPBACK_HOSTS, MAX_UPLOAD_IMAGE_BYTES

__all__ = ["LOOPBACK_HOSTS", "MAX_UPLOAD_IMAGE_BYTES", "STATIC_DIR", "create_app"]
