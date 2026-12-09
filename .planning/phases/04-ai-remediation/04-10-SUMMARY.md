---
phase: 04-ai-remediation
plan: 10
subsystem: docs
tags: [ai-remediation, adr, documentation, human-verification]
requires:
  - 04-09 (fake provider and browser E2E evidence)
provides:
  - docs/adr/0008-ai-remediation-pipeline.md (+ index entries)
affects:
  - Phase 5 (PR creation consumes the contract ADR 0008 defines)
tech-stack:
  added: []
  patterns:
    - ADR records Implemented vs Planned explicitly; sandbox is Planned (V2-08)
key-files:
  created:
    - docs/adr/0008-ai-remediation-pipeline.md
  modified:
    - docs/adr/README.md
    - docs/ARCHITECTURE_DECISIONS.md
key-decisions:
  - "ADR 0008 marks Docker sandbox validation as Planned (V2-08) and forbids describing static checks as sandbox validation"
requirements-completed: [AI-01, AI-02, AI-03, AI-04, VAL-03]
metrics:
  duration: ~20m
  completed: 2026-12-09
  tasks: 2
  files: 3
---

# Phase 4 Plan 10: ADR 0008 and Operator Visual Approval Summary

**ADR 0008 records the remediation pipeline honestly (static checks only; Docker sandbox Planned as V2-08), and the operator visually approved the AI Fix Proposal card in light and dark themes.**

## Performance

- **Duration:** ~20 min (plus operator verification time)
- **Completed:** 2026-12-09
- **Tasks:** 2 (1 auto + 1 human-verify checkpoint)
- **Files modified:** 3

## Accomplishments

- `docs/adr/0008-ai-remediation-pipeline.md` covers the parallel `RemediationQueue` and alternating `run_loop`, the strict model output contract with a platform-built diff + sha256, the whole-file-masking context policy, guard order with `redacted_range`, static re-scan semantics with the `low` threshold default, the lowercase state machine, the exact sentence "No sandbox or runtime validation was performed." with Docker sandbox as **Planned (V2-08)**, the guarded fake provider, and the Phase 5 consumption contract. Defaults quoted match `core/config.py`.
- ADR indexed in `docs/adr/README.md` and `docs/ARCHITECTURE_DECISIONS.md`.
- Operator visual check completed (below).

## Task Commits

1. **Task 1: ADR 0008 and decision index** - `475f86c` (docs)
2. **Task 2: Operator visual check of the AI Fix Proposal card** - checkpoint, no code changes

## Files Created/Modified

- `docs/adr/0008-ai-remediation-pipeline.md` - Phase 4 decision record.
- `docs/adr/README.md`, `docs/ARCHITECTURE_DECISIONS.md` - index entries.

## Decisions Made

- Sandbox validation stays Planned (V2-08); static re-scan evidence must never be presented as execution.

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None. The Task 2 automated verify is the operator's reply (recorded verbatim below).

## Human Verification (Task 2)

Operator response (recorded verbatim): "Approved"

The operator confirmed the AI Fix Proposal card on `/findings/[id]` in light and dark themes: placement between the detail grid and Status History; Propose → Generating → Awaiting review (neutral badge); notice, signed diff with line numbers, plain-text explanation, Passed/Failed/Not applicable badges and provenance; Regenerate confirmation dialog; dismissed view with the short notice; and no validated/tested/verified wording outside the notice sentence.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- Phase 4 complete (10/10 plans). Phase 5 (remediation PRs) consumes the ADR 0008 contract: diff, diff_sha256, checks JSON schema_version 1, and provenance columns, keeping the no-sandbox disclosure until V2-08.

## Self-Check: PASSED
- FOUND: docs/adr/0008-ai-remediation-pipeline.md
- FOUND: docs/adr/README.md (0008 entry)
- FOUND commit: 475f86c
