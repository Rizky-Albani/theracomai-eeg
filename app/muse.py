from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from app.config import Settings, settings
from app.features import extract_features
from app.models import (
    EEGChannelSample,
    EEGBaselineProfile,
    EEGBaselineRequest,
    EEGManualCaptureSummary,
    EEGProcessingResponse,
    EEGTurnRequest,
)
from app.preprocessing import EEGProcessingError, preprocess_signal
from app.repositories import InMemoryRepository
from app.services import EEGService, ServiceError

DeviceModel = Literal["muse-s", "muse-s-athena", "synthetic"]
CaptureMode = Literal["preview", "baseline", "turn"]


class MuseCaptureError(RuntimeError):
    """A user-actionable direct-device capture failure."""


@dataclass(frozen=True, slots=True)
class CapturedEEG:
    captured_at: datetime
    device_model: DeviceModel
    sample_rate_hz: float
    channels: dict[str, list[float]]


def capture_device(
    model: DeviceModel,
    duration_seconds: float,
    settle_seconds: float = 2,
    capture_grace_seconds: float = 2,
    mac_address: str = "",
    serial_number: str = "",
    timeout_seconds: int = 10,
    other_info: str = "",
    debug: bool = False,
) -> CapturedEEG:
    try:
        from brainflow.board_shim import (
            BoardIds,
            BoardShim,
            BrainFlowError,
            BrainFlowInputParams,
            BrainFlowPresets,
        )
    except ImportError as exc:
        raise MuseCaptureError(
            'BrainFlow is not installed. Run: pip install -e ".[device]"'
        ) from exc

    board_ids = {
        "muse-s": BoardIds.MUSE_S_BOARD.value,
        "muse-s-athena": BoardIds.MUSE_S_ATHENA_BOARD.value,
        "synthetic": BoardIds.SYNTHETIC_BOARD.value,
    }
    board_id = board_ids[model]
    preset = BrainFlowPresets.DEFAULT_PRESET
    params = BrainFlowInputParams()
    params.mac_address = mac_address
    params.serial_number = serial_number
    params.timeout = timeout_seconds
    params.other_info = other_info
    if debug:
        BoardShim.enable_dev_board_logger()

    board = BoardShim(board_id, params)
    prepared = False
    streaming = False
    try:
        board.prepare_session()
        prepared = True
        sample_rate_hz = float(board.get_board_sampling_rate(preset))
        eeg_rows = BoardShim.get_eeg_channels(board_id, preset)
        channel_names = list(BoardShim.get_eeg_names(board_id, preset))

        board.start_stream()
        streaming = True
        if settle_seconds:
            time.sleep(settle_seconds)
            board.get_board_data(preset=preset)
        captured_at = datetime.now(timezone.utc)
        target_samples = math.ceil(duration_seconds * sample_rate_hz)
        deadline = time.monotonic() + duration_seconds + capture_grace_seconds
        # ponytail: polling is enough for one manual device; use callbacks only
        # if concurrent live visualization becomes a requirement.
        while (
            board.get_board_data_count(preset) < target_samples
            and time.monotonic() < deadline
        ):
            time.sleep(0.05)
        board.stop_stream()
        streaming = False
        board_data = board.get_board_data(preset=preset)
    except BrainFlowError as exc:
        raise MuseCaptureError(f"BrainFlow device error: {exc}") from exc
    finally:
        if streaming:
            try:
                board.stop_stream()
            except BrainFlowError:
                pass
        if prepared:
            try:
                board.release_session()
            except BrainFlowError:
                pass

    if len(channel_names) != len(eeg_rows):
        channel_names = [
            *settings.default_channel_names[: len(eeg_rows)],
            *[
                f"EEG_{index + 1}"
                for index in range(
                    len(settings.default_channel_names), len(eeg_rows)
                )
            ],
        ]
    channels = {
        name: board_data[row, -target_samples:].astype(float).tolist()
        for name, row in zip(channel_names, eeg_rows, strict=True)
    }
    received_samples = len(next(iter(channels.values()), []))
    if received_samples < target_samples:
        raise MuseCaptureError(
            f"The device returned {received_samples} EEG samples; "
            f"{target_samples} are required"
        )
    return CapturedEEG(
        captured_at=captured_at,
        device_model=model,
        sample_rate_hz=sample_rate_hz,
        channels=channels,
    )


