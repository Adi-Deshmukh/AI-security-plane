---
quick_id: 261209-x2e
slug: auto-remediation-backlog
type: quick
status: complete
---

# Quick 261209-x2e summary: automatic fix → branch → PR, with no stranded findings

## Root cause (verified in the dev DB, 2026-12-09)

- 33 open findings had no remediation attempt. All were first seen before auto-queue
  shipped (2c7678a, 13:12 UTC). Auto-queue only took findings new or reopened in the scan,
  and the manual Propose button was gone (4e384b9), so a rescan never queued them.
- `llm:*` findings always report `originating_rule = not_applicable`. Auto-publish required
  every check to be PASSED, so their fixes stopped at `proposed`: no branch, no PR.
- Skips were silent. The PR body claimed operator review even when the platform accepted
  the fix itself.

## Changes

| Commit | Change |
|--------|--------|
| 1f73054 | `queue_auto_for_findings(..., repository_id=)` queues new/reopened findings first, then the repository's open findings with no attempt at all. Both groups are ordered by severity, under `remediation_auto_max_per_scan`. Logs `remediation.auto.skipped` (`AutoSkipReason`), `remediation.auto.skipped_scan` and `remediation.auto.summary`. The scan worker now always calls it. |
| c30e813 | `checks_allow_auto_publish` replaces `checks_all_passed`. It requires no FAILED check and PASSED `patch_guards` + `new_findings`; `originating_rule` may be N/A (operator decision). The audit policy is `required_static_checks_passed`. The PR body labels an N/A originating rule "NOT VERIFIED" and says "no operator review is recorded" when `decided_by` is null. |
| 56ba6e3 | The finding-page empty-state copy describes the backlog behaviour. |

Unchanged: merging remains an operator click with a head-SHA guard. A finding with an
earlier (failed or rejected) attempt is not re-queued from the backlog. Up to 5 attempts
per finding, as before.

## Verification

- Red → green: the new tests failed first (9 failed, 9 passed), then passed.
- Backend: ruff and ruff format clean, mypy --strict clean (219 files), full pytest **1568
  passed**. In one run the scanner latency-budget test flaked under load; it passed on its
  own (173/173) and in the full rerun.
- Frontend: remediation vitest 55/55, eslint and tsc clean. Prettier's warnings come from
  CRLF line endings that were already present before this change (17 files, before and
  after).
- **Not verified live:** the API and worker were not restarted from this session (the
  process stop was denied), so no real scan → proposal → GitHub PR run has happened yet.
  The existing `proposed` llm:CWE-89 fix is not re-processed automatically. Auto-accept runs
  only when a proposal is stored, so the operator accepts it once and the PR is created.
