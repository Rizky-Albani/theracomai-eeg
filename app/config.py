from __future__ import annotations

import os
from dataclasses import dataclass


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    return default if value is None else value.lower() in {"1", "true", "yes"}


@dataclass(frozen=True, slots=True)
class Settings:
    service_name: str = os.getenv("SERVICE_NAME", "TheraComAI EEG Service")
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    store_raw_samples: bool = _bool_env("STORE_RAW_SAMPLES", False)
    window_seconds: float = float(os.getenv("EEG_WINDOW_SECONDS", "2"))
    window_overlap: float = float(os.getenv("EEG_WINDOW_OVERLAP", "0.5"))
    minimum_channels: int = int(os.getenv("EEG_MINIMUM_CHANNELS", "4"))
    maximum_samples_per_channel: int = int(
        os.getenv("EEG_MAXIMUM_SAMPLES_PER_CHANNEL", "1000000")
    )
    sample_rate_tolerance: float = float(
        os.getenv("EEG_SAMPLE_RATE_TOLERANCE", "0.05")
    )
    maximum_missing_fraction: float = float(
        os.getenv("EEG_MAXIMUM_MISSING_FRACTION", "0.2")
    )
    default_channel_names: tuple[str, ...] = tuple(
        name.strip()
        for name in os.getenv(
            "EEG_DEFAULT_CHANNEL_NAMES", "TP9,AF7,AF8,TP10"
        ).split(",")
        if name.strip()
    )

    def __post_init__(self) -> None:
        if self.window_seconds <= 0:
            raise ValueError("EEG_WINDOW_SECONDS must be positive")
        if not 0 <= self.window_overlap < 1:
            raise ValueError("EEG_WINDOW_OVERLAP must be between 0 and 1")
        if self.minimum_channels <= 0:
            raise ValueError("EEG_MINIMUM_CHANNELS must be positive")
        if len(self.default_channel_names) < self.minimum_channels:
            raise ValueError(
                "EEG_DEFAULT_CHANNEL_NAMES must contain at least "
                "EEG_MINIMUM_CHANNELS names"
            )
        if not 0 <= self.maximum_missing_fraction < 1:
            raise ValueError(
                "EEG_MAXIMUM_MISSING_FRACTION must be between 0 and 1"
            )
        if self.sample_rate_tolerance < 0:
            raise ValueError("EEG_SAMPLE_RATE_TOLERANCE cannot be negative")


settings = Settings()
