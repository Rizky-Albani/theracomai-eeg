from __future__ import annotations

import argparse
import gzip
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.lab_processing import process_windows
from app.laboratory import (
    ARTIFACT_VERSION,
    FEATURE_VERSION,
    PREPROCESSING_VERSION,
    atomic_write_bytes,
    atomic_write_json,
    sha256_file,
)


class ReprocessingError(RuntimeError):
    pass


def _load_raw(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.name != "raw.json.gz":
        raise ReprocessingError("Input must be an existing raw.json.gz file")
    if path.stat().st_size > 500 * 1024 * 1024:
        raise ReprocessingError("Compressed raw file exceeds the 500 MB safety limit")
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise ReprocessingError(f"Invalid or corrupted gzip raw capture: {exc}") from exc
    if "presets" not in payload:
        raise ReprocessingError("Raw capture does not contain presets")
    return payload


def reprocess_raw(path: Path) -> Path:
    path = path.resolve()
    payload = _load_raw(path)
    trial_path = path.parent
    checksums_path = trial_path / "checksums.json"
    if checksums_path.is_file():
        expected = json.loads(checksums_path.read_text(encoding="utf-8")).get("raw.json.gz", {}).get("digest")
        if expected and sha256_file(path) != expected:
            raise ReprocessingError("RAW_CHECKSUM_MISMATCH")
    streams = {
        name: {
            "sample_rate_hz": preset["nominal_sampling_rate_hz"],
            "rows": dict(zip(preset["channel_names"], preset["data_matrix"], strict=True)),
        }
        for name, preset in payload["presets"].items()
    }
    sample_count = len(next(iter(streams.get("default", {}).get("rows", {}).values()), []))
    stages = [{"name": "full_capture", "phase_id": "full_capture", "raw_start_samples": {"default": 0}, "raw_end_samples": {"default": sample_count}}]
    windows, quality = process_windows(streams, stages)
    run_dir = trial_path / "processing-runs"
    run_dir.mkdir(exist_ok=True)
    existing = [int(match.group(1)) for item in run_dir.glob("PR*.json.gz") if (match := re.fullmatch(r"PR(\d+)\.json\.gz", item.name))]
    run_id = f"PR{max(existing, default=1) + 1:03d}"
    result = {
        "processing_run_id": run_id,
        "source_raw_checksum": sha256_file(path),
        "processing_timestamp": datetime.now(timezone.utc).isoformat(),
        "pipeline_version": PREPROCESSING_VERSION,
        "filter_config": {"bandpass_hz": [1, 45], "window_seconds": 2, "overlap": 0.5},
        "feature_schema_version": FEATURE_VERSION,
        "artifact_detector_version": ARTIFACT_VERSION,
        "quality": quality.model_dump(),
        "windows": windows,
        "warnings": [],
    }
    output = run_dir / f"{run_id}.json.gz"
    atomic_write_bytes(output, gzip.compress(json.dumps(result, allow_nan=False).encode()))
    atomic_write_json(run_dir / f"{run_id}.checksum.json", {"algorithm": "sha256", "digest": sha256_file(output)})
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Reprocess a saved TheraComAI EEG raw capture")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--pipeline-version", default="current", choices=["current"])
    args = parser.parse_args()
    try:
        output = reprocess_raw(args.input)
    except ReprocessingError as exc:
        parser.error(str(exc))
    print(output)


if __name__ == "__main__":
    main()
