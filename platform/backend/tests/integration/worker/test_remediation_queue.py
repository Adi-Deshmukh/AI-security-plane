"""Integration tests for the PostgreSQL RemediationQueue (claim, lease, fencing, recovery)."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from aiscp.core.config import Settings
from aiscp.core.db import SessionFactory
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.remediation.models import Remediation
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan, ScanMode, ScanState
from aiscp.scans.service import ScanService
from aiscp.worker.remediation_queue import ClaimedRemediation, RemediationQueue

SHA = "a" * 40
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _fixed(t: datetime) -> Callable[[], datetime]:
    return lambda: t


def _queued(
    factory: SessionFactory,
    scope: Scope,
    repo: Repository,
    *,
    created_at: datetime | None = None,
    max_attempts: int = 2,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Commit a finding plus one queued remediation attempt; return (remediation_id, finding_id)."""
    now = datetime.now(UTC)
    with factory() as session:
        finding = Finding(
            organization_id=scope.organization_id,
            repository_id=repo.id,
            fingerprint=uuid.uuid4().hex * 2,
            rule_id="INJ-SQL-01",
            rule_name="SQL string concat",
            category="injection",
            severity="high",
            scanner="aiscp-pattern-rules",
            file_path="app.py",
            line=10,
            description="Possible SQL injection.",
            evidence="cursor.execute('SELECT ' + x)",
            remediation="Use parameters.",
            commit_sha=SHA,
            first_seen_at=now,
            last_seen_at=now,
            status="open",
            status_changed_at=now,
        )
        session.add(finding)
        session.flush()
        remediation = Remediation(
            organization_id=scope.organization_id,
            repository_id=repo.id,
            finding_id=finding.id,
            attempt_number=1,
            status="queued",
            commit_sha=SHA,
            file_path="app.py",
            requested_by=scope.user_id,
            max_attempts=max_attempts,
        )
        if created_at is not None:
            remediation.created_at = created_at
        session.add(remediation)
        session.commit()
        return remediation.id, finding.id


def _get(factory: SessionFactory, remediation_id: uuid.UUID) -> Remediation:
    with factory() as session:
        row = session.get(Remediation, remediation_id)
        assert row is not None
        session.expunge(row)
        return row


def test_claim_empty_returns_none(
    committed_session_factory: SessionFactory, worker_settings: Settings
) -> None:
    assert RemediationQueue(committed_session_factory, worker_settings, "w-empty").claim() is None


