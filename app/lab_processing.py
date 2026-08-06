from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.signal import welch

from app.laboratory import (
    ARTIFACT_VERSION,
    AI_SUMMARY_VERSION,
    FEATURE_VERSION,
    PREPROCESSING_VERSION,
    ExperimentalProxy,
    QualityDetail,
)

BANDS = {"delta": (1, 4), "theta": (4, 8), "alpha": (8, 13), "beta": (13, 30), "gamma": (30, 45)}


def _safe(value: float) -> float:
    return float(value) if math.isfinite(value) else 0.0


def _hjorth(values: np.ndarray) -> tuple[float, float, float]:
    activity = float(np.var(values))
    first = np.diff(values)
    second = np.diff(first)
    mobility = math.sqrt(float(np.var(first)) / max(activity, 1e-12))
    second_mobility = math.sqrt(float(np.var(second)) / max(float(np.var(first)), 1e-12))
    return activity, mobility, second_mobility / max(mobility, 1e-12)


def _channel_features(values: np.ndarray, rate: float) -> dict[str, Any]:
    frequencies, density = welch(values, fs=rate, nperseg=min(len(values), round(rate * 2)))
    power = {}
    for name, (low, high) in BANDS.items():
        mask = (frequencies >= low) & (frequencies < high)
        if mask.sum() >= 2:
            power[name] = _safe(np.trapezoid(density[mask], frequencies[mask]))
    total = sum(power.values())
    relative = {name: value / max(total, 1e-12) for name, value in power.items()}
    probability = density / max(float(np.sum(density)), 1e-12)
    entropy = -float(np.sum(probability * np.log2(probability + 1e-12))) / max(math.log2(len(probability)), 1)
    line_mask = (frequencies >= 48) & (frequencies <= 52)
    broad_mask = (frequencies >= 1) & (frequencies <= min(45, rate / 2))
    line_noise = float(np.sum(density[line_mask])) / max(float(np.sum(density[broad_mask])), 1e-12)
    activity, mobility, complexity = _hjorth(values)
    return {
        "absolute_band_power": power,
        "relative_band_power": relative,
        "band_ratios": {
            "beta_alpha": relative.get("beta", 0) / max(relative.get("alpha", 0), 1e-12),
            "theta_beta": relative.get("theta", 0) / max(relative.get("beta", 0), 1e-12),
        },
        "spectral_total_power": total,
        "rms": float(np.sqrt(np.mean(np.square(values)))),
        "peak_to_peak": float(np.ptp(values)),
        "variance": activity,
        "line_length": float(np.sum(np.abs(np.diff(values)))),
        "hjorth_activity": activity,
        "hjorth_mobility": mobility,
        "hjorth_complexity": complexity,
        "spectral_entropy": _safe(entropy),
        "line_noise_metric": _safe(min(1, line_noise)),
    }


def _artifact(values: dict[str, np.ndarray], expected: str | None = None, motion: float = 0, rotation: float = 0) -> dict[str, Any]:
    flat = [name for name, channel in values.items() if np.std(channel) < 1e-10]
    extreme = [name for name, channel in values.items() if np.mean(np.abs(channel - np.median(channel)) > 500) > 0.01]
    high_frequency = []
    ocular = []
    for name, channel in values.items():
        diffs = np.diff(channel)
        if np.std(diffs) > max(np.std(channel), 1e-12) * 0.8:
            high_frequency.append(name)
        if name in {"AF7", "AF8"} and np.ptp(channel) > 250:
            ocular.append(name)
    reasons = []
    candidate = "clean"
    affected = []
    if motion > 0.25 or rotation > 20:
        candidate, affected = "head_motion", list(values)
        reasons.append("concurrent IMU motion")
    elif flat:
        candidate, affected = "contact_loss", flat
        reasons.append("flatline channel")
    elif extreme:
        candidate, affected = "clipping", extreme
        reasons.append("extreme amplitude")
    elif ocular:
        candidate, affected = "ocular", ocular
        reasons.append("large frontal transient")
    elif high_frequency:
        candidate, affected = "muscle_or_jaw", high_frequency
        reasons.append("high-frequency channel variation")
    score = min(1.0, len(affected) / max(len(values), 1))
    return {
        "score": score,
        "candidate_label": candidate,
        "confidence": 0.7 if candidate != "clean" else 0.5,
        "reasons": reasons,
        "affected_channels": affected,
        "motion_evidence": motion > 0.25 or rotation > 20,
        "expected_label": expected,
        "validated": False,
        "detector_version": ARTIFACT_VERSION,
    }


