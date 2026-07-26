from __future__ import annotations

from math import erf, exp, sqrt

import numpy as np

from app.models import (
    BaselineDeviation,
    EEGBaselineProfile,
    EEGFeatureResult,
    HeuristicProxy,
)


def flatten_features(features: EEGFeatureResult) -> dict[str, float]:
    return {
        **{f"band_power.{key}": value for key, value in features.band_power.items()},
        **{
            f"normalized_band_power.{key}": value
            for key, value in features.normalized_band_power.items()
        },
        **{
            f"band_ratios.{key}": value
            for key, value in features.band_ratios.items()
        },
    }


def compare_with_baseline(
    features: EEGFeatureResult, baseline: EEGBaselineProfile
) -> dict[str, BaselineDeviation]:
    comparison: dict[str, BaselineDeviation] = {}
    for name, value in flatten_features(features).items():
        stats = baseline.feature_statistics.get(name)
        if stats is None:
            continue
        delta = value - stats.mean
        scale = max(stats.standard_deviation, abs(stats.mean) * 1e-6, 1e-12)
        z_score = float(np.clip(delta / scale, -8, 8))
        comparison[name] = BaselineDeviation(
            absolute_value=value,
            baseline_mean=stats.mean,
            absolute_delta=delta,
            relative_deviation=delta / max(abs(stats.mean), 1e-12),
            z_score=z_score,
            estimated_percentile=100
            * 0.5
            * (1 + erf(z_score / sqrt(2))),
        )
    return comparison


def _proxy(score: float) -> HeuristicProxy:
    clipped = float(np.clip(score, 0, 1))
    label = "low" if clipped < 0.4 else "high" if clipped > 0.6 else "typical"
    return HeuristicProxy(score=clipped, label=label)


def derive_heuristics(
    comparison: dict[str, BaselineDeviation], signal_quality: float
) -> dict[str, HeuristicProxy]:
    def z(name: str) -> float:
        metric = comparison.get(f"normalized_band_power.{name}")
        return metric.z_score if metric else 0.0

    def sigmoid(value: float) -> float:
        return 1 / (1 + exp(-float(np.clip(value, -20, 20))))

    return {
        "calmness_proxy": _proxy(sigmoid((z("alpha") - z("beta")) / 2)),
        "attention_proxy": _proxy(sigmoid((z("beta") - z("theta")) / 2)),
        "cognitive_load_proxy": _proxy(sigmoid((z("beta") - z("alpha")) / 2)),
        "artifact_likelihood": _proxy(1 - signal_quality),
    }
