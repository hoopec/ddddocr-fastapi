import os
from dataclasses import dataclass


_LOG_LEVELS = {"critical", "error", "warning", "info", "debug"}


def _positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 1:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _positive_float(name: str, default: float) -> float:
    value = float(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _log_level(name: str, default: str) -> str:
    value = os.getenv(name, default).strip().lower()
    if value not in _LOG_LEVELS:
        raise ValueError(
            f"{name} must be one of {', '.join(sorted(_LOG_LEVELS))}"
        )
    return value


@dataclass(frozen=True)
class Settings:
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"
    workers: int = 1
    model_pool_size: int = 1
    queue_timeout_seconds: float = 2.0
    max_request_bytes: int = 16 * 1024 * 1024
    max_image_bytes: int = 5 * 1024 * 1024
    max_image_width: int = 4096
    max_image_height: int = 4096
    max_image_pixels: int = 4 * 1024 * 1024

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            host=os.getenv("HOST", "0.0.0.0"),
            port=_positive_int("PORT", 8000),
            log_level=_log_level("LOG_LEVEL", "info"),
            workers=_positive_int("WORKERS", 1),
            model_pool_size=_positive_int("MODEL_POOL_SIZE", 1),
            queue_timeout_seconds=_positive_float("QUEUE_TIMEOUT_SECONDS", 2.0),
            max_request_bytes=_positive_int("MAX_REQUEST_BYTES", 16 * 1024 * 1024),
            max_image_bytes=_positive_int("MAX_IMAGE_BYTES", 5 * 1024 * 1024),
            max_image_width=_positive_int("MAX_IMAGE_WIDTH", 4096),
            max_image_height=_positive_int("MAX_IMAGE_HEIGHT", 4096),
            max_image_pixels=_positive_int("MAX_IMAGE_PIXELS", 4 * 1024 * 1024),
        )
