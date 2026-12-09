---
phase: 04-ai-remediation
plan: 05
subsystem: worker
tags: [ai-remediation, worker, job-queue, git, security]
requires:
  - 04-01 (Remediation model, RemediationLifecycle start/requeue/fail, RemediationReasonCode.WORKER_LOST, remediation_* settings)
  - 04-04 (queued rows created by the API; finding -> remediation lock order)
provides:
  - aiscp.worker.remediation_queue.ClaimedRemediation (lease token)
  - aiscp.worker.remediation_queue.RemediationQueue (recover_expired, claim, heartbeat, is_owned, release)
  - aiscp.remediation.source.read_finding_blob -> SourceBlob | SourceUnavailable | SourceTooLarge
affects:
  - 04-06 remediation runner (claims via RemediationQueue, finalizes under is_owned, reads the file via read_finding_blob after resolving the CloneSource like ScanWorker._resolve_clone_source + clone_source_for)
  - 04-09 ADR 0008 (records the parallel-queue decision)
tech-stack:
  added: []
  patterns: [parallel SKIP LOCKED queue per job table, fenced (status, lease_owner, attempts) ownership checks, object-only git reads in a disposable workspace]
key-files:
  created:
    - platform/backend/src/aiscp/worker/remediation_queue.py
    - platform/backend/src/aiscp/remediation/source.py
    - platform/backend/tests/integration/worker/test_remediation_queue.py
    - platform/backend/tests/integration/worker/test_remediation_source.py
  modified: []
decisions:
  - "RemediationQueue is a parallel class to JobQueue, not a generalization; worker/queue.py is unchanged"
  - "is_owned locks the finding row before the remediation row (same order as the 04-04 API); claim/recover lock only the remediation row with SKIP LOCKED, so they never wait and cannot join a deadlock cycle"
  - "Lease recovery only logs remediation.queue.recovered (JobQueue records no audit event on recovery); the worker_lost failure is still visible on the row via reason_code"
  - "read_finding_blob returns symlink/submodule/non-blob entries with empty data and never reads their object; regular files are 100644/100755 only"
  - "A malformed commit_sha raises ValueError (caller bug, the column is CHECK-constrained); git failures collapse to SourceUnavailable with only error_class and git_error_code logged"
  - "Oversize blobs return SourceTooLarge (read_blobs signals oversize via data=None); bytes are never truncated"
metrics:
  duration: ~35m
  completed: 2026-12-09
  tasks: 2
  files: 4
---

# Phase 4 Plan 05: Remediation Job Queue and Single-Blob Source Reader Summary

This plan adds the two worker-side pieces the remediation runner (04-06) needs. The first is `RemediationQueue`, a PostgreSQL SKIP LOCKED queue over `remediations` with ADR 0006 claim/lease/heartbeat/recovery/release semantics and fenced ownership. The second is `read_finding_blob`, which reads exactly one file (bytes, tree mode and blob SHA) at the finding's commit from git objects only: no working tree, with the PAT going only through the hardened `GitRunner`.

## What Was Built

### Task 1: RemediationQueue (`worker/remediation_queue.py`)
- `ClaimedRemediation(remediation_id, attempt, organization_id, repository_id, finding_id, requested_by, hard_deadline_utc)`.
- `claim()`: `status='queued'` ordered by `created_at, id` with `with_for_update(skip_locked=True)`. It calls `RemediationLifecycle.start`, increments `attempts`, sets the lease from `remediation_lease_seconds`, and sets the hard deadline to `remediation_timeout_seconds + 30`.
- `heartbeat()`: a fenced `UPDATE ... RETURNING`. It refuses once the hard deadline has passed.
- `recover_expired()`: SKIP LOCKED over expired running rows. A row with `attempts < max_attempts` goes back to `queued` with its lease cleared. Otherwise the row is set to `failed` with `worker_lost` and `finished_at`. The method returns the count.
- `release()`: requeues and refunds the attempt, but only while this worker still owns the row.
- `is_owned(session, claimed)`: locks the finding and then the attempt, and returns the row only if `(running, lease_owner, attempts)` still match. 04-06 uses it for a fenced finalize.
- Logs `remediation.queue.claimed/.recovered/.released` with ids only.

