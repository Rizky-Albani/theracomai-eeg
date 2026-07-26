from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=128)]
FiniteSample = float | None


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class TimestampedEEGSample(StrictModel):
    timestamp_seconds: float = Field(ge=0)
    channels: dict[str, FiniteSample] = Field(min_length=1)


class EEGChannelSample(StrictModel):
    channels: dict[str, list[FiniteSample]] | None = None
    channel_arrays: list[list[FiniteSample]] | None = None
    timestamped_samples: list[TimestampedEEGSample] | None = None
    buffered_windows: dict[str, list[list[FiniteSample]]] | None = None
    sample_ref: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def exactly_one_source(self) -> EEGChannelSample:
        sources = (
            self.channels,
            self.channel_arrays,
            self.timestamped_samples,
            self.buffered_windows,
            self.sample_ref,
        )
        if sum(source is not None for source in sources) != 1:
            raise ValueError(
                "Provide exactly one of channels, channel_arrays, timestamped_samples, "
                "buffered_windows, or sample_ref"
            )
        return self


class EEGTurnRequest(StrictModel):
    user_id: Identifier
    session_id: Identifier
    turn_id: Identifier
    timestamp: datetime
    sample_rate_hz: float = Field(ge=64, le=2_000)
    eeg: EEGChannelSample


class EEGBaselineRequest(StrictModel):
    user_id: Identifier
    timestamp: datetime
    sample_rate_hz: float = Field(ge=64, le=2_000)
    eeg: EEGChannelSample
    notes: str | None = Field(default=None, max_length=1_000)


class SignalQuality(StrictModel):
    score: float = Field(ge=0, le=1)
    valid_samples_fraction: float = Field(ge=0, le=1)
    artifact_fraction: float = Field(ge=0, le=1)
    windows_total: int = Field(ge=1)
    windows_used: int = Field(ge=1)


class ChannelFeatures(StrictModel):
    band_power: dict[str, float]
    normalized_band_power: dict[str, float]


class EEGFeatureResult(StrictModel):
    band_power: dict[str, float]
    normalized_band_power: dict[str, float]
    band_ratios: dict[str, float]
    per_channel: dict[str, ChannelFeatures]


class FeatureStatistics(StrictModel):
    mean: float
    standard_deviation: float = Field(ge=0)
    median: float
    percentile_05: float
    percentile_25: float
    percentile_75: float
    percentile_95: float


class EEGBaselineProfile(StrictModel):
    user_id: Identifier
    version: int = Field(ge=1)
    calibrated_at: datetime
    created_at: datetime
    sample_rate_hz: float
    channel_names: list[str]
    feature_statistics: dict[str, FeatureStatistics]
    channel_statistics: dict[str, dict[str, FeatureStatistics]]
    signal_quality: SignalQuality
    notes: str | None = None


class BaselineDeviation(StrictModel):
    absolute_value: float
    baseline_mean: float
    absolute_delta: float
    relative_deviation: float
    z_score: float
    estimated_percentile: float = Field(ge=0, le=100)


class HeuristicProxy(StrictModel):
    score: float = Field(ge=0, le=1)
    label: Literal["low", "typical", "high"]


class ProcessingMetadata(StrictModel):
    user_id: Identifier
    session_id: Identifier
    turn_id: Identifier
    timestamp: datetime
    baseline_version: int = Field(ge=1)


class EEGProcessingResponse(StrictModel):
    metadata: ProcessingMetadata
    preprocessing_status: Literal["processed"]
    signal_quality: SignalQuality
    feature_summary: EEGFeatureResult
    baseline_comparison: dict[str, BaselineDeviation]
    derived_heuristics: dict[str, HeuristicProxy]
    warnings: list[str]
    confidence_score: float = Field(ge=0, le=1)
    interpretation_notice: Literal[
        "Heuristic proxies only; not a clinical diagnosis."
    ] = "Heuristic proxies only; not a clinical diagnosis."


class EEGSessionRequest(StrictModel):
    user_id: Identifier
    session_id: Identifier
    turn_ids: list[Identifier] | None = Field(default=None, min_length=1)


class EEGSessionSummary(StrictModel):
    user_id: Identifier
    session_id: Identifier
    generated_at: datetime
    turn_ids: list[str]
    turn_count: int = Field(ge=1)
    average_signal_quality: float = Field(ge=0, le=1)
    average_confidence_score: float = Field(ge=0, le=1)
    feature_summary: dict[str, float]
    baseline_deviation_summary: dict[str, float]
    derived_heuristics: dict[str, HeuristicProxy]
    warnings: list[str]
    interpretation_notice: Literal[
        "Heuristic proxies only; not a clinical diagnosis."
    ] = "Heuristic proxies only; not a clinical diagnosis."


class EEGManualCaptureSummary(StrictModel):
    captured_at: datetime
    device_model: str
    sample_rate_hz: float
    channel_names: list[str]
    sample_count: int = Field(ge=1)
    duration_seconds: float = Field(gt=0)
    signal_quality: SignalQuality
    feature_summary: EEGFeatureResult
    warnings: list[str]
    processing_notice: Literal[
        "Normalized EEG features only; no baseline comparison or clinical interpretation."
    ] = (
        "Normalized EEG features only; no baseline comparison or clinical "
        "interpretation."
    )


class HealthResponse(StrictModel):
    status: Literal["ok"] = "ok"
    service: str
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


class ErrorDetail(StrictModel):
    code: str
    message: str
    details: object | None = None


class ErrorResponse(StrictModel):
    error: ErrorDetail
