---
phase: 04-ai-remediation
plan: 06
subsystem: worker
tags: [ai-remediation, worker, llm, pipeline, diff, rescan, security]
requires:
  - 04-02 (redacted window, prompt, strict proposal parser)
  - 04-03 (patch guards, unified diff, static re-scan)
  - 04-04 (queued attempts created by the API)
  - 04-05 (RemediationQueue, ClaimedRemediation, read_finding_blob)
provides:
  - aiscp.worker.remediation_runner.RemediationWorker (run_once, run_forever)
  - aiscp.worker.main.run_loop (fair scan + remediation alternation)
  - Phase happy-path backend slice test (request -> worker -> proposed -> accept)
affects:
  - 04-08 (frontend review consumes the provenance and checks this worker stores)
  - 04-09 (ADR 0008 records the worker/queue execution model)
tech-stack:
  added: []
  patterns:
    - pure pipeline composition with an _Outcome sum type and one fenced finalize path
    - fixed reason-code mapping with error_class-only logging
key-files:
  created:
    - platform/backend/src/aiscp/worker/remediation_runner.py
    - platform/backend/tests/integration/worker/test_remediation_worker.py
    - platform/backend/tests/integration/test_remediation_flow.py
  modified:
    - platform/backend/src/aiscp/worker/main.py
    - platform/backend/tests/unit/test_cli_worker.py
key-decisions:
  - "The runner returns a small _Outcome sum type (Proposed | Rejected(code) | Failed(code) | Release) so finalize is one code path; model text can never select a state"
  - "LLM client construction is inside the error mapping: build_llm_client can raise LLMRequestError (unknown provider / unsafe base URL) and must map to provider_error, not internal_error"
  - "run_loop evaluates every worker's run_once() each cycle (boolean OR after the call, never short-circuited) so a busy scan worker cannot starve remediation and vice versa"
  - "The flow and worker tests delete committed remediation.* audit events afterwards: older migrations cannot be downgraded while rows with newer actions exist"
requirements-completed: [AI-01, AI-02, AI-03, VAL-03]
metrics:
  duration: ~50m
  completed: 2026-12-09
  tasks: 2
  files: 5
---

# Phase 4 Plan 06: Remediation Worker and Alternating Worker Loop Summary

**The RemediationWorker now turns a queued attempt into proposed, rejected or failed with full provenance and honest static checks, and `aiscp worker` processes scans and remediations fairly from one process.**

## Performance

- **Duration:** ~50 min
- **Completed:** 2026-12-09
- **Tasks:** 2
- **Files modified:** 5

## Accomplishments

- `RemediationWorker` composes the pure modules end to end: single-blob git read at the finding commit -> path pre-flight -> decode -> redacted window -> one `CallBudget`-limited LLM call -> strict parse -> patch guards -> platform diff -> static re-scan -> fenced finalize.
- Every failure class maps to a fixed reason code (`provider_timeout`, `provider_error`, `schema_invalid`, `source_unavailable`, `ai_not_configured`, `internal_error`) with `error_class`-only logging; `LLMCancelledError`/stop releases the attempt back to `queued`.
- The terminal write is fenced by `RemediationQueue.is_owned`; a lost lease logs `remediation.worker.finalize.lease_lost` and writes nothing.
- `run_loop` alternates scan and remediation workers so neither starves the other; `--once` covers both.
- The phase's happy-path slice test drives request -> worker -> proposed with passed checks -> accept through the API, and the finding stays `open`.

## Task Commits

1. **Task 1: Failing happy-path slice test, then RemediationWorker** - `dd73286` (test: flow slice RED), `165bf49` (test: worker tests RED), `08761cc` (feat)
2. **Task 2: Alternate scan and remediation jobs in `aiscp worker`** - `dc4d5c1` (test), `8178851` (feat)

## Files Created/Modified

- `platform/backend/src/aiscp/worker/remediation_runner.py` - deterministic remediation pipeline and fenced finalize.
- `platform/backend/tests/integration/worker/test_remediation_worker.py` - every outcome, provenance, error mapping, audit and no-leak rules.
- `platform/backend/tests/integration/test_remediation_flow.py` - end-to-end API + worker + fake LLM slice.
- `platform/backend/src/aiscp/worker/main.py` - `run_loop`, `RemediationWorker` wiring, remediation settings in the start log.
- `platform/backend/tests/unit/test_cli_worker.py` - alternation, no-starvation, idle wait and `--once` coverage.

## Decisions Made

- `_Outcome` sum type keeps state selection in deterministic code; finalize handles proposed/rejected/failed/release in one place.
- Client construction is error-mapped: an `LLMRequestError` from `build_llm_client` is `provider_error`.
- `run_loop` calls each `run_once()` unconditionally before OR-ing results (no short-circuit starvation).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Client-construction errors mapped to internal_error**
- **Found during:** Task 1 (GREEN run)
- **Issue:** `_call_model` built the client outside its `try`, so `build_llm_client` raising `LLMRequestError` fell to the broad handler and stored `internal_error`.
- **Fix:** Extracted `_provider_outcome` and wrapped client construction in the same mapping.
- **Files modified:** `platform/backend/src/aiscp/worker/remediation_runner.py`
- **Verification:** `test_client_construction_error_is_provider_error` passes.
- **Committed in:** `08761cc`

**2. [Rule 1 - Bug] Flow test failed at commit time due to unflushed repository FK**
- **Found during:** Task 1
- **Issue:** The seeded `Repository` was not flushed before the `Finding` referencing it was inserted.
- **Fix:** `db_session.flush()` after adding the repository.
- **Files modified:** `platform/backend/tests/integration/test_remediation_flow.py`
- **Committed in:** `165bf49`

**3. [Rule 3 - Blocking] Test DB could not be reset between sessions**
- **Found during:** Task 1 verification
- **Issue:** Committed `remediation.*` audit rows violate the older `ck_audit_events_action` CHECK when a migration downgrades.
- **Fix:** Module-local cleanup of `remediation.%` audit events after each worker test (trigger disabled in a transaction), plus a one-off reset of the stale test DB.
- **Files modified:** `platform/backend/tests/integration/worker/test_remediation_worker.py`
- **Committed in:** `08761cc`

---

**Total deviations:** 3 auto-fixed (2 bug, 1 blocking)
**Impact on plan:** All three were needed for correctness and repeatable tests. No scope creep.

## Issues Encountered

- The test database had stale committed rows from earlier runs; cleared locally once. The new fixture prevents recurrence.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- Ready for 04-07 (sandbox or next worker-side plan) and 04-08 (dashboard review of proposals).
- `bash platform/scripts/backend-gates.sh`: exit 0, **1519 passed**.

## Self-Check: PASSED
- FOUND: platform/backend/src/aiscp/worker/remediation_runner.py
- FOUND: platform/backend/tests/integration/worker/test_remediation_worker.py
- FOUND: platform/backend/tests/integration/test_remediation_flow.py
- FOUND commits: dd73286, 165bf49, 08761cc, dc4d5c1, 8178851
