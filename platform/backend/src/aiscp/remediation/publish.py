"""Publish an accepted remediation as a GitHub PR, merge it on operator request, clean up.

Quick task 261209-u41. Flow (deterministic; the AI never drives any step):

1. **publish**: only for an ``accepted`` remediation whose static checks have no FAILED result.
   A branch ``aiscp/fix-<finding>-a<attempt>[-r<revision>]`` is cut from the *current* head of
   the default branch. The reviewed diff is re-applied to the file at that head and proven
   against the reviewed diff (:mod:`aiscp.remediation.patching`). Only that file is committed,
   and a PR is opened. Retries reuse the same branch and PR.
2. **merge** (explicit operator click): the PR head must still be the head the platform
   produced; anything else is refused. If GitHub reports a conflict (base moved over the same
   lines), the platform rebuilds the fix on the latest base as a new PR and asks for review
   again: it never merges content the operator has not seen. If the branch is only *behind*
   and GitHub requires it to be current, the platform runs GitHub's update-branch (a merge
   commit, never a force push). The merge is a squash merge guarded by ``sha=<head>``. The
   remediation branch is deleted afterwards.
3. **refresh**: picks up merges or closes done on GitHub and deletes the merged branch.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

import structlog
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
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
)
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding, FindingHistory, FindingStatus
from aiscp.providers.base import (
    ProviderAuthError,
    ProviderError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderRateLimitedError,
)
from aiscp.providers.github.pulls import (
    GitHubPullClient,
    MergeNotAllowedError,
    ProviderConflictError,
    PullInfo,
)
from aiscp.remediation.codes import RemediationState
from aiscp.remediation.guards import GuardRejected, decode_original
from aiscp.remediation.models import Remediation
from aiscp.remediation.patching import PatchConflict, PatchMismatch, apply_reviewed_diff
from aiscp.remediation.pr_body import build_pr_body, build_title
from aiscp.remediation.pr_models import PullRequestState, RemediationPullRequest
from aiscp.remediation.schemas import checks_allow_accept
from aiscp.repositories.models import Repository
from aiscp.repositories.repository import RepositoryRepository
from aiscp.scanner.files import InvalidRepoPath, is_excluded, validate_repo_path
from aiscp.settings.service import CredentialService

_log = structlog.get_logger(__name__)
_UTF8_BOM: Final = b"\xef\xbb\xbf"
_MERGEABLE_POLLS: Final = 5
_POLL_SECONDS: Final = 1.0
# Bounds the GitHub calls one scan makes while it holds its lease; the rest sync next scan.
_SYNC_MAX_PER_RUN: Final = 50


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class PublishResult:
    pull_request: RemediationPullRequest
    created: bool
    notice: str | None = None


@dataclass(slots=True)
class SyncCounts:
    merged: int = 0
    closed: int = 0
    still_open: int = 0
    failed: int = 0


def _provider_error(exc: ProviderError) -> AppError:
    """Map provider failures to problem responses; messages are fixed, never token text."""
    if isinstance(exc, ProviderRateLimitedError):
        return TooManyRequestsError(str(exc), retry_after_seconds=exc.retry_after)
    if isinstance(exc, ProviderAuthError):
        return BadRequestError(str(exc), extra={"code": "github_token_invalid"})
    if isinstance(exc, ProviderPermissionError):
        return ForbiddenError(
            "The GitHub token cannot write to this repository. It needs Contents and "
            "Pull requests write access."
        )
    if isinstance(exc, ProviderNotFoundError):
        return ConflictError("The repository, branch or file is no longer available on GitHub.")
    if isinstance(exc, ProviderConflictError | MergeNotAllowedError):
        return ConflictError(str(exc))
    return BadGatewayError(str(exc))


class PullRequestService:
    """Publishes, merges and refreshes remediation pull requests (tenant-scoped)."""

    def __init__(
        self,
        session: Session,
        settings: Settings,
        client: GitHubPullClient,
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
        self._system_actor = False

    # -- loading ------------------------------------------------------------------------------

    def _remediation(self, scope: Scope, remediation_id: uuid.UUID) -> Remediation:
        # Row lock: concurrent publish/merge clicks for one remediation are serialised.
        stmt = (
            select(Remediation)
            .where(
                Remediation.id == remediation_id,
                Remediation.organization_id == scope.organization_id,
            )
            .with_for_update()
        )
        remediation = self._session.scalar(stmt)
        if remediation is None:
            raise NotFoundError("Remediation not found.")
        return remediation

    def _row(self, scope: Scope, remediation_id: uuid.UUID) -> RemediationPullRequest | None:
        return self._session.scalar(
            select(RemediationPullRequest).where(
                RemediationPullRequest.remediation_id == remediation_id,
                RemediationPullRequest.organization_id == scope.organization_id,
            )
        )

    def _repository(self, scope: Scope, repository_id: uuid.UUID) -> Repository:
        repo = self._repos.get(scope.organization_id, repository_id)
        if repo is None:
            raise NotFoundError("Remediation not found.")
        return repo

    def _token(self, scope: Scope) -> SecretStr:
        try:
            return CredentialService(self._session, self._settings).reveal_for_internal_use(
                scope, "github_pat"
            )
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

    # -- reads ----------------------------------------------------------------------------------

    def get(self, scope: Scope, remediation_id: uuid.UUID) -> RemediationPullRequest:
        row = self._row(scope, remediation_id)
        if row is None:
            raise NotFoundError("No pull request has been created for this remediation.")
        return row

    # -- publish --------------------------------------------------------------------------------

    def publish(
        self,
        scope: Scope,
        remediation_id: uuid.UUID,
        *,
        request_id: str | None,
        system_actor: bool = False,
    ) -> PublishResult:
        """``system_actor``: the worker's auto-publish; recorded with no human actor."""
        self._system_actor = system_actor
        remediation = self._remediation(scope, remediation_id)
        existing = self._row(scope, remediation_id)
        if existing is not None and existing.status != PullRequestState.CLOSED.value:
            return PublishResult(pull_request=existing, created=False)
        self._check_publishable(remediation)
        repo = self._repository(scope, remediation.repository_id)
        if repo.can_write is False:
            raise ConflictError("The configured GitHub token cannot write to this repository.")
        finding = self._session.get(Finding, remediation.finding_id)
        if finding is None or finding.organization_id != scope.organization_id:
            raise NotFoundError("Remediation not found.")

        revision = 1 if existing is None else existing.revision + 1
        token = self._token(scope)
        try:
            branch, pull = self._open(token, repo, remediation, finding, revision)
        except ProviderError as exc:
            raise _provider_error(exc) from None

        row = existing or RemediationPullRequest(
            id=uuid.uuid7(),
            organization_id=scope.organization_id,
            repository_id=repo.id,
            remediation_id=remediation.id,
            created_by=None if system_actor else scope.user_id,
        )
        self._apply_pull(row, pull, branch=branch, base_branch=repo.default_branch)
        row.revision = revision
        row.status = PullRequestState.OPEN.value
        row.branch_deleted = False
        self._session.add(row)
        self._record(scope, AuditAction.REMEDIATION_PR_OPENED, row, request_id)
        self._session.flush()
        return PublishResult(pull_request=row, created=True)

    @staticmethod
    def _check_publishable(remediation: Remediation) -> None:
        if remediation.status != RemediationState.ACCEPTED.value:
            raise ConflictError("Only an accepted fix can be published as a pull request.")
        if (
            remediation.diff is None
            or remediation.diff_sha256 is None
            or not checks_allow_accept(remediation.checks)
        ):
            raise ConflictError("This fix has a failed static check and cannot be published.")

    def _patched_bytes(self, remediation: Remediation, content: bytes, blob_sha: str) -> bytes:
        if remediation.diff is None or remediation.diff_sha256 is None:
            raise ConflictError("This fix has no reviewed diff to publish.")
        decoded = decode_original(content, max_file_bytes=self._settings.remediation_max_file_bytes)
        if isinstance(decoded, GuardRejected):
            raise ConflictError("The file on the default branch can no longer be patched.")
        try:
            text = apply_reviewed_diff(
                path=remediation.file_path,
                original=decoded.text,
                diff=remediation.diff,
                expected_sha256=remediation.diff_sha256,
                base_unchanged=blob_sha == remediation.blob_sha,
            )
        except PatchConflict, PatchMismatch:
            raise ConflictError(
                "The lines this fix changes were modified on the default branch. "
                "Request a new fix for the current code.",
                extra={"code": "remediation_patch_conflict"},
            ) from None
        return (_UTF8_BOM if decoded.bom else b"") + text.encode("utf-8")

    def _open(
        self,
        token: SecretStr,
        repo: Repository,
        remediation: Remediation,
        finding: Finding,
        revision: int,
    ) -> tuple[str, PullInfo]:
        path = remediation.file_path
        try:
            validate_repo_path(path)
        except InvalidRepoPath:
            raise ConflictError("The fix targets an invalid path.") from None
        if is_excluded(path, self._settings.remediation_denied_paths):
            raise ConflictError("The fix targets a path the platform must not modify.")

        owner, name, base_branch = repo.owner, repo.name, repo.default_branch
        # uuid7: the leading hex digits are a timestamp shared by every row of one scan, so the
        # branch is keyed on the remediation id's random tail (one branch per remediation).
        branch = f"aiscp/fix-{remediation.id.hex[-12:]}-a{remediation.attempt_number}"
        if revision > 1:
            branch += f"-r{revision}"
        gh = self._client
        owner_row = self._session.scalar(
            select(RemediationPullRequest.remediation_id).where(
                RemediationPullRequest.repository_id == repo.id,
                RemediationPullRequest.branch_name == branch,
            )
        )
        if owner_row is not None and owner_row != remediation.id:
            raise ConflictError("The fix branch name is already used by another remediation.")

        if gh.get_branch_sha(token, owner, name, branch) is not None:
            pull = gh.find_pull_for_branch(token, owner, name, branch)
            if pull is not None and pull.state == "open":
                return branch, pull  # retry after an interrupted publish: reuse it
            # Our own namespaced branch left by an interrupted attempt: start it over.
            gh.delete_branch(token, owner, name, branch)

        base_sha = gh.get_branch_sha(token, owner, name, base_branch)
        if base_sha is None:
            raise ConflictError(f"The default branch '{base_branch}' was not found on GitHub.")
        remote = gh.get_file(token, owner, name, path, base_sha)
        if remote is None:
            raise ConflictError("The file no longer exists on the default branch.")
        patched = self._patched_bytes(remediation, remote.content, remote.blob_sha)

        gh.create_branch(token, owner, name, branch, base_sha)
        gh.put_file(
            token,
            owner,
            name,
            path=path,
            branch=branch,
            content=patched,
            blob_sha=remote.blob_sha,
            message=build_title(finding),
        )
        pull = gh.create_pull(
            token,
            owner,
            name,
            title=build_title(finding),
            head=branch,
            base=base_branch,
            body=build_pr_body(remediation, finding),
        )
        if pull is None:
            pull = gh.find_pull_for_branch(token, owner, name, branch)
        if pull is None:
            raise BadGatewayError("GitHub did not open the pull request.")
        _log.info("remediation_pr_opened", remediation_id=str(remediation.id), pr=pull.number)
        return branch, pull

    @staticmethod
    def _apply_pull(
        row: RemediationPullRequest, pull: PullInfo, *, branch: str, base_branch: str
    ) -> None:
        row.branch_name = branch
        row.base_branch = base_branch
        row.base_sha = pull.base_sha
        row.head_sha = pull.head_sha
        row.pr_number = pull.number
        row.pr_url = pull.html_url

    # -- merge ----------------------------------------------------------------------------------

    def merge(
        self, scope: Scope, remediation_id: uuid.UUID, *, request_id: str | None
    ) -> PublishResult:
        remediation = self._remediation(scope, remediation_id)
        row = self.get(scope, remediation_id)
        if row.status == PullRequestState.MERGED.value:
            return PublishResult(pull_request=row, created=False)
        if row.status == PullRequestState.CLOSED.value:
            raise ConflictError("This pull request was closed. Create a new pull request first.")
        repo = self._repository(scope, row.repository_id)
        finding = self._session.get(Finding, remediation.finding_id)
        if finding is None:
            raise NotFoundError("Remediation not found.")
        token = self._token(scope)
        try:
            return self._merge(scope, token, repo, remediation, finding, row, request_id)
        except ProviderError as exc:
            raise _provider_error(exc) from None

    def _merge(
        self,
        scope: Scope,
        token: SecretStr,
        repo: Repository,
        remediation: Remediation,
        finding: Finding,
        row: RemediationPullRequest,
        request_id: str | None,
    ) -> PublishResult:
        gh, owner, name = self._client, repo.owner, repo.name
        pull = gh.get_pull(token, owner, name, row.pr_number)
        if pull.merged or pull.state == "closed":
            self._sync(scope, token, repo, row, pull, request_id)
            if row.status == PullRequestState.MERGED.value:
                return PublishResult(pull_request=row, created=False)
            raise ConflictError("This pull request was closed on GitHub.")
        if pull.head_sha != row.head_sha:
            raise ConflictError(
                "The pull request has commits the platform did not create. "
                "Review and merge it on GitHub.",
                extra={"code": "remediation_pr_head_changed"},
            )

        polls = 0
        while pull.mergeable is None and polls < _MERGEABLE_POLLS:
            self._sleep(_POLL_SECONDS)
            pull = gh.get_pull(token, owner, name, row.pr_number)
            polls += 1
        if pull.head_sha != row.head_sha:
            raise ConflictError(
                "The pull request changed while checking mergeability. Try again.",
                extra={"code": "remediation_pr_head_changed"},
            )
        if pull.mergeable is False or pull.mergeable_state == "dirty":
            return self._rebuild(scope, token, repo, remediation, finding, row, request_id)

        try:
            merge_sha = gh.merge_pull(
                token,
                owner,
                name,
                row.pr_number,
                head_sha=row.head_sha,
                commit_title=f"{build_title(finding)} (#{row.pr_number})",
            )
        except MergeNotAllowedError:
            if pull.mergeable_state != "behind":
                raise
            return self._update_branch(token, repo, row, pull)

        self._mark_merged(row, merge_sha, merged_by=scope.user_id)
        self._delete_branch(token, repo, row)
        self._record(scope, AuditAction.REMEDIATION_PR_MERGED, row, request_id)
        self._session.flush()
        return PublishResult(pull_request=row, created=False)

    def _update_branch(
        self, token: SecretStr, repo: Repository, row: RemediationPullRequest, pull: PullInfo
    ) -> PublishResult:
        """Bring a behind branch up to date (GitHub merge commit, no force push)."""
        gh = self._client
        gh.update_pull_branch(token, repo.owner, repo.name, row.pr_number, row.head_sha)
        for _ in range(_MERGEABLE_POLLS):
            self._sleep(_POLL_SECONDS)
            pull = gh.get_pull(token, repo.owner, repo.name, row.pr_number)
            if pull.head_sha != row.head_sha:
                break
        row.head_sha = pull.head_sha
        self._session.flush()
        return PublishResult(
            pull_request=row,
            created=False,
            notice=(
                "The branch was updated with the latest default branch. Wait for required "
                "checks to pass, then press Merge again."
            ),
        )

    def _rebuild(
        self,
        scope: Scope,
        token: SecretStr,
        repo: Repository,
        remediation: Remediation,
        finding: Finding,
        row: RemediationPullRequest,
        request_id: str | None,
    ) -> PublishResult:
        """Re-create the fix on the latest base as a new PR; the old one is closed."""
        old_number, revision = row.pr_number, row.revision + 1
        branch, pull = self._open(token, repo, remediation, finding, revision)
        self._client.close_pull(token, repo.owner, repo.name, old_number)
        self._delete_branch(token, repo, row)
        self._apply_pull(row, pull, branch=branch, base_branch=repo.default_branch)
        row.revision = revision
        row.branch_deleted = False
        self._record(
            scope,
            AuditAction.REMEDIATION_PR_REBUILT,
            row,
            request_id,
            extra={"replaced_pr_number": old_number},
        )
        self._session.flush()
        return PublishResult(
            pull_request=row,
            created=True,
            notice=(
                f"The default branch changed under pull request #{old_number}, so the fix was "
                f"rebuilt on the latest code as #{row.pr_number}. Review it, then press Merge."
            ),
        )

    # -- close (quick 261210-0z1) ------------------------------------------------------------------

    def close(
        self, scope: Scope, remediation_id: uuid.UUID, *, request_id: str | None
    ) -> RemediationPullRequest:
        """Close the PR without merging and delete its branch; idempotent.

        The fix stays accepted and its finding stays open. Auto-publish never republishes a
        fix that has a PR row, so the operator's decision is final unless they republish it.
        A PR already merged on GitHub is synced and returned as merged instead.
        """
        self._remediation(scope, remediation_id)  # row lock + tenant check
        row = self.get(scope, remediation_id)
        if row.status == PullRequestState.CLOSED.value:
            return row
        if row.status == PullRequestState.MERGED.value:
            raise ConflictError("This pull request is already merged.")
        repo = self._repository(scope, row.repository_id)
        token = self._token(scope)
        try:
            pull = self._client.get_pull(token, repo.owner, repo.name, row.pr_number)
            if pull.merged:
                self._sync(scope, token, repo, row, pull, request_id)
                self._session.flush()
                return row
            if pull.state == "open":
                self._client.close_pull(token, repo.owner, repo.name, row.pr_number)
            if not row.branch_deleted:
                self._delete_branch(token, repo, row)
        except ProviderError as exc:
            raise _provider_error(exc) from None
        row.status = PullRequestState.CLOSED.value
        self._record(
            scope,
            AuditAction.REMEDIATION_PR_CLOSED,
            row,
            request_id,
            extra={"closed_by": "operator"},
        )
        self._session.flush()
        _log.info("remediation_pr_closed", remediation_id=str(remediation_id), pr=row.pr_number)
        return row

    # -- refresh --------------------------------------------------------------------------------

    def refresh(
        self, scope: Scope, remediation_id: uuid.UUID, *, request_id: str | None
    ) -> RemediationPullRequest:
        row = self.get(scope, remediation_id)
        if row.status == PullRequestState.MERGED.value and row.branch_deleted:
            return row
        repo = self._repository(scope, row.repository_id)
        token = self._token(scope)
        try:
            pull = self._client.get_pull(token, repo.owner, repo.name, row.pr_number)
            self._sync(scope, token, repo, row, pull, request_id)
        except ProviderError as exc:
            raise _provider_error(exc) from None
        self._session.flush()
        return row

    def sync_open_for_repository(self, scope: Scope, repository_id: uuid.UUID) -> SyncCounts:
        """Pull GitHub's state for every PR row still ``open`` (quick 261210-3ng).

        Run by the worker after a completed scan, so PRs merged or closed directly on GitHub stop
        showing as open. A merge seen here does not resolve the finding: the scan that just ran
        is authoritative for finding status. Each PR is isolated in a savepoint; a provider or
        credential failure is logged with its class and never raised.
        """
        self._system_actor = True
        counts = SyncCounts()
        rows = list(
            self._session.scalars(
                select(RemediationPullRequest)
                .where(
                    RemediationPullRequest.organization_id == scope.organization_id,
                    RemediationPullRequest.repository_id == repository_id,
                    RemediationPullRequest.status == PullRequestState.OPEN.value,
                )
                .order_by(RemediationPullRequest.pr_number)
                .limit(_SYNC_MAX_PER_RUN)
            )
        )
        if not rows:
            return counts
        repo = self._repos.get(scope.organization_id, repository_id)
        if repo is None:
            return counts
        try:
            token = self._token(scope)
        except AppError:
            _log.info("remediation_pr_sync.skipped", repository_id=str(repository_id))
            return counts
        for row in rows:
            try:
                with self._session.begin_nested():
                    pull = self._client.get_pull(token, repo.owner, repo.name, row.pr_number)
                    self._sync(scope, token, repo, row, pull, None, resolve_finding=False)
            except ProviderError as exc:
                counts.failed += 1
                _log.warning(
                    "remediation_pr_sync.failed",
                    repository_id=str(repository_id),
                    pr=row.pr_number,
                    error_class=type(exc).__name__,
                )
                continue
            if row.status == PullRequestState.MERGED.value:
                counts.merged += 1
            elif row.status == PullRequestState.CLOSED.value:
                counts.closed += 1
            else:
                counts.still_open += 1
        self._session.flush()
        _log.info(
            "remediation_pr_sync.done",
            repository_id=str(repository_id),
            merged=counts.merged,
            closed=counts.closed,
            still_open=counts.still_open,
            failed=counts.failed,
        )
        return counts

    def _sync(
        self,
        scope: Scope,
        token: SecretStr,
        repo: Repository,
        row: RemediationPullRequest,
        pull: PullInfo,
        request_id: str | None,
        *,
        resolve_finding: bool = True,
    ) -> None:
        if pull.merged:
            if row.status != PullRequestState.MERGED.value:
                self._mark_merged(
                    row,
                    pull.merge_commit_sha or pull.head_sha,
                    merged_by=None,
                    resolve_finding=resolve_finding,
                )
                self._record(scope, AuditAction.REMEDIATION_PR_MERGED, row, request_id)
            if not row.branch_deleted:
                self._delete_branch(token, repo, row)
        elif pull.state == "closed" and row.status == PullRequestState.OPEN.value:
            row.status = PullRequestState.CLOSED.value
            self._record(scope, AuditAction.REMEDIATION_PR_CLOSED, row, request_id)

    # -- helpers ----------------------------------------------------------------------------------

    def _mark_merged(
        self,
        row: RemediationPullRequest,
        merge_sha: str,
        *,
        merged_by: uuid.UUID | None,
        resolve_finding: bool = True,
    ) -> None:
        row.status = PullRequestState.MERGED.value
        row.merge_commit_sha = merge_sha
        row.merged_at = self._clock()
        row.merged_by = merged_by
        if resolve_finding:
            self._resolve_finding(row, merged_by)

    def _resolve_finding(self, row: RemediationPullRequest, actor: uuid.UUID | None) -> None:
        """The merged fix closes its finding now; a later scan reopens it if still detected."""
        remediation = self._session.get(Remediation, row.remediation_id)
        finding = (
            self._session.get(Finding, remediation.finding_id) if remediation is not None else None
        )
        if finding is None or finding.status not in (
            FindingStatus.OPEN.value,
            FindingStatus.REOPENED.value,
        ):
            return
        old_status, now = finding.status, self._clock()
        finding.status = FindingStatus.FIXED.value
        finding.status_changed_at = now
        self._session.add(
            FindingHistory(
                id=uuid.uuid7(),
                organization_id=finding.organization_id,
                finding_id=finding.id,
                scan_id=None,
                from_status=old_status,
                to_status=FindingStatus.FIXED.value,
                actor_user_id=actor,
                reason=f"Fixed by merged pull request #{row.pr_number}",
            )
        )

    def _delete_branch(
        self, token: SecretStr, repo: Repository, row: RemediationPullRequest
    ) -> None:
        self._client.delete_branch(token, repo.owner, repo.name, row.branch_name)
        row.branch_deleted = True

    def _record(
        self,
        scope: Scope,
        action: AuditAction,
        row: RemediationPullRequest,
        request_id: str | None,
        *,
        extra: dict[str, object] | None = None,
    ) -> None:
        self._audit.record(
            # A Scope would default the actor to its user; system actions record none.
            organization_id=scope.organization_id if self._system_actor else scope,
            action=action,
            actor_user_id=None if self._system_actor else scope.user_id,
            target_type="remediation",
            target_id=str(row.remediation_id),
            metadata={
                "pr_number": row.pr_number,
                "branch": row.branch_name,
                "head_sha": row.head_sha,
                "merge_commit_sha": row.merge_commit_sha,
                **(extra or {}),
            },
            request_id=request_id,
        )
