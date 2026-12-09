"""API tests for the GitHub Actions push endpoint ``POST /api/v1/ci/push`` (quick 261210-1uq).

The endpoint authenticates with the per-repository bearer trigger token only: no session, no
CSRF token and no Origin header (GitHub Actions' curl sends none).
"""

from __future__ import annotations

import secrets
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.ci.service import hash_trigger_token
from aiscp.core.config import Settings
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID
from aiscp.identity.models import Organization
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan
from tests.api.conftest import BASE_URL, SettingsFactory

PUBLIC_HOST = "scan-hooks.example.com"
PUSH = "/api/v1/ci/push"
BEFORE = "a" * 40
AFTER = "b" * 40
ZERO = "0" * 40


@pytest.fixture
def api_settings(make_settings: SettingsFactory, migrated_database: str) -> Settings:
    return make_settings(public_base_url=f"https://{PUBLIC_HOST}")


@pytest.fixture
def bare_client(app: FastAPI) -> TestClient:
    """No cookies, no CSRF header and no Origin header, like curl in a GitHub runner."""
    return TestClient(app, base_url=BASE_URL)


def _repo(
    db: Session,
    org_id: uuid.UUID = DEFAULT_ORGANIZATION_ID,
    *,
    num: int = 9401,
    last_scanned_sha: str | None = "c" * 40,
) -> tuple[Repository, str]:
    token = secrets.token_urlsafe(32)
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"svc{num}",
        full_name=f"acme/svc{num}",
        clone_url=f"https://github.com/acme/svc{num}.git",
        default_branch="main",
        connection_status="connected",
        can_read=True,
        last_scanned_sha=last_scanned_sha,
        last_scan_status="completed" if last_scanned_sha else "not_scanned",
        ci_status="installed",
        ci_token_hash=hash_trigger_token(token),
        ci_token_last4=token[-4:],
    )
    db.add(repo)
    db.commit()
    return repo, token


def _push(
    client: TestClient,
    token: str | None,
    *,
    before: str = BEFORE,
    after: str = AFTER,
    ref: str = "refs/heads/main",
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> Any:
    sent = dict(headers or {})
    if token is not None:
        sent["Authorization"] = f"Bearer {token}"
    body: dict[str, Any] = {"before": before, "after": after, "ref": ref, **(extra or {})}
    return client.post(PUSH, json=body, headers=sent)


def _scans(db: Session, repo: Repository) -> list[Scan]:
    return list(db.scalars(select(Scan).where(Scan.repository_id == repo.id)))


def test_valid_token_queues_incremental_scan_as_system_actor(
    bare_client: TestClient, db_session: Session
) -> None:
    repo, token = _repo(db_session)
    response = _push(bare_client, token)
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert token not in response.text
    scans = _scans(db_session, repo)
    assert len(scans) == 1
    scan = scans[0]
    assert str(scan.id) == body["scan_id"]
    assert scan.requested_mode == "incremental"
    assert scan.triggered_by is None
    # Diff from the last scanned commit to the branch head at run time (coalescing-safe).
    assert scan.requested_before_sha is None
    assert scan.requested_after_sha is None
    event = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.action == AuditAction.SCAN_TRIGGERED.value,
            AuditEvent.target_id == str(scan.id),
        )
    ).one()
    assert event.actor_user_id is None
    assert event.metadata_["source"] == "ci_push"


def test_push_while_scan_active_coalesces(bare_client: TestClient, db_session: Session) -> None:
    repo, token = _repo(db_session)
    first = _push(bare_client, token).json()
    second = _push(bare_client, token, before=AFTER, after="d" * 40)
    assert second.status_code == 202
    assert second.json() == {"status": "coalesced", "scan_id": first["scan_id"]}
    assert len(_scans(db_session, repo)) == 1