def process_windows(raw: dict[str, Any], stages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], QualityDetail]:
    default = raw.get("default", {})
    rate = float(default.get("sample_rate_hz", 0))
    rows = default.get("rows", {})
    eeg = {name.removeprefix("eeg_"): np.asarray(values, dtype=float) for name, values in rows.items() if name.startswith("eeg_")}
    timestamps = np.asarray(rows.get("timestamp", []), dtype=float)
    auxiliary = raw.get("auxiliary", {}).get("rows", {})
    if rate <= 0 or not eeg:
        quality = QualityDetail(overall_score=0, valid_sample_fraction=0, valid_window_fraction=0, flatline_fraction=1, extreme_amplitude_fraction=0, motion_contaminated_fraction=0, high_frequency_contaminated_fraction=0, line_noise_score=1, channel_balance_score=0, timestamp_integrity_score=0, packet_integrity_score=0)
        return [], quality
    window_size = round(rate * 2)
    step = round(window_size * 0.5)
    windows = []
    for stage in stages:
        start = int(stage.get("raw_start_samples", {}).get("default", 0))
        end = int(stage.get("raw_end_samples", {}).get("default", min(map(len, eeg.values()))))
        for offset in range(start, max(start, end - window_size + 1), step):
            channels = {name: values[offset:offset + window_size] for name, values in eeg.items()}
            if any(len(value) != window_size for value in channels.values()):
                continue
            start_time = float(timestamps[offset]) if offset < len(timestamps) else offset / rate
            end_time = float(timestamps[offset + window_size - 1]) if offset + window_size - 1 < len(timestamps) else (offset + window_size) / rate
            motion, rotation = _motion_for_interval(auxiliary, start_time, end_time)
            artifact = _artifact(channels, stage.get("expected_artifact"), motion, rotation)
            features = {name: _channel_features(value, rate) for name, value in channels.items()}
            windows.append({
                "window_index": len(windows), "start_timestamp": start_time,
                "end_timestamp": end_time, "duration_seconds": 2,
                "phase_id": stage.get("phase_id", stage.get("name", "unknown")),
                "protocol_label": stage.get("name", "unknown"),
                "channel_validity": {name: True for name in channels},
                "artifact": artifact,
                "quality": {"score": 1 - artifact["score"]},
                "features": features, "motion_magnitude": motion,
                "rotation_magnitude": rotation,
                "baseline_comparison": {}, "warnings": [],
                "valid_for_aggregation": artifact["score"] < 0.5,
                "feature_version": FEATURE_VERSION,
            })
    valid = [window for window in windows if window["valid_for_aggregation"]]
    flat_fraction = sum(w["artifact"]["candidate_label"] == "contact_loss" for w in windows) / max(len(windows), 1)
    extreme_fraction = sum(w["artifact"]["candidate_label"] == "clipping" for w in windows) / max(len(windows), 1)
    hf_fraction = sum(w["artifact"]["candidate_label"] == "muscle_or_jaw" for w in windows) / max(len(windows), 1)
    motion_fraction = sum(w["artifact"]["candidate_label"] == "head_motion" for w in windows) / max(len(windows), 1)
    line_noise = float(np.mean([np.mean([c["line_noise_metric"] for c in w["features"].values()]) for w in windows])) if windows else 1
    valid_fraction = len(valid) / max(len(windows), 1)
    quality = QualityDetail(
        overall_score=max(0, min(1, valid_fraction * (1 - line_noise))),
        valid_sample_fraction=1, valid_window_fraction=valid_fraction,
        flatline_fraction=flat_fraction, extreme_amplitude_fraction=extreme_fraction,
        motion_contaminated_fraction=motion_fraction, high_frequency_contaminated_fraction=hf_fraction,
        line_noise_score=min(1, line_noise), channel_balance_score=1,
        timestamp_integrity_score=1, packet_integrity_score=1,
        per_channel={name: 1 for name in eeg},
    )
    return windows, quality


