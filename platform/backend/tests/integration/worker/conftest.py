"""Committed PostgreSQL fixtures for worker queue and runner integration tests."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import delete, or_, select, text

from aiscp.audit.models import AuditEvent
from aiscp.core.config import Settings, load_settings
from aiscp.core.db import SessionFactory, create_db_engine
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.identity.models import User
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan

_REPO_SEQ = itertools.count(90000)


@pytest.fixture
def worker_settings(valid_env: dict[str, str], test_database_url: str) -> Settings:
    return load_settings(database_url=test_database_url)


@pytest.fixture
def committed_session_factory(
    migrated_database: str,
) -> Iterator[SessionFactory]:
    """Provide a real committing SessionFactory bound to migrated ``aiscp_test``."""
    engine = create_db_engine(migrated_database)
    try:
        yield SessionFactory(engine)
    finally:
        engine.dispose()


@pytest.fixture
def committed_repository(
    committed_session_factory: SessionFactory,
    default_org_id: uuid.UUID,
) -> Iterator[Callable[..., tuple[Scope, Repository]]]:
    """Create committed repositories under ``default_org_id`` and clean up non-audit rows."""
    created_repo_ids: list[uuid.UUID] = []
    created_user_ids: list[uuid.UUID] = []

    def _create(
        *,
        owner: str = "acme",
        name: str | None = None,
        can_read: bool = True,
        default_branch: str = "main",
    ) -> tuple[Scope, Repository]:
        seq = next(_REPO_SEQ)
        repo_name = name or f"worker-repo-{seq}"
        user_id = uuid.uuid7()
        repo_id = uuid.uuid7()
        with committed_session_factory() as session:
            user = User(
                id=user_id,
                email=f"worker-{seq}@example.invalid",
                password_hash="not-a-hash",
            )
            repo = Repository(
                id=repo_id,
                organization_id=default_org_id,
                provider="github",
                provider_repo_id=seq,
                owner=owner,
                name=repo_name,
                full_name=f"{owner}/{repo_name}",
                clone_url=f"https://github.com/{owner}/{repo_name}.git",
                default_branch=default_branch,
                connection_status="connected",
                can_read=can_read,
            )
            session.add_all([user, repo])
            session.commit()
        created_repo_ids.append(repo_id)
        created_user_ids.append(user_id)
        return Scope(organization_id=default_org_id, user_id=user_id), repo

    try:
        yield _create
    finally:
        if created_repo_ids or created_user_ids:
            with committed_session_factory() as session:
                scan_ids: list[uuid.UUID] = []
                if created_repo_ids:
                    scan_ids = list(
                        session.scalars(
                            select(Scan.id).where(Scan.repository_id.in_(created_repo_ids))
                        )
                    )
                    session.execute(
                        delete(Finding).where(Finding.repository_id.in_(created_repo_ids))
                    )
                    session.execute(delete(Scan).where(Scan.repository_id.in_(created_repo_ids)))
                    session.execute(delete(Repository).where(Repository.id.in_(created_repo_ids)))
                target_ids = [str(rid) for rid in created_repo_ids] + [str(sid) for sid in scan_ids]
                if target_ids or created_user_ids:
                    clauses = []
                    if target_ids:
                        clauses.append(AuditEvent.target_id.in_(target_ids))
                    if created_user_ids:
                        clauses.append(AuditEvent.actor_user_id.in_(created_user_ids))
                    session.execute(
                        text("ALTER TABLE audit_events DISABLE TRIGGER audit_events_append_only")
                    )
                    try:
                        session.execute(delete(AuditEvent).where(or_(*clauses)))
                        # Auto-remediation (quick 261209-aut) writes remediation.* audit events
                        # during scan finalize; they target remediation ids, not repo/scan ids,
                        # so remove them with the rest of this fixture's committed rows.
                        session.execute(
                            delete(AuditEvent).where(AuditEvent.action.like("remediation.%"))
                        )
                    finally:
                        session.execute(
                            text("ALTER TABLE audit_events ENABLE TRIGGER audit_events_append_only")
                        )
                if created_user_ids:
                    session.execute(delete(User).where(User.id.in_(created_user_ids)))
                session.commit()
