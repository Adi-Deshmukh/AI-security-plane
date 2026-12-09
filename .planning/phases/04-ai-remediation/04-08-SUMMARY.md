---
phase: 04-ai-remediation
plan: 08
subsystem: frontend
tags: [ai-remediation, frontend, finding-detail, review-ui, security]
requires:
  - 04-07 (hooks, reason copy, diff renderer and leaf components)
provides:
  - components/remediation/remediation-card.tsx (RemediationCard({ finding }))
  - components/remediation/accept-fix-dialog.tsx, regenerate-fix-dialog.tsx
  - components/remediation/attempt-history.tsx, provenance.tsx
  - components/findings/detail-field.tsx (shared DetailField)
affects:
  - 04-10 (E2E operator flow over this card)
tech-stack:
  added: []
  patterns:
    - one status-driven content switch with a single action-bar renderer
    - server-computed accept_allowed gates the Accept button (never a client flag)
key-files:
  created:
    - platform/frontend/src/components/remediation/remediation-card.tsx
    - platform/frontend/src/components/remediation/remediation-card.test.tsx
    - platform/frontend/src/components/remediation/accept-fix-dialog.tsx
    - platform/frontend/src/components/remediation/regenerate-fix-dialog.tsx
    - platform/frontend/src/components/remediation/attempt-history.tsx
    - platform/frontend/src/components/remediation/provenance.tsx
    - platform/frontend/src/components/remediation/test-api.ts
    - platform/frontend/src/components/findings/detail-field.tsx
  modified:
    - platform/frontend/src/components/findings/finding-detail-view.tsx
    - platform/frontend/src/components/findings/test-api.ts
key-decisions:
  - "Accept is rendered from the server's accept_allowed flag only; a disabled button carries aria-describedby to the visible blocked helper"
  - "The status region is always mounted with tabIndex=-1 so focus can move there immediately after Propose/Regenerate, even before the new attempt renders"
  - "The explanation is a plain text node (no markdown/linkify); a test asserts the card has no anchor, so untrusted output cannot become a link"
requirements-completed: [AI-01, AI-04, VAL-03]
metrics:
  duration: ~55m
  completed: 2026-12-09
  tasks: 2
  files: 10
---

# Phase 4 Plan 08: AI Fix Proposal Card on the Finding Detail Page Summary

**The finding detail page now carries a full AI Fix Proposal card: propose, watch Queued/Generating, review the diff with patch checks and provenance, then accept, dismiss or regenerate, always under the static-checks-only notice.**

## Performance

- **Duration:** ~55 min
- **Completed:** 2026-12-09
- **Tasks:** 2
- **Files modified:** 10

## Accomplishments

- `DetailField` extracted into `components/findings/detail-field.tsx` and reused by finding and remediation views (existing finding tests pass unchanged).
- Accept and Regenerate confirmation dialogs with the binding Checker Revision copy ("Keep reviewing" / "Keep current proposal").
- `AttemptHistory` renders native `<details>` entries with read-only bodies (notice, diff, explanation, checks, provenance) and no action buttons.
- `RemediationCard` switches on the current attempt status: empty (eligible/ineligible/AI-not-configured), queued/running, proposed, accepted, rejected, failed and dismissed. It polls through the 04-07 hooks, announces terminal transitions in a polite live region, and handles 409 conflicts with an alert plus refetch.
- A polling-capable fake API mirrors the backend routes for card tests.

## Task Commits

1. **Task 1: DetailField extraction, dialogs, attempt history and test fake API** - `138626d` (feat)
2. **Task 2: RemediationCard state machine UI and finding-detail integration** - `5746d2b` (test), `855c5c9` (feat)

## Files Created/Modified

- `components/remediation/remediation-card.tsx` (+ test) - the card state machine and actions.
- `components/remediation/accept-fix-dialog.tsx`, `regenerate-fix-dialog.tsx` - confirmations.
- `components/remediation/attempt-history.tsx`, `provenance.tsx` - history and provenance.
- `components/remediation/test-api.ts` - fake remediation API.
- `components/findings/detail-field.tsx`, `finding-detail-view.tsx` - shared field + card placement.
- `components/findings/test-api.ts` - handles the remediation and settings GETs the card makes.

## Decisions Made

- Accept visibility is driven only by `accept_allowed` from the API.
- Focus target is stable and always mounted.
- Explanation stays inert plain text.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing Critical] Shared provenance component**
- **Found during:** Task 1
- **Issue:** Both the current attempt and history entries need the same provenance grid; duplicating it would drift.
- **Fix:** Added `components/remediation/provenance.tsx` and used it in both.
- **Verification:** Covered through card and history rendering tests.

**2. [Rule 3 - Blocking] Existing finding tests hit unhandled fetch paths**
- **Found during:** Task 2
- **Issue:** The card fetches remediation + settings on the detail page; `fakeFindingsApi` threw for those paths.
- **Fix:** Added default handlers/options to `components/findings/test-api.ts`.
- **Verification:** `npx vitest run src/components/findings` passes unchanged in intent.

---

**Total deviations:** 2 auto-fixed (1 missing critical, 1 blocking)
**Impact on plan:** Both keep one source of truth and keep existing tests meaningful. No scope creep.

## Issues Encountered

- The initial card test assertions were refined for duplicated status text (badge + alert title) and for the accepted line being part of a longer text node. No production change was needed.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- The operator-facing slice is complete; 04-09/04-10 can document and exercise it.
- `bash platform/scripts/frontend-gates.sh`: exit 0, **196 passed**.

## Self-Check: PASSED
- FOUND: platform/frontend/src/components/remediation/remediation-card.tsx
- FOUND: platform/frontend/src/components/findings/detail-field.tsx
- FOUND commits: 138626d, 5746d2b, 855c5c9
