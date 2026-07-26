from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.integrate import trapezoid
from scipy.signal import welch

from app.models import ChannelFeatures, EEGFeatureResult, FeatureStatistics
from app.preprocessing import PreprocessedSignal

BANDS: dict[str, tuple[float, float]] = {
    "delta": (1.0, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 13.0),
    "beta": (13.0, 30.0),
    "gamma": (30.0, 45.0),
}


@dataclass(slots=True)
class ExtractedFeatures:
    result: EEGFeatureResult
    window_values: dict[str, list[float]]
    channel_window_values: dict[str, dict[str, list[float]]]


def _band_powers(
    signal: NDArray[np.float64], sample_rate_hz: float
) -> dict[str, float]:
    frequencies, density = welch(
        signal,
        fs=sample_rate_hz,
        nperseg=min(signal.size, round(sample_rate_hz * 2)),
    )
    powers: dict[str, float] = {}
    for name, (low, high) in BANDS.items():
        if high >= sample_rate_hz / 2:
            continue
        mask = (frequencies >= low) & (frequencies < high)
        powers[name] = (
            float(trapezoid(density[mask], frequencies[mask]))
            if np.count_nonzero(mask) >= 2
            else 0.0
        )
    return powers


def _normalized(powers: dict[str, float]) -> dict[str, float]:
    total = sum(powers.values())
    return {
        name: (power / total if total > np.finfo(float).eps else 0.0)
        for name, power in powers.items()
    }


def _ratios(normalized: dict[str, float]) -> dict[str, float]:
    epsilon = np.finfo(float).eps
    return {
        "beta_alpha": normalized["beta"] / max(normalized["alpha"], epsilon),
        "theta_beta": normalized["theta"] / max(normalized["beta"], epsilon),
    }


def extract_features(
    signal: PreprocessedSignal, sample_rate_hz: float
) -> ExtractedFeatures:
    channel_windows: dict[str, list[dict[str, float]]] = {
        channel: [] for channel in signal.channel_names
    }
    window_values: dict[str, list[float]] = {}
    channel_window_values: dict[str, dict[str, list[float]]] = {
        channel: {} for channel in signal.channel_names
    }

    for window in signal.windows:
        window_channel_powers: list[dict[str, float]] = []
        window_channel_normalized: list[dict[str, float]] = []
        for index, channel in enumerate(signal.channel_names):
            powers = _band_powers(window[index], sample_rate_hz)
            normalized = _normalized(powers)
            channel_windows[channel].append(powers)
            window_channel_powers.append(powers)
            window_channel_normalized.append(normalized)
            for name, value in powers.items():
                channel_window_values[channel].setdefault(
                    f"band_power.{name}", []
                ).append(value)
            for name, value in normalized.items():
                channel_window_values[channel].setdefault(
                    f"normalized_band_power.{name}", []
                ).append(value)

        mean_power = {
            band: float(np.mean([values[band] for values in window_channel_powers]))
            for band in window_channel_powers[0]
        }
        mean_normalized = {
            band: float(
                np.mean([values[band] for values in window_channel_normalized])
            )
            for band in window_channel_normalized[0]
        }
        ratios = _ratios(mean_normalized)
        for prefix, values in (
            ("band_power", mean_power),
            ("normalized_band_power", mean_normalized),
            ("band_ratios", ratios),
        ):
            for name, value in values.items():
                window_values.setdefault(f"{prefix}.{name}", []).append(value)

    per_channel: dict[str, ChannelFeatures] = {}
    for channel, windows in channel_windows.items():
        mean_power = {
            band: float(np.mean([window[band] for window in windows]))
            for band in windows[0]
        }
        per_channel[channel] = ChannelFeatures(
            band_power=mean_power,
            normalized_band_power=_normalized(mean_power),
        )

    aggregate_power = {
        band: float(np.mean([features.band_power[band] for features in per_channel.values()]))
        for band in next(iter(per_channel.values())).band_power
    }
    aggregate_normalized = _normalized(aggregate_power)
    result = EEGFeatureResult(
        band_power=aggregate_power,
        normalized_band_power=aggregate_normalized,
        band_ratios=_ratios(aggregate_normalized),
        per_channel=per_channel,
    )
    return ExtractedFeatures(result, window_values, channel_window_values)


def statistics(values: list[float]) -> FeatureStatistics:
    array = np.asarray(values, dtype=np.float64)
    return FeatureStatistics(
        mean=float(np.mean(array)),
        standard_deviation=float(np.std(array)),
        median=float(np.median(array)),
        percentile_05=float(np.percentile(array, 5)),
        percentile_25=float(np.percentile(array, 25)),
        percentile_75=float(np.percentile(array, 75)),
        percentile_95=float(np.percentile(array, 95)),
    )
