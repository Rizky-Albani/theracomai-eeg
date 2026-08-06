from __future__ import annotations

import gzip
import json

import pytest
from pydantic import ValidationError

from app.lab_processing import baseline_compatibility
from app.laboratory import (
    ExperimentProtocol,
    ProtocolPhase,
    calculate_integrity,
    sha256_file,
    validate_safe_id,
)
from app.protocols import get_protocol, list_protocols
from app.reprocess import ReprocessingError, reprocess_raw
from app.state import AcquisitionState, AcquisitionStateMachine, InvalidStateTransition


def test_protocol_schema_and_builtins() -> None:
    assert len(list_protocols()) == 10
    assert get_protocol("artifact-characterization-v1") is not None
    with pytest.raises(ValidationError):
        ExperimentProtocol(
            protocol_id="bad/path",
            name="Bad",
            description="Bad protocol",
            version="1",
            category="test",
            phases=[ProtocolPhase(phase_id="one", label="One", duration_seconds=1, instruction="Test")],
        )


def test_safe_id_rejects_path_traversal() -> None:
    assert validate_safe_id("P001") == "P001"
    with pytest.raises(ValueError):
        validate_safe_id("../secret")


def test_integrity_detects_timestamp_and_packet_problems() -> None:
    metrics = calculate_integrity(
        {
            "timestamp": [1.0, 1.004, 1.004, 1.020, 1.016],
            "package_number": [1, 2, 4, 5, 1],
            "eeg_TP9": [0, 1, 2, 3],
        },
        nominal_rate=250,
        wall_duration=1,
    )
    assert metrics.duplicate_timestamp_count == 1
    assert metrics.non_monotonic_timestamp_count == 1
    assert metrics.timestamp_gap_count == 1
    assert metrics.missing_packet_count == 1
    assert metrics.package_reset_count == 1
    assert metrics.dropped_channel_count > 0


def test_state_machine_rejects_illegal_transition() -> None:
    machine = AcquisitionStateMachine()
    machine.transition(AcquisitionState.CONNECTING)
    machine.transition(AcquisitionState.CONNECTED)
    machine.transition(AcquisitionState.STREAMING)
    with pytest.raises(InvalidStateTransition):
        machine.transition(AcquisitionState.TRIAL_RUNNING)


def test_baseline_compatibility_is_explicit() -> None:
    result = baseline_compatibility(
        {"sample_rate_hz": 256, "channel_names": ["TP9"], "pipeline_version": "1"},
        {"sample_rate_hz": 250, "channel_names": ["TP9"], "pipeline_version": "1"},
    )
    assert result["status"] == "baseline_incompatible"
    assert result["reasons"] == ["sample_rate_mismatch"]


def test_reprocessing_creates_new_immutable_run(tmp_path) -> None:
    trial = tmp_path / "T001"
    trial.mkdir()
    raw = trial / "raw.json.gz"
    values = [float(index) for index in range(500)]
    payload = {
        "presets": {
            "default": {
                "nominal_sampling_rate_hz": 250,
                "channel_names": ["eeg_TP9", "eeg_AF7", "eeg_AF8", "eeg_TP10", "timestamp"],
                "data_matrix": [values, values, values, values, [index / 250 for index in range(500)]],
            }
        }
    }
    raw.write_bytes(gzip.compress(json.dumps(payload).encode()))

    first = reprocess_raw(raw)
    second = reprocess_raw(raw)

    assert first.name == "PR002.json.gz"
    assert second.name == "PR003.json.gz"
    assert first.is_file() and sha256_file(first)


def test_reprocessing_rejects_corrupt_gzip(tmp_path) -> None:
    raw = tmp_path / "raw.json.gz"
    raw.write_bytes(b"not gzip")
    with pytest.raises(ReprocessingError, match="corrupted"):
        reprocess_raw(raw)
