"""Integration tests for RepositoryService against real PostgreSQL."""

import uuid
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction, AuditEvent
from aiscp.core.config import Settings
from aiscp.core.errors import (
    BadGatewayError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    TooManyRequestsError,
)
from aiscp.core.scope import Scope
from aiscp.identity.models import Organization, User
from aiscp.identity.service import AdminBootstrapService
from aiscp.providers.base import (
    GitHubTokenValidation,
    ProviderAuthError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderRateLimitedError,
    ProviderUnavailableError,
    RemoteCommit,
    RemoteRepository,
)
from aiscp.repositories.schemas import RepositoryCreate
from aiscp.repositories.service import RepositoryService
from aiscp.settings.service import CredentialService
from tests.api.conftest import make_settings as _unused_type  # noqa: F401


class FakeProvider:
    def __init__(
        self,
        *,
        repos: list[RemoteRepository] | None = None,
        commits: dict[tuple[str, str, str], RemoteCommit] | None = None,
        validation: GitHubTokenValidation | None = None,
        auth_error: bool = False,
        permission_error: bool = False,
        not_found_error: bool = False,
        rate_limited: bool = False,
    ) -> None:
        self.repos = repos or [
            RemoteRepository(
                provider="github",
                provider_repo_id=1001,
                owner="acme",
                name="payments",
                full_name="acme/payments",
                clone_url="https://github.com/acme/payments.git",
                html_url="https://github.com/acme/payments",
                default_branch="main",
                is_private=True,
                can_read=True,
                can_write=True,
            ),
            RemoteRepository(
                provider="github",
                provider_repo_id=1002,
                owner="acme",
                name="readonly-lib",
                full_name="acme/readonly-lib",
                clone_url="https://github.com/acme/readonly-lib.git",
                html_url="https://github.com/acme/readonly-lib",
                default_branch="develop",
                is_private=False,
                can_read=True,
                can_write=False,
            ),
        ]
        self.commits = commits or {
            ("acme", "payments", "main"): RemoteCommit(
                sha="a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
                message="chore: update deps",
                author="Alice",
                committed_at=datetime(2026, 12, 8, 9, 0, 0, tzinfo=UTC),
            )
        }
        self.validation = validation or GitHubTokenValidation(
            valid=True,
            status="valid",
            login="alice",
            token_type="fine_grained",
            expires_at=datetime(2027, 1, 1, 0, 0, 0, tzinfo=UTC),
        )
        self.auth_error = auth_error
        self.permission_error = permission_error
        self.not_found_error = not_found_error
        self.rate_limited = rate_limited
        self.commit_error: Exception | None = None

    def _maybe_rate_limit(self) -> None:
        if self.rate_limited:
            raise ProviderRateLimitedError(retry_after=30)

    def validate_token(self, token: SecretStr) -> GitHubTokenValidation:
        assert token.get_secret_value()
        self._maybe_rate_limit()
        return self.validation

    def list_repositories(
        self, token: SecretStr, *, query: str | None = None, max_pages: int = 5
    ) -> list[RemoteRepository]:
        del max_pages
        assert token.get_secret_value()
        self._maybe_rate_limit()
        if self.auth_error:
            raise ProviderAuthError("GitHub rejected the configured token.")
        if self.permission_error:
            raise ProviderPermissionError("GitHub denied access.")
        if query and query.strip():
            needle = query.strip().lower()
            return [r for r in self.repos if needle in r.full_name.lower()]
        return list(self.repos)

    def get_repository_by_id(self, token: SecretStr, provider_repo_id: int) -> RemoteRepository:
        assert token.get_secret_value()
        self._maybe_rate_limit()
        if self.auth_error:
            raise ProviderAuthError("GitHub rejected the configured token.")
        if self.permission_error:
            raise ProviderPermissionError("GitHub denied access.")
        if self.not_found_error:
            raise ProviderNotFoundError("Repository not found.")
        for repo in self.repos:
            if repo.provider_repo_id == provider_repo_id:
                return repo
        raise ProviderNotFoundError("Repository not found.")

    def get_repository_by_name(self, token: SecretStr, owner: str, name: str) -> RemoteRepository:
        assert token.get_secret_value()
        if self.auth_error:
            raise ProviderAuthError("GitHub rejected the configured token.")
        if self.permission_error:
            raise ProviderPermissionError("GitHub denied access.")
        if self.not_found_error:
            raise ProviderNotFoundError("Repository not found.")
        full = f"{owner}/{name}".lower()
        for repo in self.repos:
            if repo.full_name.lower() == full:
                return repo
        raise ProviderNotFoundError("Repository not found.")

    def get_latest_commit(
        self, token: SecretStr, owner: str, name: str, branch: str
    ) -> RemoteCommit | None:
        assert token.get_secret_value()
        if self.commit_error is not None:
            raise self.commit_error
        return self.commits.get((owner, name, branch))


