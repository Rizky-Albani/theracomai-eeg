# TheraComAI EEG Preprocessing Service

FastAPI service that turns Muse S EEG samples into compact band-power features,
compares them with a versioned per-user baseline, and returns heuristic proxies
to the main TheraComAI backend. It does not call an LLM or make clinical or
diagnostic claims.

Developer and AI coding context starts at [`AGENTS.md`](AGENTS.md). The full
product, architecture, API, signal-processing, and development documentation
is indexed in [`docs/README.md`](docs/README.md).

## Manual Muse S test

Install the optional hardware adapter and verify the pipeline without a device:

```powershell
pip install -e ".[device,test]"
theracomai-muse --model synthetic --duration 2 --settle-seconds 0
```

Then connect a standard Muse S:

```powershell
theracomai-muse --model muse-s --duration 10 `
  --output captures\normalized.json
```

Use `--model muse-s-athena` for the newer Muse S Athena protocol. Raw EEG is
not saved unless `--raw-output` is supplied. See
[`docs/MANUAL_DEVICE_TEST.md`](docs/MANUAL_DEVICE_TEST.md) for setup and
troubleshooting.

Create a guided 60-second baseline:

```powershell
.\.venv\Scripts\theracomai-muse.exe --mode baseline --model muse-s `
  --user-id user-001 --output captures\baseline-user-001.json
```

The CLI asks the user to sit still, keep eyes open, look at a neutral point,
breathe normally, and avoid talking or chewing.

## System boundary

```text
Unity -> Main FastAPI backend -> EEG service -> Main FastAPI backend
                                          -> multimodal merge and LLM scoring
```

The main backend remains the system orchestrator and source of truth. This
service owns only EEG baseline management, validation, preprocessing, feature
extraction, baseline comparison, and EEG-only turn/session summaries. It does
not authenticate Unity users, combine modalities, construct prompts, or produce
final therapeutic communication scores.

## Input assumptions

- A payload contains at least four equally sized channels and a declared sample
  rate between 64 and 2,000 Hz.
- Input can be named channel arrays, unnamed arrays, timestamped rows, buffered
  windows, or a stored sample reference.
- Unnamed arrays use `EEG_DEFAULT_CHANNEL_NAMES` (default:
  `TP9,AF7,AF8,TP10`) in order.
- At least one two-second window is required. `null` samples are interpolated
  up to the configured missing-data limit.
- A user baseline must exist before a turn can be processed.

The example JSON files contain shortened sample arrays for readability. Real
requests need at least `sample_rate_hz * EEG_WINDOW_SECONDS` samples per
channel.

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[test]"
uvicorn app.main:app --reload
```

OpenAPI JSON is available at `GET /openapi.json`. Interactive HTML docs are
disabled so service responses remain JSON-only.

## Live device monitor

The optional local monitor streams Muse or synthetic EEG to a browser. It is
an engineering test tool and is deliberately separate from the production API:

```powershell
pip install -e ".[device,test]"
theracomai-eeg-live
```

Open `http://127.0.0.1:8001`, select a device, then start streaming. The page
plots recent channel samples and updates signal quality and normalized band
power once per second. Raw samples are kept only in browser/server memory and
are not written to disk.

The **Uji EEG Terpandu** control runs timed eyes-open, eyes-closed, silent
mental-arithmetic, and recovery stages, then displays average quality,
artifact fraction, and normalized band power for comparison.

Completed guided trials are saved automatically as JSON under
`captures/participants/{participant_id}/sessions/{session_id}/trials/`. The
page lists indexed trials and provides summary, raw, event, window, and AI-ready
outputs. Raw matrices remain outside SQLite and are protected by SHA-256
checksums. See [`docs/LABORATORY.md`](docs/LABORATORY.md).

Reprocess a saved raw capture without overwriting previous output:

```powershell
theracomai-eeg-reprocess --input captures\participants\P001\sessions\S001\trials\T001\raw.json.gz
```

## Run with Docker

```powershell
docker build -t theracomai-eeg .
docker run --rm -p 8000:8000 theracomai-eeg
```

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness check |
| `POST` | `/baseline` | Create the next baseline version |
| `GET` | `/baseline/{user_id}?version=1` | Fetch latest or selected baseline |
| `POST` | `/turn/process` | Process and baseline-normalize one turn |
| `GET` | `/turn/{turn_id}` | Fetch a processed turn |
| `POST` | `/session/aggregate` | Aggregate processed turns |
| `GET` | `/session/{session_id}` | Fetch an aggregated session |

See [`examples/baseline-request.json`](examples/baseline-request.json),
[`examples/turn-request.json`](examples/turn-request.json), and
[`examples/turn-response.json`](examples/turn-response.json).

Raw payloads are not returned. Set `STORE_RAW_SAMPLES=true` to retain accepted
payloads in memory under `baseline:{user_id}:{version}` or `turn:{turn_id}`;
these references can be supplied later through `eeg.sample_ref`. In-memory
data is lost on restart and is not shared across workers. Stored turn/session
results support the required retrieval endpoints; the main backend remains the
durable source of truth.

## Processing

The pipeline validates shape and timing, interpolates bounded missing values,
applies a 1–45 Hz fourth-order Butterworth band-pass filter, rejects robust
outlier/flatline windows, and estimates power with Welch's method. It returns
delta, theta, alpha, beta, and (when the sample rate supports it) gamma power,
normalized power, ratios, z-scores, estimated percentiles, signal quality,
confidence, and clearly labeled heuristic proxies.

Configuration:

| Environment variable | Default |
|---|---:|
| `EEG_WINDOW_SECONDS` | `2` |
| `EEG_WINDOW_OVERLAP` | `0.5` |
| `EEG_MINIMUM_CHANNELS` | `4` |
| `EEG_MAXIMUM_SAMPLES_PER_CHANNEL` | `1000000` |
| `EEG_SAMPLE_RATE_TOLERANCE` | `0.05` |
| `EEG_MAXIMUM_MISSING_FRACTION` | `0.2` |
| `EEG_DEFAULT_CHANNEL_NAMES` | `TP9,AF7,AF8,TP10` |
| `STORE_RAW_SAMPLES` | `false` |
| `LOG_LEVEL` | `INFO` |

## Tests

```powershell
pytest
```

The repository layer is deliberately one thread-safe in-memory implementation.
Replace it with durable storage before using multiple service processes or
requiring data persistence.
