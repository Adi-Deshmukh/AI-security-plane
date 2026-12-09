"""Integration tests for ScanService triggering, deduplication, and removal guard."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings, load_settings
from aiscp.core.errors import ConflictError, NotFoundError
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.identity.models import Organization, User
from aiscp.providers.base import SourceControlProvider
from aiscp.repositories.models import Repository
from aiscp.repositories.service import RepositoryService
from aiscp.scans.lifecycle import ScanLifecycle
from aiscp.scans.models import Scan, ScanFailureCode, ScanMode, ScanState
from aiscp.scans.outcome import ScanOutcome
from aiscp.scans.repository import ScanRepository
from aiscp.scans.service import ScanService

SHA_A = "a" * 40
SHA_B = "b" * 40


@pytest.fixture
def test_settings(valid_env: dict[str, str]) -> Settings:
    return load_settings()


class _UnusedProvider:
    def validate_token(self, token: object) -> Any:  # pragma: no cover - unused in remove
        raise NotImplementedError

    def list_repositories(self, token: object, *, page: int = 1, per_page: int = 30) -> Any:
        raise NotImplementedError

    def get_repository(self, token: object, owner: str, name: str) -> Any:
        raise NotImplementedError

    def get_latest_commit(self, token: object, owner: str, name: str, branch: str) -> Any:
        raise NotImplementedError


def _seed_scope_and_repo(
    session: Session,
    org_id: uuid.UUID,
    *,
    num: int,
    can_read: bool = True,
    create_org: bool = True,
) -> tuple[Scope, Repository]:
    if create_org:
        session.add(Organization(id=org_id, name=f"Org-{num}"))
    user = User(id=uuid.uuid7(), email=f"user-{num}@example.invalid", password_hash="h")
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"repo-{num}",
        full_name=f"acme/repo-{num}",
        clone_url=f"https://github.com/acme/repo-{num}.git",
        default_branch="main",
        connection_status="connected",
        can_read=can_read,
    )
    session.add_all([user, repo])
    session.flush()
    return Scope(organization_id=org_id, user_id=user.id), repo


def test_trigger_dedupe_and_lost_race(
    db_session: Session,
    test_settings: Settings,
    default_org_id: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scope, repo = _seed_scope_and_repo(db_session, default_org_id, num=101, create_org=False)
    svc = ScanService(db_session, test_settings)

    res1 = svc.trigger(scope, repo.id, mode=ScanMode.FULL, request_id="req-1")
    assert res1.created is True
    assert res1.scan.status == ScanState.PENDING.value
    assert res1.scan.requested_mode == ScanMode.FULL.value
    assert res1.scan.max_attempts == test_settings.scan_max_attempts
    assert res1.scan.triggered_by == scope.user_id
    assert repo.last_scan_status == "pending"

    audits = list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.organization_id == default_org_id,
                AuditEvent.action == AuditAction.SCAN_TRIGGERED.value,
            )
        )
    )
    assert len(audits) == 1
    assert audits[0].metadata_ == {"scan_id": str(res1.scan.id), "mode": "full"}

    # Dedupe while pending
    res2 = svc.trigger(scope, repo.id, mode=ScanMode.FULL)
    assert res2.created is False
    assert res2.scan.id == res1.scan.id

    # Simulate lost race: find_active returns None once, triggering UniqueViolation inside savepoint
    real_find_active = ScanRepository.find_active
    calls = 0

    def fake_find_active(self: ScanRepository, repository_id: uuid.UUID) -> Scan | None:
        nonlocal calls
        calls += 1
        if calls == 1:
            return None
        return real_find_active(self, repository_id)

    monkeypatch.setattr(ScanRepository, "find_active", fake_find_active)
    res_race = svc.trigger(scope, repo.id, mode=ScanMode.INCREMENTAL)
    assert res_race.created is False
    assert res_race.scan.id == res1.scan.id

    # Transition to running -> still dedupes without second audit row
    ScanLifecycle(db_session).transition(res1.scan, ScanState.RUNNING)
    db_session.flush()
    res3 = svc.trigger(scope, repo.id, mode=ScanMode.FULL)
    assert res3.created is False
    assert res3.scan.id == res1.scan.id
    assert (
        len(
            list(
                db_session.scalars(
                    select(AuditEvent).where(
                        AuditEvent.organization_id == default_org_id,
                        AuditEvent.action == AuditAction.SCAN_TRIGGERED.value,
                    )
                )
            )
        )
        == 1
    )


def test_trigger_scope_and_permission_checks_and_listing(
    db_session: Session,
    test_settings: Settings,
    default_org_id: uuid.UUID,
) -> None:
    scope, repo = _seed_scope_and_repo(db_session, default_org_id, num=201, create_org=False)
    other_org = uuid.uuid7()
    other_scope, unreadable = _seed_scope_and_repo(
        db_session, other_org, num=202, can_read=False, create_org=True
    )
    svc = ScanService(db_session, test_settings)

    with pytest.raises(NotFoundError):
        svc.trigger(other_scope, repo.id, mode=ScanMode.FULL)
    with pytest.raises(ConflictError, match="cannot read"):
        svc.trigger(other_scope, unreadable.id, mode=ScanMode.FULL)

    # Trigger with explicit requested SHAs and test cross-org get/list plus pagination
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    s1_res = svc.trigger(
        scope,
        repo.id,
        mode=ScanMode.INCREMENTAL,
        before_sha=SHA_A,
        after_sha=SHA_B,
    )
    assert s1_res.scan.requested_before_sha == SHA_A
    assert s1_res.scan.requested_after_sha == SHA_B
    s1_res.scan.created_at = t0
    ScanLifecycle(db_session, clock=lambda: t0 + timedelta(seconds=1)).transition(
        s1_res.scan, ScanState.RUNNING
    )
    ScanLifecycle(db_session, clock=lambda: t0 + timedelta(seconds=2)).fail(
        s1_res.scan, ScanFailureCode.GIT_FAILED
    )

    s2_res = svc.trigger(scope, repo.id, mode=ScanMode.FULL)
    s2_res.scan.created_at = t0 + timedelta(seconds=10)
    db_session.flush()

    with pytest.raises(NotFoundError):
        svc.get(other_scope, s2_res.scan.id)
    assert svc.list_for_repository(other_scope, repo.id) == []

    all_items = svc.list_for_repository(scope, repo.id, limit=10)
    assert [s.id for s in all_items] == [s2_res.scan.id, s1_res.scan.id]
    older = svc.list_for_repository(scope, repo.id, limit=10, before=s2_res.scan.created_at)
    assert [s.id for s in older] == [s1_res.scan.id]


def test_remove_repository_refuses_active_scan_and_cascades_completed(
    db_session: Session,
    test_settings: Settings,
    default_org_id: uuid.UUID,
) -> None:
    scope, repo = _seed_scope_and_repo(db_session, default_org_id, num=301, create_org=False)
    scan_svc = ScanService(db_session, test_settings)
    repo_svc = RepositoryService(
        db_session, test_settings, cast(SourceControlProvider, _UnusedProvider())
    )

    res = scan_svc.trigger(scope, repo.id, mode=ScanMode.FULL)
    with pytest.raises(ConflictError, match="in progress"):
        repo_svc.remove_repository(scope, repo.id)

    lifecycle = ScanLifecycle(db_session)
    lifecycle.transition(res.scan, ScanState.RUNNING)
    lifecycle.complete(
        res.scan,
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

    scan_id = res.scan.id
    repo_id = repo.id
    repo_svc.remove_repository(scope, repo_id)
    db_session.expire_all()
    assert db_session.get(Scan, scan_id) is None
    assert list(db_session.scalars(select(Finding).where(Finding.repository_id == repo_id))) == []
