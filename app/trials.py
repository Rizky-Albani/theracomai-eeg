from __future__ import annotations

import gzip
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Literal
from uuid import uuid4

from pydantic import ConfigDict, Field, model_validator

from app.lab_processing import build_ai_summary, process_windows
from app.laboratory import (
    ACQUISITION_VERSION,
    ARTIFACT_VERSION,
    FEATURE_VERSION,
    PREPROCESSING_VERSION,
    PROXY_VERSION,
    SCHEMA_VERSION,
    ExperimentEvent,
    LabModel,
    application_version,
    atomic_write_bytes,
    atomic_write_json,
    calculate_integrity,
    git_commit,
    sha256_file,
    validate_safe_id,
)
from app.protocols import get_protocol


class TrialStage(LabModel):
    name: str = Field(min_length=1, max_length=100)
    phase_id: str | None = None
    sample_count: int = Field(ge=1)
    quality: float = Field(ge=0, le=1)
    artifact: float = Field(ge=0, le=1)
    delta: float = Field(ge=0, le=1)
    theta: float = Field(ge=0, le=1)
    alpha: float = Field(ge=0, le=1)
    beta: float = Field(ge=0, le=1)
    gamma: float | None = Field(default=None, ge=0, le=1)
    raw_start_samples: dict[str, int] = Field(default_factory=dict)
    raw_end_samples: dict[str, int] = Field(default_factory=dict)
    expected_artifact: str | None = None


class RawPreset(LabModel):
    sample_rate_hz: float = Field(ge=1, le=5000)
    rows: dict[str, list[float]]


class TrialCreate(LabModel):
    participant_id: str | None = Field(default=None, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)
    protocol_id: str = "eyes-open-closed-v1"
    label: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=1000)
    operator_id: str | None = Field(default=None, max_length=128)
    consent_confirmed: bool = False
    electrode_condition: Literal["gel", "no-gel", "unspecified"] = "unspecified"
    gel_product: str | None = Field(default=None, max_length=200)
    gel_amount_category: Literal["none", "small", "medium", "large", "unspecified"] = "unspecified"
    sensor_compatibility_confirmed: bool | None = None
    headset_repositioned: bool | None = None
    condition_order: int | None = Field(default=None, ge=1)
    device_model: str = Field(min_length=1, max_length=50)
    device_id: str | None = Field(default=None, max_length=128)
    sample_rate_hz: float = Field(ge=1, le=5000)
    channel_names: list[str] = Field(min_length=1, max_length=64)
    stages: list[TrialStage] = Field(default_factory=list, max_length=100)
    events: list[ExperimentEvent] = Field(default_factory=list)
    raw_streams: dict[str, RawPreset] = Field(default_factory=dict)
    completion_status: Literal["completed", "aborted", "incomplete"] = "completed"
    protocol_completed: bool = True
    stop_reason: str = "protocol_completed"
    disconnect_detected: bool = False
    reconnect_detected: bool = False
    wall_clock_duration_seconds: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def safe_identifiers(self) -> "TrialCreate":
        if self.participant_id:
            validate_safe_id(self.participant_id, "participant_id")
        if self.session_id:
            validate_safe_id(self.session_id, "session_id")
        validate_safe_id(self.protocol_id, "protocol_id")
        if self.operator_id:
            validate_safe_id(self.operator_id, "operator_id")
        return self


class SavedTrial(LabModel):
    trial_id: str
    participant_id: str
    session_id: str
    created_at: datetime
    protocol_id: str
    protocol_version: str
    label: str | None = None
    notes: str | None = None
    operator_id: str | None = None
    electrode_condition: Literal["gel", "no-gel", "unspecified"]
    device_model: str
    sample_rate_hz: float
    channel_names: list[str]
    stages: list[TrialStage]
    completion_status: Literal["completed", "aborted", "incomplete"]
    protocol_completed: bool
    quality_score: float | None = None
    trial_directory: str
    raw_data_file: str | None = None
    summary_file: str = "summary.json"
    events_file: str = "events.json"
    windows_file: str = "windows.json.gz"
    ai_summary_file: str = "ai-summary.json"


