from __future__ import annotations

import argparse
import asyncio
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from app.config import settings
from app.muse import CapturedEEG, DeviceModel, MuseCaptureError, normalize_capture
from app.trials import SavedTrial, TrialCreate, TrialRepository
from app.protocols import ExperimentProtocol, get_protocol, list_protocols
from app.reprocess import ReprocessingError, reprocess_raw
from app.state import AcquisitionState, AcquisitionStateMachine


STATIC_DIR = Path(__file__).with_name("static")
trial_repository = TrialRepository(Path("captures"))
MODEL_BOARD_NAMES = {
    "muse-s": "MUSE_S_BOARD",
    "muse-s-athena": "MUSE_S_ATHENA_BOARD",
    "synthetic": "SYNTHETIC_BOARD",
}


@dataclass(slots=True)
class LiveBoard:
    board: Any
    presets: dict[str, dict[str, Any]]
    model: DeviceModel
    sample_rate_hz: float
    eeg_rows: list[int]
    channel_names: list[str]

    @classmethod
    def connect(cls, config: dict[str, Any]) -> "LiveBoard":
        try:
            from brainflow.board_shim import (
                BoardIds,
                BoardShim,
                BrainFlowInputParams,
                BrainFlowPresets,
            )
        except ImportError as exc:
            raise MuseCaptureError(
                'BrainFlow is not installed. Run: pip install -e ".[device]"'
            ) from exc

        model = config.get("model", "synthetic")
        if model not in MODEL_BOARD_NAMES:
            raise MuseCaptureError(f"Unsupported device model: {model}")
        board_id = getattr(BoardIds, MODEL_BOARD_NAMES[model]).value
        preset = BrainFlowPresets.DEFAULT_PRESET
        params = BrainFlowInputParams()
        params.mac_address = str(config.get("mac_address", "")).strip()
        params.serial_number = str(config.get("serial_number", "")).strip()
        params.timeout = min(max(int(config.get("timeout", 10)), 1), 60)
        if model == "muse-s":
            params.other_info = "p61"
        board = BoardShim(board_id, params)
        try:
            board.prepare_session()
            sample_rate_hz = float(BoardShim.get_sampling_rate(board_id, preset))
            eeg_rows = list(BoardShim.get_eeg_channels(board_id, preset))
            channel_names = list(BoardShim.get_eeg_names(board_id, preset))
            if len(channel_names) != len(eeg_rows):
                channel_names = [f"EEG_{index + 1}" for index in range(len(eeg_rows))]
            presets = {}
            preset_names = {0: "default", 1: "auxiliary", 2: "ancillary"}
            for preset_id in BoardShim.get_board_presets(board_id):
                description = BoardShim.get_board_descr(board_id, preset_id)
                presets[preset_names.get(preset_id, f"preset_{preset_id}")] = {
                    "id": preset_id,
                    "sample_rate_hz": float(description["sampling_rate"]),
                    "row_names": _row_names(description, channel_names),
                }
            board.start_stream()
        except Exception:
            if board.is_prepared():
                board.release_session()
            raise
        return cls(
            board=board,
            presets=presets,
            model=model,
            sample_rate_hz=sample_rate_hz,
            eeg_rows=eeg_rows,
            channel_names=channel_names,
        )

    def read(self) -> dict[str, dict[str, Any]]:
        streams = {}
        for name, metadata in self.presets.items():
            data = self.board.get_board_data(preset=metadata["id"])
            streams[name] = {
                "sample_rate_hz": metadata["sample_rate_hz"],
                "rows": {
                    row_name: data[row].astype(float).tolist()
                    for row, row_name in enumerate(metadata["row_names"])
                },
            }
        return streams

    def close(self) -> None:
        try:
            if self.board.is_prepared():
                self.board.stop_stream()
        finally:
            if self.board.is_prepared():
                self.board.release_session()


app = FastAPI(
    title="TheraComAI EEG Live Monitor",
    docs_url=None,
    redoc_url=None,
)

MAX_REQUEST_BYTES = 250 * 1024 * 1024


