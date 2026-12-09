# Phase 03 Plan 01: Settings, Scan & Finding Schema, and Migration 0004 Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`platform\scripts\backend-gates.ps1`: ruff, ruff format, mypy strict, alembic check, 660 passed pytest suite)

## What Was Built

1. **Worker & Acquisition Settings (`platform/backend/src/aiscp/core/config.py`)**
   - Added bounded settings: `worker_poll_interval_seconds`, `scan_lease_seconds`, `scan_timeout_seconds`, `scan_max_attempts`, `git_timeout_seconds`, `scan_max_repo_mb`, `scan_max_files`.
   - Added `scan_workdir_root` validator rejecting relative paths, non-existent directories, and any `OneDrive*` path segment.
   - Added test-only `scan_clone_source_override_dir` and `scan_test_hold_seconds` guarded to reject `env == "production"` or databases not ending in `_test`/`_e2e`.
   - Added unit tests in `platform/backend/tests/unit/test_config.py`.

2. **Scan & Finding Domain Models (`platform/backend/src/aiscp/scans/models.py`, `platform/backend/src/aiscp/findings/models.py`)**
   - `ScanState` (`pending`, `running`, `completed`, `failed`, `cancelled`), `ACTIVE_SCAN_STATES`, `TERMINAL_SCAN_STATES`, `ScanMode` (`full`, `incremental`), `ScanFailureCode`, `ScanFileErrorCode`, `Scan`, and `ScanFileError`.
   - `Severity`, `SEVERITY_RANK`, `FindingStatus` (`open`, `fixed`, `reopened`, `removed`, `ignored`), `Finding`, and `FindingHistory`.
   - Extended `repositories/models.py`, `repositories/schemas.py`, `audit/models.py`, and registered scan/finding models in `platform/backend/src/aiscp/models.py`.

3. **Database Migration (`platform/backend/migrations/versions/0004_scans_findings.py`)**
   - Revision `0004`, `down_revision = "0003"` (building on `0003_repository_token_capability.py`).
   - Created `scans`, `scan_file_errors`, `findings`, `finding_history` with named constraints/indexes via `op.f()`, including partial unique active-scan index `uq_scans_repository_id_active`.
   - Widened `ck_repositories_last_scan_status` and `ck_audit_events_action`; downgrade restores Phase 2 constraints with `NOT VALID` and deletes/cleans test audit rows safely in integration tests.
   - Verified schema constraints, cascades, and migration round-trip via `tests/integration/test_scan_schema.py` and `tests/integration/test_migrations.py`.
