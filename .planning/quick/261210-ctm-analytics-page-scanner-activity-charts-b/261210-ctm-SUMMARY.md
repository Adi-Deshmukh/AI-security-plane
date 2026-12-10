---
phase: quick-261210-ctm
plan: 01
status: complete
subsystem: analytics
tags: [analytics, dashboard, charts, api]
requires: [scans, findings, remediation, remediation_pull_requests]
provides: [GET /api/v1/analytics/overview, /analytics page]
key-files:
  created:
    - platform/backend/src/aiscp/analytics/{__init__,schemas,service,breakdown,router}.py
    - platform/backend/tests/integration/test_analytics_service.py
    - platform/backend/tests/api/test_analytics_api.py
    - platform/frontend/src/components/analytics/* (charts, view, tests)
    - platform/frontend/src/lib/api/analytics.ts
    - platform/frontend/src/app/(app)/analytics/page.tsx
    - docs/API_CONTRACTS.md
  modified:
    - platform/backend/src/aiscp/main.py
    - platform/frontend/src/lib/api/openapi.json
    - platform/frontend/src/lib/api/schema.d.ts
    - platform/frontend/src/components/app-sidebar.tsx
    - platform/frontend/src/components/app-sidebar.test.tsx
decisions:
  - "days is a plain int query param checked against {30,90,180} in the router, raising the app's standard RequestValidationError 422; FastAPI did not coerce '30' to Literal[30] (the 200 test returned 422)"
  - "completed_with_errors reuses the backend constant aiscp.ai.types.AI_DEGRADED_STATUSES; NULL ai_status is coalesced so it never drops out of both outcome buckets"
  - "Hand-written SVG charts, no charting dependency"
completed: 2026-12-10
---

# Quick 261210-ctm: Analytics page (scanner activity charts) Summary

One org-scoped, read-only `GET /api/v1/analytics/overview?days=30|90|180` aggregate (UTC daily buckets, previous-period totals with a null-not-zero median, outcomes, current hotspots, AI stage sums, static-check verdict roll-ups) feeding a new `/analytics` page of hand-written SVG charts, each with a hidden data table, text-labelled legend and hover tooltip.

## Commits

| Task | Commit | Message |
|------|--------|---------|
| 1 | 25fa4e0 | feat(261210-ctm): analytics overview aggregate endpoint (includes PLAN.md) |
| 2 | 8f5e6e5 | feat(261210-ctm): hand-written SVG analytics charts |
| 3 | dae775f | feat(261210-ctm): analytics page, nav entry and API contract doc |

## Verification (actual results)

Backend, from `platform/` via the repo gate script `powershell -File scripts/backend-gates.ps1` (dot-sources `dev-env.ps1` for `AISCP_TEST_DATABASE_URL`; run after Task 1 and again after Task 3, both exit 0):
- `uv run ruff check .`: All checks passed
- `uv run ruff format --check .`: 250 files already formatted
- `uv run mypy src tests`: no issues found in 238 source files
- `alembic upgrade head` + `alembic check` on aiscp_test: no new upgrade operations
- `uv run pytest`: **1684 passed**, 0 failed
- Targeted: `pytest tests/integration/test_analytics_service.py tests/api/test_analytics_api.py tests/api/test_route_security.py`: 26 passed

Frontend, from `platform/frontend`:
- `npx vitest run --maxWorkers=4`: **39 files, 243 tests passed**
- `npx tsc --noEmit`: exit 0
- `npx eslint src`: exit 0
- `npm run gen:api` (with dev-env): diff only adds analytics paths/schemas (+442 openapi.json, +210 schema.d.ts, 0 deletions)
- Every file in `src/components/analytics` is under 250 lines (largest 226). No package.json change.

## Deviations from Plan

1. **[Rule 3] Literal[30, 90, 180] not coerced by FastAPI** — switched to `days: int = 90` plus an explicit membership check raising `RequestValidationError` (same 422 problem+json shape). This is the fallback the plan pre-authorised.
2. **[Rule 1] NULL ai_status in outcomes** — `ai_status IN (...)` is NULL for null status, which would have dropped such completed scans from both `completed` and `completed_with_errors`; coalesced to `''`.
3. **[Rule 2, dataviz rule] Marker size** — plan said `r=3` (6px); the binding dataviz rule requires markers >= 8px, so dots use `r=4` with a 2x hit target.
4. **Extra file `components/analytics/section.tsx`** — the plan allowed extracting a local `Section`; it is shared by the view and summary blocks, so it lives in its own file (also holds the `NoScans` empty state). Not in `files_modified`.
5. **`formatDuration` lives in `scales.ts`** (DotPlot needs it) and is re-exported from `format.ts`.
6. **Range state** — the view keeps `days` in local state initialised from `?days=` and calls `router.replace("/analytics?days=N")` on change, so the refetch does not depend on the mocked router re-rendering. A later back/forward URL change without remount would not resync the selection.
7. **Test fixture correction** — the first remediation test seed used invented check names; `parse_checks` only accepts `patch_guards` / `originating_rule` / `new_findings`, so the test helper was fixed (not the code).
8. **TDD note** — Task 1 tests were run RED (collection error) before implementation. Task 2/3 tests were written before the components but not executed in a separate RED run.
9. **Formatting** — new frontend files were formatted with a Prettier available on the machine (not a repo dependency); the one pre-existing file it touched (app-sidebar.test.tsx) was restored and edited by hand to avoid churn.

## Known Stubs

None. All figures come from the endpoint; empty periods show an explicit empty state, errors show only QueryError.

## Unverified

- Visual rendering, layout and dark-mode contrast were **not** checked in a browser. The ramp text contrast was reasoned from token values only (`.dark` inverts chart-1..5; step 2 (#8a8985, identical in both themes) uses `dark:text-background`).
- SSE/e2e not involved; `scripts/e2e.sh` not run per instructions.

## Threat Flags

None beyond the plan's register (T-ctm-01..06 mitigations implemented: org filter in every query + cross-org test, protected_router + 401 test + route-security walk, days whitelist/caps, labels rendered only as React text).

## Self-Check: PASSED
- Files exist: service.py, router.py, analytics.ts, page.tsx, API_CONTRACTS.md.
- Commits 25fa4e0, 8f5e6e5, dae775f present on feat/analytics.
