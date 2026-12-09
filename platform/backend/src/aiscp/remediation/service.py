"""Operator-facing remediation service: request / regenerate, accept / dismiss, scoped reads.

Execution model: this service only creates queued attempts and reads results. It never calls an
LLM, never decrypts the AI key and never touches git; the remediation worker does that work.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.config import Settings
from aiscp.core.errors import ConflictError, NotFoundError
from aiscp.core.scope import Scope
from aiscp.findings.models import SEVERITY_RANK, Finding, FindingStatus
from aiscp.remediation.codes import RemediationState
from aiscp.remediation.lifecycle import RemediationLifecycle
from aiscp.remediation.models import Remediation
from aiscp.remediation.repository import RemediationRepository
from aiscp.remediation.schemas import RemediationListOut, RemediationOut, checks_allow_accept
from aiscp.repositories.repository import RepositoryRepository
from aiscp.scanner.files import is_excluded
from aiscp.settings.models import CredentialKind
from aiscp.settings.repository import AIProviderConfigRepository, CredentialRepository

_ELIGIBLE_FINDING_STATUSES: Final = frozenset(
    {FindingStatus.OPEN.value, FindingStatus.REOPENED.value}
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class RequestResult:
    """Result of requesting a fix: the attempt and whether it was newly created."""

    remediation: Remediation
    created: bool


class RemediationService:
    """Creates queued remediation attempts and serves tenant-scoped reads."""

    def __init__(
        self,
        session: Session,
        settings: Settings,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._session = session
        self._settings = settings
        self._repo = RemediationRepository(session)
        self._repos = RepositoryRepository(session)
        self._audit = AuditService(session)
        self._lifecycle = RemediationLifecycle(clock=clock)

    # -- helpers ------------------------------------------------------------------------------

    def _finding(self, scope: Scope, finding_id: uuid.UUID, *, for_update: bool) -> Finding:
        stmt = select(Finding).where(
            Finding.id == finding_id, Finding.organization_id == scope.organization_id
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        finding = self._session.scalar(stmt)
        if finding is None:
            raise NotFoundError("Finding not found.")
        return finding

    def _ai_configured(self, scope: Scope) -> bool:
        """Presence check only: the API never decrypts the AI key (the worker does)."""
        return self._ai_configured_for(scope.organization_id)

    def _ai_configured_for(self, organization_id: uuid.UUID) -> bool:
        if AIProviderConfigRepository(self._session).get(organization_id) is None:
            return False
        key = CredentialRepository(self._session).get(
            organization_id, CredentialKind.AI_API_KEY.value
        )
        return key is not None

    def _new_attempt(self, scope: Scope, finding: Finding, attempt_number: int) -> Remediation:
        return Remediation(
            id=uuid.uuid7(),
            organization_id=scope.organization_id,
            repository_id=finding.repository_id,
            finding_id=finding.id,
            attempt_number=attempt_number,
            status=RemediationState.QUEUED.value,
            commit_sha=finding.commit_sha,
            file_path=finding.file_path,
            requested_by=scope.user_id,
            max_attempts=self._settings.remediation_max_job_attempts,
        )

    # -- request / regenerate -----------------------------------------------------------------

    def request(
        self, scope: Scope, finding_id: uuid.UUID, *, request_id: str | None
    ) -> RequestResult:
        """Queue a new attempt, or return the active one; supersedes a current proposal."""
        # The finding row lock serializes request/regenerate and accept/dismiss per finding.
        finding = self._finding(scope, finding_id, for_update=True)
        if finding.status not in _ELIGIBLE_FINDING_STATUSES:
            raise ConflictError("Fixes can only be requested for open or reopened findings.")
        repo = self._repos.get(scope.organization_id, finding.repository_id)
        if repo is None:
            raise NotFoundError("Finding not found.")
        if not repo.can_read:
            raise ConflictError("The configured token cannot read this repository.")
        if not self._ai_configured(scope):
            raise ConflictError("Configure an AI provider and API key before requesting a fix.")

        org_id = scope.organization_id
        existing = self._repo.find_active(org_id, finding.id)
        if existing is not None:
            return RequestResult(remediation=existing, created=False)

        used = self._repo.count_for_finding(org_id, finding.id)
        if used >= self._settings.remediation_max_attempts_per_finding:
            raise ConflictError("Attempt limit reached.")

        current = self._repo.find_current(org_id, finding.id, for_update=True)
        superseded: Remediation | None = None
        remediation = self._new_attempt(scope, finding, used + 1)
        try:
            # Supersede and insert in one savepoint so a lost race undoes both.
            with self._session.begin_nested():
                if current is not None and current.status == RemediationState.PROPOSED.value:
                    self._lifecycle.supersede(current)
                    superseded = current
                self._repo.add(remediation)
                self._session.flush()
        except IntegrityError as exc:
            raced = self._repo.find_active(org_id, finding.id)
            if raced is None:
                raise ConflictError("A fix request is already in progress.") from exc
            return RequestResult(remediation=raced, created=False)

        metadata: dict[str, object] = {
            "remediation_id": str(remediation.id),
            "finding_id": str(finding.id),
            "attempt_number": remediation.attempt_number,
        }
        if superseded is not None:
            metadata["superseded_remediation_id"] = str(superseded.id)
        self._audit.record(
            organization_id=scope,
            action=AuditAction.REMEDIATION_REQUESTED,
            target_type="remediation",
            target_id=str(remediation.id),
            metadata=metadata,
            request_id=request_id,
        )
        self._session.flush()
        return RequestResult(remediation=remediation, created=True)

    # -- automatic queueing after a completed scan (quick 261209-aut) --------------------------

    def queue_auto_for_findings(
        self,
        organization_id: uuid.UUID,
        finding_ids: Sequence[uuid.UUID],
        *,
        scan_id: uuid.UUID,
    ) -> int:
        """Queue proposals for findings that are new/reopened in a just-completed scan.

        Always-on behaviour with bounded cost: at most ``remediation_auto_max_per_scan``
        attempts, highest severities first. Every skip (no AI configured, unreadable repo,
        denied path, active attempt, operator-reviewed current attempt, attempt cap) is silent
        and returns no row — the scan outcome must never fail because of auto-remediation.
        Returns the number of attempts queued.
        """
        if not finding_ids or not self._ai_configured_for(organization_id):
            return 0
        findings = list(
            self._session.scalars(
                select(Finding).where(
                    Finding.id.in_(finding_ids),
                    Finding.organization_id == organization_id,
                )
            )
        )
        findings.sort(key=lambda f: (-SEVERITY_RANK.get(f.severity, -1), f.line, str(f.id)))
        queued = 0
        for finding in findings[: self._settings.remediation_auto_max_per_scan]:
            if self._queue_auto_one(finding, scan_id=scan_id) is not None:
                queued += 1
        return queued

    def _queue_auto_one(self, finding: Finding, *, scan_id: uuid.UUID) -> Remediation | None:
        org_id = finding.organization_id
        locked = self._session.scalar(
            select(Finding)
            .where(Finding.id == finding.id, Finding.organization_id == org_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked is None or locked.status not in _ELIGIBLE_FINDING_STATUSES:
            return None
        repo = self._repos.get(org_id, locked.repository_id)
        if repo is None or not repo.can_read:
            return None
        if is_excluded(locked.file_path, self._settings.remediation_denied_paths):
            return None
        if self._repo.find_active(org_id, locked.id) is not None:
            return None
        used = self._repo.count_for_finding(org_id, locked.id)
        if used >= self._settings.remediation_max_attempts_per_finding:
            return None
        current = self._repo.find_current(org_id, locked.id)
        if current is not None and current.status in (
            RemediationState.PROPOSED.value,
            RemediationState.ACCEPTED.value,
        ):
            # Never override an operator's pending review or recorded approval automatically.
            return None

        remediation = Remediation(
            id=uuid.uuid7(),
            organization_id=org_id,
            repository_id=locked.repository_id,
            finding_id=locked.id,
            attempt_number=used + 1,
            status=RemediationState.QUEUED.value,
            commit_sha=locked.commit_sha,
            file_path=locked.file_path,
            requested_by=None,
            max_attempts=self._settings.remediation_max_job_attempts,
        )
        try:
            with self._session.begin_nested():
                self._repo.add(remediation)
                self._session.flush()
        except IntegrityError:
            return None  # A concurrent request won the single-active-attempt race; skip.
        self._audit.record(
            organization_id=org_id,
            action=AuditAction.REMEDIATION_REQUESTED,
            actor_user_id=None,
            target_type="remediation",
            target_id=str(remediation.id),
            metadata={
                "remediation_id": str(remediation.id),
                "finding_id": str(locked.id),
                "attempt_number": remediation.attempt_number,
                "scan_id": str(scan_id),
                "trigger": "scan_auto",
            },
        )
        self._session.flush()
        return remediation

    # -- operator decisions -------------------------------------------------------------------

    def accept(
        self, scope: Scope, remediation_id: uuid.UUID, *, request_id: str | None
    ) -> Remediation:
        """proposed -> accepted, only for the current attempt with no FAILED check.

        The finding is intentionally left untouched: Fixed is driven by scans, not acceptance.
        """
        remediation = self._lock_for_decision(scope, remediation_id)
        current = self._repo.find_current(scope.organization_id, remediation.finding_id)
        if (
            remediation.status != RemediationState.PROPOSED.value
            or current is None
            or current.id != remediation.id
            # Re-derived from the stored checks JSON on every call; never a client flag.
            or not checks_allow_accept(remediation.checks)
        ):
            raise ConflictError("This proposal changed or cannot be accepted.")
        self._lifecycle.accept(remediation, actor_id=scope.user_id)
        self._record_decision(scope, remediation, AuditAction.REMEDIATION_ACCEPTED, request_id)
        return remediation

    def dismiss(
        self, scope: Scope, remediation_id: uuid.UUID, *, request_id: str | None
    ) -> Remediation:
        """proposed -> dismissed (allowed with or without failed checks)."""
        remediation = self._lock_for_decision(scope, remediation_id)
        if remediation.status != RemediationState.PROPOSED.value:
            raise ConflictError("This proposal changed or cannot be dismissed.")
        self._lifecycle.dismiss(remediation, actor_id=scope.user_id)
        self._record_decision(scope, remediation, AuditAction.REMEDIATION_DISMISSED, request_id)
        return remediation

    def _lock_for_decision(self, scope: Scope, remediation_id: uuid.UUID) -> Remediation:
        """Lock the finding, then the attempt: the same order as ``request`` (no deadlock),
        so a decision and a concurrent regenerate are serialized per finding."""
        found = self._repo.get(scope.organization_id, remediation_id)
        if found is None:
            raise NotFoundError("Remediation not found.")
        self._finding(scope, found.finding_id, for_update=True)
        locked = self._repo.lock_for_update(scope.organization_id, remediation_id)
        if locked is None:
            raise NotFoundError("Remediation not found.")
        return locked

    def _record_decision(
        self,
        scope: Scope,
        remediation: Remediation,
        action: AuditAction,
        request_id: str | None,
    ) -> None:
        self._audit.record(
            organization_id=scope,
            action=action,
            target_type="remediation",
            target_id=str(remediation.id),
            metadata={
                "remediation_id": str(remediation.id),
                "finding_id": str(remediation.finding_id),
                "attempt_number": remediation.attempt_number,
                "diff_sha256": remediation.diff_sha256,
            },
            request_id=request_id,
        )
        self._session.flush()

    # -- reads --------------------------------------------------------------------------------

    def list_for_finding(self, scope: Scope, finding_id: uuid.UUID) -> RemediationListOut:
        finding = self._finding(scope, finding_id, for_update=False)
        attempts = self._repo.list_for_finding(scope.organization_id, finding.id)
        cap = self._settings.remediation_max_attempts_per_finding
        return RemediationListOut(
            current=RemediationOut.from_model(attempts[0]) if attempts else None,
            history=[RemediationOut.from_model(r) for r in attempts[1:]],
            attempts_used=len(attempts),
            attempt_cap=cap,
            eligible=finding.status in _ELIGIBLE_FINDING_STATUSES and len(attempts) < cap,
        )

    def get(self, scope: Scope, remediation_id: uuid.UUID) -> Remediation:
        remediation = self._repo.get(scope.organization_id, remediation_id)
        if remediation is None:
            raise NotFoundError("Remediation not found.")
        return remediation
