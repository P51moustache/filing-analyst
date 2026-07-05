"""Environment-driven configuration for the GIF restyler."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "")
    try:
        return int(raw)
    except ValueError:
        return default


class Settings:
    # "openrouter" for real restyling, "mock" for a keyless local filter (dev/tests)
    STYLE_PROVIDER: str = os.environ.get("STYLE_PROVIDER", "openrouter")
    OPENROUTER_API_KEY: str = os.environ.get("OPENROUTER_API_KEY", "")
    # Any OpenRouter model with image output support works here.
    OPENROUTER_MODEL: str = os.environ.get("OPENROUTER_MODEL", "google/gemini-2.5-flash-image")

    # Upload / processing limits
    MAX_FILE_SIZE: int = _int_env("MAX_FILE_SIZE", 15 * 1024 * 1024)  # 15 MB
    # GIFs longer than this are resampled down to this many frames
    # (durations are merged so total animation length is preserved).
    MAX_FRAMES: int = _int_env("MAX_FRAMES", 60)
    # Frames larger than this on either side are scaled down before styling.
    MAX_DIMENSION: int = _int_env("MAX_DIMENSION", 1024)

    # Per-frame provider retries
    PROVIDER_RETRIES: int = _int_env("PROVIDER_RETRIES", 3)

    # How many jobs may style frames at once (each job is sequential internally
    # because every frame references the previous stylized frame).
    WORKERS: int = _int_env("WORKERS", 2)

    # Job artifacts older than this are pruned at startup.
    RETENTION_HOURS: int = _int_env("RETENTION_HOURS", 24)

    DATA_DIR: Path = Path(os.environ.get("DATA_DIR", "./data")).resolve()


settings = Settings()
