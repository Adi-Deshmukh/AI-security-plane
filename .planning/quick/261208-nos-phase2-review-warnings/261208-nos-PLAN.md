---
quick_id: 261208-nos
slug: phase2-review-warnings
type: tdd
source: .planning/phases/02-github-repositories-pipeline-core/02-REVIEW.md
findings: [WR-01, WR-02, WR-03, WR-09, WR-10]
depends_on: [261208-n6d]
must_haves:
  - can_write is never reported true unless the token itself can write; unknown token capability is shown as unknown, not as write access
  - GitHub rate limiting (primary 403 with x-ratelimit-remaining=0, secondary limits, 429) is reported as rate-limited and never changes stored repository permissions/connection status
  - A failed commit lookup during sync never overwrites stored last_commit_* with nulls and does not report the repository as healthy
  - A non-ASCII stored PAT produces a clear non-leaking error (no 500, no secret characters in logs)
  - The UI never shows a success toast for a sync that recorded a failure state
---

# Quick task: fix Phase 2 review warnings that Phase 3 depends on

Fix the findings listed above as described in 02-REVIEW.md. Tests first (failing commit, then fix commit) per task. Remaining Phase 2 warnings (WR-04..08) and info items stay open; note them in the SUMMARY.

## Task 1 — WR-01: token capability vs user role

- GitHub's repository `permissions` object describes the user's role, not the token's capability. Determine token write capability honestly:
  - classic PAT: use the `X-OAuth-Scopes` header (`repo` / `public_repo` for public repos) together with the role;
  - fine-grained PAT / unknown: GitHub does not expose per-repo token permissions without a write probe — do NOT probe by writing. Store write capability as unknown (e.g. `can_write` nullable or a `write_capability` enum: `yes|no|unknown`) and say so in the UI ("Write access: unknown — verified when a PR is opened (Phase 5)").
  - `can_read` remains true when the repository is visible to the token.
- This may need a migration (0003 is reserved for Phase 3 scanning — if a schema change is needed, coordinate: use the next free revision number and note it in STATE.md so Phase 3 plans renumber; prefer no schema change if a nullable reinterpretation is possible without one).
- Update schemas, frontend badges and tests accordingly.

## Task 2 — WR-02 + WR-03 + WR-09: honest error classification in the GitHub client and sync

- Add a distinct `ProviderRateLimitedError` (403 with `x-ratelimit-remaining: 0`, 403/429 with `retry-after`, secondary-rate-limit messages). Map to HTTP 429 problem (with `Retry-After` when known, not 401) for validate/discover; during sync it must leave stored permissions/connection status unchanged and record nothing as `access_denied`.
- Sync: a failed commit lookup (permission, rate limit, not found, network) keeps existing `last_commit_*` values and sets a non-healthy status or a `last_sync_error` — never `connected` with nulled commit data.
- WR-09: validate the PAT is ASCII/visible characters before use (and ideally when it is saved — if the save path changes, add a 422 with a non-leaking message); catch encoding errors so no endpoint returns 500 and no log contains token characters or positions. Add a canary-style test.
- Expired token: distinguish `token_expired`/`unauthorized` from the generic `error` where GitHub's response allows it (WR-10 second half).

## Task 3 — WR-10: UI tells the truth about sync results

- The sync mutation shows a success toast only when the resulting status is healthy; otherwise an error/warning toast naming the recorded status in plain words (rate limited, token missing, access denied, not found, token expired, error).
- Component tests for each outcome; regenerate API types (`npm run gen:api`) if schemas changed.

## Verification

- `platform/scripts/backend-gates.ps1`, `bash platform/scripts/frontend-gates.sh`, `bash platform/scripts/e2e.sh` all exit 0; report counts.
- Mark fixed findings in 02-REVIEW.md with `**Status:** fixed in <commit>`; add a STATE.md "Quick Tasks Completed" row.