@pytest.fixture
def svc_settings(test_database_url: str) -> Settings:
    import base64
    import os

    key = base64.b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        _env_file=None,
        env="test",
        database_url=test_database_url,  # type: ignore[arg-type]
        encryption_keys=f"k1:{key}",  # type: ignore[arg-type]
        active_key_id="k1",
        session_secret="integration-test-session-secret-0123456789",  # type: ignore[arg-type]
    )


@pytest.fixture
def actor_scope(db_session: Session, default_org_id: uuid.UUID) -> Scope:
    user: User = AdminBootstrapService(db_session).create_admin(
        "repo-svc@example.com", "very-long-passphrase-1234"
    )
    db_session.flush()
    return Scope(organization_id=default_org_id, user_id=user.id)


def test_validate_token_states_and_audit(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    service = RepositoryService(db_session, svc_settings, FakeProvider())
    missing = service.validate_github_token(actor_scope)
    assert missing.configured is False
    assert missing.valid is False
    assert missing.status == "not_configured"

    CredentialService(db_session, svc_settings).put(
        actor_scope, "github_pat", SecretStr("github_pat_0123456789abcdef0123456789")
    )
    valid = service.validate_github_token(actor_scope)
    assert valid.configured is True
    assert valid.decryptable is True
    assert valid.valid is True
    assert valid.login == "alice"
    assert valid.token_type == "fine_grained"

    actions = list(db_session.scalars(select(AuditEvent.action)))
    assert AuditAction.GITHUB_TOKEN_VALIDATED.value in actions


def test_discovery_import_sync_search_and_remove(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    CredentialService(db_session, svc_settings).put(
        actor_scope, "github_pat", SecretStr("ghp_0123456789abcdef0123456789abcdef")
    )
    provider = FakeProvider()
    service = RepositoryService(db_session, svc_settings, provider)

    available = service.list_available_github_repositories(actor_scope)
    assert available.total == 2
    assert all(not item.already_added for item in available.items)

    added = service.add_repository(actor_scope, RepositoryCreate(provider_repo_id=1001))
    assert added.full_name == "acme/payments"
    assert added.default_branch == "main"
    assert added.can_read is True
    assert added.can_write is True
    assert added.last_commit is not None
    assert added.last_commit.sha == "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"
    assert added.last_scan_status == "not_scanned"
    assert added.connection_status == "connected"

    # Duplicate import is rejected
    with pytest.raises(ConflictError):
        service.add_repository(actor_scope, RepositoryCreate(full_name="acme/payments"))

    # Available list now marks 1001 as already_added
    after_add = service.list_available_github_repositories(actor_scope)
    by_id = {item.provider_repo_id: item for item in after_add.items}
    assert by_id[1001].already_added is True
    assert by_id[1002].already_added is False

    # Import second repo by clone_url (empty commits)
    second = service.add_repository(
        actor_scope,
        RepositoryCreate(clone_url="https://github.com/acme/readonly-lib.git"),
    )
    assert second.can_write is False
    assert second.last_commit is None

    # Search connected repositories
    found = service.list_repositories(actor_scope, query="readonly")
    assert [r.full_name for r in found.items] == ["acme/readonly-lib"]

    # Sync when access is revoked updates connection_status
    provider.permission_error = True
    synced = service.sync_repository(actor_scope, added.id)
    assert synced.connection_status == "access_denied"
    assert synced.can_read is False

    # Remove repository
    service.remove_repository(actor_scope, added.id)
    with pytest.raises(NotFoundError):
        service.get_repository(actor_scope, added.id)

    actions = list(db_session.scalars(select(AuditEvent.action)))
    assert AuditAction.REPOSITORY_ADDED.value in actions
    assert AuditAction.REPOSITORY_SYNCED.value in actions
    assert AuditAction.REPOSITORY_REMOVED.value in actions


def test_import_rejects_unreadable_repo_and_invalid_token_and_enforces_tenant_scope(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    CredentialService(db_session, svc_settings).put(
        actor_scope, "github_pat", SecretStr("ghp_0123456789abcdef0123456789abcdef")
    )
    unreadable = RemoteRepository(
        provider="github",
        provider_repo_id=5000,
        owner="acme",
        name="locked",
        full_name="acme/locked",
        clone_url="https://github.com/acme/locked.git",
        html_url="https://github.com/acme/locked",
        default_branch="main",
        is_private=True,
        can_read=False,
        can_write=False,
    )
    service = RepositoryService(db_session, svc_settings, FakeProvider(repos=[unreadable]))
    with pytest.raises(ForbiddenError):
        service.add_repository(actor_scope, RepositoryCreate(provider_repo_id=5000))

    bad_token_service = RepositoryService(db_session, svc_settings, FakeProvider(auth_error=True))
    with pytest.raises(BadRequestError):
        bad_token_service.list_available_github_repositories(actor_scope)

    # Tenant isolation: a different organization cannot see or remove the repo
    good_service = RepositoryService(db_session, svc_settings, FakeProvider())
    created = good_service.add_repository(actor_scope, RepositoryCreate(provider_repo_id=1001))

    other_org = Organization(id=uuid.uuid7(), name="Other Org")
    db_session.add(other_org)
    db_session.flush()
    other_scope = Scope(organization_id=other_org.id, user_id=actor_scope.user_id)
    assert good_service.list_repositories(other_scope).total == 0
    with pytest.raises(NotFoundError):
        good_service.get_repository(other_scope, created.id)
    with pytest.raises(NotFoundError):
        good_service.remove_repository(other_scope, created.id)
    # Prevent unused-import warning for httpx in strict checks
    assert httpx.__name__ == "httpx"


def test_unknown_write_capability_is_stored_and_returned_as_none(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    """WR-01: an unknown token write capability is persisted as NULL, never as ``True``."""
    CredentialService(db_session, svc_settings).put(
        actor_scope, "github_pat", SecretStr("github_pat_0123456789abcdef0123456789")
    )
    unknown = RemoteRepository(
        provider="github",
        provider_repo_id=7001,
        owner="acme",
        name="fine",
        full_name="acme/fine",
        clone_url="https://github.com/acme/fine.git",
        html_url="https://github.com/acme/fine",
        default_branch="main",
        is_private=True,
        can_read=True,
        can_write=None,
    )
    service = RepositoryService(db_session, svc_settings, FakeProvider(repos=[unknown]))
    available = service.list_available_github_repositories(actor_scope)
    assert available.items[0].can_write is None
    added = service.add_repository(actor_scope, RepositoryCreate(provider_repo_id=7001))
    assert added.can_write is None
    db_session.expire_all()
    assert service.get_repository(actor_scope, added.id).can_write is None
    synced = service.sync_repository(actor_scope, added.id)
    assert synced.can_write is None
    assert synced.connection_status == "connected"


COMMIT_SHA = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2"


def _audit_count(db_session: Session, action: AuditAction) -> int:
    return len(
        list(db_session.scalars(select(AuditEvent.id).where(AuditEvent.action == action.value)))
    )


def _connected_repo(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> tuple[RepositoryService, FakeProvider, uuid.UUID]:
    CredentialService(db_session, svc_settings).put(
        actor_scope, "github_pat", SecretStr("ghp_0123456789abcdef0123456789abcdef")
    )
    provider = FakeProvider()
    service = RepositoryService(db_session, svc_settings, provider)
    added = service.add_repository(actor_scope, RepositoryCreate(provider_repo_id=1001))
    assert added.last_commit is not None
    return service, provider, added.id


def test_rate_limit_is_429_and_never_changes_stored_repository(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    """WR-02: a throttle is reported as rate-limited and is never persisted as access denial."""
    service, provider, repo_id = _connected_repo(db_session, svc_settings, actor_scope)
    synced_before = _audit_count(db_session, AuditAction.REPOSITORY_SYNCED)
    provider.rate_limited = True

    for call in (
        lambda: service.sync_repository(actor_scope, repo_id),
        lambda: service.list_available_github_repositories(actor_scope),
        lambda: service.validate_github_token(actor_scope),
        lambda: service.add_repository(actor_scope, RepositoryCreate(provider_repo_id=1002)),
    ):
        with pytest.raises(TooManyRequestsError) as info:
            call()
        assert info.value.headers == {"Retry-After": "30"}

    db_session.expire_all()
    stored = service.get_repository(actor_scope, repo_id)
    assert stored.connection_status == "connected"
    assert stored.can_read is True
    assert stored.can_write is True
    assert stored.last_commit is not None
    assert stored.last_commit.sha == COMMIT_SHA
    assert _audit_count(db_session, AuditAction.REPOSITORY_SYNCED) == synced_before
    assert service.list_repositories(actor_scope).total == 1


def test_commit_lookup_rate_limit_keeps_stored_commit(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    """WR-03: a throttled /commits call raises 429 and keeps the stored commit snapshot."""
    service, provider, repo_id = _connected_repo(db_session, svc_settings, actor_scope)
    provider.commit_error = ProviderRateLimitedError(retry_after=None)
    with pytest.raises(TooManyRequestsError) as info:
        service.sync_repository(actor_scope, repo_id)
    assert "Retry-After" not in info.value.headers
    db_session.expire_all()
    stored = service.get_repository(actor_scope, repo_id)
    assert stored.connection_status == "connected"
    assert stored.last_commit is not None
    assert stored.last_commit.sha == COMMIT_SHA


def test_commit_lookup_unavailable_is_502_and_keeps_stored_commit(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    service, provider, repo_id = _connected_repo(db_session, svc_settings, actor_scope)
    provider.commit_error = ProviderUnavailableError("Could not reach GitHub API.")
    with pytest.raises(BadGatewayError):
        service.sync_repository(actor_scope, repo_id)
    db_session.expire_all()
    stored = service.get_repository(actor_scope, repo_id)
    assert stored.last_commit is not None
    assert stored.last_commit.sha == COMMIT_SHA
    assert stored.connection_status == "connected"


def test_commit_lookup_denied_is_not_healthy_and_keeps_stored_commit(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    """WR-03: the repo is visible but its contents are denied -> not connected, commit kept."""
    service, provider, repo_id = _connected_repo(db_session, svc_settings, actor_scope)
    provider.commit_error = ProviderPermissionError("GitHub denied access.")
    synced = service.sync_repository(actor_scope, repo_id)
    assert synced.connection_status == "access_denied"
    assert synced.can_read is False
    assert synced.last_commit is not None
    assert synced.last_commit.sha == COMMIT_SHA


def test_add_with_denied_commit_lookup_is_rejected(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    CredentialService(db_session, svc_settings).put(
        actor_scope, "github_pat", SecretStr("ghp_0123456789abcdef0123456789abcdef")
    )
    provider = FakeProvider()
    provider.commit_error = ProviderPermissionError("GitHub denied access.")
    service = RepositoryService(db_session, svc_settings, provider)
    with pytest.raises(ForbiddenError):
        service.add_repository(actor_scope, RepositoryCreate(provider_repo_id=1001))
    assert service.list_repositories(actor_scope).total == 0


def test_sync_with_rejected_token_records_token_invalid(
    db_session: Session, svc_settings: Settings, actor_scope: Scope
) -> None:
    """WR-10: an upstream 401 is recorded as token_invalid, not the generic error."""
    service, provider, repo_id = _connected_repo(db_session, svc_settings, actor_scope)
    provider.auth_error = True
    synced = service.sync_repository(actor_scope, repo_id)
    assert synced.connection_status == "token_invalid"
    assert synced.last_commit is not None
    assert synced.last_commit.sha == COMMIT_SHA
