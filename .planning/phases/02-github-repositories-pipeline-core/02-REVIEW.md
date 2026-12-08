---
phase: 02-github-repositories-pipeline-core
reviewed: 2026-12-08T00:00:00Z
depth: standard
files_reviewed: 27
files_reviewed_list:
  - platform/backend/migrations/versions/0002_repositories.py
  - platform/backend/src/aiscp/audit/models.py
  - platform/backend/src/aiscp/core/errors.py
  - platform/backend/src/aiscp/core/security_headers.py
  - platform/backend/src/aiscp/main.py
  - platform/backend/src/aiscp/models.py
  - platform/backend/src/aiscp/providers/__init__.py
  - platform/backend/src/aiscp/providers/base.py
  - platform/backend/src/aiscp/providers/github/__init__.py
  - platform/backend/src/aiscp/providers/github/client.py
  - platform/backend/src/aiscp/providers/github/validation.py
  - platform/backend/src/aiscp/repositories/__init__.py
  - platform/backend/src/aiscp/repositories/dependencies.py
  - platform/backend/src/aiscp/repositories/models.py
  - platform/backend/src/aiscp/repositories/repository.py
  - platform/backend/src/aiscp/repositories/router.py
  - platform/backend/src/aiscp/repositories/schemas.py
  - platform/backend/src/aiscp/repositories/service.py
  - platform/frontend/src/app/(app)/layout.tsx
  - platform/frontend/src/app/(app)/page.tsx
  - platform/frontend/src/app/(app)/repositories/[id]/page.tsx
  - platform/frontend/src/app/(app)/repositories/page.tsx
  - platform/frontend/src/components/repositories/discover-repositories-panel.tsx
  - platform/frontend/src/components/repositories/repositories-view.tsx
  - platform/frontend/src/components/repositories/repository-detail-view.tsx
  - platform/frontend/src/components/settings/credential-section.tsx
  - platform/frontend/src/lib/api/repositories.ts
findings:
  critical: 0
  warning: 10
  info: 6
  total: 16
status: issues_found
---

# Phase 2: Code Review Report

**Reviewed:** 2026-12-08T00:00:00Z
**Depth:** standard
**Files Reviewed:** 27
**Status:** issues_found

## Summary

Reviewed commit 43179c2 ("Phase-2 Implemented- github repo access"): the GitHub provider client, URL validation, repository persistence and service, the routes, migration 0002, and the Next.js repository pages and hooks. Generated files (`openapi.json`, `schema.d.ts`), markdown and lock files were skipped. Tests were consulted only for coverage.

Several things are done well:
- **PAT handling:** the token appears only in the `Authorization` header. No error path includes the URL, headers or `str(exc)` of an httpx error.
- **URL validation:** clone and html URLs are strictly validated (https only, `github.com` only, no userinfo, port, query or `..`), and the API base URL is a constant.
- **Tenant scoping:** every query in `RepositoryRepository` filters on `organization_id`.
- **401 mapping:** an upstream 401 never reaches the browser as 401.
- **Duplicate-add race:** a concurrent duplicate add falls through to the global `IntegrityError` → 409 handler.
- **Migration names:** migration 0002 uses `op.f(...)` names that match the model and the naming convention.

No BLOCKER was proven. The defects are in how the code reads GitHub's answers, so the stored state can be wrong:
- The `permissions` object is taken as the token's capability (it is the user's role).
- A rate limit is treated as "access denied" or "invalid token" and saved to the row.
- A temporary failure during sync deletes the stored last-commit data.
- The discovery UI calls GitHub on every keystroke. This makes rate-limit exhaustion, and so the misclassification above, easy to trigger.

The migration downgrade also cannot run on any database that has used Phase 2.

## Warnings

### WR-01: `can_read` / `can_write` reflect the user's repo role, not the PAT's actual capability

**Status:** fixed in 6c1801d (backend + migration 0003) and 57c94ad (UI) — quick task 261208-nos. `can_write` is NULL (unknown) unless a classic/OAuth token's `X-OAuth-Scopes` proves write access.

**File:** `platform/backend/src/aiscp/providers/github/client.py:131-142`
**Issue:** GitHub's `permissions` object on `/user/repos`, `/repositories/{id}` and `/repos/{o}/{r}` describes the **authenticated user's** role on the repository. It does not describe what the **token** may do. Example: a user with admin rights uses a fine-grained PAT limited to "Contents: read-only" (or with no repository permissions). The response still reports `push: true, admin: true`, so the code stores `can_write=True`. A classic PAT that has only `public_repo` scope is handled the same way. The UI shows a "write" badge, and `repositories.can_write` is the field that later phases are meant to check before Git operations ("Check repository permissions before performing Git operations", CLAUDE.md §5). That check would then be based on false data. The 02-CONTEXT and SUMMARY describe these columns as "permissions", which suggests they are accurate token capabilities.
**Fix:** Name and document the fields as `user_role_can_*`, or combine them with the token's capability:
- Classic PATs: require `repo` (or `public_repo` for public repositories) in `X-OAuth-Scopes`, which is already parsed in `validate_token`.
- Fine-grained PATs: the scopes header is empty and the capability cannot be read. Store `can_write=None` ("unknown") rather than `True`, and verify write access when a write is actually attempted.

