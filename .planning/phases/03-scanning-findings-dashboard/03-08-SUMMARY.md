# Phase 03 Plan 08: PostgreSQL JobQueue, ScanWorker, CLI & Runner Scripts Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`uv run python -m aiscp.cli worker --once` against migrated dev DB; `platform\scripts\backend-gates.ps1`: ruff check & format, mypy strict 158 files, alembic check, 1,128 pytest passed)

## What Was Built

1. **PostgreSQL Job Queue (`platform/backend/src/aiscp/worker/queue.py`)**
   - Implemented `JobQueue` and `ClaimedScan` backed by `FOR UPDATE SKIP LOCKED` atomic claim (`_claim_sql`), ordered by `(created_at ASC, id ASC)`.
   - Lease recovery (`recover_expired()`) sweeps expired `running` scans: transitions `cancel_requested_at != null` directly to `cancelled`, exhausts `attempts >= max_attempts` to `failed` with `WORKER_LOST` and clears repository active status cleanly, and requeues remaining expired leases back to `pending`.
   - Implements lease-fenced `heartbeat`, `cancel_requested` cooperative polling, and shutdown `release` (preserving `attempts`).

2. **Scan Worker Execution Loop (`platform/backend/src/aiscp/worker/runner.py`)**
   - Implemented `ScanWorker` with short-lived session management (`_load_inputs`, `_resolve_clone_source`, `_execute_with_heartbeat`), cooperative cancellation polling on a heartbeat thread bounded by `scan_lease_seconds` and `scan_timeout_seconds`, and fenced terminal persistence via `ScanLifecycle` (`fail_and_reconcile`, `complete_and_reconcile`, `cancel_and_reconcile`).
   - Supports optional `scan_test_hold_seconds` for deterministic E2E/integration cancellation testing during execution without executing `ScanPipeline`.
   - Enforces fail-closed `InvalidTokenError`, `UndecryptableError`, `InvalidCloneUrlError`, `PipelineFailure`, `ScanAborted`, and unexpected `Exception` redaction (`ENGINE_ERROR`) without exposing secrets or stack traces.

3. **Worker Runner, CLI & Dev Scripts (`platform/backend/src/aiscp/worker/main.py`, `cli.py`, `platform/scripts/run-worker.{sh,ps1}`)**
   - Implemented `run_worker(settings, once=...)` with migration readiness verification (`check_migrations`), `SIGTERM`/`SIGINT` signal handler wiring (`install_signal_handlers`/`restore_signal_handlers`), and clean exit after releasing or draining active scans.
   - Added `aiscp worker [--once]` subcommand in `cli.py` and convenience scripts `platform/scripts/run-worker.sh` and `platform/scripts/run-worker.ps1`.

4. **Integration & CLI Tests (`platform/backend/tests/integration/worker/`, `tests/unit/test_cli_worker.py`)**
   - Added `tests/integration/worker/conftest.py` (with `AuditEvent` trigger cleanup alongside `Finding`/`Scan`/`Repository`/`User` teardown), `test_queue.py`, `test_worker_run.py`, `test_worker_cancel.py`, and `tests/unit/test_cli_worker.py` covering concurrent `SKIP LOCKED` claims, lease expiry recovery (requeue, `WORKER_LOST`, and expired cancel recovery), `cancel` vs `claim` concurrency, full/incremental/divergence-fallback runs, timeout & crash redaction, lease-stolen fencing, PAT canary isolation, and CLI `--once` / migration gate exit codes.
