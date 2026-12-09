"""Integration tests for ScanLifecycle transitions, completion, failure, and messages."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.repositories.models import Repository
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scanner.types import FileError
from aiscp.scans.lifecycle import FAILURE_MESSAGES, InvalidScanTransition, ScanLifecycle
from aiscp.scans.models import Scan, ScanFailureCode, ScanFileError, ScanMode, ScanState
from aiscp.scans.outcome import FALLBACK_REASONS, ScanOutcome

SHA_A = "a" * 40


def _seed_repo(session: Session, org_id: uuid.UUID, num: int) -> Repository:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"lc-{num}",
        full_name=f"acme/lc-{num}",
        clone_url=f"https://github.com/acme/lc-{num}.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
    )
    session.add(repo)
    session.flush()
    return repo


def _new_scan(session: Session, repo: Repository, requested_mode: ScanMode = ScanMode.FULL) -> Scan:
    scan = Scan(
        id=uuid.uuid7(),
        organization_id=repo.organization_id,
        repository_id=repo.id,
        requested_mode=requested_mode.value,
        status=ScanState.PENDING.value,
        max_attempts=3,
    )
    session.add(scan)
    session.flush()
    return scan


def test_failure_messages_complete_and_static() -> None:
    for code in ScanFailureCode:
        msg = FAILURE_MESSAGES[code]
        assert msg
        assert "{" not in msg


def test_transitions_and_terminal_guards(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _seed_repo(db_session, default_org_id, 601)
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)

    s = _new_scan(db_session, repo)
    lc.transition(s, ScanState.RUNNING, at=t0)
    assert s.started_at == t0
    lc.transition(s, ScanState.PENDING, at=t0 + timedelta(seconds=5))
    assert s.requeued_at == t0 + timedelta(seconds=5)
    lc.transition(s, ScanState.FAILED, at=t0 + timedelta(seconds=10))
    assert s.finished_at == t0 + timedelta(seconds=10)

    with pytest.raises(InvalidScanTransition):
        lc.transition(s, ScanState.RUNNING)
    with pytest.raises(InvalidScanTransition):
        lc.transition(s, ScanState.CANCELLED)


def test_complete_stores_counts_fallback_and_caps_file_errors(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _seed_repo(db_session, default_org_id, 602)
    scan = _new_scan(db_session, repo, requested_mode=ScanMode.INCREMENTAL)
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)
    lc.transition(scan, ScanState.RUNNING, at=t0)

    errors = tuple(
        FileError(path=f"bad_{i}.py", code="engine_error", message="failed") for i in range(250)
    )
    finding = NormalizedFinding(
        fingerprint="d" * 64,
        rule_id="CRY-MD5",
        rule_name="MD5",
        category="cryptography",
        cwe="CWE-327",
        severity="high",
        scanner=SCANNER_NAME,
        file_path="app.py",
        line=1,
        end_line=1,
        description="May indicate MD5.",
        evidence="hashlib.md5(x)",
        remediation="Use SHA-256.",
    )
    outcome = ScanOutcome(
        effective_mode=ScanMode.FULL,
        commit_sha=SHA_A,
        before_sha=None,
        fallback_reason=FALLBACK_REASONS["no_previous_scan"],
        tree_paths=frozenset({"app.py"}),
        scanned_paths=frozenset({"app.py"}),
        deleted_paths=frozenset(),
        active_rule_ids=frozenset({"CRY-MD5"}),
        findings=(finding,),
        file_errors=errors,
        files_skipped=4,
        engine_version="1.0.0",
        ruleset_hash="h" * 64,
        config_snapshot={"min_severity": "low"},
    )
    lc.complete(scan, outcome, at=t0 + timedelta(seconds=20))

    assert scan.status == ScanState.COMPLETED.value
    assert scan.requested_mode == ScanMode.INCREMENTAL.value
    assert scan.mode == ScanMode.FULL.value
    assert scan.fallback_reason == FALLBACK_REASONS["no_previous_scan"]
    assert scan.findings_count == 1
    assert scan.high_count == 1
    assert scan.new_count == 1
    assert scan.files_scanned == 1
    assert scan.files_skipped == 4
    assert scan.error_count == 250

    stored_errs = list(
        db_session.scalars(select(ScanFileError).where(ScanFileError.scan_id == scan.id))
    )
    assert len(stored_errs) == 200

    assert repo.last_scan_status == "completed"
    assert repo.last_scanned_sha == SHA_A
    assert repo.last_scanned_at == scan.finished_at

    audit = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.organization_id == default_org_id,
            AuditEvent.action == AuditAction.SCAN_COMPLETED.value,
        )
    )
    assert audit is not None
    assert audit.actor_user_id is None
    assert audit.metadata_["error_count"] == 250


def test_fail_leaves_counts_null_and_repo_sha_untouched(
    db_session: Session,
    default_org_id: uuid.UUID,
) -> None:
    repo = _seed_repo(db_session, default_org_id, 603)
    repo.last_scanned_sha = SHA_A
    scan = _new_scan(db_session, repo)
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    lc = ScanLifecycle(db_session, clock=lambda: t0)
    lc.transition(scan, ScanState.RUNNING, at=t0)
    lc.fail(scan, ScanFailureCode.GIT_TIMEOUT, at=t0 + timedelta(seconds=5))

    assert scan.status == ScanState.FAILED.value
    assert scan.failure_code == ScanFailureCode.GIT_TIMEOUT.value
    assert scan.failure_reason == FAILURE_MESSAGES[ScanFailureCode.GIT_TIMEOUT]
    assert scan.findings_count is None
    assert scan.new_count is None
    assert scan.files_scanned is None
    assert repo.last_scan_status == "failed"
    assert repo.last_scanned_sha == SHA_A

    audit = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.organization_id == default_org_id,
            AuditEvent.action == AuditAction.SCAN_FAILED.value,
        )
    )
    assert audit is not None
    assert audit.metadata_ == {"scan_id": str(scan.id), "failure_code": "git_timeout"}
