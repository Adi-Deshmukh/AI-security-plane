---
phase: 04-ai-remediation
plan: 09
subsystem: testing
tags: [ai-remediation, e2e, playwright, fake-llm, worker, security]
requires:
  - 04-06 (RemediationWorker pipeline)
  - 04-08 (AI Fix Proposal card)
provides:
  - aiscp.devtools.fake_remediation_llm (FakeRemediationLLMClient, fake_remediation_client_factory, FAKE_PROVENANCE)
  - Settings.remediation_test_fake_llm (test-only guarded)
  - Playwright remediation journey spec wired into e2e.sh/e2e.ps1
affects:
  - 04-10 (operator visual check can reuse the same fake-provider stack)
tech-stack:
  added: []
  patterns:
    - test-only feature guarded by env != production and *_test/*_e2e DB name, enforced at startup
    - fake provenance recorded on attempts (test-fake / fake-remediation-1), never the configured provider
key-files:
  created:
    - platform/backend/src/aiscp/devtools/fake_remediation_llm.py
    - platform/backend/tests/unit/test_fake_remediation_llm.py
    - platform/frontend/e2e/remediation.spec.ts
  modified:
    - platform/backend/src/aiscp/core/config.py
    - platform/backend/src/aiscp/worker/main.py
    - platform/backend/tests/unit/test_config.py
    - platform/scripts/e2e.sh
    - platform/scripts/e2e.ps1
key-decisions:
  - "The fake client returns a comment replacement for the finding's own lines, so the originating-rule re-scan passes deterministically and the E2E exercises the real guards/diff/rescan"
  - "The E2E still configures a dummy AI provider/key in Settings (the UI and worker require a resolved runtime) and removes the key in a finally block"
  - "Playwright ordering: scans-findings creates the findings the remediation spec needs, auth-settings runs last and removes its canary keys"
requirements-completed: [AI-01, AI-04, VAL-03]
metrics:
  duration: ~1h
  completed: 2026-12-09
  tasks: 2
  files: 8
---

# Phase 4 Plan 09: Guarded Fake Remediation Provider and Browser E2E Summary

**A test-only fake remediation LLM, impossible to enable outside *_test/*_e2e databases, now drives the real worker in a Playwright journey: propose, Generating, Awaiting review with passed checks and test-fake provenance, then Accept.**

## Performance

- **Duration:** ~1h (including two full E2E runs)
- **Completed:** 2026-12-09
- **Tasks:** 2
- **Files modified:** 8

## Accomplishments

- `remediation_test_fake_llm` added to Settings and folded into `_check_test_only_scan_settings`: production env or a non-test DB name fails startup naming the setting.
- `FakeRemediationLLMClient` parses the real `build_remediation_prompt` output (Finding lines + UNTRUSTED_PATH block), holds ~4s in 0.25s steps honouring budget cancellation, and returns a strict-schema proposal replacing exactly the finding lines with a comment.
- Worker wiring logs `remediation.fake_llm.active` and labels fake attempts `test-fake / fake-remediation-1` via `provenance_label`.
- `e2e/remediation.spec.ts` runs between scans-findings and auth-settings in both e2e scripts with `AISCP_REMEDIATION_TEST_FAKE_LLM=true`; it configures a dummy provider key, removes it in `finally`, asserts the notice, three Passed checks, fake provenance, the accepted view, the finding still Open, and no fixture canary in the DOM.

## Task Commits

1. **Task 1: Guarded test-only fake remediation LLM and worker wiring** - `b2ed33b` (test), `4ee3b00` (feat)
2. **Task 2: Playwright remediation journey and e2e script wiring** - `592df8b` (feat)

## Files Created/Modified

- `platform/backend/src/aiscp/devtools/fake_remediation_llm.py` - fake client + factory.
- `platform/backend/src/aiscp/core/config.py` - guarded setting.
- `platform/backend/src/aiscp/worker/main.py` - conditional fake wiring.
- `platform/backend/tests/unit/test_fake_remediation_llm.py`, `test_config.py` - guard/parser/cancellation tests.
- `platform/frontend/e2e/remediation.spec.ts` - browser journey.
- `platform/scripts/e2e.sh`, `e2e.ps1` - worker env + spec order.

## Decisions Made

- Comment replacement for the finding's own lines removes the rule match, so static checks genuinely pass through the real pipeline.
- Dummy provider configured and removed within the spec; the fake never reads the runtime key.
- Spec order preserved: scans-findings (creates findings) -> remediation -> auth-settings.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Path-block regex missed the opening marker**
- **Found during:** Task 1 (GREEN run)
- **Issue:** The regex expected `<<<UNTRUSTED_PATH_<nonce>>` (angle-close), but the prompt emits `<<<UNTRUSTED_PATH_<nonce>` without `>` on the opening line, so parsing always fell back to `not json`.
- **Fix:** Corrected the opening marker in `_PATH_BLOCK_RE`.
- **Files modified:** `platform/backend/src/aiscp/devtools/fake_remediation_llm.py`
- **Verification:** `test_fake_remediation_llm.py` passes (proposal parses, path/lines exact).
- **Committed in:** `4ee3b00`

**2. [Rule 1 - Bug] Ambiguous Playwright provider option**
- **Found during:** Task 2 (first E2E run)
- **Issue:** `getByRole('option', { name: 'OpenAI' })` also matched "OpenAI-compatible".
- **Fix:** Exact-name match.
- **Files modified:** `platform/frontend/e2e/remediation.spec.ts`
- **Verification:** Full `e2e.sh` passes.
- **Committed in:** `592df8b`

---

**Total deviations:** 2 auto-fixed (2 bug)
**Impact on plan:** Both were required for the fake/E2E to function. No scope creep.

## Issues Encountered

- The first E2E attempt was blocked because ports 8000/3000 were held by the operator's already-running dev servers; stopped them with operator approval, after which the script owned the ports cleanly.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- 04-10 can run its operator visual check against the same guarded fake-provider stack.
- `bash platform/scripts/e2e.sh`: exit 0 (scans-findings, remediation, auth-settings). `backend-gates.sh`: **1525 passed**.

## Self-Check: PASSED
- FOUND: platform/backend/src/aiscp/devtools/fake_remediation_llm.py
- FOUND: platform/frontend/e2e/remediation.spec.ts
- FOUND commits: b2ed33b, 4ee3b00, 592df8b