def test_claim_sets_running_lease_and_token(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    rid, fid = _queued(committed_session_factory, scope, repo)

    claimed = RemediationQueue(
        committed_session_factory, worker_settings, "worker-1", clock=_fixed(T0)
    ).claim()

    assert claimed is not None
    assert claimed.remediation_id == rid
    assert claimed.finding_id == fid
    assert claimed.attempt == 1
    assert claimed.organization_id == scope.organization_id
    assert claimed.repository_id == repo.id
    assert claimed.requested_by == scope.user_id
    assert claimed.hard_deadline_utc == T0 + timedelta(
        seconds=worker_settings.remediation_timeout_seconds + 30
    )
    row = _get(committed_session_factory, rid)
    assert row.status == "running"
    assert row.attempts == 1
    assert row.lease_owner == "worker-1"
    assert row.lease_expires_at == T0 + timedelta(seconds=worker_settings.remediation_lease_seconds)
    assert row.heartbeat_at == T0
    assert row.started_at == T0


def test_concurrent_claims_never_share_a_row(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    r1, _ = _queued(committed_session_factory, scope, repo)
    r2, _ = _queued(committed_session_factory, scope, repo)

    barrier = threading.Barrier(2)

    def _claim(name: str) -> ClaimedRemediation | None:
        q = RemediationQueue(committed_session_factory, worker_settings, name)
        barrier.wait(timeout=5)
        return q.claim()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_claim, "worker-a")
        f2 = pool.submit(_claim, "worker-b")
        c1, c2 = f1.result(timeout=10), f2.result(timeout=10)
    assert c1 is not None
    assert c2 is not None
    assert {c1.remediation_id, c2.remediation_id} == {r1, r2}

    # One queued row, two concurrent claimers: exactly one wins, the other gets None.
    r3, _ = _queued(committed_session_factory, scope, repo)
    barrier2 = threading.Barrier(2)

    def _claim_single(name: str) -> ClaimedRemediation | None:
        q = RemediationQueue(committed_session_factory, worker_settings, name)
        barrier2.wait(timeout=5)
        return q.claim()

    with ThreadPoolExecutor(max_workers=2) as pool:
        g1 = pool.submit(_claim_single, "worker-c")
        g2 = pool.submit(_claim_single, "worker-d")
        results = [g1.result(timeout=10), g2.result(timeout=10)]
    winners = [c for c in results if c is not None]
    assert len(winners) == 1
    assert winners[0].remediation_id == r3


def test_claim_order_is_created_at_then_id(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    base = datetime(2020, 1, 1, tzinfo=UTC)
    newer, _ = _queued(committed_session_factory, scope, repo, created_at=base + timedelta(hours=1))
    older, _ = _queued(committed_session_factory, scope, repo, created_at=base)
    tie_a, _ = _queued(committed_session_factory, scope, repo, created_at=base + timedelta(hours=2))
    tie_b, _ = _queued(committed_session_factory, scope, repo, created_at=base + timedelta(hours=2))

    q = RemediationQueue(committed_session_factory, worker_settings, "worker-order")
    order = []
    for _ in range(4):
        c = q.claim()
        assert c is not None
        order.append(c.remediation_id)
    assert order == [older, newer, *sorted([tie_a, tie_b])]


def test_heartbeat_extends_and_is_fenced(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    rid, _ = _queued(committed_session_factory, scope, repo, max_attempts=3)
    q1 = RemediationQueue(committed_session_factory, worker_settings, "worker-1", clock=_fixed(T0))
    claimed = q1.claim()
    assert claimed is not None

    later = T0 + timedelta(seconds=20)
    q1_later = RemediationQueue(
        committed_session_factory, worker_settings, "worker-1", clock=_fixed(later)
    )
    assert q1_later.heartbeat(claimed) is True
    row = _get(committed_session_factory, rid)
    assert row.heartbeat_at == later
    assert row.lease_expires_at == later + timedelta(
        seconds=worker_settings.remediation_lease_seconds
    )

    # Past the hard deadline the heartbeat refuses without touching the row.
    past_deadline = RemediationQueue(
        committed_session_factory,
        worker_settings,
        "worker-1",
        clock=_fixed(claimed.hard_deadline_utc),
    )
    assert past_deadline.heartbeat(claimed) is False

    # Lease expires, recovery requeues, another worker claims: the old token is fenced out.
    expired = T0 + timedelta(hours=1)
    RemediationQueue(
        committed_session_factory, worker_settings, "recoverer", clock=_fixed(expired)
    ).recover_expired()
    q2 = RemediationQueue(committed_session_factory, worker_settings, "worker-2")
    claimed2 = q2.claim()
    assert claimed2 is not None
    assert claimed2.remediation_id == rid
    assert claimed2.attempt == 2
    assert q1.heartbeat(claimed) is False
    # Same worker id but stale attempt is fenced too.
    same_id_stale = ClaimedRemediation(
        remediation_id=rid,
        attempt=1,
        organization_id=claimed.organization_id,
        repository_id=claimed.repository_id,
        finding_id=claimed.finding_id,
        requested_by=claimed.requested_by,
        hard_deadline_utc=datetime.now(UTC) + timedelta(hours=1),
    )
    assert (
        RemediationQueue(committed_session_factory, worker_settings, "worker-2").heartbeat(
            same_id_stale
        )
        is False
    )
    assert q2.heartbeat(claimed2) is True


def test_recover_expired_requeues_then_fails_worker_lost(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    rid, _ = _queued(committed_session_factory, scope, repo, max_attempts=2)
    live_rid, _ = _queued(committed_session_factory, scope, repo, max_attempts=2)

    lease = worker_settings.remediation_lease_seconds
    q = RemediationQueue(committed_session_factory, worker_settings, "worker-1", clock=_fixed(T0))
    first = q.claim()
    assert first is not None
    assert first.remediation_id == rid

    # A lease that has not expired yet is left alone.
    t1 = T0 + timedelta(seconds=lease + 1)
    live_q = RemediationQueue(
        committed_session_factory, worker_settings, "worker-live", clock=_fixed(t1)
    )
    live = live_q.claim()
    assert live is not None
    assert live.remediation_id == live_rid

    assert (
        RemediationQueue(
            committed_session_factory, worker_settings, "recoverer", clock=_fixed(t1)
        ).recover_expired()
        == 1
    )
    row = _get(committed_session_factory, rid)
    assert row.status == "queued"
    assert row.attempts == 1
    assert row.lease_owner is None
    assert row.lease_expires_at is None
    assert row.heartbeat_at is None
    assert row.finished_at is None
    assert row.reason_code is None
    assert _get(committed_session_factory, live_rid).status == "running"

    second = RemediationQueue(
        committed_session_factory, worker_settings, "worker-2", clock=_fixed(t1)
    ).claim()
    assert second is not None
    assert second.remediation_id == rid
    assert second.attempt == 2

    t2 = t1 + timedelta(seconds=lease + 1)
    # Both rows are now expired at t2; the live one has attempts 1 < 2 and is requeued.
    assert (
        RemediationQueue(
            committed_session_factory, worker_settings, "recoverer", clock=_fixed(t2)
        ).recover_expired()
        == 2
    )
    row = _get(committed_session_factory, rid)
    assert row.status == "failed"
    assert row.reason_code == "worker_lost"
    assert row.finished_at == t2
    assert row.lease_owner is None
    assert row.lease_expires_at is None
    assert _get(committed_session_factory, live_rid).status == "queued"

    assert (
        RemediationQueue(
            committed_session_factory, worker_settings, "recoverer", clock=_fixed(t2)
        ).recover_expired()
        == 0
    )


def test_release_refunds_attempt_only_when_owned(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    rid, _ = _queued(committed_session_factory, scope, repo)
    q = RemediationQueue(committed_session_factory, worker_settings, "worker-1")
    claimed = q.claim()
    assert claimed is not None

    # A different worker id cannot release the attempt.
    RemediationQueue(committed_session_factory, worker_settings, "intruder").release(claimed)
    assert _get(committed_session_factory, rid).status == "running"

    q.release(claimed)
    row = _get(committed_session_factory, rid)
    assert row.status == "queued"
    assert row.attempts == 0
    assert row.lease_owner is None
    assert row.lease_expires_at is None

    # Releasing again (no longer owned) is a no-op.
    q.release(claimed)
    row = _get(committed_session_factory, rid)
    assert row.status == "queued"
    assert row.attempts == 0


def test_is_owned_is_fenced(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    rid, _ = _queued(committed_session_factory, scope, repo)
    q = RemediationQueue(committed_session_factory, worker_settings, "worker-1")
    claimed = q.claim()
    assert claimed is not None

    with committed_session_factory() as session:
        owned = q.is_owned(session, claimed)
        assert owned is not None
        assert owned.id == rid
        session.rollback()

    other = RemediationQueue(committed_session_factory, worker_settings, "worker-2")
    with committed_session_factory() as session:
        assert other.is_owned(session, claimed) is None
        session.rollback()

    q.release(claimed)
    with committed_session_factory() as session:
        assert q.is_owned(session, claimed) is None
        session.rollback()


def test_scan_rows_are_never_touched(
    committed_session_factory: SessionFactory,
    worker_settings: Settings,
    committed_repository: Callable[..., tuple[Scope, Repository]],
) -> None:
    scope, repo = committed_repository()
    with committed_session_factory() as session:
        scan_id = ScanService(session, worker_settings).trigger(scope, repo.id, mode=ScanMode.FULL)
        scan_id_value = scan_id.scan.id
        session.commit()
    rid, _ = _queued(committed_session_factory, scope, repo)

    q = RemediationQueue(committed_session_factory, worker_settings, "worker-1", clock=_fixed(T0))
    claimed = q.claim()
    assert claimed is not None
    assert claimed.remediation_id == rid
    RemediationQueue(
        committed_session_factory,
        worker_settings,
        "recoverer",
        clock=_fixed(T0 + timedelta(hours=1)),
    ).recover_expired()
    assert q.claim() is not None

    with committed_session_factory() as session:
        scan = session.get(Scan, scan_id_value)
        repo_row = session.get(Repository, repo.id)
        assert scan is not None
        assert repo_row is not None
        assert scan.status == ScanState.PENDING.value
        assert scan.attempts == 0
        assert scan.lease_owner is None
        assert repo_row.last_scan_status == "pending"
