# Phase 2 (Slice 1): GitHub Repository Management - Context

**Gathered:** 2026-12-08
**Status:** Ready for execution
**Scope:** Repository Management only (`REPO-01`..`REPO-04`). Pipeline execution and security scanning (`PIPE-01`..`PIPE-04`, `SCAN-*`) are explicitly NOT implemented in this slice.

<domain>
## Slice Boundary

Delivers end-to-end GitHub repository management in `platform/`:

- **Backend:**
  - `SourceControlProvider` protocol + `GitHubClient` (`httpx.Client` sync) for token validation, accessible repository listing, single-repository access verification, and latest default-branch commit lookup.
  - Strict GitHub HTTPS clone URL validation (`validate_github_clone_url`): rejects arbitrary schemes, non-`github.com` hosts, embedded credentials/userinfo, fragments, queries, and path traversal.
  - `repositories` PostgreSQL table via Alembic migration `0002_repositories.py` (tenant-scoped via `organization_id`, keyed by immutable `provider_repo_id`, storing owner, name, full_name, clone_url, default_branch, provider, connection_status, permissions `can_read`/`can_write`, last commit metadata, last scan status, timestamps).
  - Expanded `AuditAction` enum + migration-updated `ck_audit_events_action` check constraint (`github.token.validated`, `repository.added`, `repository.synced`, `repository.removed`).
  - Protected `/api/v1/repositories` routes (`protected_router`: session + CSRF + Origin checks).
- **Frontend:**
  - `/repositories`: GitHub token validation status & button, accessible GitHub repository discovery with search & permission badges, import by discovery or validated `owner/repo` / GitHub HTTPS URL, connected repository list with search, default branch, last commit info, last scan status (`Not scanned`), disabled manual scan button (honest Phase 3 state), sync action, and remove confirmation dialog.
  - `/repositories/[id]`: Repository detail page showing all stored metadata, permissions, last commit details, last scan status, manual scan button (disabled), sync, and remove.
  - `/settings#github`: "Test connection" button for configured GitHub PAT.
  - Dashboard `/` and Sidebar: active Repositories navigation (remove `Soon` label), live Repositories summary card on dashboard.

Out of scope for this slice:
- Security scanning execution, clone/fetch workers, pipeline orchestration (`PIPE-*`, `SCAN-*`).
- Returning or logging the stored GitHub PAT anywhere.
</domain>

<decisions>
## Key Design Decisions

- **Upstream auth failures never return HTTP 401 to the browser:** `platform/frontend/src/lib/api/client.ts` treats any `401` on `/api/v1/*` as an expired session and redirects to `/login`. Therefore:
  - `POST /api/v1/repositories/github/validate` returns `200` with `{ valid: false, status: "invalid" | "not_configured" | "undecryptable" | "unreachable", ... }` when the GitHub PAT is missing, undecryptable, rejected by GitHub, or unreachable.
  - Repository discovery/import endpoints map missing/undecryptable/rejected GitHub PATs to `400 BadRequestError` (never `401`), forbidden repo access to `403 ForbiddenError`, missing repo to `404 NotFoundError`, duplicate import to `409 ConflictError`, and upstream network/5xx errors to `502 BadGatewayError`.
- **Canonical clone URLs only:** Only `https://github.com/<owner>/<repo>.git` (parsed and validated against `github.com`, no userinfo, no port, no query/fragment, no `..`) is accepted or stored. All repository imports verify access against GitHub API on the backend before persisting.
- **Sync-first provider client:** `GitHubClient` uses synchronous `httpx.Client` with explicit timeouts and injectable `httpx.BaseTransport` via FastAPI `Depends` (ADR 0004).
- **Honest manual scan button:** Rendered on repository list rows and the detail page as a disabled button (`Run scan`) with explanatory text noting scanning arrives in Phase 3 (`CLAUDE.md` §11: no fake functionality).
</decisions>
