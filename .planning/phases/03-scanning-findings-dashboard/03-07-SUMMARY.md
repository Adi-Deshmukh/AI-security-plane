# Phase 03 Plan 07: Protected Scans & Findings API, Reports & Frontend OpenAPI Types Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`platform\scripts\backend-gates.ps1`: ruff, mypy strict, 1,116 passed; `platform\scripts\frontend-gates.ps1`: eslint, tsc, 109 passed; `package.json` and `package-lock.json` unchanged)

## What Was Built

1. **Scans & Report API (`platform/backend/src/aiscp/scans/{schemas,report,router}.py`)**
   - `POST /api/v1/repositories/{repository_id}/scans`: Strict SHA validation (`^[0-9a-f]{40}$`), `before_sha` allowed only for `incremental` mode, returns `201` with `created=true` on a new scan or `200` with `created=false` when deduplicated against an existing active scan (D-03); returns `404` across organizations and `409` when `can_read=False`.
   - `GET /api/v1/repositories/{repository_id}/scans`: Keyset-paginated (`limit`, `next_before`) newest-first scan history.
   - `GET /api/v1/scans/{scan_id}`: Exposes status, SHAs, fixed failure reason, bounded persisted `file_errors` (`<= 50`), org-scoped `cancelled_by_email`, and `counts` (`null` unless `status == "completed"`). Omits worker lease/heartbeat internals.
   - `POST /api/v1/scans/{scan_id}/cancel`: CSRF-protected, tenant-scoped atomic cancellation returning `200` for immediate pending cancellations (idempotent `200` on repeat), `202` for running scan cancel requests (idempotent `202` on repeat), `409 problem+json` for terminal completed/failed scans, and `404` across organizations.
   - `GET /api/v1/scans/{scan_id}/report?format=json|markdown`: PostgreSQL-only JSON/Markdown report (`findings_complete: true` strictly for a repository's latest completed scan; `findings_complete: false` with honest `findings_note` for older, failed, or cancelled scans; dynamic backtick fence escaping and HTML/pipe escaping in Markdown).

2. **Findings API & Human-Only Ignore Lifecycle (`platform/backend/src/aiscp/findings/{schemas,service,router}.py`)**
   - `GET /api/v1/findings`, `/findings/summary`, `/findings/{finding_id}`: Filterable by `repository_id`, repeatable `severity`/`status`, `rule_id`, `scanner`, and `new_in_scan`, ordered by severity rank desc and `last_seen_at` desc, strictly tenant-scoped.
   - `POST /api/v1/findings/{finding_id}/ignore` & `/unignore`: Row-locked human-only ignore/unignore requiring 3–500 char reason on ignore, restoring previous status from `finding_history`, and writing `finding_history` + audit entries.
   - Extended `SecurityHeadersMiddleware` (`Cache-Control: no-store` on `/api/v1/scans*` and `/api/v1/findings*`), mounted both routers in `main.py`, and extended `test_canary_secret.py` (including an AWS-key canary reconciled through `PatternRuleEngine`) and `test_security_headers.py`.

3. **Frontend API Types & Table Primitive (`platform/frontend/`)**
   - Regenerated `src/lib/api/openapi.json` and `src/lib/api/schema.d.ts` via `npm run gen:api`.
   - Added shadcn `src/components/ui/table.tsx` (re-pointed `cn` import to `@/lib/utils`, replaced `font-medium` with `font-semibold`, and reverted temporary `"cn"` dependency changes from `package.json` and `package-lock.json`).
