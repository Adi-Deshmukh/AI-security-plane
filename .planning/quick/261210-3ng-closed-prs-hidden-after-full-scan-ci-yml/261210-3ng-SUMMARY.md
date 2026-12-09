---
quick_id: 261210-3ng
status: complete
date: 2026-12-10
commits: [4a96a9a, 9356fe0, 1c20e19, e0e22e2]
---

# Quick 261210-3ng summary

## Root cause (verified against the dev DB and GitHub, read-only)

- Commit `00da5d6 "test"` (20:59) reintroduced vulnerable code. The 21:03 full scan correctly
  **reopened** the finding that merged PR #2 had fixed. That finding's only attempt was `accepted`
  with merged PR #2, and `_queue_auto_one` skipped it as `CURRENT_ATTEMPT_REVIEWED`. So the
  finding page kept showing the merged PR #2 and no new fix was proposed.
- Not the cause, contrary to the first hypothesis: the 16 PR rows that are `open` in the DB are
  also open on GitHub. Nothing synced PR state in bulk, though, so a PR merged or closed directly
  on GitHub would also have kept showing as open. That path is now covered too.

## Changes

1. `PullRequestService.sync_open_for_repository` runs after every scan, before finalize: it uses
   at most 50 GitHub calls, isolates each PR in a savepoint, and logs provider errors without
   raising. A merge seen here does not resolve the finding; the scan is authoritative.
2. An `accepted` attempt whose PR is merged or closed no longer blocks a fresh auto attempt for a
   finding that is new or reopened in this scan. Backlog is unchanged: an open finding whose PR
   the operator closed is not re-proposed.
3. Commit label: `scans.commit_subject` (migration 0011, sanitized, 200 chars max, CHECK),
   `ScanOut.commit_subject`, and `FindingOut.origin`. The UI shows
   "Incremental · abc1234 · subject" on finding rows and above the finding detail title, and the
   subject under the SHA in scan history.
4. Workflow `.yml` review:
   - Defect: the workflow hard-codes `AISCP_URL`, and the quick-tunnel URL changes on every
     restart. Auto-install skipped installed repos, so they kept posting to a dead URL. Fixed by
     `CiInstallService.refresh_workflow`, which re-commits only when the content differs and does
     not rotate the token. The worker runs it at start and after full scans.
   - Defect: `--retry-all-errors` retried 401 and 422 responses, which can never succeed. It is
     now `--retry-connrefused`.
   - Defect: a missing secret produced an opaque 401. The workflow now fails early with a clear
     `::error::`.
   - Verified sound: no checkout and `permissions: {}`; default branch only. The backend diffs
     from `last_scanned_sha`, so a pending run that the concurrency group drops loses no commits.
     The zero-SHA case (new branch) runs a full scan, and a force push falls back to a full scan.

## Verification

- Backend: ruff and mypy --strict are clean. The affected suites passed (329), as did the new
  tests: bulk sync (merged, closed, still open, GitHub 502), requeue for merged/closed/open PRs,
  backlog after an operator close, commit subject read and sanitize, finding origin, and
  workflow refresh. See STATE.md for the full-suite result.
- Frontend: tsc and eslint are clean; vitest 211/211, including 3 new ScanOriginLabel tests.
- Dev DB is migrated to 0011.
- Not verified live: the worker and API were not restarted, and no live scan was run after the
  change.

## Not done (operator decision)

PRs #1, #3, #5, #7, #10–12, #14 and #15 are open on GitHub, but their findings are already
`fixed`. They are obsolete. Auto-closing them would be a new outward-facing behaviour, so it was
not added.
