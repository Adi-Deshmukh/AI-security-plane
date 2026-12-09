# Phase 03 Plan 06: Worker Clone Source Selection & DB-Free Scan Pipeline Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`platform\scripts\backend-gates.ps1`: ruff, ruff format, mypy strict, alembic check, 1,104 passed pytest suite including 7 tests in `tests/unit/worker/`)

## What Was Built

1. **Guarded Clone Source Selection (`platform/backend/src/aiscp/worker/sources.py`)**
   - `RepositoryRef`, `PipelineFailure`, and `clone_source_for(settings, repo, load_token)`:
     - Uses `CloneSource.github(repo.clone_url, load_token())` under normal operation.
     - When `settings.scan_clone_source_override_dir` (guarded by 03-01 against `production` or non-`_test`/`_e2e` databases) is active, validates `owner`/`name` via `parse_github_repo_full_name`, verifies symlink/junction containment within the override root via `.resolve()`, skips `load_token` completely, logs `scan.clone_source.override_active` without filesystem paths, and returns `CloneSource.local_fixture`.

2. **DB-Free Scanning Pipeline (`platform/backend/src/aiscp/worker/pipeline.py`)**
   - `ScanInputs` and `ScanPipeline.execute(inputs, source, deadline) -> ScanOutcome`:
     - Resolves default-branch head SHA (or validates pinned `requested_after_sha`) and acquires commits inside a disposable `Workspace`.
     - Handles `full` scans, `incremental` scans (`changed_files` diff over added/modified/deleted paths), same-SHA incremental no-ops, and explicit `FALLBACK_REASONS` (`no_previous_scan`, `before_unknown`, `not_ancestor`).
     - Enforces `scan_max_repo_mb`, `scan_max_files`, per-file size/binary/UTF-8/glob/symlink/submodule skips, invalid-path and engine `FileError` collection without marking skipped/errored paths as fixed, deadline timeout (`ScanFailureCode.SCAN_TIMEOUT`), and cooperative `ScanAborted("shutdown")` propagation.
     - Applies all secret rules during masking regardless of enabled scan categories and never exposes secret values or file contents in logs or `ScanOutcome`.
