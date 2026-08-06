# Replay and Reprocessing

Reprocess an immutable local raw capture:

```powershell
theracomai-eeg-reprocess --input `
  captures\participants\P001\sessions\S001\trials\T001\raw.json.gz
```

The command validates gzip structure and the stored SHA-256 checksum, then
writes a new `processing-runs/PRxxx.json.gz` plus its checksum. It never
overwrites raw data or earlier processing runs.

The equivalent local endpoint is:

```text
POST /api/trials/{trial_id}/reprocess
```

Current replay treats the full capture as one phase. Reconstructing original
phase boundaries in replay output from `events.json` is planned; raw timestamps
and event timestamps are already preserved for that alignment.
