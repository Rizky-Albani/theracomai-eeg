# Product Requirements Document

## 1. Product summary

The TheraComAI EEG preprocessing service accepts Muse S EEG data from the main
FastAPI backend, validates and preprocesses it, extracts compact features,
compares those features with a versioned user baseline, and returns an
analysis-ready JSON summary.

The result is one input to the main backend. The main backend may store it,
merge it with text, audio, and facial-analysis results, and later build an LLM
scoring request.

Status: **Current implementation**

## 2. Problem

Raw EEG is too large, noisy, and ambiguous to send directly into an LLM
scoring flow. Per-user EEG also varies enough that unnormalized absolute values
are not a useful cross-session signal.

The system needs a bounded preprocessing layer that:

- rejects malformed or unreliable input;
- converts samples into interpretable frequency-band features;
- compares a turn with that user's calibration baseline;
- communicates uncertainty and artifacts;
- avoids clinical or diagnostic claims.

## 3. Users and consumers

Primary consumer:

- The TheraComAI main FastAPI backend.

Operational users:

- Backend engineers integrating EEG into session orchestration.
- ML or signal-processing engineers refining feature calculations.
- Developers running calibration and integration tests.

The Unity client is not a direct trusted consumer of this service.

## 4. Goals

- Support named, unnamed, timestamped, and buffered Muse S channel data.
- Maintain versioned per-user calibration baselines.
- Produce turn-level absolute, normalized, and baseline-relative EEG features.
- Produce EEG-only session summaries from processed turns.
- Return explicit signal quality, warnings, and confidence.
- Allow an operator to capture and normalize Muse S EEG locally before API
  integration.
- Keep the service locally runnable, testable, containerized, and replaceable
  behind a stable JSON contract.

## 5. Non-goals

- Unity integration or production device transport through the HTTP service.
- Authentication or user authorization.
- Storage of text, audio, facial, or other session modalities.
- Multimodal fusion.
- Final empathy, listening, questioning, or therapeutic communication scores.
- LLM prompt construction or direct LLM calls.
- Medical diagnosis, clinical interpretation, or treatment advice.
- Durable production storage in the current version.
- ML-based EEG classification in the current version.

## 6. Functional requirements

### 6.1 Baselines

- Create a baseline from a calm or neutral calibration recording.
- Assign monotonically increasing versions per user.
- Preserve sample rate and channel names.
- Store global and per-channel feature distributions.
- Include mean, standard deviation, median, and selected percentiles.
- Fetch the latest baseline or a requested version.

### 6.2 Turn preprocessing

- Require `user_id`, `session_id`, `turn_id`, timestamp, sample rate, and one
  EEG source.
- Validate source exclusivity, sample rate, channel count, channel length,
  timestamps, finite values, duration, and configured sample limit.
- Interpolate a bounded proportion of missing values.
- Filter, window, and reject obvious artifact windows.
- Extract band power, normalized band power, and band ratios.
- Compare turn features with the latest user baseline.
- Return only derived features and metadata; raw samples are not returned.

### 6.3 Baseline comparison and proxies

- Return the measured value, baseline mean, absolute delta, relative deviation,
  z-score, and estimated percentile for comparable features.
- Return calmness, attention, cognitive-load, and artifact-likelihood proxies.
- Clearly label all proxy output as heuristic and non-clinical.

### 6.4 Session aggregation

- Aggregate processed turns belonging to one user and session.
- Optionally restrict aggregation to supplied turn IDs.
- Weight feature and proxy summaries by turn confidence.
- Return an EEG-only session summary.

### 6.5 Retrieval

- Retrieve previously processed turns and aggregated sessions by their IDs.
- Return explicit JSON errors for missing resources and ID ownership conflicts.

### 6.6 Manual device validation

- Provide an optional host-side CLI using native BLE through BrainFlow.
- Support standard Muse S, Muse S Athena, and BrainFlow's synthetic board.
- Record raw EEG only when an explicit output path is supplied.
- Run captured EEG through the same preprocessing and feature modules as API
  input.
- Return normalized features, signal quality, and warnings without requiring
  the FastAPI server.
- Guide the operator through a calm, eyes-open baseline recording.
- Save a baseline profile and accept it as input for a later manual turn.
- Return the same baseline comparison and non-clinical proxies as API turn
  processing.

## 7. Non-functional requirements

- Python 3.11 or newer.
- FastAPI and Pydantic v2.
- Typed, modular business logic.
- JSON-only HTTP responses.
- Environment-based runtime configuration.
- Thread-safe in-process storage for the current single-process version.
- Logging for processing steps, validation failures, and artifact warnings.
- Docker image running as a non-root user.
- Pytest coverage for each core workflow.
- BrainFlow remains an optional dependency and does not enlarge the API-only
  installation or Docker image.

## 8. Acceptance criteria

A release is acceptable when:

- all seven documented endpoints are present;
- a baseline can be created, versioned, and fetched;
- a valid four-channel turn produces finite feature and comparison values;
- invalid payloads produce structured JSON errors;
- missing baselines produce a clear error;
- multiple turns can produce and retrieve an EEG-only session summary;
- raw samples do not appear in processing responses;
- proxy output includes the non-diagnostic notice;
- `pytest -q` passes.
- the manual CLI can normalize BrainFlow's synthetic board without starting
  the API.

## 9. Current limitations

- Repository data is process-local and disappears on restart.
- Multiple Uvicorn workers do not share repository state.
- Stored raw references exist only when `STORE_RAW_SAMPLES=true`.
- Artifact detection and proxies are transparent heuristics, not clinically
  validated measures.
- There is no service-to-service authentication; deployment must place this
  service behind the main backend or a trusted internal network.
- Physical Muse BLE connectivity depends on host Bluetooth support and cannot
  be verified in automated tests.

## 10. Future candidates

These are not approved implementation scope:

- PostgreSQL or Firebase repository implementation.
- Shared object storage for raw sample references.
- Internal service authentication and request-size enforcement at the gateway.
- Dataset-backed calibration of quality and proxy formulas.
- Metrics, tracing, and production readiness probes.

Add them only after an explicit requirement and an architecture decision.
