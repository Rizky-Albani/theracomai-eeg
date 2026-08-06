from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.0.0"
ACQUISITION_VERSION = "1.0.0"
PREPROCESSING_VERSION = "1.0.0"
FEATURE_VERSION = "1.0.0"
ARTIFACT_VERSION = "1.0.0"
PROXY_VERSION = "1.0.0"
AI_SUMMARY_VERSION = "1.0.0"
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


class LabModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def validate_safe_id(value: str, field: str = "identifier") -> str:
    if not SAFE_ID.fullmatch(value):
        raise ValueError(
            f"{field} must start with a letter or number and contain only "
            "letters, numbers, underscores, or hyphens"
        )
    return value


class ProtocolPhase(LabModel):
    phase_id: str
    label: str = Field(min_length=1, max_length=100)
    duration_seconds: float | None = Field(default=None, gt=0, le=3600)
    instruction: str = Field(min_length=1, max_length=1000)
    countdown_seconds: int = Field(default=0, ge=0, le=30)
    periodic_cue_seconds: float | None = Field(default=None, gt=0)
    expected_artifact: str | None = None
    task_metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def safe_phase_id(self) -> "ProtocolPhase":
        validate_safe_id(self.phase_id, "phase_id")
        return self


class ExperimentProtocol(LabModel):
    protocol_id: str
    name: str
    description: str
    version: str
    category: str
    phases: list[ProtocolPhase] = Field(min_length=1)
    manual_stop: bool = False
    experimental_notice: str = (
        "Experimental, non-clinical protocol; not a diagnosis."
    )

    @model_validator(mode="after")
    def valid_protocol(self) -> "ExperimentProtocol":
        validate_safe_id(self.protocol_id, "protocol_id")
        ids = [phase.phase_id for phase in self.phases]
        if len(ids) != len(set(ids)):
            raise ValueError("phase_id values must be unique")
        return self

    @property
    def estimated_duration_seconds(self) -> float | None:
        if self.manual_stop or any(p.duration_seconds is None for p in self.phases):
            return None
        return sum((p.duration_seconds or 0) + p.countdown_seconds for p in self.phases)


class ExperimentEvent(LabModel):
    event_id: str
    event_type: Literal[
        "phase_start", "phase_end", "instruction_shown", "cue_played",
        "manual_marker", "participant_response", "device_disconnect",
        "device_reconnect", "warning", "operator_note", "artifact_event",
        "trial_start", "trial_end", "trial_cancelled",
    ]
    label: str = Field(min_length=1, max_length=200)
    timestamp: float
    source: Literal["protocol_engine", "operator", "participant", "device", "system"]
    metadata: dict[str, Any] = Field(default_factory=dict)


class IntegrityMetrics(LabModel):
    nominal_sampling_rate_hz: float
    effective_sampling_rate_hz: float | None
    sampling_rate_error_fraction: float | None
    timestamp_duration_seconds: float
    wall_clock_duration_seconds: float
    duplicate_timestamp_count: int
    non_monotonic_timestamp_count: int
    timestamp_gap_count: int
    maximum_timestamp_gap_seconds: float | None
    median_timestamp_interval_seconds: float | None
    missing_packet_count: int
    estimated_missing_sample_count: int
    package_reset_count: int
    channel_sample_count: dict[str, int]
    dropped_channel_count: int


class QualityDetail(LabModel):
    overall_score: float = Field(ge=0, le=1)
    valid_sample_fraction: float = Field(ge=0, le=1)
    valid_window_fraction: float = Field(ge=0, le=1)
    flatline_fraction: float = Field(ge=0, le=1)
    extreme_amplitude_fraction: float = Field(ge=0, le=1)
    motion_contaminated_fraction: float = Field(ge=0, le=1)
    high_frequency_contaminated_fraction: float = Field(ge=0, le=1)
    line_noise_score: float = Field(ge=0, le=1)
    channel_balance_score: float = Field(ge=0, le=1)
    timestamp_integrity_score: float = Field(ge=0, le=1)
    packet_integrity_score: float = Field(ge=0, le=1)
    per_channel: dict[str, float] = Field(default_factory=dict)


class ExperimentalProxy(LabModel):
    value: float | None = Field(default=None, ge=0, le=1)
    status: Literal[
        "not_computed", "insufficient_data", "artifact_dominated",
        "speech_contaminated", "baseline_missing", "baseline_incompatible",
        "experimental", "research_usable",
    ] = "experimental"
    usable: bool = False
    confidence: float = Field(default=0, ge=0, le=1)
    reason: str
    inputs: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_bytes(
        path,
        (json.dumps(payload, indent=2, allow_nan=False) + "\n").encode("utf-8"),
    )


def application_version() -> str:
    try:
        from importlib.metadata import version
        return version("theracomai-eeg-service")
    except Exception:
        return "unknown"


def git_commit(repository_root: Path) -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repository_root,
            capture_output=True, text=True, check=True, timeout=2,
        ).stdout.strip()
    except Exception:
        return "unknown"


def calculate_integrity(
    rows: dict[str, list[float]], nominal_rate: float, wall_duration: float
) -> IntegrityMetrics:
    timestamps = np.asarray(rows.get("timestamp", []), dtype=float)
    package_numbers = np.asarray(rows.get("package_number", []), dtype=float)
    diffs = np.diff(timestamps) if timestamps.size > 1 else np.asarray([])
    positive = diffs[diffs > 0]
    median_interval = float(np.median(positive)) if positive.size else None
    duration = float(timestamps[-1] - timestamps[0]) if timestamps.size > 1 else 0.0
    effective_rate = (
        float((timestamps.size - 1) / duration) if duration > 0 else None
    )
    gap_limit = (1.5 / nominal_rate) if nominal_rate else math.inf
    gap_count = int(np.sum(diffs > gap_limit))
    estimated_missing = int(
        sum(max(0, round(delta * nominal_rate) - 1) for delta in positive)
    )
    package_diffs = np.diff(package_numbers) if package_numbers.size > 1 else []
    missing_packets = int(sum(max(0, round(delta) - 1) for delta in package_diffs if delta > 0))
    resets = int(sum(delta < 0 for delta in package_diffs))
    channel_counts = {name: len(values) for name, values in rows.items()}
    expected = max(channel_counts.values(), default=0)
    dropped = sum(count != expected for count in channel_counts.values())
    return IntegrityMetrics(
        nominal_sampling_rate_hz=nominal_rate,
        effective_sampling_rate_hz=effective_rate,
        sampling_rate_error_fraction=(
            abs(effective_rate - nominal_rate) / nominal_rate
            if effective_rate is not None and nominal_rate else None
        ),
        timestamp_duration_seconds=duration,
        wall_clock_duration_seconds=max(0, wall_duration),
        duplicate_timestamp_count=int(np.sum(diffs == 0)),
        non_monotonic_timestamp_count=int(np.sum(diffs < 0)),
        timestamp_gap_count=gap_count,
        maximum_timestamp_gap_seconds=float(np.max(diffs)) if diffs.size else None,
        median_timestamp_interval_seconds=median_interval,
        missing_packet_count=missing_packets,
        estimated_missing_sample_count=estimated_missing,
        package_reset_count=resets,
        channel_sample_count=channel_counts,
        dropped_channel_count=dropped,
    )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
