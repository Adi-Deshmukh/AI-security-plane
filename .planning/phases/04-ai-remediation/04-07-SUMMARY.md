---
phase: 04-ai-remediation
plan: 07
subsystem: frontend
tags: [ai-remediation, frontend, tanstack-query, diff, openapi, security]
requires:
  - 04-04 (remediation API contracts and response schemas)
provides:
  - lib/api/remediations.ts (useRemediations, useRequestRemediation, useAcceptRemediation, useDismissRemediation, isActiveRemediation, remediationRefetchInterval, isConflict)
  - components/remediation/remediation-reason.ts (describeRemediationReason, formatReasonCode)
  - components/remediation/unified-diff.tsx (parseUnifiedDiff, UnifiedDiff)
  - components/remediation/remediation-status-badge.tsx (RemediationStatusBadge, CheckResultBadge)
  - components/remediation/patch-checks-list.tsx, static-checks-notice.tsx
affects:
  - 04-08 (assembles these into the remediation card on the finding detail page)
tech-stack:
  added: []
  patterns:
    - polling only while the current attempt is active (mirrors scanRefetchInterval)
    - inert diff rendering as React text nodes with sign column and sr-only labels
key-files:
  created:
    - platform/frontend/src/lib/api/remediations.ts
    - platform/frontend/src/lib/api/remediations.test.ts
    - platform/frontend/src/components/remediation/remediation-reason.ts
    - platform/frontend/src/components/remediation/remediation-reason.test.ts
    - platform/frontend/src/components/remediation/remediation-status-badge.tsx
    - platform/frontend/src/components/remediation/unified-diff.tsx
    - platform/frontend/src/components/remediation/unified-diff.test.tsx
    - platform/frontend/src/components/remediation/patch-checks-list.tsx
    - platform/frontend/src/components/remediation/static-checks-notice.tsx
    - platform/frontend/src/components/remediation/leaf-components.test.tsx
  modified:
    - platform/frontend/src/lib/api/openapi.json
    - platform/frontend/src/lib/api/schema.d.ts
key-decisions:
  - "Diff rendering is a hand-written parser (no react-diff-view/diff2html/prismjs/shiki): the backend already builds and bounds the diff, and plain text keeps untrusted content out of any HTML-producing library"
  - "The static-checks notice overrides Alert's default role=alert with role=undefined so screen readers do not re-announce it on every poll"
  - "Unknown reason codes fall back to 'The proposal couldn't be used. Regenerate to try again.' (Checker Revision 4), never echoing provider text"
requirements-completed: [AI-04, VAL-03]
metrics:
  duration: ~40m
  completed: 2026-12-09
  tasks: 2
  files: 12
---

# Phase 4 Plan 07: Frontend Remediation Data Layer and Leaf Components Summary

**Typed remediation hooks that poll only while an attempt is active, a reason-code copy map covering all 18 backend codes, and inert diff/check/notice components that render untrusted content as plain React text.**

## Performance

- **Duration:** ~40 min
- **Completed:** 2026-12-09
- **Tasks:** 2
- **Files modified:** 12

## Accomplishments

- Regenerated `openapi.json` and `schema.d.ts` from the backend export, so the remediation endpoints and schemas are typed.
- `remediations.ts`: `useRemediations` (2 s poll only while `current` is queued/running, no background poll), request/accept/dismiss mutations that invalidate both the remediation and finding-detail queries, `isConflict` for 409s.
- `remediation-reason.ts`: every backend code mapped to the locked UI-SPEC copy with Checker Revision 4 recovery hints (`Regenerating won't help for this file.` for path_denied/binary_file, `Regenerate to try again.` for non_utf8/no_op/path_escape/apply_mismatch), plus a safe fallback.
- `unified-diff.tsx`: `parseUnifiedDiff` computes old/new line numbers from `@@` headers; `UnifiedDiff` renders sign column, sr-only labels, no-newline rows, hunk rows, copy-to-clipboard, and a plain-text fallback. No `dangerouslySetInnerHTML`.
- Badges, patch-checks list and static-checks notice with the exact honesty copy; no alert role or dismiss control on the notice.

## Task Commits

1. **Task 1: Regenerate API types, hooks with polling, reason-code copy map** - `227f8f8` (test), `447df1f` (feat)
2. **Task 2: Status badge, unified diff renderer, patch-checks list, static-checks notice** - `82be3dd` (test), `b9d06a2` (feat)

## Files Created/Modified

- `src/lib/api/remediations.ts` (+ test) - hooks, keys, polling helpers, conflict guard.
- `src/lib/api/openapi.json`, `schema.d.ts` - regenerated backend contract.
- `src/components/remediation/remediation-reason.ts` (+ test) - reason copy map.
- `src/components/remediation/unified-diff.tsx` (+ test) - parser and renderer.
- `src/components/remediation/remediation-status-badge.tsx`, `patch-checks-list.tsx`, `static-checks-notice.tsx`, `leaf-components.test.tsx` - leaf UI.

## Decisions Made

- No diff/highlight dependency: untrusted diff text stays plain React text nodes.
- Notice is not an alert (avoids re-announcement on poll).
- Unknown reason codes use the documented fallback rather than raw codes from the provider.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `gen:api` needs the dev environment and created a stray venv**
- **Found during:** Task 1
- **Issue:** Running `npm run gen:api` without `dev-env.ps1` lacked `AISCP_*` settings and made `uv` create `platform/backend/.venv` inside OneDrive.
- **Fix:** Removed the stray `.venv`, sourced `platform/scripts/dev-env.ps1`, and reran (`UV_PROJECT_ENVIRONMENT` points outside OneDrive).
- **Verification:** `gen:api` wrote both files; no `.venv` remains in the repo.

---

**Total deviations:** 1 auto-fixed (blocking)
**Impact on plan:** Environment-only; no scope change.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- The card assembly in 04-08 can import every leaf component and hook from this plan.
- `bash platform/scripts/frontend-gates.sh`: exit 0, **176 passed**.

## Self-Check: PASSED
- FOUND: platform/frontend/src/lib/api/remediations.ts
- FOUND: platform/frontend/src/components/remediation/unified-diff.tsx
- FOUND: platform/frontend/src/components/remediation/remediation-reason.ts
- FOUND commits: 227f8f8, 447df1f, 82be3dd, b9d06a2
