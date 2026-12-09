# Phase 03 Plan 09: Frontend Scan Controls, Live Polling & Scan History Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`platform\scripts\frontend-gates.ps1`: eslint, tsc, 21 files / 125 Vitest specs passed, zero `font-medium`; `package.json` & `package-lock.json` unchanged)

## What Was Built

1. **Scans API Hooks & Helpers (`platform/frontend/src/lib/api/scans.ts`, `repositories.ts`)**
   - Implemented `repositoryScansKey`, `scanKey`, `isActiveScan`, `scanRefetchInterval` (polls every 2s while any item is `pending` or `running`, stops when terminal), `describeScanOutcome` (`Pending`, `Running`, `Cancelling…`, `Completed`, `Completed with errors` + `"N files had errors"`, `Failed` + `failure_reason`, `Cancelled` + `"Cancelled by <email> at <time>"`), `useRepositoryScans`, `useScan`, `useTriggerScan` (invalidates repositories, repository scans, and `["findings"]`), and `useCancelScan` (handles 200 and 202, rejects 409 with problem detail).
   - Wired `useRepositories` and `useRepository` to poll at 2s intervals only while active scans exist (`refetchIntervalInBackground: false`).

2. **Run Scan, Cancel Scan & Honest Status Badges (`platform/frontend/src/components/repositories/`)**
   - Replaced the Phase 2 disabled `ManualScanButton` placeholder with `RunScanButton` (`Full scan` / `Incremental scan` dropdown with honest incremental fallback copy, accessible disabled reasons for `!can_read` and active scans, deduplicated `created=false` info toast, and 409 problem reporting) and `CancelScanButton` (`AlertDialog` confirmation, double-click/in-flight disabling, `Cancelling…` state for running scans with `cancel_requested_at`, 200/202 toast handling).
   - Updated `ScanStatusBadge` in `status-badges.tsx` for all states (`Not scanned`, `Pending`, `Running`, `Cancelling…`, `Completed`, `Completed with errors`, `Failed`, `Cancelled`), `RepositoriesView`, and `RepositoryDetailView` (including header cancel action).

3. **Scan History Card (`platform/frontend/src/components/repositories/scan-history-card.tsx`)**
   - Added `ScanHistoryCard` below repository metadata using the `@/components/ui/table` primitive with scanner attribution `"Regex pattern rules (aiscp-pattern-rules <version>)"` (never `"SAST"`).
   - Renders empty state, fallback mode (`Incremental → Full` + `fallback_reason`), short SHA in monospace with full title, duration, severity counts with UI-SPEC severity tokens for completed scans, `—` counts for pending/running/failed/cancelled scans (never `0 findings`), `View new findings` link on completed scans, JSON/Markdown report download links, expandable per-file errors panel (capped at 50, plain text), active row `CancelScanButton`, and cursor pagination via `next_before`.
   - Verified with unit & component specs (`scans.test.ts`, `cancel-scan.test.tsx`, `scan-history.test.tsx`, updated `repositories.test.tsx`, `repository-detail.test.tsx`, and extended `test-api.ts`).
