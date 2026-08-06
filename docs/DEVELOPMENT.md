# Development Guide

## 1. Repository structure

```text
app/
  main.py            FastAPI application, routes, JSON exception handlers
  models.py          Request, response, and domain Pydantic models
  config.py          Environment-backed settings
  repositories.py    Process-local repository
  preprocessing.py   Input normalization, filtering, artifact rejection
  features.py        Frequency features and baseline statistics
  comparison.py      Baseline deviation and proxy calculations
  services.py        Baseline, turn, and session use cases
  muse.py            Optional direct-device manual test CLI
  live.py            Optional local browser and WebSocket device monitor
  trials.py          Local guided-trial summary and compressed raw persistence
  laboratory.py      Versioned lab schemas, integrity, checksums, atomic files
  protocols.py       Validated built-in experiment definitions
  lab_processing.py  Detailed research windows, quality, artifacts, AI summary
  reprocess.py       Immutable raw replay CLI
  state.py           Acquisition state machine
  static/live.html   Live monitor interface
tests/
  test_api.py        Core HTTP workflow tests
examples/            Shortened example JSON
docs/                Product and engineering source documents
android/             Android 12+ realtime acquisition prototype
```

The current flat module layout is intentional. Split packages only when a
module has genuinely separate responsibilities that can no longer remain
readable.

## 2. Local setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[test]"
uvicorn app.main:app --reload
```

Python 3.11 or newer is required.

For manual Muse testing, install the optional device extra:

```powershell
pip install -e ".[device,test]"
theracomai-muse --model synthetic --duration 2 --settle-seconds 0
```

See [`MANUAL_DEVICE_TEST.md`](MANUAL_DEVICE_TEST.md) before connecting hardware.

To run the browser monitor on its loopback-only default address:

```powershell
theracomai-eeg-live
```

## 3. Verification

Run before handing off a change:

```powershell
pytest -q
python -m compileall -q app tests
```

For API contract changes, also inspect:

```powershell
python -c "from app.main import app; print(app.openapi())"
```

Docker verification, when the daemon is available:

```powershell
docker build -t theracomai-eeg .
docker run --rm -p 8000:8000 theracomai-eeg
```

## 4. Configuration

| Variable | Default | Meaning |
|---|---:|---|
| `SERVICE_NAME` | `TheraComAI EEG Service` | OpenAPI and health identity |
| `LOG_LEVEL` | `INFO` | Python logging level |
| `STORE_RAW_SAMPLES` | `false` | Retain accepted payloads in process memory |
| `EEG_WINDOW_SECONDS` | `2` | Analysis window duration |
| `EEG_WINDOW_OVERLAP` | `0.5` | Fractional overlap in `[0, 1)` |
| `EEG_MINIMUM_CHANNELS` | `4` | Minimum accepted channel count |
| `EEG_MAXIMUM_SAMPLES_PER_CHANNEL` | `1000000` | Per-request channel limit |
| `EEG_SAMPLE_RATE_TOLERANCE` | `0.05` | Relative timing/rate tolerance |
| `EEG_MAXIMUM_MISSING_FRACTION` | `0.2` | Maximum missing fraction per channel |
| `EEG_DEFAULT_CHANNEL_NAMES` | `TP9,AF7,AF8,TP10` | Unnamed array mapping |

Invalid configuration fails during application import.

## 5. Coding conventions

- Use Python type hints for every function and return value.
- Use strict Pydantic models at HTTP boundaries.
- Keep routes thin and calculations outside `app/main.py`.
- Raise `EEGProcessingError` for signal input failures.
- Raise `ServiceError` for use-case or repository failures.
- Return finite native Python floats through response models.
- Keep formulas explicit; document any threshold or calibration change.
- Preserve channel names and avoid device-specific assumptions outside config.
- Reuse the single standard JSON error shape.
- Do not log raw EEG payloads or sensitive note content.
- Keep BrainFlow imports inside the manual adapter so API-only installations do
  not require the hardware SDK.

## 6. Change workflow

### API change

1. Update or add Pydantic models.
2. Add service behavior.
3. Keep route code limited to HTTP translation.
4. Add one focused API test.
5. Update `docs/API.md`.

### Signal-processing change

1. State the intended calculation and evidence.
2. Change the shared pipeline or feature function, not individual endpoints.
3. Add a deterministic synthetic-signal test.
4. Recheck finite values, low sample rates, and missing data.
5. Update `docs/EEG_PIPELINE.md`.

### Repository change

1. Preserve current service-facing repository operations.
2. Make baseline version allocation transactional.
3. Preserve turn/session ownership conflict behavior.
4. Add persistence integration tests.
5. Update storage and deployment sections in `docs/ARCHITECTURE.md`.

## 7. Test coverage baseline

Current tests cover:

- versioned baseline creation;
- turn preprocessing happy path;
- structured invalid-payload rejection;
- baseline comparison;
- multi-turn EEG session aggregation and retrieval.
- manual-capture normalization through the shared signal pipeline.
- guided manual baseline creation and baseline-file turn comparison.

Add tests for new behavior, not copies of existing assertions.

## 8. AI coding checklist

Before editing:

- Which product requirement authorizes this?
- Does it stay inside the EEG-only service boundary?
- Which existing shared function owns the behavior?
- Does the API contract change?
- Does a formula, threshold, or environment variable change?

Before completing:

- Are raw samples absent from responses and logs?
- Are all interpretations still explicitly heuristic?
- Are error responses JSON?
- Did the smallest relevant test pass?
- Did the matching documentation change?
