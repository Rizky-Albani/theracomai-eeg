# Local EEG Laboratory

The local laboratory runs separately from the production preprocessing API.
It is experimental, non-clinical software and does not diagnose or infer
specific thoughts or emotions.

## Data hierarchy

```text
captures/
  experiments.sqlite3
  participants/{participant_id}/sessions/{session_id}/
    session-manifest.json
    trials/{trial_id}/
      manifest.json
      raw.json.gz
      events.json
      windows.json.gz
      summary.json
      ai-summary.json
      checksums.json
      processing-runs/
```

Participant IDs must be pseudonyms containing only letters, numbers, `_`, or
`-`. Names are not requested. SQLite indexes metadata and paths only; raw
matrices remain in immutable filesystem captures.

The local form intentionally asks only for participant ID, protocol category,
protocol type, gel/no-gel, and optional notes. Session ID and trial label are
generated automatically. More detailed contact metadata remains backward-
compatible in the schema but is not required for routine operation.

## Trial artifacts

- `manifest.json`: schema and pipeline versions, git commit, device, protocol,
  participant/session/trial identity, completion state, contact condition,
  privacy, and acquisition integrity.
- `raw.json.gz`: unmodified matrices for every BrainFlow preset with row names,
  indices, units, timestamps, package numbers, and markers.
- `events.json`: phase, instruction, manual marker, operator, warning, and
  device events on a common Unix timestamp axis.
- `windows.json.gz`: derived two-second feature windows, quality, and
  rule-based artifact candidates.
- `summary.json`: stage summaries, integrity, and detailed quality.
- `ai-summary.json`: pseudonymous structured summary with raw omitted and
  limitations explicit.
- `checksums.json`: SHA-256 hashes for auditable files.

Files are written through a flushed temporary file and atomically renamed.
Raw files are never served as a static directory and require an explicit API
download.

## Acquisition integrity

Integrity is calculated independently per preset using its timestamps. It
reports effective rate, nominal-rate error, duplicates, non-monotonic values,
gaps, estimated missing samples, package loss/reset, channel counts, and
dropout. Presets are never aligned by sample index.

## Window output and quality

Derived windows include per-channel absolute/relative band power, ratios,
total spectral power, RMS, peak-to-peak, variance, line length, Hjorth
parameters, spectral entropy, and line-noise metric. Quality is decomposed into
valid samples/windows, flatline, extreme amplitude, high-frequency and motion
contamination, line noise, channel balance, timestamp integrity, packet
integrity, and per-channel scores.

Artifact labels (`clean`, `ocular`, `muscle_or_jaw`, `head_motion`,
`contact_loss`, `line_noise`, `clipping`, `unknown_artifact`) are transparent
rule-based candidates and are not validated classifications.

## Local API

Key endpoints:

- `GET /api/devices/models`
- `GET /api/device/status`
- `GET /api/protocols`
- `GET /api/protocols/{protocol_id}`
- `POST /api/trials`
- `GET /api/trials`
- `GET /api/trials/{trial_id}`
- `GET /api/trials/{trial_id}/download`
- `GET /api/trials/{trial_id}/raw`
- `GET /api/trials/{trial_id}/events`
- `GET /api/trials/{trial_id}/windows`
- `GET /api/trials/{trial_id}/ai-summary`
- `POST /api/trials/{trial_id}/reprocess`

The request limit is 250 MB. Raw downloads and ID/path resolution use explicit
allowlists. Capture retention is manual; nothing deletes raw automatically.

## State and failure behavior

The acquisition state model is `disconnected -> connecting -> connected ->
streaming -> trial_preparing -> trial_running -> trial_stopping ->
trial_completed`. Illegal transitions raise an explicit error. Cancelled trials
are saved with `completion_status=aborted`, `protocol_completed=false`, and a
stop reason so partial raw is not silently lost.

## Migration

Earlier flat files under `captures/live-trials/` are not rewritten or deleted.
New captures use the hierarchy above. Re-run or explicitly migrate legacy data
if it must appear in the SQLite index.
