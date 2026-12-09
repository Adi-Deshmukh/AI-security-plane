"""Repository management business logic.

All repository queries are tenant-scoped through ``Scope``. Outbound GitHub requests are
always performed backend-side using the encrypted PAT retrieved via ``CredentialService``;
plaintext tokens never leave this service or appear in logs, responses, or audit metadata.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal, cast

import structlog
from pydantic import SecretStr
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.config import Settings
from aiscp.core.crypto import UndecryptableError
from aiscp.core.errors import (
    BadGatewayError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    TooManyRequestsError,
)
from aiscp.core.scope import Scope
from aiscp.providers.base import (
    InvalidCloneUrlError,
    ProviderAuthError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderRateLimitedError,
    ProviderUnavailableError,
    RemoteCommit,
    RemoteRepository,
    SourceControlProvider,
)
from aiscp.providers.github.validation import (
    extract_owner_repo_from_clone_url,
    parse_github_repo_full_name,
    validate_github_clone_url,
)
from aiscp.repositories.models import ConnectionStatus, Repository, ScanStatus
from aiscp.repositories.repository import RepositoryRepository
from aiscp.repositories.schemas import (
    CiStatusName,
    ConnectionStatusName,
    GitHubRepositoryCandidateOut,
    GitHubRepositoryListOut,
    GitHubTokenValidationOut,
    RepositoryCommitOut,
    RepositoryCreate,
    RepositoryListOut,
    RepositoryOut,
    ScanStatusName,
)
from aiscp.scans.repository import ScanRepository
from aiscp.settings.service import CredentialService

_log = structlog.get_logger(__name__)


def _to_out(row: Repository) -> RepositoryOut:
    last_commit = (
        RepositoryCommitOut(
            sha=row.last_commit_sha,
            message=row.last_commit_message or "",
            author=row.last_commit_author,
            committed_at=row.last_commit_at,
        )
        if row.last_commit_sha
        else None
    )
    return RepositoryOut(
        id=row.id,
        provider=cast(Literal["github"], row.provider),
        provider_repo_id=row.provider_repo_id,
        owner=row.owner,
        name=row.name,
        full_name=row.full_name,
        clone_url=row.clone_url,
        html_url=row.html_url,
        default_branch=row.default_branch,
        is_private=row.is_private,
        connection_status=cast(ConnectionStatusName, row.connection_status),
        can_read=row.can_read,
        can_write=row.can_write,
        last_commit=last_commit,
        last_scan_status=cast(ScanStatusName, row.last_scan_status),
        last_scanned_at=row.last_scanned_at,
        last_scanned_sha=row.last_scanned_sha,
        last_scan_ai_status=row.last_scan_ai_status,
        last_synced_at=row.last_synced_at,
        ci_status=cast(CiStatusName, row.ci_status),
        ci_error=row.ci_error,
        ci_installed_at=row.ci_installed_at,
        ci_token_last4=row.ci_token_last4,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def repository_out(row: Repository) -> RepositoryOut:
    """Public mapping of a repository row to its response schema (secret-free)."""
    return _to_out(row)


def _rate_limited(exc: ProviderRateLimitedError) -> TooManyRequestsError:
    """Map a provider throttle to a 429 problem. Nothing is persisted for it (WR-02)."""
    return TooManyRequestsError(
        str(exc),
        retry_after_seconds=exc.retry_after,
        extra={"code": "github_rate_limited"},
    )


class RepositoryService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        provider: SourceControlProvider,
    ) -> None:
        self._session = session
        self._settings = settings
        self._provider = provider
        self._repository = RepositoryRepository(session)
        self._credentials = CredentialService(session, settings)
        self._audit = AuditService(session)

    def _require_github_token(self, scope: Scope) -> SecretStr:
        try:
            return self._credentials.reveal_for_internal_use(scope, "github_pat")
        except NotFoundError:
            raise BadRequestError(
                "GitHub token is not configured. Save a personal access token in Settings.",
                extra={"code": "github_token_not_configured"},
            ) from None
        except UndecryptableError:
            raise BadRequestError(
                "The stored GitHub token cannot be decrypted. Re-enter it in Settings.",
                extra={"code": "github_token_undecryptable"},
            ) from None

    def validate_github_token(
        self, scope: Scope, *, request_id: str | None = None
    ) -> GitHubTokenValidationOut:
        meta = self._credentials.metadata(scope, "github_pat")
        if not meta.configured:
            return GitHubTokenValidationOut(
                configured=False,
                decryptable=False,
                valid=False,
                status="not_configured",
                detail="No GitHub personal access token is configured.",
            )
        if meta.status == "undecryptable":
            return GitHubTokenValidationOut(
                configured=True,
                decryptable=False,
                valid=False,
                status="undecryptable",
                detail=(
                    "The stored GitHub token cannot be decrypted with the current encryption keys."
                ),
            )

        token = self._require_github_token(scope)
        try:
            result = self._provider.validate_token(token)
        except ProviderRateLimitedError as exc:
            raise _rate_limited(exc) from None
        self._audit.record(
            organization_id=scope,
            action=AuditAction.GITHUB_TOKEN_VALIDATED,
            target_type="credential",
            target_id="github_pat",
            metadata={
                "status": result.status,
                "valid": result.valid,
                "login": result.login,
                "auth_kind": result.token_type,
            },
            request_id=request_id,
        )
        self._session.flush()
        _log.info(
            "github_token_validated",
            organization_id=str(scope.organization_id),
            valid=result.valid,
            status=result.status,
        )
        return GitHubTokenValidationOut(
            configured=True,
            decryptable=True,
            valid=result.valid,
            status=result.status,
            login=result.login,
            token_type=result.token_type,
            expires_at=result.expires_at,
            scopes=list(result.scopes),
            detail=result.detail,
        )

    def list_available_github_repositories(
        self, scope: Scope, *, query: str | None = None
    ) -> GitHubRepositoryListOut:
        token = self._require_github_token(scope)
        try:
            remote_repos = self._provider.list_repositories(token, query=query)
        except ProviderRateLimitedError as exc:
            raise _rate_limited(exc) from None
        except ProviderAuthError as exc:
            raise BadRequestError(str(exc), extra={"code": "github_token_invalid"}) from None
        except ProviderPermissionError as exc:
            raise ForbiddenError(str(exc)) from None
        except ProviderUnavailableError as exc:
            raise BadGatewayError(str(exc)) from None

        existing = self._repository.existing_provider_ids(scope.organization_id, "github")
        items = [
            GitHubRepositoryCandidateOut(
                provider="github",
                provider_repo_id=repo.provider_repo_id,
                owner=repo.owner,
                name=repo.name,
                full_name=repo.full_name,
                clone_url=repo.clone_url,
                html_url=repo.html_url,
                default_branch=repo.default_branch,
                is_private=repo.is_private,
                can_read=repo.can_read,
                can_write=repo.can_write,
                already_added=repo.provider_repo_id in existing,
            )
            for repo in remote_repos
        ]
        return GitHubRepositoryListOut(items=items, total=len(items))

    def list_repositories(self, scope: Scope, *, query: str | None = None) -> RepositoryListOut:
        rows = self._repository.list_for_org(scope.organization_id, query=query)
        items = [_to_out(row) for row in rows]
        return RepositoryListOut(items=items, total=len(items))

    def get_repository(self, scope: Scope, repository_id: uuid.UUID) -> RepositoryOut:
        row = self._repository.get(scope.organization_id, repository_id)
        if row is None:
            raise NotFoundError("Repository not found.")
        return _to_out(row)

    def _resolve_remote_repository(
        self, token: SecretStr, data: RepositoryCreate
    ) -> RemoteRepository:
        try:
            if data.provider_repo_id is not None:
                remote = self._provider.get_repository_by_id(token, data.provider_repo_id)
            else:
                if data.full_name is not None:
                    owner, name = parse_github_repo_full_name(data.full_name)
                elif data.clone_url is not None:
                    owner, name = extract_owner_repo_from_clone_url(data.clone_url)
                else:
                    raise BadRequestError("Repository identifier is required.")
                remote = self._provider.get_repository_by_name(token, owner, name)
        except ProviderRateLimitedError as exc:
            raise _rate_limited(exc) from None
        except ProviderAuthError as exc:
            raise BadRequestError(str(exc), extra={"code": "github_token_invalid"}) from None
        except ProviderPermissionError as exc:
            raise ForbiddenError(str(exc)) from None
        except ProviderNotFoundError as exc:
            raise NotFoundError(str(exc)) from None
        except ProviderUnavailableError as exc:
            raise BadGatewayError(str(exc)) from None

        if data.full_name is not None and remote.full_name.lower() != data.full_name.lower():
            raise BadRequestError(
                "Repository ID and repository name do not refer to the same GitHub repository."
            )

        try:
            canonical_remote_clone = validate_github_clone_url(remote.clone_url)
        except InvalidCloneUrlError:
            raise BadGatewayError(
                "GitHub returned a repository clone URL that failed validation."
            ) from None

        if data.clone_url is not None and data.clone_url.lower() != canonical_remote_clone.lower():
            raise BadRequestError(
                "Provided clone URL does not match the verified GitHub repository."
            )

        if not remote.can_read:
            raise ForbiddenError(
                "The configured GitHub token does not have read access to this repository."
            )
        return remote

    def _fetch_latest_commit(
        self, token: SecretStr, remote: RemoteRepository
    ) -> RemoteCommit | None:
        """Latest commit for a new import; ``None`` only for an empty repository (WR-03)."""
        try:
            return self._provider.get_latest_commit(
                token, remote.owner, remote.name, remote.default_branch
            )
        except ProviderNotFoundError:
            return None
        except ProviderRateLimitedError as exc:
            raise _rate_limited(exc) from None
        except ProviderPermissionError:
            raise ForbiddenError(
                "The configured GitHub token cannot read this repository's commits."
            ) from None
        except ProviderAuthError as exc:
            raise BadRequestError(str(exc), extra={"code": "github_token_invalid"}) from None
        except ProviderUnavailableError as exc:
            raise BadGatewayError(str(exc)) from None

    def add_repository(
        self,
        scope: Scope,
        data: RepositoryCreate,
        *,
        request_id: str | None = None,
    ) -> RepositoryOut:
        token = self._require_github_token(scope)
        remote = self._resolve_remote_repository(token, data)

        existing = self._repository.get_by_provider_id(
            scope.organization_id, remote.provider, remote.provider_repo_id
        )
        if existing is not None:
            raise ConflictError("This repository is already connected.")

        latest_commit = self._fetch_latest_commit(token, remote)
        now = datetime.now(UTC)
        row = Repository(
            organization_id=scope.organization_id,
            provider=remote.provider,
            provider_repo_id=remote.provider_repo_id,
            owner=remote.owner,
            name=remote.name,
            full_name=remote.full_name,
            clone_url=validate_github_clone_url(remote.clone_url),
            html_url=remote.html_url,
            default_branch=remote.default_branch,
            is_private=remote.is_private,
            connection_status=ConnectionStatus.CONNECTED.value,
            can_read=remote.can_read,
            can_write=remote.can_write,
            last_commit_sha=latest_commit.sha if latest_commit else None,
            last_commit_message=latest_commit.message if latest_commit else None,
            last_commit_author=latest_commit.author if latest_commit else None,
            last_commit_at=latest_commit.committed_at if latest_commit else None,
            last_scan_status=ScanStatus.NOT_SCANNED.value,
            last_scanned_at=None,
            last_scanned_sha=None,
            last_synced_at=now,
            created_by=scope.user_id,
        )
        self._repository.add(row)

        self._audit.record(
            organization_id=scope,
            action=AuditAction.REPOSITORY_ADDED,
            target_type="repository",
            target_id=str(row.id),
            metadata={
                "provider": row.provider,
                "provider_repo_id": row.provider_repo_id,
                "full_name": row.full_name,
                "default_branch": row.default_branch,
            },
            request_id=request_id,
        )
        self._session.flush()
        _log.info(
            "repository_added",
            organization_id=str(scope.organization_id),
            repository_id=str(row.id),
            provider_repo_id=row.provider_repo_id,
        )
        return _to_out(row)

    def sync_repository(
        self,
        scope: Scope,
        repository_id: uuid.UUID,
        *,
        request_id: str | None = None,
    ) -> RepositoryOut:
        row = self._repository.get(scope.organization_id, repository_id, for_update=True)
        if row is None:
            raise NotFoundError("Repository not found.")

        meta = self._credentials.metadata(scope, "github_pat")
        if not meta.configured:
            row.connection_status = ConnectionStatus.TOKEN_MISSING.value
            row.can_read = False
            row.can_write = False
            row.last_synced_at = datetime.now(UTC)
            return self._finish_sync(scope, row, request_id)
        if meta.status == "undecryptable":
            row.connection_status = ConnectionStatus.ERROR.value
            row.can_read = False
            row.can_write = False
            row.last_synced_at = datetime.now(UTC)
            return self._finish_sync(scope, row, request_id)

        token = self._require_github_token(scope)
        # Throttling and unreachable upstreams raise without touching the row: they say
        # nothing about the repository or the token (WR-02). Stored commit data is only ever
        # replaced by a successful lookup (WR-03).
        try:
            remote = self._provider.get_repository_by_id(token, row.provider_repo_id)
        except ProviderRateLimitedError as exc:
            raise _rate_limited(exc) from None
        except ProviderAuthError:
            return self._record_sync_failure(scope, row, ConnectionStatus.TOKEN_INVALID, request_id)
        except ProviderPermissionError:
            return self._record_sync_failure(scope, row, ConnectionStatus.ACCESS_DENIED, request_id)
        except ProviderNotFoundError:
            return self._record_sync_failure(scope, row, ConnectionStatus.NOT_FOUND, request_id)
        except ProviderUnavailableError as exc:
            raise BadGatewayError(str(exc)) from None

        try:
            canonical_clone = validate_github_clone_url(remote.clone_url)
        except InvalidCloneUrlError:
            raise BadGatewayError(
                "GitHub returned a repository clone URL that failed validation."
            ) from None

        commits_denied = False
        latest_commit: RemoteCommit | None = None
        try:
            latest_commit = self._provider.get_latest_commit(
                token, remote.owner, remote.name, remote.default_branch
            )
        except ProviderNotFoundError:
            latest_commit = None  # empty repository / unborn default branch
        except ProviderRateLimitedError as exc:
            raise _rate_limited(exc) from None
        except ProviderAuthError:
            return self._record_sync_failure(scope, row, ConnectionStatus.TOKEN_INVALID, request_id)
        except ProviderPermissionError:
            # The repository is visible but its contents are not: not healthy, commit kept.
            commits_denied = True
        except ProviderUnavailableError as exc:
            raise BadGatewayError(str(exc)) from None

        row.owner = remote.owner
        row.name = remote.name
        row.full_name = remote.full_name
        row.clone_url = canonical_clone
        row.html_url = remote.html_url
        row.default_branch = remote.default_branch
        row.is_private = remote.is_private
        row.can_write = remote.can_write
        row.last_synced_at = datetime.now(UTC)
        if commits_denied:
            row.can_read = False
            row.connection_status = ConnectionStatus.ACCESS_DENIED.value
            return self._finish_sync(scope, row, request_id)

        row.can_read = remote.can_read
        row.connection_status = (
            ConnectionStatus.CONNECTED.value
            if remote.can_read
            else ConnectionStatus.ACCESS_DENIED.value
        )
        row.last_commit_sha = latest_commit.sha if latest_commit else None
        row.last_commit_message = latest_commit.message if latest_commit else None
        row.last_commit_author = latest_commit.author if latest_commit else None
        row.last_commit_at = latest_commit.committed_at if latest_commit else None
        return self._finish_sync(scope, row, request_id)

    def _record_sync_failure(
        self,
        scope: Scope,
        row: Repository,
        status: ConnectionStatus,
        request_id: str | None,
    ) -> RepositoryOut:
        """Record a definitive access failure; the stored commit snapshot is left unchanged."""
        row.connection_status = status.value
        row.can_read = False
        row.can_write = False
        row.last_synced_at = datetime.now(UTC)
        return self._finish_sync(scope, row, request_id)

    def _finish_sync(self, scope: Scope, row: Repository, request_id: str | None) -> RepositoryOut:
        self._session.flush()
        self._audit.record(
            organization_id=scope,
            action=AuditAction.REPOSITORY_SYNCED,
            target_type="repository",
            target_id=str(row.id),
            metadata={
                "connection_status": row.connection_status,
                "default_branch": row.default_branch,
                "can_read": row.can_read,
                "can_write": row.can_write,
            },
            request_id=request_id,
        )
        self._session.flush()
        _log.info(
            "repository_synced",
            organization_id=str(scope.organization_id),
            repository_id=str(row.id),
            connection_status=row.connection_status,
        )
        return _to_out(row)

    def remove_repository(
        self,
        scope: Scope,
        repository_id: uuid.UUID,
        *,
        request_id: str | None = None,
    ) -> None:
        row = self._repository.get(scope.organization_id, repository_id, for_update=True)
        if row is None:
            raise NotFoundError("Repository not found.")
        if ScanRepository(self._session).find_active(repository_id) is not None:
            raise ConflictError("A scan is in progress for this repository.")
        meta = {
            "provider": row.provider,
            "provider_repo_id": row.provider_repo_id,
            "full_name": row.full_name,
        }
        self._repository.delete(row)
        self._audit.record(
            organization_id=scope,
            action=AuditAction.REPOSITORY_REMOVED,
            target_type="repository",
            target_id=str(repository_id),
            metadata=meta,
            request_id=request_id,
        )
        self._session.flush()
        _log.info(
            "repository_removed",
            organization_id=str(scope.organization_id),
            repository_id=str(repository_id),
        )