@pytest.mark.parametrize(
    "authorization",
    [None, "", "Bearer ", "Basic dXNlcjpwYXNz", "Bearer not-the-token-but-long-enough-0123456789"],
)
def test_missing_or_wrong_token_is_401(
    bare_client: TestClient, db_session: Session, authorization: str | None
) -> None:
    repo, _token = _repo(db_session)
    headers = {} if authorization is None else {"Authorization": authorization}
    response = _push(bare_client, None, headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert _scans(db_session, repo) == []


def test_unauthenticated_invalid_body_is_401_not_422(bare_client: TestClient) -> None:
    response = bare_client.post(PUSH, json={"unexpected": True})
    assert response.status_code == 401


def test_token_only_triggers_its_own_repository(
    bare_client: TestClient, db_session: Session
) -> None:
    other_org = uuid.uuid7()
    db_session.add(Organization(id=other_org, name="other-org"))
    db_session.commit()
    mine, _my_token = _repo(db_session)
    theirs, their_token = _repo(db_session, other_org, num=9402)
    response = _push(bare_client, their_token)
    assert response.status_code == 202
    assert _scans(db_session, mine) == []
    (scan,) = _scans(db_session, theirs)
    assert scan.organization_id == other_org


def test_non_default_ref_is_ignored(bare_client: TestClient, db_session: Session) -> None:
    repo, token = _repo(db_session)
    for ref in ("refs/heads/feature/x", "refs/tags/v1.0", "refs/heads/main-old"):
        response = _push(bare_client, token, ref=ref)
        assert response.status_code == 202
        assert response.json() == {"status": "ignored", "scan_id": None}
    assert _scans(db_session, repo) == []


def test_branch_deletion_push_is_ignored(bare_client: TestClient, db_session: Session) -> None:
    repo, token = _repo(db_session)
    assert _push(bare_client, token, after=ZERO).json()["status"] == "ignored"
    assert _scans(db_session, repo) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("before", "abc"),
        ("after", "B" * 40),
        ("after", "g" * 40),
        ("before", "a" * 41),
        ("ref", ""),
        ("ref", "heads/main"),
        ("ref", "refs/heads/" + "x" * 300),
        ("ref", "refs/heads/ma in"),
    ],
)
def test_bad_body_is_422(
    bare_client: TestClient, db_session: Session, field: str, value: str
) -> None:
    repo, token = _repo(db_session)
    values = {"before": BEFORE, "after": AFTER, "ref": "refs/heads/main", field: value}
    response = _push(
        bare_client, token, before=values["before"], after=values["after"], ref=values["ref"]
    )
    assert response.status_code == 422
    assert _scans(db_session, repo) == []


def test_extra_body_field_is_422(bare_client: TestClient, db_session: Session) -> None:
    _repo_row, token = _repo(db_session)
    assert _push(bare_client, token, extra={"mode": "full"}).status_code == 422


def test_first_push_of_branch_runs_full_scan(bare_client: TestClient, db_session: Session) -> None:
    repo, token = _repo(db_session)
    assert _push(bare_client, token, before=ZERO).status_code == 202
    (scan,) = _scans(db_session, repo)
    assert scan.requested_mode == "full"


def test_never_scanned_repository_runs_full_scan(
    bare_client: TestClient, db_session: Session
) -> None:
    repo, token = _repo(db_session, last_scanned_sha=None)
    assert _push(bare_client, token).status_code == 202
    (scan,) = _scans(db_session, repo)
    assert scan.requested_mode == "full"


def test_push_needs_no_csrf_and_accepts_foreign_origin(
    bare_client: TestClient, db_session: Session
) -> None:
    _repo_row, token = _repo(db_session)
    response = _push(bare_client, token, headers={"Origin": "https://evil.example"})
    assert response.status_code == 202


def test_public_tunnel_host_reaches_only_the_push_endpoint(
    app: FastAPI, db_session: Session
) -> None:
    _repo_row, token = _repo(db_session)
    tunnel = TestClient(app, base_url=f"https://{PUBLIC_HOST}")
    assert _push(tunnel, token).status_code == 202
    assert tunnel.get("/api/v1/health/live").status_code == 400
    # Unsafe methods meet the origin check (403) before the host check (400).
    assert tunnel.post("/api/v1/auth/login", json={}).status_code == 403
    login_from_allowed_origin = tunnel.post(
        "/api/v1/auth/login", json={}, headers={"Origin": "http://localhost:3000"}
    )
    assert login_from_allowed_origin.status_code == 400
