"""AuditService and append-only audit storage against the real ``aiscp_test`` database."""

import uuid
from collections.abc import Iterator

import pytest
import structlog
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.audit.repository import AuditRepository
from aiscp.audit.service import AuditService
from aiscp.core.scope import Scope


@pytest.fixture
def _clear_contextvars() -> Iterator[None]:
    structlog.contextvars.clear_contextvars()
    yield
    structlog.contextvars.clear_contextvars()


def _only_event(session: Session) -> AuditEvent:
    return session.execute(select(AuditEvent)).scalars().one()


@pytest.mark.usefixtures("_clear_contextvars")
def test_record_inserts_a_row(db_session: Session, default_org_id: uuid.UUID) -> None:
    actor = uuid.uuid7()
    AuditService(db_session).record(
        organization_id=default_org_id,
        action=AuditAction.CREDENTIAL_SET,
        actor_user_id=actor,
        target_type="credential",
        target_id="github_pat",
        metadata={"kind": "github_pat", "last4": "abcd"},
        request_id="req-1",
    )
    db_session.flush()

    event = _only_event(db_session)
    assert event.organization_id == default_org_id
    assert event.actor_user_id == actor
    assert event.action == "credential.set"
    assert event.target_type == "credential"
    assert event.target_id == "github_pat"
    assert event.metadata_ == {"kind": "github_pat", "last4": "abcd"}
    assert event.request_id == "req-1"
    assert event.created_at is not None


@pytest.mark.usefixtures("_clear_contextvars")
def test_record_defaults(db_session: Session, default_org_id: uuid.UUID) -> None:
    AuditService(db_session).record(organization_id=default_org_id, action="auth.logout")
    db_session.flush()
    event = _only_event(db_session)
    assert event.metadata_ == {}
    assert event.actor_user_id is None
    assert event.request_id is None


@pytest.mark.usefixtures("_clear_contextvars")
def test_record_takes_request_id_from_structlog_context(
    db_session: Session, default_org_id: uuid.UUID
) -> None:
    structlog.contextvars.bind_contextvars(request_id="ctx-req-42")
    AuditService(db_session).record(organization_id=default_org_id, action="auth.logout")
    db_session.flush()
    assert _only_event(db_session).request_id == "ctx-req-42"


@pytest.mark.usefixtures("_clear_contextvars")
def test_record_accepts_a_scope(db_session: Session, default_org_id: uuid.UUID) -> None:
    user = uuid.uuid7()
    AuditService(db_session).record(
        organization_id=Scope(organization_id=default_org_id, user_id=user),
        action=AuditAction.AI_CONFIG_UPDATED,
    )
    db_session.flush()
    event = _only_event(db_session)
    assert event.organization_id == default_org_id
    assert event.actor_user_id == user


def test_record_rejects_unknown_action(db_session: Session, default_org_id: uuid.UUID) -> None:
    with pytest.raises(ValueError, match="action"):
        AuditService(db_session).record(organization_id=default_org_id, action="auth.hacked")


@pytest.mark.parametrize(
    "metadata",
    [
        {"password": "x"},
        {"github_token": "x"},
        {"Client_Secret": "x"},
        {"api_key": "x"},
        {"apiKey": "x"},
        {"Authorization": "x"},
        {"session_cookie": "x"},
        {"csrf": "x"},
        {"private_key": "x"},
        {"passwd": "x"},
        {"nested": {"inner": {"token": "x"}}},
        {"items": [{"secret": "x"}]},
    ],
)
def test_record_rejects_secret_looking_metadata_keys(
    db_session: Session, default_org_id: uuid.UUID, metadata: dict[str, object]
) -> None:
    with pytest.raises(ValueError, match="metadata"):
        AuditService(db_session).record(
            organization_id=default_org_id, action="credential.set", metadata=metadata
        )
    assert db_session.execute(select(AuditEvent)).first() is None


def test_rejection_message_does_not_echo_the_value(
    db_session: Session, default_org_id: uuid.UUID
) -> None:
    with pytest.raises(ValueError, match="metadata") as excinfo:
        AuditService(db_session).record(
            organization_id=default_org_id,
            action="credential.set",
            metadata={"token": "ghp_supersecretvalue123"},
        )
    assert "ghp_supersecretvalue123" not in str(excinfo.value)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET action = 'auth.logout'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ],
)
def test_audit_events_are_append_only(
    db_session: Session, default_org_id: uuid.UUID, statement: str
) -> None:
    AuditService(db_session).record(organization_id=default_org_id, action="auth.login.succeeded")
    db_session.flush()

    with pytest.raises(DBAPIError, match="append-only"), db_session.begin_nested():
        db_session.execute(text(statement))

    assert _only_event(db_session).action == "auth.login.succeeded"


def test_repository_exposes_add_only() -> None:
    public = {name for name in dir(AuditRepository) if not name.startswith("_")}
    assert public == {"add"}
