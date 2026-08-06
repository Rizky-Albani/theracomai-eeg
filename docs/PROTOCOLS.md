# Experiment Protocols

Protocols are validated Pydantic objects served by `/api/protocols`; the
browser no longer owns the protocol definitions. Each phase has an ID, label,
instruction, duration, countdown/cue fields, expected artifact label, and task
metadata.

Built-ins:

1. Free recording with manual markers and explicit stop/save
2. Device validation
3. Repeated eyes-open/eyes-closed
4. Artifact characterization
5. Settling-time
6. Gel versus no-gel
7. Graded silent mental arithmetic
8. Reading
9. Drowsiness exploratory
10. Listening versus speaking

The browser records instruction/phase events and supports manual markers.
Expected artifact labels are stored separately from detected candidates to
support later confusion-matrix research. Speaking phases are intended to study
contamination; no mental proxy should be treated as usable during speech.

Add a protocol in `app/protocols.py` using unique safe IDs. Protocol changes
require a version bump and tests. Terms such as drowsiness remain exploratory,
non-clinical labels.
