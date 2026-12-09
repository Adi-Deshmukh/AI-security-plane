"""Integration tests for atomic scan cancellation and race protection."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings, load_settings
from aiscp.core.errors import ConflictError, NotFoundError
from aiscp.core.scope import Scope
from aiscp.identity.models import Organization, User
from aiscp.repositories.models import Repository
from aiscp.scans.lifecycle import InvalidScanTransition, ScanLifecycle
from aiscp.scans.models import ScanFailureCode, ScanFileError, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome
from aiscp.scans.service import ScanService

SHA_A = "a" * 40


@pytest.fixture
def test_settings(valid_env: dict[str, str]) -> Settings:
    return load_settings()


def _seed_scope_and_repo(session: Session, org_id: uuid.UUID, num: int) -> tuple[Scope, Repository]:
    user = User(id=uuid.uuid7(), email=f"cancel-{num}@example.invalid", password_hash="h")
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"cancel-{num}",
        full_name=f"acme/cancel-{num}",
        clone_url=f"https://github.com/acme/cancel-{num}.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
        last_scanned_sha=SHA_A,
    )
    session.add_all([user, repo])
    session.flush()
    return Scope(organization_id=org_id, user_id=user.id), repo


def test_cancel_pending_scan_immediately_and_allow_retrigger(
    db_session: Session,
    test_settings: Settings,
    default_org_id: uuid.UUID,
) -> None:
    scope, repo = _seed_scope_and_repo(db_session, default_org_id, 701)
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    svc = ScanService(db_session, test_settings, clock=lambda: t0)
    trig = svc.trigger(scope, repo.id, mode=ScanMode.FULL)

    res = svc.request_cancel(scope, trig.scan.id, request_id="req-cancel")
    assert res.outcome == "cancelled"
    assert res.scan.status == ScanState.CANCELLED.value
    assert res.scan.cancel_requested_at == t0
    assert res.scan.finished_at == t0
    assert res.scan.cancelled_by == scope.user_id
    assert res.scan.findings_count is None
    assert res.scan.failure_code is None
    assert repo.last_scan_status == "cancelled"
    assert repo.last_scanned_sha == SHA_A

    req_audits = list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.organization_id == default_org_id,
                AuditEvent.action == AuditAction.SCAN_CANCEL_REQUESTED.value,
            )
        )
    )
    fin_audits = list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.organization_id == default_org_id,
                AuditEvent.action == AuditAction.SCAN_CANCELLED.value,
            )
        )
    )
    assert len(req_audits) == 1
    assert req_audits[0].actor_user_id == scope.user_id
    assert len(fin_audits) == 1

    # Idempotent repeat returns already_cancelled with no new audit rows
    repeat = svc.request_cancel(scope, trig.scan.id)
    assert repeat.outcome == "already_cancelled"
    assert (
        len(
            list(
                db_session.scalars(
                    select(AuditEvent).where(
                        AuditEvent.action == AuditAction.SCAN_CANCEL_REQUESTED.value
                    )
                )
            )
        )
        == 1
    )

    # Cancelled scan is terminal -> new trigger succeeds cleanly
    retrig = svc.trigger(scope, repo.id, mode=ScanMode.FULL)
    assert retrig.created is True
    assert retrig.scan.id != trig.scan.id


def test_cancel_running_scan_idempotence_terminal_conflicts_and_cross_org(
    db_session: Session,
    test_settings: Settings,
    default_org_id: uuid.UUID,
) -> None:
    scope, repo = _seed_scope_and_repo(db_session, default_org_id, 702)
    other_org = uuid.uuid7()
    db_session.add(Organization(id=other_org, name="OtherCancel"))
    db_session.flush()
    other_scope = Scope(organization_id=other_org, user_id=scope.user_id)

    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    clock_val = t0
    svc = ScanService(db_session, test_settings, clock=lambda: clock_val)
    lc = ScanLifecycle(db_session, clock=lambda: clock_val)

    trig = svc.trigger(scope, repo.id, mode=ScanMode.FULL)
    lc.transition(trig.scan, ScanState.RUNNING, at=t0)
    db_session.flush()

    with pytest.raises(NotFoundError):
        svc.request_cancel(other_scope, trig.scan.id)

    req1 = svc.request_cancel(scope, trig.scan.id, request_id="r1")
    assert req1.outcome == "cancel_requested"
    assert req1.scan.status == ScanState.RUNNING.value
    assert req1.scan.cancel_requested_at == t0
    assert req1.scan.cancelled_by == scope.user_id

    clock_val = t0 + timedelta(seconds=30)
    req2 = svc.request_cancel(scope, trig.scan.id, request_id="r2")
    assert req2.outcome == "already_requested"
    assert req2.scan.cancel_requested_at == t0

    # DB constraint forbids complete() when cancel_requested_at is set
    def _complete_cancelled() -> None:
        with db_session.begin_nested():
            lc.complete(
                req2.scan,
                ScanOutcome(
                    effective_mode=ScanMode.FULL,
                    commit_sha=SHA_A,
                    before_sha=None,
                    fallback_reason=None,
                    tree_paths=frozenset({"a.py"}),
                    scanned_paths=frozenset({"a.py"}),
                    deleted_paths=frozenset(),
                    active_rule_ids=frozenset(),
                    findings=(),
                    file_errors=(),
                    files_skipped=0,
                    engine_version="1.0.0",
                    ruleset_hash="h" * 64,
                    config_snapshot={},
                ),
            )

    with pytest.raises(IntegrityError):
        _complete_cancelled()

    db_session.expire_all()
    running_row = svc.get(scope, trig.scan.id)
    lc.cancel(running_row, at=t0 + timedelta(seconds=35))
    assert running_row.status == ScanState.CANCELLED.value
    assert running_row.finished_at == t0 + timedelta(seconds=35)
    assert running_row.findings_count is None
    assert (
        list(
            db_session.scalars(select(ScanFileError).where(ScanFileError.scan_id == running_row.id))
        )
        == []
    )
    fin_audit = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.organization_id == default_org_id,
            AuditEvent.action == AuditAction.SCAN_CANCELLED.value,
        )
    )
    assert fin_audit is not None
    assert fin_audit.metadata_["was_running"] is True

    # Completed and failed scans refuse cancellation with ConflictError
    trig2 = svc.trigger(scope, repo.id, mode=ScanMode.FULL)
    lc.transition(trig2.scan, ScanState.RUNNING)
    lc.fail(trig2.scan, ScanFailureCode.GIT_FAILED)
    db_session.flush()
    with pytest.raises(ConflictError, match="already finished"):
        svc.request_cancel(scope, trig2.scan.id)

    # Direct cancel() without cancel_requested_at raises InvalidScanTransition
    trig3 = svc.trigger(scope, repo.id, mode=ScanMode.FULL)
    with pytest.raises(InvalidScanTransition):
        lc.cancel(trig3.scan)


def test_cancel_claim_race_falls_through_to_running_branch(
    db_session: Session,
    test_settings: Settings,
    default_org_id: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scope, repo = _seed_scope_and_repo(db_session, default_org_id, 703)
    svc = ScanService(db_session, test_settings)
    trig = svc.trigger(scope, repo.id, mode=ScanMode.FULL)

    # Transition scan to RUNNING between the caller's trigger and request_cancel's pending UPDATE
    ScanLifecycle(db_session).transition(trig.scan, ScanState.RUNNING)
    db_session.flush()

    res = svc.request_cancel(scope, trig.scan.id)
    assert res.outcome == "cancel_requested"
    assert res.scan.status == ScanState.RUNNING.value
    assert res.scan.cancel_requested_at is not None
