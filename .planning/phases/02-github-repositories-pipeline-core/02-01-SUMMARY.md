---
phase: 02-github-repositories-pipeline-core
plan: 01
subsystem: backend (providers, repositories, migrations)
tags: [github, repositories, alembic, httpx, security, canary]
status: complete
requires:
  - phase: 01-07
    provides: CredentialService, write-only secrets, canary test suite
provides:
  - SourceControlProvider protocol and GitHubClient (httpx sync)
  - Strict GitHub HTTPS clone URL validation (validate_github_clone_url)
  - Alembic migration 0002_repositories (repositories table + expanded AuditAction check)
  - Organization-scoped RepositoryService and protected /api/v1/repositories routes
  - Unit, integration, migration, API, route-security, and canary tests
affects: [02-02, phase-03]
metrics:
  completed: 2026-12-08
  tests: 536 passed (up from 483)
---

# Phase 2 Plan 01: Backend Repository Management Summary

Implemented backend GitHub integration and repository persistence in `platform/backend/`:

- **Providers (`aiscp/providers/`):** `SourceControlProvider` protocol (`base.py`), `GitHubClient` (`github/client.py`) using `httpx.Client` with explicit timeouts and non-leaking error mapping, and strict `validate_github_clone_url` / `parse_github_repo_full_name` (`github/validation.py`) accepting only canonical `https://github.com/owner/repo.git` URLs without credentials, ports, query/fragment, or path traversal.
- **Persistence (`aiscp/repositories/models.py`, `migrations/versions/0002_repositories.py`):** Added `repositories` table (UUIDv7 PK, `organization_id` FK, `provider`, `provider_repo_id`, `owner`, `name`, `full_name`, `clone_url`, `html_url`, `default_branch`, `is_private`, `connection_status`, `can_read`, `can_write`, `last_commit_*`, `last_scan_status='not_scanned'`, `last_scanned_*`, `last_synced_at`, `created_by`, `created_at`, `updated_at`) and expanded `ck_audit_events_action` with `github.token.validated`, `repository.added`, `repository.synced`, `repository.removed`.
- **Service & API (`aiscp/repositories/service.py`, `router.py`, `schemas.py`):** Added `POST /api/v1/repositories/github/validate`, `GET /api/v1/repositories/github/available`, `GET /api/v1/repositories`, `POST /api/v1/repositories`, `GET /api/v1/repositories/{repository_id}`, `POST /api/v1/repositories/{repository_id}/sync`, and `DELETE /api/v1/repositories/{repository_id}` under `protected_router`. Upstream GitHub auth failures never return HTTP 401 so browser sessions remain intact.

## Verification

- `powershell -File platform\scripts\backend-gates.ps1`: exit 0 (`ruff check`, `ruff format --check`, `mypy --strict`, `alembic upgrade head` + `alembic check`, `536 passed`).