class SQLiteTrialIndex:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS participants (
                    participant_id TEXT PRIMARY KEY, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY, participant_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trials (
                    trial_id TEXT PRIMARY KEY, participant_id TEXT NOT NULL,
                    session_id TEXT NOT NULL, protocol_id TEXT NOT NULL,
                    device_model TEXT NOT NULL, completion_status TEXT NOT NULL,
                    gel_condition TEXT NOT NULL, quality_score REAL,
                    created_at TEXT NOT NULL, trial_directory TEXT NOT NULL,
                    processing_version TEXT NOT NULL
                );
            """)

    def upsert(self, trial: SavedTrial) -> None:
        with self._connect() as connection:
            connection.execute("INSERT OR IGNORE INTO participants VALUES (?, ?)", (trial.participant_id, trial.created_at.isoformat()))
            connection.execute("INSERT OR IGNORE INTO sessions VALUES (?, ?, ?)", (trial.session_id, trial.participant_id, trial.created_at.isoformat()))
            connection.execute("""INSERT OR REPLACE INTO trials VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
                trial.trial_id, trial.participant_id, trial.session_id,
                trial.protocol_id, trial.device_model, trial.completion_status,
                trial.electrode_condition, trial.quality_score,
                trial.created_at.isoformat(), trial.trial_directory,
                PREPROCESSING_VERSION,
            ))

    def list(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            return [dict(row) for row in connection.execute("SELECT * FROM trials ORDER BY created_at DESC")]


class TrialRepository:
    def __init__(self, directory: Path) -> None:
        self.directory = directory.resolve()
        self._lock = RLock()
        self.index = SQLiteTrialIndex(self.directory / "experiments.sqlite3")

    def _trial_path(self, participant: str, session: str, trial: str) -> Path:
        for field, value in (("participant_id", participant), ("session_id", session), ("trial_id", trial)):
            validate_safe_id(value, field)
        return self.directory / "participants" / participant / "sessions" / session / "trials" / trial

    def save(self, request: TrialCreate) -> SavedTrial:
        now = datetime.now(timezone.utc)
        participant = request.participant_id or "anonymous"
        session = request.session_id or f"session-{now:%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"
        trial_id = f"trial-{now:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
        protocol = get_protocol(request.protocol_id)
        protocol_version = protocol.version if protocol else "unknown"
        trial_path = self._trial_path(participant, session, trial_id)
        wall_duration = request.wall_clock_duration_seconds or sum(
            max(stage.raw_end_samples.get("default", 0) - stage.raw_start_samples.get("default", 0), 0) / request.sample_rate_hz
            for stage in request.stages
        )
        integrity = {
            name: calculate_integrity(stream.rows, stream.sample_rate_hz, wall_duration).model_dump()
            for name, stream in request.raw_streams.items()
        }
        raw_payload = {
            "schema_version": SCHEMA_VERSION, "trial_id": trial_id,
            "created_at": now.isoformat(), "device_model": request.device_model,
            "presets": {
                name: {
                    "preset_name": name,
                    "nominal_sampling_rate_hz": stream.sample_rate_hz,
                    "channel_indices": {row: index for index, row in enumerate(stream.rows)},
                    "channel_names": list(stream.rows),
                    "channel_units": {row: _unit_for_row(row) for row in stream.rows},
                    "data_matrix": list(stream.rows.values()),
                    "timestamps": stream.rows.get("timestamp", []),
                    "package_numbers": stream.rows.get("package_number", []),
                    "markers": stream.rows.get("marker", []),
                    "first_timestamp": _first(stream.rows.get("timestamp", [])),
                    "last_timestamp": _last(stream.rows.get("timestamp", [])),
                    "sample_count": max(map(len, stream.rows.values()), default=0),
                } for name, stream in request.raw_streams.items()
            },
        }
        windows, quality = process_windows(
            {name: stream.model_dump() for name, stream in request.raw_streams.items()},
            [stage.model_dump() for stage in request.stages],
        )
        saved = SavedTrial(
            trial_id=trial_id, participant_id=participant, session_id=session,
            created_at=now, protocol_id=request.protocol_id,
            protocol_version=protocol_version,
            label=request.label or (protocol.name if protocol else request.protocol_id),
            notes=request.notes,
            operator_id=request.operator_id, electrode_condition=request.electrode_condition,
            device_model=request.device_model, sample_rate_hz=request.sample_rate_hz,
            channel_names=request.channel_names, stages=request.stages,
            completion_status=request.completion_status,
            protocol_completed=request.protocol_completed,
            quality_score=quality.overall_score,
            trial_directory=str(trial_path.relative_to(self.directory)),
            raw_data_file="raw.json.gz" if request.raw_streams else None,
        )
        manifest = self._manifest(request, saved, protocol_version, wall_duration, integrity)
        summary = {
            **saved.model_dump(mode="json"), "quality": quality.model_dump(),
            "integrity": integrity,
            "stage_feature_summary": {stage.name: {band: getattr(stage, band) for band in ("delta", "theta", "alpha", "beta", "gamma")} for stage in request.stages},
            "experimental_notice": "Experimental, heuristic, non-clinical; not a diagnosis.",
        }
        ai_summary = build_ai_summary(manifest, summary, quality)
        events = [event.model_dump(mode="json") for event in request.events]
        if not events:
            events = _events_from_stages(request.stages, raw_payload, now.timestamp())
        with self._lock:
            trial_path.mkdir(parents=True, exist_ok=False)
            atomic_write_json(trial_path / "manifest.json", manifest)
            atomic_write_json(trial_path / "events.json", events)
            atomic_write_json(trial_path / "summary.json", summary)
            atomic_write_json(trial_path / "ai-summary.json", ai_summary)
            atomic_write_bytes(trial_path / "windows.json.gz", gzip.compress(json.dumps(windows, allow_nan=False).encode()))
            if request.raw_streams:
                atomic_write_bytes(trial_path / "raw.json.gz", gzip.compress(json.dumps(raw_payload, allow_nan=False).encode()))
            (trial_path / "processing-runs").mkdir()
            processing_run = {
                "processing_run_id": "PR001", "processing_timestamp": now.isoformat(),
                "pipeline_version": PREPROCESSING_VERSION, "feature_version": FEATURE_VERSION,
                "artifact_detector_version": ARTIFACT_VERSION,
                "source_raw_checksum": sha256_file(trial_path / "raw.json.gz") if request.raw_streams else None,
                "output_checksum": sha256_file(trial_path / "windows.json.gz"),
                "warnings": [],
            }
            atomic_write_bytes(
                trial_path / "processing-runs" / "PR001.json.gz",
                gzip.compress(json.dumps(processing_run, allow_nan=False).encode()),
            )
            self._write_checksums(trial_path)
            self._update_session_manifest(saved)
            self.index.upsert(saved)
        return saved

    def _manifest(self, request: TrialCreate, saved: SavedTrial, protocol_version: str, duration: float, integrity: dict[str, Any]) -> dict[str, Any]:
        try:
            import brainflow
            brainflow_version = getattr(brainflow, "__version__", "5.22.2")
        except ImportError:
            brainflow_version = "not-installed"
        return {
            "schema_version": SCHEMA_VERSION, "protocol_id": request.protocol_id,
            "protocol_version": protocol_version, "application_version": application_version(),
            "git_commit": git_commit(Path(__file__).parents[1]), "brainflow_version": brainflow_version,
            "acquisition_version": ACQUISITION_VERSION, "preprocessing_version": PREPROCESSING_VERSION,
            "feature_version": FEATURE_VERSION, "artifact_detector_version": ARTIFACT_VERSION,
            "proxy_version": PROXY_VERSION,
            "device": {"model": request.device_model, "device_id": request.device_id, "channels": request.channel_names, "presets_available": list(request.raw_streams)},
            "participant": {"participant_id": saved.participant_id, "pseudonymous": True, "consent_confirmed": request.consent_confirmed},
            "session": {"session_id": saved.session_id},
            "trial": {"trial_id": saved.trial_id, "label": request.label, "completion_status": request.completion_status, "protocol_completed": request.protocol_completed, "stop_reason": request.stop_reason},
            "capture": {"started_at": saved.created_at.isoformat(), "wall_clock_duration_seconds": duration, "disconnect_detected": request.disconnect_detected, "reconnect_detected": request.reconnect_detected, "integrity": integrity},
            "contact": {"gel_condition": request.electrode_condition, "gel_product": request.gel_product, "gel_amount_category": request.gel_amount_category, "sensor_compatibility_confirmed": request.sensor_compatibility_confirmed, "headset_repositioned": request.headset_repositioned, "condition_order": request.condition_order},
            "operator": {"operator_id": request.operator_id},
            "privacy": {"raw_sensitive": True, "contains_direct_name": False, "retention_policy": "manual"},
        }

    def _write_checksums(self, path: Path) -> None:
        names = ["manifest.json", "raw.json.gz", "events.json", "windows.json.gz", "summary.json", "ai-summary.json"]
        atomic_write_json(path / "checksums.json", {name: {"algorithm": "sha256", "digest": sha256_file(path / name)} for name in names if (path / name).exists()})

    def _update_session_manifest(self, trial: SavedTrial) -> None:
        session_path = self.directory / "participants" / trial.participant_id / "sessions" / trial.session_id
        atomic_write_json(session_path / "session-manifest.json", {"schema_version": SCHEMA_VERSION, "participant_id": trial.participant_id, "session_id": trial.session_id, "updated_at": datetime.now(timezone.utc).isoformat()})
        summaries = []
        for path in (session_path / "trials").glob("*/summary.json"):
            try:
                summaries.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        quality_values = [item.get("quality_score") for item in summaries if item.get("quality_score") is not None]
        atomic_write_json(session_path / "session-summary.json", {
            "schema_version": SCHEMA_VERSION,
            "participant_id": trial.participant_id,
            "session_id": trial.session_id,
            "trial_ids": [item["trial_id"] for item in summaries],
            "trial_count": len(summaries),
            "average_quality_score": sum(quality_values) / len(quality_values) if quality_values else None,
            "experimental_notice": "EEG-only experimental summary; non-clinical.",
        })

    def list(self) -> list[SavedTrial]:
        result = []
        for row in self.index.list():
            summary = self.directory / row["trial_directory"] / "summary.json"
            if summary.is_file():
                result.append(_saved_from_summary(summary))
        return result

    def get(self, trial_id: str) -> SavedTrial | None:
        try:
            validate_safe_id(trial_id, "trial_id")
        except ValueError:
            return None
        for row in self.index.list():
            if row["trial_id"] == trial_id:
                path = self.directory / row["trial_directory"] / "summary.json"
                return _saved_from_summary(path)
        return None

    def file_for(self, trial_id: str, filename: str) -> Path | None:
        allowed = {"manifest.json", "raw.json.gz", "events.json", "windows.json.gz", "summary.json", "ai-summary.json", "checksums.json"}
        if filename not in allowed:
            return None
        trial = self.get(trial_id)
        if trial is None:
            return None
        path = (self.directory / trial.trial_directory / filename).resolve()
        if self.directory not in path.parents or not path.is_file():
            return None
        return path


def _first(values: list[float]) -> float | None:
    return values[0] if values else None


def _last(values: list[float]) -> float | None:
    return values[-1] if values else None


def _unit_for_row(name: str) -> str:
    if name.startswith("eeg_"):
        return "microvolts"
    if name.startswith("accelerometer_"):
        return "g"
    if name.startswith("gyroscope_"):
        return "degrees_per_second"
    if name == "timestamp":
        return "unix_seconds"
    if name.startswith(("ppg_", "optical_")):
        return "device_counts"
    return "device_native"


def _events_from_stages(stages: list[TrialStage], raw: dict[str, Any], fallback: float) -> list[dict[str, Any]]:
    timestamps = raw.get("presets", {}).get("default", {}).get("timestamps", [])
    events = []
    for index, stage in enumerate(stages, 1):
        start_index = stage.raw_start_samples.get("default", 0)
        end_index = max(stage.raw_end_samples.get("default", 1) - 1, 0)
        start = timestamps[start_index] if start_index < len(timestamps) else fallback
        end = timestamps[end_index] if end_index < len(timestamps) else fallback
        phase_id = stage.phase_id or f"phase-{index}"
        events.extend([
            {"event_id": f"E{index * 2 - 1:03d}", "event_type": "phase_start", "label": phase_id, "timestamp": start, "source": "protocol_engine", "metadata": {}},
            {"event_id": f"E{index * 2:03d}", "event_type": "phase_end", "label": phase_id, "timestamp": end, "source": "protocol_engine", "metadata": {}},
        ])
    return events


def _saved_from_summary(path: Path) -> SavedTrial:
    payload = json.loads(path.read_text(encoding="utf-8"))
    fields = SavedTrial.model_fields
    return SavedTrial.model_validate({key: value for key, value in payload.items() if key in fields})
