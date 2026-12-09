# Phase 03 Plan 05: Scan Service, Lifecycle, Cancellation & Finding Reconciliation Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`platform\scripts\backend-gates.ps1`: ruff, ruff format, mypy strict, alembic check, 1,097 passed pytest suite including 13 PostgreSQL integration tests in `test_scan_service.py`, `test_finding_reconcile.py`, `test_scan_lifecycle.py`, and `test_scan_cancel.py`)

## What Was Built

1. **Scan Persistence & Trigger Service (`platform/backend/src/aiscp/scans/repository.py`, `service.py`)**
   - `ScanRepository`: Tenant-scoped lookups (`get`, `list_for_repository` keyset-paginated newest first, `find_active`, `last_completed_for_repository`, `list_file_errors`, `lock_for_update`).
   - `ScanService.trigger`: Locks repository row (`for_update`), verifies `can_read`, deduplicates against active scans (`created=False` on both `find_active` and `UniqueViolation` savepoint race recovery), sets `repositories.last_scan_status = 'pending'`, and records `scan.triggered` audit events only for newly created scans. (Per D-03, API returns `201` on new scan creation or `200` with `created=false` on duplicate active-scan trigger.)
   - `RepositoryService.remove_repository` (`repositories/service.py`): Refuses repository deletion with `409 Conflict` while a pending or running scan is active.

2. **Scan Outcome Contract & Finding Reconciler (`scans/outcome.py`, `findings/repository.py`, `findings/reconcile.py`)**
   - `ScanOutcome` & `FALLBACK_REASONS` contract cleanly separating pure scan execution from PostgreSQL transaction state.
   - `FindingReconciler.apply`: Bulk-loads fingerprints and live repository findings; transitions findings accurately (`None -> open`, `fixed/removed -> reopened`, `open/reopened -> fixed`, `open/reopened -> removed`), leaves `ignored` findings untouched by machine scans, prevents false `fixed` transitions when files are skipped/errored or rules disabled, updates severity/evidence/line in place, writes `finding_history` rows with `actor_user_id=None`, and enforces `SeverityName == Severity` parity.

3. **Scan State Machine & Atomic Cancellation (`scans/lifecycle.py`, `scans/service.py`)**
   - `ScanLifecycle`: Enforces `ALLOWED_TRANSITIONS`, fixed static `FAILURE_MESSAGES` for every `ScanFailureCode`, capped (`<= 200`) persisted `ScanFileError` rows while preserving total `error_count`, `NULL` counts on failed/cancelled scans, and `last_scanned_sha` preservation on failure/cancellation.
   - `ScanService.request_cancel`: Executes atomic conditional `UPDATE` (`status='pending'` -> immediate `cancelled`, then `status='running' AND cancel_requested_at IS NULL` -> `cancel_requested`), avoids read-then-write races under `READ COMMITTED` against worker claims, supports idempotent repeats (`already_cancelled`, `already_requested`), rejects terminal completed/failed scans with `409`, and records `scan.cancel_requested` / `scan.cancelled` audit rows cleanly.
