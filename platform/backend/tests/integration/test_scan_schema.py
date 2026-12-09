"""Integration tests for Phase 3 scan and finding DB constraints and cascades."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.findings.models import Finding, FindingHistory
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan, ScanFileError

SHA_A = "a" * 40
FP_A = "b" * 64


def _flush_savepoint(session: Session, row: object) -> None:
    with session.begin_nested():
        session.add(row)
        session.flush()


def _expect_integrity(session: Session, row: object) -> None:
    with pytest.raises(IntegrityError):
        _flush_savepoint(session, row)


def _repo(org_id: uuid.UUID, repo_num: int) -> Repository:
    return Repository(
        organization_id=org_id,
        provider="github",
        provider_repo_id=repo_num,
        owner="acme",
        name=f"repo-{repo_num}",
        full_name=f"acme/repo-{repo_num}",
        clone_url=f"https://github.com/acme/repo-{repo_num}.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
    )


def _scan(org_id: uuid.UUID, repo_id: uuid.UUID, **kw: object) -> Scan:
    defaults: dict[str, object] = {
        "organization_id": org_id,
        "repository_id": repo_id,
        "requested_mode": "full",
        "max_attempts": 3,
    }
    defaults.update(kw)
    return Scan(**defaults)


def _finding(org_id: uuid.UUID, repo_id: uuid.UUID, *, fp: str = FP_A, **kw: object) -> Finding:
    now = datetime.now(UTC)
    defaults: dict[str, object] = {
        "organization_id": org_id,
        "repository_id": repo_id,
        "fingerprint": fp,
        "rule_id": "INJ-SQL-01",
        "rule_name": "SQL string concat",
        "category": "injection",
        "severity": "high",
        "scanner": "aiscp-pattern-rules",
        "file_path": "app.py",
        "line": 10,
        "description": "Possible SQL injection.",
        "evidence": "cursor.execute('SELECT ' + x)",
        "remediation": "Use parameters.",
        "commit_sha": SHA_A,
        "first_seen_at": now,
        "last_seen_at": now,
        "status": "open",
        "status_changed_at": now,
    }
    defaults.update(kw)
    return Finding(**defaults)


def test_active_scan_partial_unique_index(db_session: Session, default_org_id: uuid.UUID) -> None:
    r1 = _repo(default_org_id, 10001)
    r2 = _repo(default_org_id, 10002)
    db_session.add_all([r1, r2])
    db_session.flush()

    now = datetime.now(UTC)
    # Completed + cancelled + pending coexist on r1
    db_session.add(_scan(default_org_id, r1.id, status="completed", finished_at=now))
    db_session.add(
        _scan(
            default_org_id,
            r1.id,
            status="cancelled",
            cancel_requested_at=now,
            finished_at=now,
        )
    )
    db_session.add(_scan(default_org_id, r1.id, status="pending"))
    # Running on r2 coexists
    db_session.add(_scan(default_org_id, r2.id, status="running"))
    db_session.flush()

    # Second active scan on r1 fails at the unique index
    _expect_integrity(db_session, _scan(default_org_id, r1.id, status="pending"))
    _expect_integrity(db_session, _scan(default_org_id, r1.id, status="running"))


def test_scan_state_and_cancellation_checks(db_session: Session, default_org_id: uuid.UUID) -> None:
    repo = _repo(default_org_id, 10003)
    db_session.add(repo)
    db_session.flush()
    now = datetime.now(UTC)

    # failed requires failure_code and finished_at, forbids findings_count
    _expect_integrity(db_session, _scan(default_org_id, repo.id, status="failed", finished_at=now))
    _expect_integrity(
        db_session,
        _scan(
            default_org_id,
            repo.id,
            status="failed",
            failure_code="git_failed",
            finished_at=now,
            findings_count=0,
        ),
    )
    _expect_integrity(db_session, _scan(default_org_id, repo.id, status="completed"))

    # cancelled requires cancel_requested_at + finished_at, forbids findings_count / failure_code
    _expect_integrity(
        db_session, _scan(default_org_id, repo.id, status="cancelled", finished_at=now)
    )
    _expect_integrity(
        db_session,
        _scan(
            default_org_id,
            repo.id,
            status="cancelled",
            cancel_requested_at=now,
            finished_at=now,
            findings_count=0,
        ),
    )
    _expect_integrity(
        db_session,
        _scan(
            default_org_id,
            repo.id,
            status="cancelled",
            cancel_requested_at=now,
            finished_at=now,
            failure_code="git_failed",
        ),
    )
    _expect_integrity(
        db_session,
        _scan(default_org_id, repo.id, status="cancelled", cancel_requested_at=now),
    )
    # cancel_requested_at allowed only on running or cancelled
    _expect_integrity(
        db_session,
        _scan(default_org_id, repo.id, status="pending", cancel_requested_at=now),
    )
    _expect_integrity(
        db_session,
        _scan(
            default_org_id,
            repo.id,
            status="completed",
            cancel_requested_at=now,
            finished_at=now,
        ),
    )
    # Running with cancel_requested_at is valid
    _flush_savepoint(
        db_session, _scan(default_org_id, repo.id, status="running", cancel_requested_at=now)
    )

    # SHA checks (separate repo because repo already holds an active running scan)
    repo2 = _repo(default_org_id, 10030)
    db_session.add(repo2)
    db_session.flush()
    _expect_integrity(db_session, _scan(default_org_id, repo2.id, requested_after_sha="abc"))
    _expect_integrity(db_session, _scan(default_org_id, repo2.id, requested_after_sha="A" * 40))
    _flush_savepoint(db_session, _scan(default_org_id, repo2.id, requested_after_sha=SHA_A))


def test_finding_constraints_and_cascades(db_session: Session, default_org_id: uuid.UUID) -> None:
    r1 = _repo(default_org_id, 10004)
    r2 = _repo(default_org_id, 10005)
    db_session.add_all([r1, r2])
    db_session.flush()

    f1 = _finding(default_org_id, r1.id)
    db_session.add(f1)
    db_session.flush()

    # Duplicate fingerprint on r1 fails; same fingerprint on r2 succeeds
    _expect_integrity(db_session, _finding(default_org_id, r1.id))
    _flush_savepoint(db_session, _finding(default_org_id, r2.id))

    # Ignored requires reason; bad status/severity/evidence length fail
    _expect_integrity(db_session, _finding(default_org_id, r1.id, fp="c" * 64, status="ignored"))
    _expect_integrity(db_session, _finding(default_org_id, r1.id, fp="c" * 64, status="bogus"))
    _expect_integrity(db_session, _finding(default_org_id, r1.id, fp="c" * 64, severity="CRITICAL"))
    _expect_integrity(db_session, _finding(default_org_id, r1.id, fp="c" * 64, evidence="x" * 1001))

    # Repository last_scan_status & audit actions
    r1.last_scan_status = "running"
    db_session.add(
        AuditEvent(
            organization_id=default_org_id,
            action=AuditAction.SCAN_COMPLETED.value,
            target_type="scan",
        )
    )
    db_session.add(
        AuditEvent(
            organization_id=default_org_id,
            action=AuditAction.SCAN_CANCELLED.value,
            target_type="scan",
        )
    )
    db_session.flush()

    _expect_integrity(
        db_session,
        AuditEvent(organization_id=default_org_id, action="scan.bogus"),
    )

    # Delete repository cascades scans, scan_file_errors, findings, finding_history
    scan = _scan(default_org_id, r1.id)
    db_session.add(scan)
    db_session.flush()
    db_session.add(
        ScanFileError(
            organization_id=default_org_id,
            scan_id=scan.id,
            file_path="bad.py",
            code="engine_error",
            message="Error",
        )
    )
    db_session.add(
        FindingHistory(
            organization_id=default_org_id,
            finding_id=f1.id,
            scan_id=scan.id,
            from_status=None,
            to_status="open",
        )
    )
    db_session.flush()

    db_session.delete(r1)
    db_session.flush()
    assert db_session.scalar(select(Scan).where(Scan.repository_id == r1.id)) is None
    assert db_session.scalar(select(Finding).where(Finding.repository_id == r1.id)) is None
    assert (
        db_session.scalar(select(FindingHistory).where(FindingHistory.finding_id == f1.id)) is None
    )
    assert db_session.scalar(select(ScanFileError).where(ScanFileError.scan_id == scan.id)) is None
