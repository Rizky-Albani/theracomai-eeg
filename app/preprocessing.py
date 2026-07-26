from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.signal import butter, sosfiltfilt

from app.config import Settings
from app.models import EEGChannelSample, SignalQuality

logger = logging.getLogger(__name__)


class EEGProcessingError(ValueError):
    def __init__(self, message: str, code: str = "invalid_eeg_data") -> None:
        super().__init__(message)
        self.code = code


@dataclass(slots=True)
class PreprocessedSignal:
    channel_names: list[str]
    windows: list[NDArray[np.float64]]
    signal_quality: SignalQuality
    warnings: list[str]


def _materialize(
    data: EEGChannelSample,
    sample_rate_hz: float,
    settings: Settings,
) -> tuple[list[str], NDArray[np.float64], list[float] | None]:
    if data.channels is not None:
        channel_names = list(data.channels)
        channel_values = list(data.channels.values())
        timestamps = None
    elif data.channel_arrays is not None:
        if len(data.channel_arrays) > len(settings.default_channel_names):
            raise EEGProcessingError(
                "More unnamed channel arrays were supplied than configured channel names"
            )
        channel_names = list(settings.default_channel_names[: len(data.channel_arrays)])
        channel_values = data.channel_arrays
        timestamps = None
    elif data.buffered_windows is not None:
        channel_names = list(data.buffered_windows)
        channel_values = [
            [sample for window in windows for sample in window]
            for windows in data.buffered_windows.values()
        ]
        timestamps = None
    elif data.timestamped_samples is not None:
        if not data.timestamped_samples:
            raise EEGProcessingError("timestamped_samples cannot be empty")
        channel_names = list(data.timestamped_samples[0].channels)
        expected = set(channel_names)
        for sample in data.timestamped_samples:
            if set(sample.channels) != expected:
                raise EEGProcessingError(
                    "Every timestamped sample must contain the same channels"
                )
        channel_values = [
            [sample.channels[name] for sample in data.timestamped_samples]
            for name in channel_names
        ]
        timestamps = [
            sample.timestamp_seconds for sample in data.timestamped_samples
        ]
    else:
        raise EEGProcessingError(
            "sample_ref must be resolved before preprocessing",
            "sample_reference_not_resolved",
        )

    if len(channel_names) < settings.minimum_channels:
        raise EEGProcessingError(
            f"At least {settings.minimum_channels} EEG channels are required"
        )
    if len(set(channel_names)) != len(channel_names) or any(
        not name.strip() for name in channel_names
    ):
        raise EEGProcessingError("Channel names must be non-empty and unique")
    lengths = {len(values) for values in channel_values}
    if len(lengths) != 1:
        raise EEGProcessingError("All channels must contain the same sample count")
    sample_count = lengths.pop() if lengths else 0
    minimum_samples = round(sample_rate_hz * settings.window_seconds)
    if sample_count < minimum_samples:
        raise EEGProcessingError(
            f"At least {minimum_samples} samples per channel are required"
        )
    if sample_count > settings.maximum_samples_per_channel:
        raise EEGProcessingError(
            f"Sample count exceeds the configured limit of "
            f"{settings.maximum_samples_per_channel}"
        )

    matrix = np.asarray(
        [
            [np.nan if value is None else value for value in values]
            for values in channel_values
        ],
        dtype=np.float64,
    )
    if not np.isfinite(matrix[~np.isnan(matrix)]).all():
        raise EEGProcessingError("Samples must be finite numbers or null")
    return channel_names, matrix, timestamps


def _validate_timestamps(
    timestamps: list[float] | None,
    sample_rate_hz: float,
    tolerance: float,
) -> None:
    if timestamps is None:
        return
    differences = np.diff(np.asarray(timestamps, dtype=np.float64))
    if np.any(differences <= 0):
        raise EEGProcessingError("Sample timestamps must be strictly increasing")
    inferred_rate = 1.0 / float(np.median(differences))
    if abs(inferred_rate - sample_rate_hz) / sample_rate_hz > tolerance:
        raise EEGProcessingError(
            f"Timestamp-derived sample rate {inferred_rate:.2f} Hz is inconsistent "
            f"with declared rate {sample_rate_hz:.2f} Hz"
        )