def _motion_for_interval(rows: dict[str, list[float]], start: float, end: float) -> tuple[float, float]:
    timestamps = np.asarray(rows.get("timestamp", []), dtype=float)
    if not timestamps.size:
        return 0.0, 0.0
    mask = (timestamps >= start) & (timestamps <= end)
    def magnitude(prefix: str) -> float:
        axes = [np.asarray(values, dtype=float)[mask] for name, values in rows.items() if name.startswith(prefix) and len(values) == len(timestamps)]
        if not axes or not axes[0].size:
            return 0.0
        matrix = np.vstack(axes)
        norms = np.sqrt(np.sum(np.square(matrix), axis=0))
        return float(np.std(norms))
    return magnitude("accelerometer_"), magnitude("gyroscope_")


def build_ai_summary(manifest: dict[str, Any], summary: dict[str, Any], quality: QualityDetail) -> dict[str, Any]:
    proxies = {
        name: ExperimentalProxy(value=None, status="experimental", usable=False, confidence=0, reason="insufficient_validation", inputs=inputs, limitations=["Non-clinical heuristic", "Sensitive to motion and facial muscle artifacts"]).model_dump()
        for name, inputs in {
            "attention_proxy": ["relative_alpha", "relative_beta", "theta_beta_ratio"],
            "calmness_proxy": ["relative_alpha", "relative_beta"],
            "cognitive_load_proxy": ["relative_theta", "relative_alpha", "relative_beta"],
            "artifact_likelihood": ["artifact_fraction", "quality"],
            "drowsiness_exploratory_proxy": ["relative_theta", "relative_alpha", "time_on_task", "self_reported_sleepiness"],
        }.items()
    }
    return {
        "ai_summary_schema_version": AI_SUMMARY_VERSION,
        "participant_context": {"pseudonymous_id": manifest["participant"]["participant_id"]},
        "trial_context": {"protocol_id": manifest["protocol_id"], "phase_labels": [s["name"] for s in summary.get("stages", [])], "duration_seconds": manifest["capture"].get("wall_clock_duration_seconds", 0), "task_metadata": {}},
        "data_quality": quality.model_dump(),
        "feature_summary": {"global": summary.get("stage_feature_summary", {}), "per_channel": {}, "phase_comparison": {}, "baseline_comparison": {"status": "baseline_missing"}},
        "behavioral_metadata": {"reaction_time": None, "accuracy": None, "self_reported_focus": None, "self_reported_sleepiness": None, "difficulty_rating": None},
        "experimental_proxies": proxies,
        "limitations": ["Consumer wearable EEG", "Limited frontal-temporal montage", "Non-clinical experimental interpretation", "Raw EEG omitted"],
        "pipeline_version": PREPROCESSING_VERSION,
        "raw_reference": {"trial_id": manifest["trial"]["trial_id"], "available_locally": True, "included_in_ai_payload": False},
    }


def baseline_compatibility(baseline: dict[str, Any], trial: dict[str, Any]) -> dict[str, Any]:
    reasons = []
    if baseline.get("sample_rate_hz") != trial.get("sample_rate_hz"):
        reasons.append("sample_rate_mismatch")
    if baseline.get("channel_names") != trial.get("channel_names"):
        reasons.append("channel_set_mismatch")
    if baseline.get("pipeline_version") != trial.get("pipeline_version"):
        reasons.append("pipeline_version_mismatch")
    return {"status": "baseline_valid" if not reasons else "baseline_incompatible", "compatible": not reasons, "reasons": reasons}