@app.middleware("http")
async def request_size_limit(request: Request, call_next: Any) -> Any:
    content_length = request.headers.get("content-length")
    try:
        too_large = bool(content_length) and int(content_length) > MAX_REQUEST_BYTES
    except ValueError:
        too_large = True
    if too_large:
        return JSONResponse(
            status_code=413,
            content={"error": {"code": "REQUEST_TOO_LARGE", "message": "Request exceeds the 250 MB local capture limit"}},
        )
    return await call_next(request)


def _row_names(description: dict[str, Any], eeg_names: list[str]) -> list[str]:
    names = [f"row_{index}" for index in range(int(description["num_rows"]))]
    scalar_channels = {
        "package_num_channel": "package_number",
        "timestamp_channel": "timestamp",
        "marker_channel": "marker",
        "battery_channel": "battery",
    }
    grouped_channels = {
        "eeg_channels": ("eeg", eeg_names),
        "accel_channels": ("accelerometer", ["x", "y", "z"]),
        "gyro_channels": ("gyroscope", ["x", "y", "z"]),
        "ppg_channels": ("ppg", []),
        "optical_channels": ("optical", []),
        "other_channels": ("other", []),
    }
    for key, label in scalar_channels.items():
        if key in description:
            names[int(description[key])] = label
    for key, (prefix, labels) in grouped_channels.items():
        for index, row in enumerate(description.get(key, [])):
            suffix = labels[index] if index < len(labels) else str(index + 1)
            if names[int(row)].startswith("row_"):
                names[int(row)] = f"{prefix}_{suffix}"
    return names


@app.get("/", include_in_schema=False)
def live_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "live.html")


@app.get("/api/devices/models")
def device_models() -> list[dict[str, Any]]:
    return [
        {"model": "muse-s", "brainflow_board": "MUSE_S_BOARD", "presets": ["default", "auxiliary", "ancillary"]},
        {"model": "muse-s-athena", "brainflow_board": "MUSE_S_ATHENA_BOARD", "presets": ["default", "auxiliary", "ancillary"]},
        {"model": "synthetic", "brainflow_board": "SYNTHETIC_BOARD", "presets": ["default", "auxiliary"]},
    ]


@app.get("/api/device/status")
def device_status() -> dict[str, Any]:
    return {"state": "connection_scoped_to_websocket", "active_stream_state": "see websocket", "raw_sensitive": True}


@app.post("/api/trials", response_model=SavedTrial, status_code=201)
def save_trial(request: TrialCreate) -> SavedTrial:
    return trial_repository.save(request)


@app.get("/api/trials", response_model=list[SavedTrial])
def list_trials() -> list[SavedTrial]:
    return trial_repository.list()


@app.get("/api/protocols", response_model=list[ExperimentProtocol])
def protocols() -> list[ExperimentProtocol]:
    return list_protocols()


@app.get("/api/protocols/{protocol_id}", response_model=ExperimentProtocol)
def protocol_detail(protocol_id: str) -> ExperimentProtocol:
    protocol = get_protocol(protocol_id)
    if protocol is None:
        raise HTTPException(status_code=404, detail="Protocol not found")
    return protocol


@app.get("/api/trials/{trial_id}/download")
def download_trial(trial_id: str) -> FileResponse:
    trial = trial_repository.get(trial_id)
    if trial is None:
        raise HTTPException(status_code=404, detail="Trial not found")
    path = trial_repository.file_for(trial_id, "summary.json")
    if path is None:
        raise HTTPException(status_code=404, detail="Trial summary not found")
    return FileResponse(path, filename=path.name, media_type="application/json")


@app.get("/api/trials/{trial_id}")
def trial_detail(trial_id: str) -> FileResponse:
    path = trial_repository.file_for(trial_id, "manifest.json")
    if path is None:
        raise HTTPException(status_code=404, detail="Trial not found")
    return FileResponse(path, media_type="application/json")


@app.get("/api/trials/{trial_id}/windows")
def trial_windows(trial_id: str) -> FileResponse:
    path = trial_repository.file_for(trial_id, "windows.json.gz")
    if path is None:
        raise HTTPException(status_code=404, detail="Trial windows not found")
    return FileResponse(path, filename=path.name, media_type="application/gzip")