def normalize_capture(
    capture: CapturedEEG, runtime_settings: Settings = settings
) -> EEGManualCaptureSummary:
    processed = preprocess_signal(
        EEGChannelSample(channels=capture.channels),
        capture.sample_rate_hz,
        runtime_settings,
    )
    features = extract_features(processed, capture.sample_rate_hz)
    sample_count = len(next(iter(capture.channels.values())))
    return EEGManualCaptureSummary(
        captured_at=capture.captured_at,
        device_model=capture.device_model,
        sample_rate_hz=capture.sample_rate_hz,
        channel_names=processed.channel_names,
        sample_count=sample_count,
        duration_seconds=sample_count / capture.sample_rate_hz,
        signal_quality=processed.signal_quality,
        feature_summary=features.result,
        warnings=processed.warnings,
    )


def create_manual_baseline(
    capture: CapturedEEG,
    user_id: str,
    notes: str | None = None,
    runtime_settings: Settings = settings,
) -> EEGBaselineProfile:
    return EEGService(InMemoryRepository(), runtime_settings).create_baseline(
        EEGBaselineRequest(
            user_id=user_id,
            timestamp=capture.captured_at,
            sample_rate_hz=capture.sample_rate_hz,
            eeg=EEGChannelSample(channels=capture.channels),
            notes=notes,
        )
    )


def process_manual_turn(
    capture: CapturedEEG,
    baseline: EEGBaselineProfile,
    session_id: str,
    turn_id: str,
    runtime_settings: Settings = settings,
) -> EEGProcessingResponse:
    repository = InMemoryRepository()
    repository.save_baseline(baseline)
    return EEGService(repository, runtime_settings).process_turn(
        EEGTurnRequest(
            user_id=baseline.user_id,
            session_id=session_id,
            turn_id=turn_id,
            timestamp=capture.captured_at,
            sample_rate_hz=capture.sample_rate_hz,
            eeg=EEGChannelSample(channels=capture.channels),
        )
    )


