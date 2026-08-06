# Application Architecture

## 1. System context

```mermaid
flowchart LR
    Unity[Unity Android app] --> Main[Main FastAPI backend]
    Main --> EEG[EEG preprocessing service]
    EEG --> Main
    Main --> Store[(System data store)]
    Main --> LLM[LLM scoring service]
```

The main backend owns authentication, Unity integration, session orchestration,
all-modality storage, multimodal merging, prompt construction, final scoring,
and history.

The EEG service owns baseline management, EEG validation, preprocessing,
feature extraction, baseline comparison, and EEG-only aggregation.

Local hardware validation is a separate adapter:

```mermaid
flowchart LR
    Muse[Muse S over BLE] --> CLI[app/muse.py manual CLI]
    CLI --> Pipeline[Shared preprocessing and features]
    Pipeline --> JSON[Normalized local JSON]
```

The CLI is not part of the production HTTP request path.

An Android acquisition prototype lives under `android/`. It owns BLE device
access and a bounded realtime display buffer. It does not move Bluetooth
ownership into this FastAPI process or change the production API boundary.

The optional `app/live.py` local monitor is a second manual-test adapter. It
owns one BrainFlow session per browser WebSocket, sends short sample chunks for
an in-browser rolling plot, and computes a two-second normalized preview once
per second through the shared preprocessing pipeline. It runs as the separate
`theracomai-eeg-live` process on loopback by default; `app/main.py` never owns
the device. Samples stay in bounded process/browser memory and are not saved.
Completed guided tests are the exception: the local monitor writes derived
stage averages to JSON and all BrainFlow preset rows to a separate compressed
raw JSON file under the participant/session/trial hierarchy in `captures/`.
Capture begins only when the user
starts a guided trial; the production service remains unaffected.

## 2. Runtime components

```mermaid
flowchart TD
    API[app/main.py<br/>HTTP and JSON errors]
    Service[app/services.py<br/>Use cases and orchestration]
    Pre[app/preprocessing.py<br/>Validation, repair, filtering, windows]
    Features[app/features.py<br/>Band features and statistics]
    Compare[app/comparison.py<br/>Baseline deviations and proxies]
    Models[app/models.py<br/>Pydantic contracts]
    Config[app/config.py<br/>Environment settings]
    Repo[app/repositories.py<br/>Thread-safe in-memory state]
    Muse[app/muse.py<br/>Optional manual BrainFlow adapter]
    Live[app/live.py<br/>Optional local live monitor]

    API --> Service
    API --> Repo
    Service --> Pre
    Service --> Features
    Service --> Compare
    Service --> Repo
    API --> Models
    Service --> Models
    Pre --> Config
    Muse --> Pre
    Muse --> Features
    Live --> Pre
    Live --> Features
```

`app/main.py` may translate HTTP input and errors but must not acquire signal
processing or scoring logic.

## 3. Turn-processing sequence

```mermaid
sequenceDiagram
    participant Main as Main backend
    participant API as EEG API
    participant Service as EEG service layer
    participant Repo as Repository
    participant Pipeline as Preprocessing/features

    Main->>API: POST /turn/process
    API->>Service: validated EEGTurnRequest
    Service->>Repo: fetch latest user baseline
    Repo-->>Service: EEGBaselineProfile
    Service->>Pipeline: resolve, validate, filter, window, extract
    Pipeline-->>Service: features, quality, warnings
    Service->>Service: compare baseline and derive proxies
    Service->>Repo: cache processed turn
    Service-->>API: EEGProcessingResponse
    API-->>Main: compact JSON
```

No step contacts an LLM or another modality service.

## 4. Manual device flow

1. The CLI connects to standard Muse S, Muse S Athena, or BrainFlow's synthetic
   board.
2. It lets startup data settle, clears the stream buffer, and waits until the
   requested EEG sample count is available.
3. BrainFlow EEG rows and fixed electrode names become `EEGChannelSample`.
4. Preview mode returns normalized local output.
5. Baseline mode creates an `EEGBaselineProfile` and saves it as JSON.
6. Turn mode loads that profile and invokes the same `EEGService.process_turn`
   flow used by the API.
7. Raw microvolt samples are written only when `--raw-output` is explicit.

The baseline file supports local manual comparison but does not update a
separately running API process. Submit calibration through `POST /baseline`
when the API repository must own it.

## 5. Baseline lifecycle

1. The main backend collects a dedicated calm/neutral calibration recording.
2. `POST /baseline` processes it through the same signal pipeline used by
   turns.
3. Window distributions become global and per-channel statistics.
4. The repository assigns the next user version.
5. Turn processing always uses the latest version.
6. Historical versions remain fetchable with the `version` query parameter.

Baseline replacement is additive; a recalibration creates a new version.

## 6. Session aggregation

Session aggregation reads only processed EEG turns matching both `user_id` and
`session_id`. It computes an EEG summary and caches it for retrieval. It does
not read or combine text, audio, face, or final-score data.

## 7. Storage model

Current storage is one `InMemoryRepository` guarded by `RLock`.

Stored collections:

- baseline versions keyed by user ID;
- processed turns keyed by globally unique turn ID;
- EEG session summaries keyed by globally unique session ID;
- optional raw inputs keyed by generated sample reference.

This implementation is appropriate for local development and one process.
Persistent or multi-worker deployment requires replacing the repository and
making baseline version allocation transactional.

## 8. Error architecture

Pydantic rejects structural input failures. The preprocessing layer raises
`EEGProcessingError` for signal failures. The service layer raises
`ServiceError` for missing resources, conflicts, and use-case failures.
FastAPI exception handlers convert all known and unknown failures to the
standard JSON error shape.

Unexpected errors are logged and return a generic message without leaking
internals.

## 9. Security and trust boundary

Current status:

- Strict request models reject unknown fields.
- Identifiers and notes have length limits.
- Sample rate and sample count are bounded.
- Non-finite values are rejected.
- Docker runs as a non-root user.

External deployment requirements:

- Route traffic through the authenticated main backend.
- Apply TLS, network policy, rate limits, and request-body limits at the
  gateway or platform.
- Do not enable raw retention without a retention and access policy.
- Do not run multiple workers with the in-memory repository.
- Treat raw manual captures as sensitive data and keep them outside version
  control.

## 10. Architectural decisions

### ADR-001: Main backend is the orchestrator

Decision: the EEG service returns one modality summary and never performs
multimodal or final scoring.

Reason: session truth, authorization, and final scoring context already belong
to the main backend.

### ADR-002: Explicit signal processing before LLM use

Decision: raw EEG is converted into compact frequency features, quality,
baseline deviations, and heuristic proxies.

Reason: raw samples are noisy, large, user-specific, and unsuitable as direct
LLM input.

### ADR-003: In-memory repository first

Decision: use a locked process-local repository behind service methods.

Reason: it satisfies the current development scope without introducing an
unselected production database.

Upgrade trigger: persistence, multiple workers, cross-instance reads, or
transactional versioning becomes required.

### ADR-004: Transparent heuristics

Decision: calculations remain explicit in NumPy/SciPy and outputs state that
they are not clinical diagnoses.

Reason: hidden learned behavior or clinically framed conclusions are outside
the evidence and product scope.

### ADR-005: BrainFlow is an optional manual adapter

Decision: use BrainFlow only in `app/muse.py` and install it through the
`device` extra.

Reason: BrainFlow provides current native BLE board support and board metadata,
while the core API and signal pipeline do not need a hardware SDK.

Upgrade trigger: none. Production device ownership remains outside this
microservice unless the system architecture is explicitly changed.
