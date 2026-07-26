from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app, repository
from app.muse import (
    CapturedEEG,
    create_manual_baseline,
    normalize_capture,
    process_manual_turn,
)

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_repository() -> None:
    repository.clear()


@pytest.fixture
def eeg_payload() -> Callable[[float], dict[str, list[float]]]:
    def build(beta_scale: float = 0.25) -> dict[str, list[float]]:
        rate = 256
        time = np.arange(rate * 8) / rate
        rng = np.random.default_rng(42)
        return {
            channel: (
                np.sin(2 * np.pi * 10 * time + phase)
                + beta_scale * np.sin(2 * np.pi * 20 * time)
                + 0.03 * rng.normal(size=time.size)
            ).tolist()
            for channel, phase in {
                "TP9": 0.0,
                "AF7": 0.2,
                "AF8": 0.4,
                "TP10": 0.6,
            }.items()
        }

    return build


def create_baseline(channels: dict[str, list[float]]) -> dict:
    response = client.post(
        "/baseline",
        json={
            "user_id": "user-1",
            "timestamp": "2026-07-26T10:00:00Z",
            "sample_rate_hz": 256,
            "eeg": {"channels": channels},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def process_turn(
    channels: dict[str, list[float]], turn_id: str = "turn-1"
) -> dict:
    response = client.post(
        "/turn/process",
        json={
            "user_id": "user-1",
            "session_id": "session-1",
            "turn_id": turn_id,
            "timestamp": "2026-07-26T10:01:00Z",
            "sample_rate_hz": 256,
            "eeg": {"channels": channels},
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_baseline_creation_is_versioned(
    eeg_payload: Callable[[float], dict[str, list[float]]],
) -> None:
    first = create_baseline(eeg_payload())
    second = create_baseline(eeg_payload(0.3))

    assert first["version"] == 1
    assert second["version"] == 2
    assert "band_power.alpha" in second["feature_statistics"]
    assert set(second["channel_statistics"]) == {"TP9", "AF7", "AF8", "TP10"}
    assert client.get("/baseline/user-1?version=1").json()["version"] == 1


def test_preprocessing_happy_path(
    eeg_payload: Callable[[float], dict[str, list[float]]],
) -> None:
    create_baseline(eeg_payload())
    result = process_turn(eeg_payload(0.8))

    assert result["preprocessing_status"] == "processed"
    assert result["signal_quality"]["score"] > 0.9
    assert 0 <= result["confidence_score"] <= 1
    assert set(result["feature_summary"]["band_power"]) >= {
        "delta",
        "theta",
        "alpha",
        "beta",
    }
    assert result["interpretation_notice"].startswith("Heuristic proxies")
    assert client.get("/turn/turn-1").status_code == 200


def test_invalid_payload_is_rejected_as_json() -> None:
    response = client.post(
        "/turn/process",
        json={
            "user_id": "",
            "session_id": "session-1",
            "turn_id": "turn-1",
            "timestamp": "not-a-timestamp",
            "sample_rate_hz": 10,
            "eeg": {"channels": {}, "sample_ref": "duplicate-source"},
        },
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "validation_error"


def test_turn_is_compared_with_baseline(
    eeg_payload: Callable[[float], dict[str, list[float]]],
) -> None:
    create_baseline(eeg_payload(0.15))
    result = process_turn(eeg_payload(1.0))
    beta = result["baseline_comparison"]["normalized_band_power.beta"]

    assert beta["absolute_delta"] > 0
    assert beta["z_score"] > 0
    assert result["derived_heuristics"]["attention_proxy"]["score"] >= 0


def test_session_aggregation(
    eeg_payload: Callable[[float], dict[str, list[float]]],
) -> None:
    create_baseline(eeg_payload())
    process_turn(eeg_payload(0.4), "turn-1")
    process_turn(eeg_payload(0.8), "turn-2")

    response = client.post(
        "/session/aggregate",
        json={
            "user_id": "user-1",
            "session_id": "session-1",
            "turn_ids": ["turn-1", "turn-2"],
        },
    )

    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["turn_count"] == 2
    assert summary["turn_ids"] == ["turn-1", "turn-2"]
    assert "normalized_band_power.alpha" in summary["feature_summary"]
    assert client.get("/session/session-1").status_code == 200


def test_manual_capture_uses_the_same_normalization_pipeline(
    eeg_payload: Callable[[float], dict[str, list[float]]],
) -> None:
    summary = normalize_capture(
        CapturedEEG(
            captured_at=datetime.now(timezone.utc),
            device_model="synthetic",
            sample_rate_hz=256,
            channels=eeg_payload(),
        )
    )

    assert summary.sample_count == 2_048
    assert summary.signal_quality.score > 0.9
    assert sum(summary.feature_summary.normalized_band_power.values()) == pytest.approx(
        1
    )
    assert "channels" not in summary.model_dump()


def test_manual_baseline_file_flow_compares_a_turn(
    eeg_payload: Callable[[float], dict[str, list[float]]],
) -> None:
    baseline = create_manual_baseline(
        CapturedEEG(
            captured_at=datetime.now(timezone.utc),
            device_model="synthetic",
            sample_rate_hz=256,
            channels=eeg_payload(0.15),
        ),
        user_id="manual-user",
    )
    result = process_manual_turn(
        CapturedEEG(
            captured_at=datetime.now(timezone.utc),
            device_model="synthetic",
            sample_rate_hz=256,
            channels=eeg_payload(1),
        ),
        baseline=baseline,
        session_id="manual-session",
        turn_id="manual-turn",
    )

    assert result.metadata.baseline_version == 1
    assert result.metadata.user_id == "manual-user"
    assert (
        result.baseline_comparison["normalized_band_power.beta"].absolute_delta
        > 0
    )
