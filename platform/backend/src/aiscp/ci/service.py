"""Install the GitHub Actions push trigger and turn authenticated pushes into scans.

Quick task 261210-1uq. Install flow (deterministic, REST calls only, no repository code run):

1. Preconditions: ``AISCP_PUBLIC_BASE_URL`` is set, the default branch can be embedded safely,
   the GitHub PAT is configured and the token is not known to lack write access.
2. A fresh trigger token (``secrets.token_urlsafe(32)``) is sealed with the repository's Actions
   public key and stored as the ``AISCP_TRIGGER_TOKEN`` Actions secret. Only its SHA-256 and last
   four characters are kept; installing again rotates it.
3. ``.github/workflows/aiscp-security.yml`` is created on the default branch, updated against its
   current blob sha when the content differs, or left alone when identical.

A push request authenticates with that token (looked up by hash through a unique index; the
token alone identifies the repository and therefore the tenant) and queues a scan as the system
actor. A push to any branch other than the default branch is ignored.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal

import structlog
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.ci.github_ci import GitHubCiClient, seal_secret
from aiscp.ci.workflow import (
    SECRET_NAME,
    WORKFLOW_PATH,
    WorkflowRenderError,
    is_supported_branch,
    render_workflow,
)
from aiscp.core.config import Settings
from aiscp.core.crypto import UndecryptableError
from aiscp.core.errors import (
    AppError,
    BadGatewayError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    TooManyRequestsError,
    UnauthorizedError,
)
from aiscp.core.scope import Scope
from aiscp.providers.base import (
    ProviderAuthError,
    ProviderError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderRateLimitedError,
    ProviderUnavailableError,
)
from aiscp.providers.github.pulls import ProviderConflictError
from aiscp.repositories.models import CiStatus, Repository
from aiscp.repositories.repository import RepositoryRepository
from aiscp.scans.models import ScanMode
from aiscp.scans.service import ScanService
from aiscp.settings.service import CredentialService

_log = structlog.get_logger(__name__)

COMMIT_MESSAGE: Final = "ci: AI Security Control Plane push trigger"
_TRIGGER_TOKEN_RE: Final = re.compile(r"[A-Za-z0-9_-]{32,128}")
_ZERO_SHA: Final = "0" * 40
_SENTINEL_ACTOR_ID: Final = uuid.UUID(int=0)

PushStatus = Literal["queued", "coalesced", "ignored"]
WorkflowChange = Literal["created", "updated", "unchanged"]


# A dropped connection on the workflow commit is retried this many times in total.
_COMMIT_ATTEMPTS = 3
_COMMIT_RETRY_SECONDS = 1.0


def _utcnow() -> datetime:
    return datetime.now(UTC)


def hash_trigger_token(raw: str) -> bytes:
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _advisory_key(repository_id: uuid.UUID) -> int:
    digest = hashlib.sha256(b"aiscp-ci-install:" + repository_id.bytes).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@dataclass(frozen=True, slots=True)
class InstallResult:
    repository: Repository
    workflow: WorkflowChange


@dataclass(frozen=True, slots=True)
class PushResult:
    status: PushStatus
    scan_id: uuid.UUID | None


def _provider_failure(exc: ProviderError) -> tuple[str, AppError]:
    """Map a provider failure to (fixed ci_error code, problem). Never includes token text."""
    if isinstance(exc, ProviderRateLimitedError):
        return "github_rate_limited", TooManyRequestsError(
            str(exc), retry_after_seconds=exc.retry_after, extra={"code": "github_rate_limited"}
        )
    if isinstance(exc, ProviderAuthError):
        return "github_token_invalid", BadRequestError(
            str(exc), extra={"code": "github_token_invalid"}
        )
    if isinstance(exc, ProviderPermissionError):
        return "github_permission_denied", ForbiddenError(
            "The GitHub token cannot manage this repository's Actions secrets or workflows. A "
            "classic token needs the 'repo' and 'workflow' scopes; a fine-grained token needs "
            "Contents, Secrets and Workflows write access.",
            extra={"code": "github_permission_denied"},
        )
    if isinstance(exc, ProviderNotFoundError):
        return "github_not_found", ConflictError(
            "GitHub did not find the repository, or the token lacks the 'workflow' scope or "
            "Secrets access.",
            extra={"code": "github_not_found"},
        )
    if isinstance(exc, ProviderConflictError):
        return "github_conflict", ConflictError(
            "GitHub refused the workflow commit (the file changed, or the default branch is "
            "protected against direct commits).",
            extra={"code": "github_conflict"},
        )
    return "github_unavailable", BadGatewayError(str(exc), extra={"code": "github_unavailable"})


class CiInstallService:
    """Installs the push-trigger workflow and handles authenticated push requests."""

    def __init__(
        self,
        session: Session,
        settings: Settings,
        client: GitHubCiClient,
        *,
        clock: Callable[[], datetime] = _utcnow,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._session = session
        self._settings = settings
        self._client = client
        self._clock = clock
        self._sleep = sleep
        self._repos = RepositoryRepository(session)
        self._audit = AuditService(session)

    # -- install --------------------------------------------------------------------------------

    def install(
        self,
        scope: Scope,
        repository_id: uuid.UUID,
        *,
        system_actor: bool = False,
        request_id: str | None = None,
    ) -> InstallResult:
        """Install (or reinstall, rotating the trigger token) and commit the session.

        Raises:
            NotFoundError: no such repository in this organization.
            ConflictError: no public URL, unsupported branch, no write access, install running.
            AppError: a GitHub failure; ``ci_status`` is then ``failed`` (committed).
        """
        repo = self._repos.get(scope.organization_id, repository_id)
        if repo is None:
            raise NotFoundError("Repository not found.")
        base_url = self._settings.public_base_url
        if base_url is None:
            raise ConflictError(
                "Set AISCP_PUBLIC_BASE_URL to the public (tunnel) URL of this API first.",
                extra={"code": "public_url_not_configured"},
            )
        if not is_supported_branch(repo.default_branch):
            raise ConflictError(
                "The repository's default branch name is not supported for the push trigger.",
                extra={"code": "default_branch_unsupported"},
            )
        if repo.can_write is False:
            raise ConflictError(
                "The configured GitHub token cannot write to this repository.",
                extra={"code": "repository_not_writable"},
            )
        try:
            workflow = render_workflow(base_url, repo.default_branch).encode("utf-8")
        except WorkflowRenderError as exc:
            raise ConflictError(str(exc), extra={"code": "workflow_render_failed"}) from None
        # One install per repository at a time: two concurrent rotations could leave GitHub
        # holding one token and the database the hash of the other.
        locked = self._session.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _advisory_key(repo.id)}
        )
        if not locked:
            raise ConflictError(
                "A push-trigger install is already running for this repository.",
                extra={"code": "install_in_progress"},
            )
        gh_token = self._github_token(scope)

        try:
            self._store_trigger_secret(gh_token, repo)
            change = self._commit_workflow(gh_token, repo, workflow)
        except ProviderError as exc:
            code, problem = _provider_failure(exc)
            repo.ci_status = CiStatus.FAILED.value
            repo.ci_error = code
            self._session.commit()
            _log.warning(
                "ci.install.failed",
                repository_id=str(repo.id),
                code=code,
                automatic=system_actor,
            )
            raise problem from None

        repo.ci_status = CiStatus.INSTALLED.value
        repo.ci_error = None
        repo.ci_installed_at = self._clock()
        self._audit.record(
            organization_id=scope.organization_id if system_actor else scope,
            action=AuditAction.REPOSITORY_CI_INSTALLED,
            actor_user_id=None if system_actor else scope.user_id,
            target_type="repository",
            target_id=str(repo.id),
            metadata={
                "workflow_path": WORKFLOW_PATH,
                "workflow_change": change,
                "automatic": system_actor,
            },
            request_id=request_id,
        )
        self._session.commit()
        _log.info(
            "ci.install.succeeded",
            repository_id=str(repo.id),
            workflow_change=change,
            automatic=system_actor,
        )
        return InstallResult(repository=repo, workflow=change)

    def refresh_workflow(self, scope: Scope, repository_id: uuid.UUID) -> WorkflowChange | None:
        """Re-commit an installed workflow whose content is out of date (quick 261210-3ng).

        The workflow embeds ``AISCP_PUBLIC_BASE_URL``, and a quick tunnel gets a new URL on every
        restart, so an installed workflow can keep posting to a dead URL. This renders the
        current workflow and commits it only when GitHub holds different content. The trigger
        token is not rotated. Returns None when the repository is not installed or the workflow
        cannot be rendered. Raises AppError on a GitHub failure (the caller logs it); the
        install state is left unchanged.
        """
        repo = self._repos.get(scope.organization_id, repository_id)
        base_url = self._settings.public_base_url
        if repo is None or base_url is None or repo.ci_status != CiStatus.INSTALLED.value:
            return None
        try:
            workflow = render_workflow(base_url, repo.default_branch).encode("utf-8")
        except WorkflowRenderError:
            return None
        gh_token = self._github_token(scope)
        try:
            change = self._commit_workflow(gh_token, repo, workflow)
        except ProviderError as exc:
            _code, problem = _provider_failure(exc)
            raise problem from None
        if change != "unchanged":
            _log.info("ci.workflow.refreshed", repository_id=str(repo.id), workflow_change=change)
        return change

    def _github_token(self, scope: Scope) -> SecretStr:
        try:
            return CredentialService(self._session, self._settings).reveal_for_internal_use(
                scope, "github_pat"
            )
        except NotFoundError:
            raise ConflictError(
                "GitHub token is not configured. Save a personal access token in Settings.",
                extra={"code": "github_token_not_configured"},
            ) from None
        except UndecryptableError:
            raise ConflictError(
                "The stored GitHub token cannot be decrypted. Re-enter it in Settings.",
                extra={"code": "github_token_undecryptable"},
            ) from None

    def _store_trigger_secret(self, gh_token: SecretStr, repo: Repository) -> None:
        trigger = SecretStr(secrets.token_urlsafe(32))
        public_key = self._client.get_actions_public_key(gh_token, repo.owner, repo.name)
        self._client.put_actions_secret(
            gh_token,
            repo.owner,
            repo.name,
            secret_name=SECRET_NAME,
            encrypted_value=seal_secret(public_key.key, trigger),
            key_id=public_key.key_id,
        )
        # GitHub now holds the new token: persist its hash even if the workflow commit fails.
        raw = trigger.get_secret_value()
        repo.ci_token_hash = hash_trigger_token(raw)
        repo.ci_token_last4 = raw[-4:]
        self._session.flush()

    def _commit_workflow(
        self, gh_token: SecretStr, repo: Repository, workflow: bytes
    ) -> WorkflowChange:
        """Create or update the workflow file; retries a dropped connection (quick 261210-1uq).

        A dropped connection may still have committed on GitHub's side, so each retry re-reads
        the file first: matching content means the earlier write landed. Otherwise it writes
        again against the current blob sha, so a retry never makes a duplicate commit.
        """
        branch = repo.default_branch
        initial = self._client.get_file(gh_token, repo.owner, repo.name, WORKFLOW_PATH, branch)
        if initial is not None and initial.content == workflow:
            return "unchanged"
        change: WorkflowChange = "created" if initial is None else "updated"
        remote = initial
        for attempt in range(_COMMIT_ATTEMPTS):
            try:
                self._client.put_file(
                    gh_token,
                    repo.owner,
                    repo.name,
                    path=WORKFLOW_PATH,
                    branch=branch,
                    content=workflow,
                    blob_sha=None if remote is None else remote.blob_sha,
                    message=COMMIT_MESSAGE,
                )
                return change
            except ProviderUnavailableError:
                if attempt == _COMMIT_ATTEMPTS - 1:
                    raise
                _log.warning(
                    "ci.install.commit_retry", repository_id=str(repo.id), attempt=attempt + 1
                )
                self._sleep(_COMMIT_RETRY_SECONDS * (attempt + 1))
                remote = self._client.get_file(
                    gh_token, repo.owner, repo.name, WORKFLOW_PATH, branch
                )
                if remote is not None and remote.content == workflow:
                    return change  # the dropped request had committed
        raise AssertionError("unreachable")  # pragma: no cover

    # -- push -----------------------------------------------------------------------------------

    def authenticate_push(self, token: SecretStr) -> Repository:
        """Return the repository whose trigger token this is, or raise UnauthorizedError."""
        raw = token.get_secret_value()
        if _TRIGGER_TOKEN_RE.fullmatch(raw) is None:
            raise UnauthorizedError("Invalid trigger token.")
        digest = hash_trigger_token(raw)
        repo = self._session.scalar(select(Repository).where(Repository.ci_token_hash == digest))
        if repo is None or repo.ci_token_hash is None:
            raise UnauthorizedError("Invalid trigger token.")
        if not hmac.compare_digest(repo.ci_token_hash, digest):  # pragma: no cover - defensive
            raise UnauthorizedError("Invalid trigger token.")
        return repo

    def handle_push(
        self,
        repo: Repository,
        *,
        before: str,
        after: str,
        ref: str,
        request_id: str | None = None,
    ) -> PushResult:
        """Queue a scan for a push to the default branch; other refs are ignored.

        The scan diffs from the last *scanned* commit to the branch head at run time (not the
        push's ``before``/``after``), so pushes that coalesce into an already queued scan are not
        skipped. With no completed scan yet, or on a branch's first push, it is a full scan.
        """
        if ref != f"refs/heads/{repo.default_branch}" or after == _ZERO_SHA:
            _log.info("ci.push.ignored", repository_id=str(repo.id))
            return PushResult(status="ignored", scan_id=None)
        mode = (
            ScanMode.FULL
            if before == _ZERO_SHA or repo.last_scanned_sha is None
            else ScanMode.INCREMENTAL
        )
        scope = Scope(organization_id=repo.organization_id, user_id=_SENTINEL_ACTOR_ID)
        result = ScanService(self._session, self._settings).trigger(
            scope, repo.id, mode=mode, request_id=request_id, system_actor=True
        )
        _log.info(
            "ci.push.accepted",
            repository_id=str(repo.id),
            scan_id=str(result.scan.id),
            created=result.created,
            mode=mode.value,
            after_sha=after,
        )
        return PushResult(
            status="queued" if result.created else "coalesced", scan_id=result.scan.id
        )