At minimum, do not set `can_write=True` for `token_type == "fine_grained"` from role data alone.

### WR-02: Rate limiting is misreported as access denial / invalid token and persisted

**Status:** fixed in 3775c52 — quick task 261208-nos. `ProviderRateLimitedError` -> 429 problem (`code=github_rate_limited`, `Retry-After` when known); nothing is persisted.

**File:** `platform/backend/src/aiscp/providers/github/client.py:214-225, 243-249`; `platform/backend/src/aiscp/repositories/service.py:385-390`
**Issue:**
- A primary rate limit (403 with `x-ratelimit-remaining: 0`) raises `ProviderPermissionError`.
- `validate_token` returns `status="invalid"` for it, so the UI says the token is invalid.
- In `sync_repository`, the same exception sets `connection_status=access_denied`, `can_read=False`, `can_write=False`, commits the row and writes a `repository.synced` audit event. A temporary throttle is saved as revoked access, with no automatic recovery.
- Secondary rate limits (403 with `retry-after` but a non-zero remaining count, or 429) are not detected at all. They become "GitHub denied access" or a 502 "unexpected status (429)".
**Fix:** Add a separate `ProviderRateLimitedError`. Raise it for 429, and for 403 when `x-ratelimit-remaining == "0"` or a `retry-after` header is present. Map it to HTTP 503 (or 429) with a retry hint. In `sync_repository`, re-raise it **without** changing the stored row, and in `validate_token` return a new `status="rate_limited"`:
```python
if response.status_code == 429 or (
    response.status_code == 403
    and (response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers)
):
    raise ProviderRateLimitedError("GitHub API rate limit exceeded. Try again later.")
```

### WR-03: Sync deletes stored last-commit data on temporary upstream errors

**Status:** fixed in 3775c52 — quick task 261208-nos. A failed commit lookup never overwrites `last_commit_*`; denied contents -> `access_denied`, throttled/unreachable -> 429/502 with the row untouched.

**File:** `platform/backend/src/aiscp/repositories/service.py:271-279, 407, 422-425`; `platform/backend/src/aiscp/providers/github/client.py:372-374`
**Issue:** `_fetch_latest_commit` catches `ProviderNotFoundError` and `ProviderPermissionError` (which includes the rate limit, see WR-02) and returns `None`. `sync_repository` then writes `last_commit_sha/message/author/at = None` without any condition. One throttled or temporarily failing `/commits` call removes the commit snapshot that later scanning (`last_scanned_sha` versus `last_commit_sha`) will depend on. The response still says the sync succeeded and the status is `connected`.
**Fix:** Return `None` only for the documented empty-repository cases (409, or 404 on an empty default branch). Let permission and rate-limit errors propagate. In `sync_repository`, keep the previous commit fields when the commit lookup fails:
```python
except (ProviderNotFoundError,):
    return None          # empty/unborn branch only
# ProviderPermissionError / rate limit -> raise, do not overwrite stored commit
```

### WR-04: Discovery search calls GitHub on every keystroke (up to 5 API pages each), and cache invalidation re-triggers it

