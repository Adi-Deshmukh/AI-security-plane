"""API tests for installing the GitHub Actions push trigger (quick 261210-1uq)."""

from __future__ import annotations

import hashlib
import io
import sys
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import AnyHttpUrl, SecretStr
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.ci.router import get_github_ci_client
from aiscp.ci.service import CiInstallService
from aiscp.ci.workflow import SECRET_NAME, WORKFLOW_PATH, render_workflow
from aiscp.core.config import Settings
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID, Scope
from aiscp.identity.models import Organization, User
from aiscp.main import create_app
from aiscp.repositories.models import Repository
from aiscp.settings.service import CredentialService
from tests.api.conftest import CSRF_HEADER, SettingsFactory, login, make_client, override_db
from tests.ci_fakes import NAME, OWNER, FakeCiGitHub, blob_sha

PUBLIC_URL = "https://scan-hooks.example.com"
PAT = "ghp_ciinstalltesttoken0123456789abcdefgh"


@pytest.fixture
def api_settings(make_settings: SettingsFactory, migrated_database: str) -> Settings:
    return make_settings(public_base_url=PUBLIC_URL)


@pytest.fixture
def github() -> FakeCiGitHub:
    return FakeCiGitHub()


def _put_pat(db: Session, settings: Settings, admin: User) -> None:
    CredentialService(db, settings).put(
        Scope(organization_id=DEFAULT_ORGANIZATION_ID, user_id=admin.id),
        "github_pat",
        SecretStr(PAT),
    )
    db.commit()


@pytest.fixture
def ci_client(
    app: FastAPI,
    logged_in_client: TestClient,
    github: FakeCiGitHub,
    db_session: Session,
    api_settings: Settings,
    admin: User,
) -> TestClient:
    app.dependency_overrides[get_github_ci_client] = github.client
    _put_pat(db_session, api_settings, admin)
    return logged_in_client


def _repo(
    db: Session,
    org_id: uuid.UUID = DEFAULT_ORGANIZATION_ID,
    *,
    num: int = 9301,
    can_write: bool | None = None,
    default_branch: str = "main",
) -> Repository:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner=OWNER,
        name=NAME,
        full_name=f"{OWNER}/{NAME}",
        clone_url=f"https://github.com/{OWNER}/{NAME}.git",
        default_branch=default_branch,
        connection_status="connected",
        can_read=True,
        can_write=can_write,
    )
    db.add(repo)
    db.commit()
    return repo


def _install_url(repo: Repository) -> str:
    return f"/api/v1/repositories/{repo.id}/ci/install"


def _expected_workflow() -> bytes:
    return render_workflow(AnyHttpUrl(PUBLIC_URL), "main").encode("utf-8")


def test_install_creates_workflow_and_sealed_secret(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session, admin: User
) -> None:
    repo = _repo(db_session)
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["workflow"] == "created"
    out = body["repository"]
    assert out["ci_status"] == "installed"
    assert out["ci_error"] is None
    assert out["ci_installed_at"] is not None
    assert "ci_token_hash" not in out

    assert github.files[("main", WORKFLOW_PATH)] == _expected_workflow()
    assert len(github.commits) == 1
    assert github.commits[0]["message"] == "ci: AI Security Control Plane push trigger"
    assert "sha" not in github.commits[0]  # a create, not an update

    trigger = github.decrypt_secret(SECRET_NAME)
    assert len(trigger) >= 40
    assert trigger not in response.text
    assert out["ci_token_last4"] == trigger[-4:]
    db_session.refresh(repo)
    assert repo.ci_token_hash == hashlib.sha256(trigger.encode()).digest()

    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.action == AuditAction.REPOSITORY_CI_INSTALLED.value)
    ).all()
    assert len(events) == 1
    assert events[0].actor_user_id == admin.id
    assert events[0].target_id == str(repo.id)
    assert events[0].metadata_["workflow_change"] == "created"