@app.get("/api/trials/{trial_id}/raw")
def download_raw_trial(trial_id: str) -> FileResponse:
    trial = trial_repository.get(trial_id)
    if trial is None or trial.raw_data_file is None:
        raise HTTPException(status_code=404, detail="Raw trial data not found")
    path = trial_repository.file_for(trial_id, "raw.json.gz")
    if path is None:
        raise HTTPException(status_code=404, detail="Raw trial data not found")
    return FileResponse(path, filename=path.name, media_type="application/gzip")


@app.get("/api/trials/{trial_id}/events")
def trial_events(trial_id: str) -> FileResponse:
    path = trial_repository.file_for(trial_id, "events.json")
    if path is None:
        raise HTTPException(status_code=404, detail="Trial events not found")
    return FileResponse(path, filename=path.name, media_type="application/json")


@app.get("/api/trials/{trial_id}/ai-summary")
def trial_ai_summary(trial_id: str) -> FileResponse:
    path = trial_repository.file_for(trial_id, "ai-summary.json")
    if path is None:
        raise HTTPException(status_code=404, detail="AI summary not found")
    return FileResponse(path, filename=path.name, media_type="application/json")


@app.post("/api/trials/{trial_id}/reprocess")
def reprocess_trial(trial_id: str) -> dict[str, str]:
    path = trial_repository.file_for(trial_id, "raw.json.gz")
    if path is None:
        raise HTTPException(status_code=404, detail="Raw trial data not found")
    try:
        output = reprocess_raw(path)
    except ReprocessingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"processing_run": output.name}


def _append_rolling(
    rolling: dict[str, list[float]], chunk: dict[str, list[float]], limit: int
) -> None:
    for name, values in chunk.items():
        rolling.setdefault(name, []).extend(values)
        if len(rolling[name]) > limit:
            del rolling[name][:-limit]


async def _stream(websocket: WebSocket, config: dict[str, Any]) -> None:
    machine = AcquisitionStateMachine()
    machine.transition(AcquisitionState.CONNECTING)
    live = await asyncio.to_thread(LiveBoard.connect, config)
    machine.transition(AcquisitionState.CONNECTED)
    machine.transition(AcquisitionState.STREAMING)
    rolling = {name: [] for name in live.channel_names}
    rolling_limit = math.ceil(live.sample_rate_hz * 4)
    analysis_samples = math.ceil(live.sample_rate_hz * settings.window_seconds)
    await websocket.send_json(
        {
            "type": "connected",
            "model": live.model,
            "sample_rate_hz": live.sample_rate_hz,
            "channel_names": live.channel_names,
            "state": machine.state,
            "presets": {
                name: {"sample_rate_hz": metadata["sample_rate_hz"], "row_names": metadata["row_names"]}
                for name, metadata in live.presets.items()
            },
        }
    )
    last_analysis = 0.0
    loop = asyncio.get_running_loop()
    try:
        while True:
            await asyncio.sleep(0.1)
            streams = await asyncio.to_thread(live.read)
            default_rows = streams.get("default", {}).get("rows", {})
            chunk = {
                channel_name: default_rows.get(f"eeg_{channel_name}", [])
                for channel_name in live.channel_names
            }
            if not any(chunk.values()):
                continue
            _append_rolling(rolling, chunk, rolling_limit)
            payload: dict[str, Any] = {
                "type": "samples",
                "channels": chunk,
                "raw_streams": streams,
            }
            now = loop.time()
            if now - last_analysis >= 1 and all(
                len(values) >= analysis_samples for values in rolling.values()
            ):
                capture = CapturedEEG(
                    captured_at=datetime.now(timezone.utc),
                    device_model=live.model,
                    sample_rate_hz=live.sample_rate_hz,
                    channels={
                        name: values[-analysis_samples:]
                        for name, values in rolling.items()
                    },
                )
                try:
                    summary = await asyncio.to_thread(normalize_capture, capture)
                    payload["analysis"] = summary.model_dump(mode="json")
                except Exception as exc:
                    payload["analysis_error"] = str(exc)
                last_analysis = now
            await websocket.send_json(payload)
    finally:
        await asyncio.to_thread(live.close)


@app.websocket("/ws/eeg")
async def eeg_websocket(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        config = await websocket.receive_json()
        await _stream(websocket, config)
    except WebSocketDisconnect:
        return
    except Exception as exc:
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except RuntimeError:
            pass
        await websocket.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local EEG live monitor")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()
    uvicorn.run("app.live:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
