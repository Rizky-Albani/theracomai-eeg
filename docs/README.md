# Documentation Index

These documents are the durable context for developers and AI coding agents.
Read them before editing the service.

## Reading order

| Document | Purpose |
|---|---|
| [`PRD.md`](PRD.md) | Product goals, scope, requirements, and acceptance criteria |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | System boundary, components, runtime flow, and decisions |
| [`API.md`](API.md) | HTTP contract, payload forms, outputs, and errors |
| [`EEG_PIPELINE.md`](EEG_PIPELINE.md) | Exact preprocessing, feature, comparison, and heuristic calculations |
| [`MANUAL_DEVICE_TEST.md`](MANUAL_DEVICE_TEST.md) | Direct Muse S and synthetic-board test procedure |
| [`DEVELOPMENT.md`](DEVELOPMENT.md) | Local setup, configuration, testing, and change workflow |
| [`LABORATORY.md`](LABORATORY.md) | Local storage hierarchy, integrity, quality, API, and migration |
| [`PROTOCOLS.md`](PROTOCOLS.md) | Machine-readable experimental protocols and extension rules |
| [`REPROCESSING.md`](REPROCESSING.md) | Immutable raw replay and processing-run workflow |

The root [`README.md`](../README.md) remains the short run guide.
[`AGENTS.md`](../AGENTS.md) is the mandatory AI entry point.

## Source-of-truth order

When documents and implementation disagree:

1. An explicitly approved current requirement wins.
2. `PRD.md` defines product scope and ownership.
3. `ARCHITECTURE.md` defines system boundaries.
4. `API.md` and `EEG_PIPELINE.md` define intended contracts and calculations.
5. Executable tests and current code describe shipped behavior.

Do not silently choose between a requirement and contradictory shipped
behavior. Record the mismatch, resolve it in the change, and update the
affected document.

## Documentation rules

- Use `Current`, `Planned`, or `Unknown` instead of implying unimplemented work
  already exists.
- Keep calculations explicit and include units where known.
- Do not describe EEG proxies as validated clinical measures.
- Update only the document whose meaning changed; avoid repeating the same
  detailed contract across multiple files.
