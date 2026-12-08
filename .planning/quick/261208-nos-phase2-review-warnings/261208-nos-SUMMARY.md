---
quick_id: 261208-nos
slug: phase2-review-warnings
status: complete
findings_fixed: [WR-01, WR-02, WR-03, WR-09, WR-10]
findings_open: [WR-04, WR-05, WR-06, WR-07, WR-08, IN-01, IN-02, IN-03, IN-04, IN-05, IN-06]
migration_added: "0003 (0003_repository_token_capability.py) — Phase 3 03-01 must use 0004"
commits: [23e2a02, 6c1801d, 4dc04ab, 57c94ad, ddb128b, 3775c52, e6e1113, 1614a54]
completed: 2026-12-08
---

# Quick task 261208-nos: Phase 2 review warnings (WR-01, WR-02, WR-03, WR-09, WR-10)

Repository state now reflects only what GitHub actually confirmed:
- `can_write` is the token's capability. It is NULL (unknown) when the token cannot prove it.
- Rate limits are reported as rate limits and never saved as lost access.
- A failed commit lookup never erases the stored commit.
- A PAT that is not safe to send as a header is rejected without a 500 and without leaking any part of it.
- The UI shows a success toast only when the sync result is `connected`.

## Commits (test-first per task)

| Task | RED | GREEN |
|------|-----|-------|
| 1 WR-01 backend (+ migration 0003) | 23e2a02 | 6c1801d |
| 1 WR-01 UI badges | 4dc04ab | 57c94ad |
| 2 WR-02 / WR-03 / WR-09 (+ WR-10 `token_invalid`) | ddb128b | 3775c52 |
| 3 WR-10 UI toasts | e6e1113 | 1614a54 |

## What changed

**WR-01.** `GitHubClient` now combines the user's role (`permissions.push/maintain/admin`) with the token's own capability:
- Classic and OAuth tokens: `X-OAuth-Scopes` must contain `repo`, or `public_repo` when the repository is public. Otherwise `can_write` is `false`.
- Fine-grained PATs, GitHub App tokens, and responses without the header: `can_write` is `None`. We never probe by writing.
- If the user's role cannot push, `can_write` is `false`.
- `can_read` is still true when the token can see the repository.

The API schemas return `can_write: bool | null`. The UI shows "Write: unknown" with the hint "Write access: unknown — verified when a PR is opened (Phase 5)." The detail page also explains the unknown state in a sentence.

**Migration 0003** (`platform/backend/migrations/versions/0003_repository_token_capability.py`):
- Makes `repositories.can_write` nullable and drops its server default.
- Resets existing role-derived `true` values to NULL. They are recomputed from the token on the next sync.
- Adds `token_invalid` to `ck_repositories_connection_status`.
- Downgrade maps NULL to `false` (never `true`) and `token_invalid` to `error`.
- A test runs it against real data: 0002 rows, then upgrade, then `token_invalid`, then downgrade.
- **Phase 3 03-01 must take revision 0004** (recorded in STATE.md Decisions).

**WR-02.** New `ProviderRateLimitedError(retry_after=)`. It is not a `ProviderPermissionError`.
- It is raised for 429, for 403 with `x-ratelimit-remaining: 0`, for 403 with `retry-after`, and for 403 whose message mentions a rate limit (secondary limits).
- `retry_after` comes from `Retry-After`, or from `x-ratelimit-reset` when the primary limit is exhausted.
- validate, discover, add and sync turn it into a 429 problem with `code: github_rate_limited` and `Retry-After` when known.
- Nothing is persisted and no `repository.synced` audit is written.

**WR-03.**
- `get_latest_commit` returns `None` only for 404/409 (empty repository or unborn branch). Every other failure raises.
- Sync never overwrites `last_commit_*` unless the lookup succeeded.
- If commits are denied while the repository is visible, the status becomes `access_denied` with `can_read=false`, and the stored commit is kept.
- Throttled or unreachable lookups return 429 or 502 and leave the row untouched.
- An import whose commit lookup is denied is rejected with 403 and no row is created.

**WR-09.**
- `GitHubClient._headers` accepts only visible ASCII (`!`..`~`). Any other character raises `ProviderTokenFormatError` (a `ProviderAuthError`) before any request is built. The message is fixed and there is no exception chain.
- validate returns `status=invalid`. discover and add return 400 `github_token_invalid`. sync records `token_invalid`.
- A defensive `UnicodeError` catch around the request maps to 502 without logging the exception.
- On save, `_strip_secret` now rejects such values with 422 "must contain only printable ASCII characters without spaces". This applies to every saved secret, including the AI API key, because all of them are sent as header values.
- An API canary test stores a smart-quote PAT directly, bypassing save validation. It asserts there is no 500, no outbound request, and no token fragment, character or "position" text in logs or responses.

**WR-10.**
- An upstream 401 during sync is now recorded as `token_invalid` ("Token rejected" badge) instead of the generic `error`.
- GitHub returns the same 401 for invalid and expired PATs, so the two cannot be told apart. The copy says "invalid or expired".
- `syncOutcome()` in `src/lib/api/repositories.ts` shows `toast.success` only for `connected`. Every other status gets `toast.error`, naming the recorded status in plain words: token missing, token rejected, access denied, not found, token unusable. A 429 keeps the rate-limit detail.
- Both the list and the detail view use it.

## Verification (actual results)

- `platform/scripts/backend-gates.ps1`: exit 0. ruff and format clean, mypy --strict clean, alembic upgrade+check clean, **621 passed** (was 586).
- `bash platform/scripts/frontend-gates.sh`: exit 0. **109 passed** in 18 files (was 96).
- `bash platform/scripts/e2e.sh`: exit 0. smoke-proxy 11/11 steps, Playwright **2 passed**. Ports 3000 and 8000 were free afterwards.
- `npm run gen:api` regenerated `schema.d.ts`/`openapi.json` for the nullable `can_write` and `token_invalid`. Task 2 needed no further schema change.

## Deviations

- **Schema change was needed.** The plan preferred none, but `can_write` was `NOT NULL DEFAULT false` and the status CHECK did not allow `token_invalid`, so no nullable reinterpretation was possible. One migration (0003) carries both changes. It went in with Task 1 so the test database never sees a revision edited after it was applied.
- **Expired vs invalid tokens are not distinguished.** GitHub's 401 body does not reliably separate them, so there is one `token_invalid` status ("invalid or expired").
- **Rate limit on validate is a 429 problem**, not a new `status="rate_limited"` value. This follows the plan ("Map to HTTP 429 problem ... for validate/discover").
- **Save-time charset validation applies to all secrets** (GitHub PAT and AI API key), not only `github_pat`. The credential body schema does not depend on the kind, and both are header values.

## Still open (not in scope)

WR-04 (discovery calls GitHub on every keystroke), WR-05 (500-repo truncation), WR-06 (3xx and single malformed items), WR-07 (row lock held across HTTP calls), WR-08 (0002 downgrade with Phase 2 audit rows), and IN-01..IN-06 are unchanged in 02-REVIEW.md.

WR-04 is the main remaining way to exhaust the rate limit. The impact is now limited to a 429 response; no stored state is corrupted.

## Notes

- While this task ran, files under `.planning/phases/03-scanning-findings-dashboard/` (03-01, 03-05, 03-07, 03-08, 03-09 PLAN.md) were modified in the working tree by something else. This task did not touch or commit them.
- Known stubs: none added.