def test_reinstall_with_identical_content_rotates_token_without_commit(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    repo = _repo(db_session)
    assert ci_client.post(_install_url(repo)).status_code == 200
    first = github.decrypt_secret(SECRET_NAME)
    second_response = ci_client.post(_install_url(repo))
    assert second_response.status_code == 200
    assert second_response.json()["workflow"] == "unchanged"
    second = github.decrypt_secret(SECRET_NAME)
    assert len(github.commits) == 1
    assert first != second
    db_session.refresh(repo)
    assert repo.ci_token_hash == hashlib.sha256(second.encode()).digest()


def test_changed_workflow_is_updated_against_its_blob_sha(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    stale = b"# an older version of the managed workflow\n"
    github.files[("main", WORKFLOW_PATH)] = stale
    repo = _repo(db_session)
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 200, response.text
    assert response.json()["workflow"] == "updated"
    assert github.commits[-1]["sha"] == blob_sha(stale)
    assert github.files[("main", WORKFLOW_PATH)] == _expected_workflow()


def test_install_without_public_url_is_409(
    ci_client: TestClient,
    github: FakeCiGitHub,
    db_session: Session,
    api_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_settings, "public_base_url", None)
    repo = _repo(db_session)
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 409
    assert response.json()["code"] == "public_url_not_configured"
    assert github.calls == []


def test_install_refused_when_token_cannot_write(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    repo = _repo(db_session, can_write=False)
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 409
    assert response.json()["code"] == "repository_not_writable"
    assert github.calls == []
    db_session.refresh(repo)
    assert repo.ci_status == "not_installed"


def test_install_without_github_token_is_409(
    app: FastAPI, logged_in_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    app.dependency_overrides[get_github_ci_client] = github.client
    repo = _repo(db_session)
    response = logged_in_client.post(_install_url(repo))
    assert response.status_code == 409
    assert response.json()["code"] == "github_token_not_configured"
    assert github.calls == []


def test_workflow_commit_failure_marks_failed_and_keeps_new_token_hash(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    github.fail["contents_put"] = 403
    repo = _repo(db_session)
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 403
    assert response.json()["code"] == "github_permission_denied"
    assert "workflow" in response.json()["detail"]
    db_session.expire_all()
    stored = db_session.get(Repository, repo.id)
    assert stored is not None
    assert stored.ci_status == "failed"
    assert stored.ci_error == "github_permission_denied"
    # GitHub already holds the rotated secret, so its hash is kept for the push endpoint.
    trigger = github.decrypt_secret(SECRET_NAME)
    assert stored.ci_token_hash == hashlib.sha256(trigger.encode()).digest()


def test_provider_outage_marks_failed_without_token(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    github.fail["public_key"] = 500
    repo = _repo(db_session)
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 502
    assert response.json()["code"] == "github_unavailable"
    db_session.expire_all()
    stored = db_session.get(Repository, repo.id)
    assert stored is not None
    assert stored.ci_status == "failed"
    assert stored.ci_error == "github_unavailable"
    assert stored.ci_token_hash is None
    assert github.secrets == {}


def test_other_tenant_repository_is_404(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    other = uuid.uuid7()
    db_session.add(Organization(id=other, name="other-org"))
    db_session.commit()
    repo = _repo(db_session, other, num=9302)
    assert ci_client.post(_install_url(repo)).status_code == 404
    assert github.calls == []


def test_install_requires_csrf_and_session(
    app: FastAPI, ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    repo = _repo(db_session)
    token = ci_client.headers.pop(CSRF_HEADER)
    try:
        assert ci_client.post(_install_url(repo)).status_code == 403
    finally:
        ci_client.headers[CSRF_HEADER] = token
    assert make_client(app).post(_install_url(repo)).status_code == 401
    assert github.calls == []


def test_raw_trigger_token_never_stored_or_logged(
    make_settings: SettingsFactory,
    migrated_database: str,
    db_session: Session,
    admin: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_logs = io.StringIO()
    monkeypatch.setattr(sys, "stderr", captured_logs)
    settings = make_settings(log_level="DEBUG", public_base_url=PUBLIC_URL)
    app = create_app(settings)
    override_db(app, db_session)
    github = FakeCiGitHub()
    app.dependency_overrides[get_github_ci_client] = github.client
    _put_pat(db_session, settings, admin)
    client = make_client(app)
    login(client)
    repo = _repo(db_session)

    response = client.post(_install_url(repo))
    assert response.status_code == 200, response.text
    trigger = github.decrypt_secret(SECRET_NAME)

    logs = captured_logs.getvalue()
    assert "ci.install.succeeded" in logs
    assert trigger not in logs
    assert PAT not in logs
    for table in ("repositories", "audit_events"):
        hits = db_session.execute(
            text(f"SELECT count(*) FROM {table} t WHERE row_to_json(t)::text LIKE :p"),  # noqa: S608
            {"p": f"%{trigger}%"},
        ).scalar_one()
        assert hits == 0, table


# -- quick 261210-1uq live bug: a dropped connection on the workflow commit ---------------------


def test_dropped_workflow_commit_is_retried_and_installs(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    """Live dev run: one RemoteProtocolError on the PUT marked the repo failed with no retry."""
    repo = _repo(db_session)
    github.drop_puts = 1
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 200, response.text
    assert response.json()["repository"]["ci_status"] == "installed"
    assert github.files[("main", WORKFLOW_PATH)] == _expected_workflow()
    assert len(github.commits) == 1


def test_dropped_response_after_commit_does_not_commit_twice(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    repo = _repo(db_session)
    github.drop_puts = 1
    github.drop_lands = True
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 200, response.text
    assert response.json()["repository"]["ci_status"] == "installed"
    assert len(github.commits) == 1  # the re-read saw the landed write; no second commit


def test_persistent_connection_drops_still_mark_failed(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session
) -> None:
    repo = _repo(db_session)
    github.drop_puts = 10
    response = ci_client.post(_install_url(repo))
    assert response.status_code == 502, response.text
    db_session.refresh(repo)
    assert repo.ci_status == "failed"
    assert github.commits == []


def test_refresh_workflow_repoints_installed_workflow_without_rotating_token(
    ci_client: TestClient,
    github: FakeCiGitHub,
    db_session: Session,
    api_settings: Settings,
) -> None:
    """Quick 261210-3ng: a new tunnel URL reaches installed workflows; the token is kept."""
    repo = _repo(db_session)
    assert ci_client.post(_install_url(repo)).status_code == 200
    token_before = github.decrypt_secret(SECRET_NAME)
    commits_before = len(github.commits)
    scope = Scope(organization_id=DEFAULT_ORGANIZATION_ID, user_id=uuid.UUID(int=0))

    same = CiInstallService(db_session, api_settings, github.client())
    assert same.refresh_workflow(scope, repo.id) == "unchanged"
    assert len(github.commits) == commits_before

    new_url = "https://new-tunnel.example.com"
    moved_settings = api_settings.model_copy(update={"public_base_url": AnyHttpUrl(new_url)})
    moved = CiInstallService(db_session, moved_settings, github.client())
    assert moved.refresh_workflow(scope, repo.id) == "updated"
    assert github.files[("main", WORKFLOW_PATH)] == render_workflow(
        AnyHttpUrl(new_url), "main"
    ).encode("utf-8")
    assert github.decrypt_secret(SECRET_NAME) == token_before


def test_refresh_workflow_ignores_repositories_not_installed(
    ci_client: TestClient, github: FakeCiGitHub, db_session: Session, api_settings: Settings
) -> None:
    repo = _repo(db_session)
    scope = Scope(organization_id=DEFAULT_ORGANIZATION_ID, user_id=uuid.UUID(int=0))
    service = CiInstallService(db_session, api_settings, github.client())
    assert service.refresh_workflow(scope, repo.id) is None
    assert github.commits == []
