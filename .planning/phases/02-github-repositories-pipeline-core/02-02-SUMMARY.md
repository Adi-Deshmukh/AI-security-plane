---
phase: 02-github-repositories-pipeline-core
plan: 02
subsystem: frontend (repositories, settings, dashboard)
tags: [nextjs, react, tanstack-query, repositories, security]
status: complete
requires:
  - phase: 02-01
    provides: /api/v1/repositories backend API and OpenAPI schema
provides:
  - Regenerated openapi.json and schema.d.ts
  - TanStack Query hooks and manual input validation in src/lib/api/repositories.ts
  - /repositories management page (token validation, discovery, search, import, sync, remove, disabled manual scan)
  - /repositories/[id] detail page
  - Settings GitHub Test connection action, Dashboard RepositoriesCard, updated sidebar nav
affects: [phase-02-pipelines, phase-03]
metrics:
  completed: 2026-12-08
  tests: 90 passed (16 test files)
---

# Phase 2 Plan 02: Frontend Repository Management Summary

Implemented the Repository Management UI in `platform/frontend/`:

- **API Client (`src/lib/api/repositories.ts`):** Regenerated OpenAPI types via `npm run gen:api` and added typed query/mutation hooks plus client-side `parseManualRepositoryInput` rejecting arbitrary schemes/hosts/userinfo.
- **Repositories Page (`/repositories`):** `GitHubConnectionCard` (backend PAT validation showing login, token type, expiry, scopes, or clear error state), `DiscoverRepositoriesPanel` (search accessible GitHub repos, read/write permission badges, one-click Add, manual `owner/repo` or `https://github.com/owner/repo.git` import), and `RepositoriesView` (search connected repos, default branch, last commit info, `Not scanned` badge, disabled `Run scan` button, sync, detail link, and `AlertDialog` removal confirmation).
- **Detail Page (`/repositories/[id]`):** `RepositoryDetailView` displaying all stored metadata, permissions, last commit details, last scan status (`Not scanned`), disabled `Run scan` button, sync, and remove.
- **Shell & Settings Integration:** Added `Test connection` to Settings GitHub card (`CredentialSection`), replaced Dashboard `RepositoriesEmpty` with live `RepositoriesCard`, and removed `Soon` from Repositories in `AppSidebar`.

## Verification

- `powershell -File platform\scripts\frontend-gates.ps1`: exit 0 (`eslint .`, `tsc --noEmit`, `vitest run` — 16 files / 90 tests passed, 0 `font-medium` hits).
