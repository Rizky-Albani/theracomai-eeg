# API Contract

Base protocol: HTTP with JSON request and response bodies.

Interactive HTML documentation is disabled. The generated OpenAPI schema is
available at `GET /openapi.json`.

## 1. Endpoints

| Method | Path | Success | Purpose |
|---|---|---:|---|
| `GET` | `/health` | `200` | Liveness and service identity |
| `POST` | `/baseline` | `201` | Create the next baseline version |
| `GET` | `/baseline/{user_id}` | `200` | Fetch latest or selected baseline |
| `POST` | `/turn/process` | `200` | Process and compare one EEG turn |
| `GET` | `/turn/{turn_id}` | `200` | Fetch a processed turn |
| `POST` | `/session/aggregate` | `200` | Aggregate EEG turns |
| `GET` | `/session/{session_id}` | `200` | Fetch an EEG session summary |

## 2. EEG source forms

Every baseline or turn request contains exactly one source inside `eeg`.

### Named channel arrays

```json
{
  "eeg": {
    "channels": {
      "TP9": [0.1, 0.2],
      "AF7": [0.1, 0.2],
      "AF8": [0.1, 0.2],
      "TP10": [0.1, 0.2]
    }
  }
}
```

### Unnamed channel arrays

```json
{
  "eeg": {
    "channel_arrays": [
      [0.1, 0.2],
      [0.1, 0.2],
      [0.1, 0.2],
      [0.1, 0.2]
    ]
  }
}
```

Names are assigned in `EEG_DEFAULT_CHANNEL_NAMES` order.

### Timestamped samples

```json
{
  "eeg": {
    "timestamped_samples": [
      {
        "timestamp_seconds": 0.0,
        "channels": {
          "TP9": 0.1,
          "AF7": 0.1,
          "AF8": 0.1,
          "TP10": 0.1
        }
      }
    ]
  }
}
```

Timestamps must be strictly increasing. Their median interval must agree with
`sample_rate_hz` within `EEG_SAMPLE_RATE_TOLERANCE`.

### Buffered windows

```json
{
  "eeg": {
    "buffered_windows": {
      "TP9": [[0.1, 0.2], [0.3, 0.4]],
      "AF7": [[0.1, 0.2], [0.3, 0.4]],
      "AF8": [[0.1, 0.2], [0.3, 0.4]],
      "TP10": [[0.1, 0.2], [0.3, 0.4]]
    }
  }
}
```

The current implementation flattens supplied buffers, then applies its
configured windowing consistently.

### Stored sample reference

```json
{
  "eeg": {
    "sample_ref": "turn:turn-123"
  }
}
```

References resolve only against this process's raw repository. Raw retention
must be enabled with `STORE_RAW_SAMPLES=true`.

## 3. Baseline contract

`POST /baseline` requires:

- `user_id`
- calibration `timestamp`
- `sample_rate_hz`
- one `eeg` source
- optional `notes`

The response is `EEGBaselineProfile`, containing the new version, calibration
metadata, channel names, signal quality, global feature statistics, and
per-channel statistics.

`GET /baseline/{user_id}` returns the latest profile. Add `?version=N` to fetch
a historical profile.

## 4. Turn contract

`POST /turn/process` requires:

- `user_id`
- `session_id`
- globally unique `turn_id`
- turn `timestamp`
- `sample_rate_hz`
- one `eeg` source

The latest baseline must exist. The response contains:

- `metadata` with user, session, turn, time, and baseline version;
- `preprocessing_status`;
- `signal_quality`;
- `feature_summary`;
- `baseline_comparison`;
- `derived_heuristics`;
- `warnings`;
- `confidence_score`;
- a non-diagnostic interpretation notice.

Raw samples are never included.

## 5. Session contract

`POST /session/aggregate` requires `user_id` and `session_id`. Optional
`turn_ids` restricts the summary to a non-empty subset.

The response contains turn membership, average quality and confidence,
confidence-weighted common features, confidence-weighted baseline z-scores,
EEG-only proxies, warnings, and the non-diagnostic notice.

`baseline_deviation_summary` values are averaged z-scores.

## 6. Validation rules

- Unknown fields are rejected.
- IDs must contain 1 to 128 characters.
- Sample references contain 1 to 256 characters.
- Sample rate must be 64 to 2,000 Hz.
- At least `EEG_MINIMUM_CHANNELS` channels are required.
- Channels must have unique non-empty names and equal sample counts.
- Each channel must contain at least one configured window.
- Each channel is capped by `EEG_MAXIMUM_SAMPLES_PER_CHANNEL`.
- Samples must be finite JSON numbers or `null`.
- A channel exceeding the missing-data limit is rejected.

## 7. Error response

All errors use:

```json
{
  "error": {
    "code": "baseline_not_found",
    "message": "No baseline exists for user 'user-123'",
    "details": null
  }
}
```

Common statuses:

| Status | Meaning |
|---:|---|
| `404` | Baseline, sample reference, turn, or session not found |
| `409` | Turn or session ID belongs to different metadata |
| `422` | Pydantic, signal, sample-rate, or baseline compatibility failure |
| `500` | Unexpected internal failure with details hidden |

Full example files are linked from the root [`README.md`](../README.md).
Those sample inputs use shortened arrays for readability and must be expanded
to a full configured window before submission.