def _load_baseline(path: Path) -> EEGBaselineProfile:
    try:
        return EEGBaselineProfile.model_validate_json(
            path.read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise MuseCaptureError(f"Cannot load baseline file '{path}': {exc}") from exc


def _guide_baseline(
    duration_seconds: float, countdown_seconds: int, no_prompt: bool
) -> None:
    guidance = (
        "\nKalibrasi baseline tenang (mata terbuka):\n"
        "1. Duduk nyaman di tempat yang tenang.\n"
        "2. Pasang Muse dengan kontak sensor yang baik.\n"
        "3. Tatap satu titik netral, bernapas normal.\n"
        "4. Jangan berbicara, mengunyah, atau menggerakkan kepala/badan.\n"
        f"5. Pertahankan kondisi ini selama {duration_seconds:g} detik.\n"
    )
    print(guidance, file=sys.stderr)
    if no_prompt:
        return
    input("Tekan Enter jika sudah siap...")
    for remaining in range(countdown_seconds, 0, -1):
        print(f"Mulai dalam {remaining}...", file=sys.stderr)
        time.sleep(1)
    print("Mulai. Tetap tenang dan diam.", file=sys.stderr)


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Capture raw EEG directly from Muse S and run the local "
            "preprocessing pipeline without the HTTP API."
        )
    )
    parser.add_argument(
        "--mode",
        choices=("preview", "baseline", "turn"),
        default="preview",
        help="preview features, create a baseline, or compare a turn.",
    )
    parser.add_argument(
        "--model",
        choices=("muse-s", "muse-s-athena", "synthetic"),
        default="muse-s",
    )
    parser.add_argument(
        "--duration",
        type=float,
        help="Capture seconds; defaults to 60 for baseline and 10 otherwise.",
    )
    parser.add_argument("--settle-seconds", type=float, default=2)
    parser.add_argument("--capture-grace-seconds", type=float, default=2)
    parser.add_argument("--mac-address", default="")
    parser.add_argument("--serial-number", default="")
    parser.add_argument("--timeout", type=int, default=10)
    parser.add_argument(
        "--other-info",
        default="",
        help="Optional BrainFlow Muse startup options or preset.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional path for the preview, baseline, or turn JSON result.",
    )
    parser.add_argument(
        "--raw-output",
        type=Path,
        help="Optional path for raw microvolt samples; never written by default.",
    )
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--user-id")
    parser.add_argument("--session-id")
    parser.add_argument("--turn-id")
    parser.add_argument("--baseline-file", type=Path)
    parser.add_argument("--notes")
    parser.add_argument("--countdown", type=int, default=5)
    parser.add_argument(
        "--no-prompt",
        action="store_true",
        help="Skip Enter prompt and countdown for automated tests.",
    )
    return parser


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    duration = args.duration
    if duration is None:
        duration = 60 if args.mode == "baseline" else 10
    if duration < settings.window_seconds:
        parser.error(
            f"--duration must be at least {settings.window_seconds:g} seconds"
        )
    if args.mode == "baseline" and duration < 30:
        parser.error("baseline --duration must be at least 30 seconds")
    if args.settle_seconds < 0:
        parser.error("--settle-seconds cannot be negative")
    if args.capture_grace_seconds < 0:
        parser.error("--capture-grace-seconds cannot be negative")
    if not 1 <= args.timeout <= 600:
        parser.error("--timeout must be between 1 and 600 seconds")
    if not 0 <= args.countdown <= 30:
        parser.error("--countdown must be between 0 and 30 seconds")
    if args.mode == "baseline" and not args.user_id:
        parser.error("baseline mode requires --user-id")
    if args.mode == "baseline" and not args.output:
        parser.error("baseline mode requires --output so calibration is preserved")
    if args.mode == "turn" and not args.baseline_file:
        parser.error("turn mode requires --baseline-file")
    if args.mode == "turn" and (not args.session_id or not args.turn_id):
        parser.error("turn mode requires --session-id and --turn-id")

    baseline: EEGBaselineProfile | None = None
    if args.mode == "turn":
        try:
            baseline = _load_baseline(args.baseline_file)
        except MuseCaptureError as exc:
            parser.error(str(exc))
        if args.user_id and args.user_id != baseline.user_id:
            parser.error("--user-id does not match the baseline file")
    if args.mode == "baseline":
        _guide_baseline(duration, args.countdown, args.no_prompt)

    try:
        capture = capture_device(
            model=args.model,
            duration_seconds=duration,
            settle_seconds=args.settle_seconds,
            capture_grace_seconds=args.capture_grace_seconds,
            mac_address=args.mac_address,
            serial_number=args.serial_number,
            timeout_seconds=args.timeout,
            other_info=args.other_info,
            debug=args.debug,
        )
        if args.mode == "baseline":
            result = create_manual_baseline(
                capture,
                user_id=args.user_id,
                notes=args.notes or "Manual calm eyes-open calibration",
            )
        elif args.mode == "turn":
            if baseline is None:
                raise MuseCaptureError("Baseline was not loaded")
            result = process_manual_turn(
                capture,
                baseline=baseline,
                session_id=args.session_id,
                turn_id=args.turn_id,
            )
        else:
            result = normalize_capture(capture)
    except (MuseCaptureError, EEGProcessingError, ServiceError) as exc:
        print(
            json.dumps(
                {"error": {"code": "manual_capture_failed", "message": str(exc)}}
            ),
            file=sys.stderr,
        )
        raise SystemExit(1) from exc
    except KeyboardInterrupt as exc:
        print(
            json.dumps(
                {"error": {"code": "capture_cancelled", "message": "Cancelled"}}
            ),
            file=sys.stderr,
        )
        raise SystemExit(130) from exc

    normalized = result.model_dump(mode="json")
    if args.output:
        _write_json(args.output, normalized)
    if args.raw_output:
        _write_json(
            args.raw_output,
            {
                "captured_at": capture.captured_at.isoformat(),
                "device_model": capture.device_model,
                "sample_rate_hz": capture.sample_rate_hz,
                "sample_unit": "microvolts",
                "eeg": {"channels": capture.channels},
            },
        )
    print(json.dumps(normalized, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
