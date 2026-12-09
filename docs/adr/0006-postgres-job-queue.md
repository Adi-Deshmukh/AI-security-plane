# 0006. PostgreSQL job queue (`FOR UPDATE SKIP LOCKED`) instead of Celery and Redis

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

`CLAUDE.md` defaults background execution to Celery with Redis. However, for the Phase 3
single-user MVP:

- PostgreSQL 18 is already required and serves as the transactional source of truth for scans,
  findings, and audit events.
- Adding Redis adds a second stateful service to run locally, configure in CI/E2E scripts, and keep
  synchronized with scan status updates in PostgreSQL.
- Celery has no first-party supported Windows worker pool, creating friction and process-lifecycle
  brittleness during local Windows development and end-to-end test runs.

## Decision

Implement the scan job queue directly on PostgreSQL 18 inside the `scans` table (`aiscp.worker.queue.JobQueue`), executed by `python -m aiscp.cli worker`:

- **Atomic claiming:** Workers claim pending jobs ordered by `(created_at ASC, id ASC)` using
  `SELECT ... FOR UPDATE SKIP LOCKED`.
- **Leases and heartbeats:** Claiming sets `lease_owner`, `lease_expires_at`, and increments
  `attempts`. While scanning, the worker renews the lease on a heartbeat thread and polls
  `cancel_requested_at` cooperatively.
- **Recovery:** Expired `running` leases (`lease_expires_at < now`) are swept before each claim.
  Expired jobs with `cancel_requested_at` transition directly to `cancelled`; exhausted retries
  (`attempts >= max_attempts`) fail closed with `worker_lost`; remaining jobs are requeued to
  `pending`.
- **Timeouts and fencing:** Each scan enforces `scan_timeout_seconds` via a monotonic deadline.
  Terminal writes (`completed`, `failed`, `cancelled`) and finding reconciliation execute in one
  database transaction fenced by `WHERE id = :id AND status = 'running' AND lease_owner = :worker`.
- **Graceful shutdown:** `SIGINT`/`SIGTERM` aborts the active run cleanly and releases its claim back
  to `pending` without consuming an attempt.

## Alternatives considered

- **Celery + Redis:** Rejected for MVP because it adds an extra broker process without Windows
  worker support and duplicates job state outside PostgreSQL.
- **PostgreSQL `LISTEN/NOTIFY` without `SKIP LOCKED`:** Still requires durable table polling on
  reconnect and adds trigger complexity before fan-out is needed.

## Consequences

- **Positive:** Zero new infrastructure services; transactional consistency between queued jobs,
  repository active status, findings reconciliation, and audit events; runs natively on both
  Linux and Windows.
- **Negative:** Idle worker latency is bounded by the polling interval (`scan_poll_interval_seconds`,
  default 2s), and throughput is suited to small/medium worker pools rather than high-frequency
  ephemeral tasks.

## Revisit criteria

Revisit adopting Redis + Celery (or a dedicated distributed workflow engine) when any of the
following occur:

- Multi-tenant scale creates contention on `scans` table polling across dozens of concurrent workers.
- Pipeline orchestration needs multi-stage DAG execution or sub-second task dispatch across hosts.
- Real-time SSE log streaming requires an out-of-process pub/sub fan-out layer.

## Testing

Automated integration and end-to-end tests verify the worker without calling GitHub over the network
by using two strictly guarded settings (`AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR` and
`AISCP_SCAN_TEST_HOLD_SECONDS`):

- `Settings` validators forbid both settings whenever `AISCP_ENV=production` or when
  `AISCP_DATABASE_URL` does not name a database ending in `_test` or `_e2e`.
- `e2e.sh` / `e2e.ps1` run `aiscp.devtools.e2e_scan_fixture` (which itself refuses non-`_e2e`
  databases) to create a local bare Git fixture repository (`e2e-owner__vulnerable-app.git`) and set
  those two variables **only on the worker process**, never on the API or frontend processes.