**File:** `platform/frontend/src/components/repositories/discover-repositories-panel.tsx:28,33,160`; `platform/frontend/src/lib/api/repositories.ts:54-66, 83-84, 100, 118-119`
**Issue:**
- `search` is bound straight to `useAvailableGitHubRepositories(tokenConfigured, search)`, and the query key includes the trimmed text. Every keystroke creates a new query and a `GET /github/available?q=...`. On the backend, each of these requests fetches **all** pages again (up to 5 GitHub calls) and then filters on the server (`client.py:324-330`). Typing a 10-character filter can use about 50 GitHub API calls and show a skeleton on each key.
- `REPOSITORIES_KEY = ["repositories"]` is a prefix of `GITHUB_AVAILABLE_KEY`. Every add, sync and remove calls `invalidateQueries({queryKey: REPOSITORIES_KEY})`, which also refetches every cached `github-available` query (one per search string typed).
- Window-focus refetch (TanStack's default) also re-lists.

Together with WR-02, this makes it realistic to exhaust the PAT's rate limit and then save repositories as `access_denied`.
**Fix:**
- Fetch the GitHub list once (no `q` in the key) and filter on the client with `useMemo`. Alternatively, debounce the input and set `staleTime` (for example 60 s) and `refetchOnWindowFocus: false`.
- Give the connected-repo list its own key root (for example `["repositories","list", q]`) and invalidate that key, not the shared prefix.

### WR-05: Discovery silently truncates at 500 repositories and filters after truncation

**File:** `platform/backend/src/aiscp/providers/github/client.py:288-331`; `platform/backend/src/aiscp/repositories/service.py:212`
**Issue:** `max_pages=5` × `per_page=100` caps the list at 500 repositories. Nothing tells the caller the list was cut short. The `q` filter is applied **after** truncation, so a search can never find a repository outside the 500 most recently updated ones. `total=len(items)` presents the truncated count as the full count. Users in large organizations will see "no matching repositories" for repositories they can access (manual import still works).
**Fix:** Follow the `Link: rel="next"` header and track whether the page cap was reached. Return a `truncated: bool` in `GitHubRepositoryListOut` and show it in the UI. For searches, use `GET /search/repositories?q=<term>+user:...` or tell the user to use manual import.

### WR-06: Redirects and single malformed items break repository lookups and the entire listing

**File:** `platform/backend/src/aiscp/providers/github/client.py:178, 209-225, 318-320, 347-359`; `platform/backend/src/aiscp/providers/github/validation.py:21`
**Issue:**
- `follow_redirects=False` is correct, but `_raise_for_status` lets 3xx through. GitHub answers `GET /repos/{old_owner}/{old_name}` for a renamed or transferred repository with `301` and a JSON body `{message,url,documentation_url}`. That body is passed to `_parse_repository`, which fails with "GitHub returned an unexpected repository payload" (502). Importing a renamed repository by name or URL therefore shows an unclear upstream error.
- In `list_repositories`, a single item that fails `_parse_repository` (for example a name containing `..`, which `_check_segment` rejects but GitHub allows, such as `a..b`) raises `ProviderUnavailableError`. The **whole** discovery list then fails with 502.
**Fix:** Treat 3xx explicitly. Map it to `ProviderNotFoundError("Repository was moved or renamed; use its new name.")`, or resolve the move by reading the `id` from the redirect target and calling `/repositories/{id}`. In the listing loop, catch `ProviderUnavailableError` per item, log `provider_repo_id`, and skip that item instead of failing the request. Also consider relaxing the `".." in segment` rule to match only exact `.`/`..`, because the canonical URL is built from validated segments.

### WR-07: Sync holds a row lock (`SELECT ... FOR UPDATE`) across two outbound HTTP calls

**File:** `platform/backend/src/aiscp/repositories/service.py:358, 378, 407`
**Issue:** `sync_repository` locks the repository row first and then makes up to two GitHub requests. Each request can wait up to 5 s to connect and 10 s to read. Concurrent sync or delete requests on the same repository (double-clicks, list and detail pages, and later pipeline workers) block for the whole time while holding a database connection from the pool. Locking across network I/O also invites lock-timeout and deadlock problems once workers exist.
**Fix:** Read the row without a lock, make the GitHub calls, then re-select `FOR UPDATE` (or use an optimistic `updated_at` check) and apply the changes in a short transaction.

### WR-08: Migration 0002 downgrade fails on any database that has used Phase 2

**File:** `platform/backend/migrations/versions/0002_repositories.py:140-146`
**Issue:** `downgrade()` restores the narrower Phase 1 `ck_audit_events_action` CHECK. Once a `github.token.validated` or `repository.*` audit row exists, `ADD CONSTRAINT ... CHECK` fails. The rows cannot be removed, because 0001 installs an append-only trigger that rejects DELETE and TRUNCATE. The round-trip test (`tests/integration/test_migrations.py:52-61`) runs only on an empty database, so it does not catch this.
**Fix:** Either (a) add the restored constraint with `NOT VALID` in downgrade (`op.execute("ALTER TABLE audit_events ADD CONSTRAINT ck_audit_events_action CHECK (...) NOT VALID")`), or (b) document that the downgrade is irreversible and raise a clear error when Phase 2 audit rows exist. Add a test that inserts a Phase 2 audit event before downgrading.

### WR-09: A non-ASCII stored PAT causes an unhandled 500 on every GitHub endpoint and leaks a character of the secret into logs

**Status:** fixed in 3775c52 — quick task 261208-nos. Header-unsafe tokens are rejected before any request (fixed message, no exception chain) and on save (422).

**File:** `platform/backend/src/aiscp/providers/github/client.py:182-206`
**Issue:** The Phase 1 credential schema (`settings/schemas.py:57-61`) only strips whitespace and checks the length of the PAT. Phase 2 is the first code that uses the stored value. httpx encodes header values as ASCII, so a PAT containing a non-ASCII character (for example a smart quote added by paste) raises `UnicodeEncodeError` when the request is built. `_request` catches only `httpx.HTTPError`, so validate, discover, add and sync all become generic 500s. `_handle_unhandled` logs `exc_info`, and the exception message contains the offending character of the secret and its position (`can't encode character '’' in position 17`). The redaction processor does not catch this.
**Fix:**
- In `_headers`, reject the token before building the request: `if not raw.isascii() or not raw.isprintable(): raise ProviderAuthError("The configured GitHub token contains invalid characters. Re-enter it in Settings.")`.
- Also validate the charset in the `github_pat` write path, so a bad token is rejected when it is saved.

### WR-10: Sync reports success even when it recorded a failure state

**Status:** fixed in 3775c52 (backend `token_invalid`) and 1614a54 (UI toasts) — quick task 261208-nos.

**File:** `platform/backend/src/aiscp/repositories/service.py:362-396`; `platform/frontend/src/components/repositories/repositories-view.tsx:150-151`; `platform/frontend/src/components/repositories/repository-detail-view.tsx:70-71`
**Issue:** When the token is missing, undecryptable or rejected (401), or the repository is denied or not found, `sync_repository` returns 200 with the downgraded `connection_status`. The frontend always shows `toast.success("Synced <repo>.")`. A user whose token has expired sees a success toast. The only sign of the problem is an `error` badge, and nothing says the token was rejected (`ProviderAuthError` is collapsed into the generic `ERROR`). This goes against the project rule not to report success when the operation did not succeed.
**Fix:** In the hooks or components, check `updated.connection_status` and show a warning toast when it is not `connected`. On the backend, keep the reason, for example `connection_status="token_invalid"` (add it to the CHECK and the enums) instead of the generic `error` for upstream 401.

## Info

### IN-01: `owner` and `name` from GitHub payloads are not validated before being interpolated into API paths

**File:** `platform/backend/src/aiscp/providers/github/client.py:100-121, 349, 368`
**Issue:** Only `clone_url` and `html_url` are validated. `owner`, `name` and `full_name` come straight from the JSON and are later used in `f"/repos/{owner}/{name}/commits"` (and stored or displayed). GitHub over TLS is a mostly trusted source, but this is defence-in-depth that the module otherwise provides.
**Fix:** Use the `(owner, repo)` returned by `extract_owner_repo_from_clone_url(raw_clone_url)` as the stored and used identifiers, or check that they match the payload fields case-insensitively.

### IN-02: `_classify_token`'s `del raw` does not scrub the secret

**File:** `platform/backend/src/aiscp/providers/github/client.py:41-53`
**Issue:** `del raw` only removes a name binding. The string stays in memory and inside the `SecretStr`. The `try/finally` suggests a protection that does not exist.
**Fix:** Remove the `try/finally`/`del`, or add a comment saying it is not a memory-scrubbing guarantee.

### IN-03: Redundant condition in `_raise_for_status`

**File:** `platform/backend/src/aiscp/providers/github/client.py:222`
**Issue:** `response.status_code >= 500 or response.status_code >= 400` is the same as `>= 400`. It also leaves 1xx and 3xx unhandled (see WR-06).
**Fix:** `if not response.is_success: raise ProviderUnavailableError(...)` after the explicit cases.

### IN-04: The connected-repository list is unbounded

**File:** `platform/backend/src/aiscp/repositories/repository.py:19-34`; `platform/backend/src/aiscp/repositories/router.py:63-72`
**Issue:** No limit or offset. This is acceptable for a single-user MVP, but the response contract (`total = len(items)`) will have to change when pagination is added.
**Fix:** Add `limit`/`offset` (or a cursor) now while the API has no other consumers.

### IN-05: Saving, replacing or removing the GitHub PAT does not invalidate repository or discovery caches

**File:** `platform/frontend/src/lib/api/settings.ts:52-65` (consumed by `credential-section.tsx`); `platform/frontend/src/lib/api/repositories.ts:54-66`
**Issue:** After the token is replaced, cached `github-available` results from the **previous** token are shown until a refetch.
**Fix:** In the credential mutations' `onSettled`, also invalidate `GITHUB_AVAILABLE_KEY`.

### IN-06: The repository search also matches `default_branch`, which gives surprising results

**File:** `platform/backend/src/aiscp/providers/github/client.py:329`; `platform/backend/src/aiscp/repositories/repository.py:30`
**Issue:** Searching for "main" or "master" matches almost every repository.
**Fix:** Search on name, owner and full name only, unless branch search is an intended feature.

---

_Reviewed: 2026-12-08T00:00:00Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