### Task 2: Single-blob reader (`remediation/source.py`)
- `SourceBlob(path, mode, object_type, blob_sha, data=repr=False)`, `SourceUnavailable()`, `SourceTooLarge()`.
- `read_finding_blob(*, settings, source, commit_sha, file_path, max_bytes, runner_factory=GitRunner)`: runs `Workspace.create` → `LocalRepository.init` → `fetch_commit` → `list_tree`, matches the path exactly, and then calls `read_blobs` for regular files only.

## Verification

- `pytest tests/integration/worker/test_remediation_queue.py tests/integration/worker/test_queue.py`: 12 passed.
- `pytest tests/integration/worker/test_remediation_source.py`: 9 passed.
- mypy and ruff (check and format) are clean on all four files.
- `bash platform/scripts/backend-gates.sh`: exit 0, **1495 passed** (previously 1477, plus 18 new).
- `git diff --stat platform/backend/src/aiscp/worker/queue.py`: no changes.
- `grep "skip_locked=True" remediation_queue.py` matches. `grep "checkout\|PipelineFailure\|except Exception" source.py` returns nothing.

The tests cover these behaviours:
- empty claim
- the claim lease and token fields
- two concurrent claimers on two rows, and on one row (exactly one winner)
- claim order by `created_at, id`
- heartbeat extension, hard-deadline refusal, and fencing against a re-claim and a stale attempt from the same worker id
- recovery requeue, then `worker_lost` failure, leaving unexpired leases alone
- release refund only while owned, plus an idempotent second release
- `is_owned` fencing
- scan rows untouched after a remediation claim and recover
- blob bytes, mode and SHA (checked against `git rev-parse`)
- missing, directory, case-variant and `./` paths returning unavailable
- a symlink (mode 120000, built with plumbing) returned without any `cat-file`
- an unknown SHA, and a bad source repository
- an invalid SHA raising `ValueError`
- an oversize blob returning `SourceTooLarge`, with the exact `max_bytes` boundary still read
- no checkout: a spy runner allows only init/remote/fetch/ls-tree/cat-file verbs, `repo_dir` holds only `.git` after every command, and the workspace is disposed

## TDD Gate Compliance

- RED `a61d8c1` → GREEN `b4d5e3c` (Task 1). RED `e4e39b0` → GREEN `e84cce2` (Task 2). In both RED runs, collection failed with `ModuleNotFoundError`.
- Process note: the Task 1 implementation was drafted before its tests. It was moved aside so that the RED run and commit happened against the tests alone, and then restored for GREEN.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Correctness] Object-id validation in source.py**
- **Found during:** Task 2
- **Issue:** `remediations.blob_sha` is CHECK-constrained to 40 hex characters. A SHA-256 object-format repository would yield 64-hex ids, and the failure would surface later as an IntegrityError.
- **Fix:** A tree entry whose object id is not 40 lowercase hex returns `SourceUnavailable`. Also added: a blob-count check and a `len(data) == size` check, both of which return `SourceUnavailable`.
- **Commit:** e84cce2

**2. [Convention] Logger wrapper**
- `remediation_queue.py` was first written with `structlog.get_logger`. It was switched to the project's `aiscp.core.logging.get_logger` (the same convention as gitsource/ai), as part of commit e84cce2.

### Environment notes (not code deviations)
- My first attempt wrapped pytest in `python -m aiscp.devtools.with_db_lock`. The test conftest already takes the same advisory lock, so the run self-deadlocked. I terminated the two stuck backends I had created and ran pytest directly, which is what the plan's verify command does.
- One `uv run` outside `dev-env.sh` created a stray, git-ignored `platform/backend/.venv` inside OneDrive. I deleted it straight away.

## Known Stubs

None.

## Threat Flags

None. All surface is covered by T-04-23 to T-04-26:
- SKIP LOCKED and fencing
- recovery up to `max_attempts`, then `worker_lost`
- reuse of the hardened `LocalRepository`/`GitRunner`, `error_class`-only logs and `data` `repr=False`
- object-only reads, with no checkout and no symlink reads

## Self-Check: PASSED
- FOUND: platform/backend/src/aiscp/worker/remediation_queue.py
- FOUND: platform/backend/src/aiscp/remediation/source.py
- FOUND: platform/backend/tests/integration/worker/test_remediation_queue.py
- FOUND: platform/backend/tests/integration/worker/test_remediation_source.py
- FOUND commits: a61d8c1, b4d5e3c, e4e39b0, e84cce2
