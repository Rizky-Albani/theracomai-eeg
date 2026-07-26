# AI Development Instructions

This repository is the TheraComAI EEG preprocessing microservice.

Before changing code:

1. Read [`docs/README.md`](docs/README.md).
2. Read [`docs/PRD.md`](docs/PRD.md) and
   [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).
3. Read the task-specific documentation:
   - API or schema work: [`docs/API.md`](docs/API.md)
   - Signal processing or feature work:
     [`docs/EEG_PIPELINE.md`](docs/EEG_PIPELINE.md)
   - Setup, testing, or repository conventions:
     [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md)
4. Inspect the implementation and every caller affected by the change.
5. Reuse current models, services, error responses, and repository patterns.

Non-negotiable boundaries:

- The main FastAPI backend is the orchestrator and system source of truth.
- This service performs EEG preprocessing only. Do not add authentication,
  Unity integration, multimodal fusion, prompt construction, final therapeutic
  communication scoring, or direct LLM calls.
- Direct Muse acquisition is allowed only in the local manual-test CLI. Do not
  make the production HTTP service own Bluetooth devices.
- Never expose raw EEG as the downstream analysis result.
- Heuristics are non-clinical proxies. Never add diagnostic or medical claims.
- Keep all API responses JSON and keep business logic out of `app/main.py`.
- Preserve strict Pydantic validation and explicit calculations.
- Do not add a dependency when Python, NumPy, SciPy, FastAPI, or an existing
  project helper already solves the requirement.
- Do not introduce persistent storage until the task explicitly requires it.

Definition of done:

- The change respects the boundaries above.
- New behavior has the smallest relevant pytest coverage.
- `pytest -q` and `python -m compileall -q app tests` pass.
- API, pipeline, configuration, or architectural changes update the matching
  document in `docs/`.
