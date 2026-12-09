"""Integration tests for PostgreSQL JobQueue claim, leases, recovery, and races."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings
from aiscp.core.db import SessionFactory
from aiscp.core.scope import Scope
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan, ScanFailureCode, ScanMode, ScanState
from aiscp.scans.service import ScanService
from aiscp.worker.queue import ClaimedScan, JobQueue


def _fixed(t: datetime) -> Callable[[], datetime]:
    return lambda: t


def _trigger_committed(
    factory: SessionFactory,
    settings: Settings,
    scope: Scope,
    repo_id: uuid.UUID,
) -> uuid.UUID:
    with factory() as session:
        res = ScanService(session, settings).trigger(scope, repo_id, mode=ScanMode.FULL)
        session.commit()
        return res.scan.id


def test_claim_and_concurrent_skip_locked(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo1 = committed_repository()
    _, repo2 = committed_repository()

    q_empty = JobQueue(committed_session_factory, worker_settings, "w-empty")
    assert q_empty.claim() is None

    s1_id = _trigger_committed(committed_session_factory, worker_settings, scope, repo1.id)
    s2_id = _trigger_committed(committed_session_factory, worker_settings, scope, repo2.id)

    barrier = threading.Barrier(2)

    def _claim_with_barrier(worker_name: str) -> ClaimedScan | None:
        q = JobQueue(committed_session_factory, worker_settings, worker_name)
        barrier.wait(timeout=5)
        return q.claim()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_claim_with_barrier, "worker-a")
        f2 = pool.submit(_claim_with_barrier, "worker-b")
        c1, c2 = f1.result(timeout=10), f2.result(timeout=10)

    assert c1 is not None
    assert c2 is not None
    assert {c1.scan_id, c2.scan_id} == {s1_id, s2_id}

    with committed_session_factory() as session:
        r1 = session.get(Scan, s1_id)
        repo_row = session.get(Repository, repo1.id)
        assert r1 is not None
        assert repo_row is not None
        assert r1.status == ScanState.RUNNING.value
        assert r1.attempts == 1
        assert r1.started_at is not None
        assert r1.lease_expires_at is not None
        assert repo_row.last_scan_status == "running"

    # Third repository with 1 pending scan -> two concurrent workers claim at most one
    _, repo3 = committed_repository()
    s3_id = _trigger_committed(committed_session_factory, worker_settings, scope, repo3.id)
    barrier2 = threading.Barrier(2)

    def _claim_single(worker_name: str) -> ClaimedScan | None:
        q = JobQueue(committed_session_factory, worker_settings, worker_name)
        barrier2.wait(timeout=5)
        return q.claim()

    with ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(_claim_single, "worker-c")
        fb = pool.submit(_claim_single, "worker-d")
        results = [fa.result(timeout=10), fb.result(timeout=10)]

    non_none = [r for r in results if r is not None]
    assert len(non_none) == 1
    assert non_none[0].scan_id == s3_id


def test_heartbeat_recover_expired_release_and_cancel_precedence(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    scan_id = _trigger_committed(committed_session_factory, worker_settings, scope, repo.id)

    now = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    q1 = JobQueue(committed_session_factory, worker_settings, "worker-1", clock=lambda: now)
    claimed = q1.claim()
    assert claimed is not None
    assert claimed.attempt == 1

    # Heartbeat succeeds before hard deadline
    now = now + timedelta(seconds=10)
    assert q1.heartbeat(claimed) is True

    # Heartbeat rejected once past hard deadline
    now = claimed.hard_deadline_utc + timedelta(seconds=1)
    assert q1.heartbeat(claimed) is False

    # Wrong worker never wins heartbeat
    q_other = JobQueue(committed_session_factory, worker_settings, "worker-2", clock=lambda: now)
    now = datetime(2026, 12, 8, 12, 0, 20, tzinfo=UTC)
    assert q_other.heartbeat(claimed) is False

    # Shutdown release refunds attempt back to 0 and requeues pending
    q1.release(claimed)
    with committed_session_factory() as session:
        row = session.get(Scan, scan_id)
        assert row is not None
        assert row.status == ScanState.PENDING.value
        assert row.attempts == 0
        assert row.lease_owner is None
        assert row.requeued_at is not None

    # Re-claim twice and expire lease until attempts == max_attempts -> worker_lost failure
    now = datetime(2026, 12, 8, 12, 5, tzinfo=UTC)
    for attempt_idx in range(worker_settings.scan_max_attempts):
        q = JobQueue(committed_session_factory, worker_settings, "worker-1", clock=_fixed(now))
        c = q.claim()
        assert c is not None
        assert c.attempt == attempt_idx + 1
        now = now + timedelta(seconds=worker_settings.scan_lease_seconds + 5)
        q_rec = JobQueue(
            committed_session_factory, worker_settings, "worker-rec", clock=_fixed(now)
        )
        assert q_rec.recover_expired() == 1

    with committed_session_factory() as session:
        failed_row = session.get(Scan, scan_id)
        assert failed_row is not None
        assert failed_row.status == ScanState.FAILED.value
        assert failed_row.failure_code == ScanFailureCode.WORKER_LOST.value
        assert failed_row.findings_count is None
        failed_audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.target_id == str(scan_id),
                AuditEvent.action == AuditAction.SCAN_FAILED.value,
            )
        )
        assert failed_audit is not None

    # Cancelled scan expired recovery (both attempts < max and attempts == max -> cancelled)
    _, repo_can = committed_repository()
    for _case in range(2):
        cid = _trigger_committed(committed_session_factory, worker_settings, scope, repo_can.id)
        now = datetime(2026, 12, 8, 13, 0, tzinfo=UTC)
        qc = JobQueue(committed_session_factory, worker_settings, "w-can", clock=_fixed(now))
        claimed_c = qc.claim()
        assert claimed_c is not None
        assert qc.cancel_requested(claimed_c) is False
        with committed_session_factory() as session:
            ScanService(session, worker_settings, clock=_fixed(now)).request_cancel(scope, cid)
            session.commit()
        assert qc.cancel_requested(claimed_c) is True
        now = now + timedelta(seconds=worker_settings.scan_lease_seconds + 5)
        qrec = JobQueue(committed_session_factory, worker_settings, "w-rec", clock=_fixed(now))
        assert qrec.recover_expired() == 1
        with committed_session_factory() as session:
            crow = session.get(Scan, cid)
            assert crow is not None
            assert crow.status == ScanState.CANCELLED.value
            assert crow.findings_count is None


def test_cancel_vs_claim_concurrent_race(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()

    for _ in range(20):
        scan_id = _trigger_committed(committed_session_factory, worker_settings, scope, repo.id)
        barrier = threading.Barrier(2)

        def _cancel(b: threading.Barrier = barrier, sid: uuid.UUID = scan_id) -> str:
            b.wait(timeout=5)
            with committed_session_factory() as session:
                res = ScanService(session, worker_settings).request_cancel(scope, sid)
                session.commit()
                return res.outcome

        def _claim(b: threading.Barrier = barrier) -> ClaimedScan | None:
            q = JobQueue(committed_session_factory, worker_settings, "race-worker")
            b.wait(timeout=5)
            return q.claim()

        with ThreadPoolExecutor(max_workers=2) as pool:
            fc = pool.submit(_cancel)
            fq = pool.submit(_claim)
            cancel_outcome = fc.result(timeout=10)
            claimed = fq.result(timeout=10)

        with committed_session_factory() as session:
            row = session.get(Scan, scan_id)
            assert row is not None
            if claimed is None:
                assert row.status == ScanState.CANCELLED.value
                assert cancel_outcome == "cancelled"
            else:
                assert row.status == ScanState.RUNNING.value
                assert row.cancel_requested_at is not None
                assert cancel_outcome == "cancel_requested"
                # Clean up so next loop iteration can trigger on the same repository
                JobQueue(committed_session_factory, worker_settings, "race-worker").release(claimed)