def _interpolate_missing(
    matrix: NDArray[np.float64], maximum_missing_fraction: float
) -> tuple[NDArray[np.float64], float]:
    missing = np.isnan(matrix)
    fractions = missing.mean(axis=1)
    if np.any(fractions > maximum_missing_fraction):
        channel_index = int(np.argmax(fractions))
        raise EEGProcessingError(
            f"Channel {channel_index} has {fractions[channel_index]:.1%} missing "
            f"samples; maximum is {maximum_missing_fraction:.1%}"
        )
    repaired = matrix.copy()
    indices = np.arange(matrix.shape[1])
    for channel_index in range(matrix.shape[0]):
        valid = ~missing[channel_index]
        if not valid.all():
            repaired[channel_index] = np.interp(
                indices, indices[valid], repaired[channel_index, valid]
            )
    return repaired, float(missing.mean())


def _is_artifact(window: NDArray[np.float64]) -> bool:
    for channel in window:
        if float(np.std(channel)) < 1e-10:
            return True
        centered = np.abs(channel - np.median(channel))
        mad = float(np.median(centered))
        if mad > 0 and float(np.mean(centered / (1.4826 * mad) > 8)) > 0.05:
            return True
        differences = np.diff(channel)
        diff_mad = float(np.median(np.abs(differences - np.median(differences))))
        if diff_mad > 0 and float(
            np.mean(
                np.abs(differences - np.median(differences))
                / (1.4826 * diff_mad)
                > 8
            )
        ) > 0.05:
            return True
    return False


def preprocess_signal(
    data: EEGChannelSample,
    sample_rate_hz: float,
    settings: Settings,
) -> PreprocessedSignal:
    channel_names, matrix, timestamps = _materialize(
        data, sample_rate_hz, settings
    )
    logger.info(
        "Preprocessing EEG channels=%d samples=%d sample_rate_hz=%.2f",
        len(channel_names),
        matrix.shape[1],
        sample_rate_hz,
    )
    _validate_timestamps(
        timestamps, sample_rate_hz, settings.sample_rate_tolerance
    )
    matrix, missing_fraction = _interpolate_missing(
        matrix, settings.maximum_missing_fraction
    )

    nyquist = sample_rate_hz / 2
    high_hz = min(45.0, nyquist * 0.95)
    sos = butter(4, [1.0, high_hz], btype="bandpass", fs=sample_rate_hz, output="sos")
    try:
        filtered = sosfiltfilt(sos, matrix, axis=1)
    except ValueError as exc:
        raise EEGProcessingError(f"Signal is too short to filter: {exc}") from exc

    window_size = round(sample_rate_hz * settings.window_seconds)
    step = max(1, round(window_size * (1 - settings.window_overlap)))
    starts = range(0, matrix.shape[1] - window_size + 1, step)
    raw_windows = [matrix[:, start : start + window_size] for start in starts]
    artifact_flags = [_is_artifact(window) for window in raw_windows]
    windows = [
        filtered[:, start : start + window_size]
        for start, is_artifact in zip(starts, artifact_flags, strict=True)
        if not is_artifact
    ]
    if not windows:
        raise EEGProcessingError("No usable EEG windows remain after artifact rejection")

    artifact_fraction = sum(artifact_flags) / len(artifact_flags)
    quality_score = float(
        np.clip(1 - 0.45 * missing_fraction - 0.55 * artifact_fraction, 0, 1)
    )
    warnings: list[str] = []
    if missing_fraction:
        warnings.append(f"Interpolated {missing_fraction:.2%} missing samples.")
    if artifact_fraction:
        warnings.append(
            f"Rejected {sum(artifact_flags)} of {len(artifact_flags)} artifact windows."
        )
    if high_hz < 45:
        warnings.append("Gamma features omitted because the sample rate is too low.")
    for warning in warnings:
        logger.warning("EEG preprocessing warning: %s", warning)
    logger.info(
        "EEG preprocessing complete windows_used=%d quality=%.3f",
        len(windows),
        quality_score,
    )

    return PreprocessedSignal(
        channel_names=channel_names,
        windows=windows,
        signal_quality=SignalQuality(
            score=quality_score,
            valid_samples_fraction=1 - missing_fraction,
            artifact_fraction=artifact_fraction,
            windows_total=len(raw_windows),
            windows_used=len(windows),
        ),
        warnings=warnings,
    )
