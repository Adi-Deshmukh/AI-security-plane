"""Scan trigger, query, and cancellation service."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.config import Settings
from aiscp.core.errors import ConflictError, NotFoundError
from aiscp.core.scope import Scope
from aiscp.repositories.models import ScanStatus
from aiscp.repositories.repository import RepositoryRepository
from aiscp.scans.lifecycle import ScanLifecycle
from aiscp.scans.models import Scan, ScanFileError, ScanMode, ScanState
from aiscp.scans.repository import ScanRepository


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class TriggerResult:
    """Result returned when triggering a repository scan."""

    scan: Scan
    created: bool


CancelOutcome = Literal["cancelled", "cancel_requested", "already_cancelled", "already_requested"]


@dataclass(frozen=True, slots=True)
class CancelResult:
    """Result returned when requesting cancellation of a scan."""

    scan: Scan
    outcome: CancelOutcome


class ScanService:
    """Coordinates scan triggering, deduplication, scoped reads, and cancellation."""

    def __init__(
        self,
        session: Session,
        settings: Settings,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._session = session
        self._settings = settings
        self._clock = clock
        self._scans = ScanRepository(session)
        self._repos = RepositoryRepository(session)
        self._audit = AuditService(session)
        self._lifecycle = ScanLifecycle(session, clock=clock)

    def _new_pending_scan(
        self,
        scope: Scope,
        repository_id: uuid.UUID,
        *,
        mode: ScanMode,
        before_sha: str | None,
        after_sha: str | None,
        system_actor: bool = False,
    ) -> Scan:
        return Scan(
            id=uuid.uuid7(),
            organization_id=scope.organization_id,
            repository_id=repository_id,
            requested_mode=mode.value,
            status=ScanState.PENDING.value,
            requested_before_sha=before_sha,
            requested_after_sha=after_sha,
            max_attempts=self._settings.scan_max_attempts,
            triggered_by=None if system_actor else scope.user_id,
        )

    def trigger(
        self,
        scope: Scope,
        repository_id: uuid.UUID,
        *,
        mode: ScanMode,
        before_sha: str | None = None,
        after_sha: str | None = None,
        request_id: str | None = None,
        system_actor: bool = False,
    ) -> TriggerResult:
        """Create a pending scan or return the existing active scan for ``repository_id``.

        ``system_actor``: triggered by the platform (the CI push trigger), not by a person; the
        scan and its audit event then record no user (``scope.user_id`` is ignored).
        """
        repo = self._repos.get(scope.organization_id, repository_id, for_update=True)
        if repo is None:
            raise NotFoundError("Repository not found.")
        if not repo.can_read:
            raise ConflictError("The configured token cannot read this repository.")

        existing = self._scans.find_active(repository_id)
        if existing is not None:
            return TriggerResult(scan=existing, created=False)

        scan = self._new_pending_scan(
            scope,
            repository_id,
            mode=mode,
            before_sha=before_sha,
            after_sha=after_sha,
            system_actor=system_actor,
        )
        try:
            with self._session.begin_nested():
                self._scans.add(scan)
                self._session.flush()
        except IntegrityError as exc:
            raced = self._scans.find_active(repository_id)
            if raced is not None:
                return TriggerResult(scan=raced, created=False)
            scan = self._new_pending_scan(
                scope,
                repository_id,
                mode=mode,
                before_sha=before_sha,
                after_sha=after_sha,
                system_actor=system_actor,
            )
            try:
                with self._session.begin_nested():
                    self._scans.add(scan)
                    self._session.flush()
            except IntegrityError as retry_exc:
                raise ConflictError("A scan is already active for this repository.") from retry_exc
            _ = exc

        repo.last_scan_status = ScanStatus.PENDING.value
        metadata = {"scan_id": str(scan.id), "mode": mode.value}
        if system_actor:
            metadata["source"] = "ci_push"
        self._audit.record(
            organization_id=scope.organization_id if system_actor else scope,
            action=AuditAction.SCAN_TRIGGERED,
            target_type="scan",
            target_id=str(scan.id),
            metadata=metadata,
            request_id=request_id,
        )
        self._session.flush()
        return TriggerResult(scan=scan, created=True)

    def get(self, scope: Scope, scan_id: uuid.UUID) -> Scan:
        """Fetch a scan scoped to ``scope.organization_id`` or raise NotFoundError."""
        scan = self._scans.get(scope.organization_id, scan_id)
        if scan is None:
            raise NotFoundError("Scan not found.")
        return scan

    def list_for_repository(
        self,
        scope: Scope,
        repository_id: uuid.UUID,
        *,
        limit: int = 20,
        before: datetime | None = None,
    ) -> list[Scan]:
        """List scans for ``repository_id`` in newest-first order within ``scope``."""
        return self._scans.list_for_repository(
            scope.organization_id,
            repository_id,
            limit=limit,
            before=before,
        )

    def get_file_errors(
        self,
        scope: Scope,
        scan_id: uuid.UUID,
        *,
        limit: int = 50,
    ) -> list[ScanFileError]:
        """List persisted per-file errors for a scoped scan."""
        self.get(scope, scan_id)
        return self._scans.list_file_errors(scope.organization_id, scan_id, limit=limit)

    def _reload_scan(self, scan_id: uuid.UUID) -> Scan | None:
        return self._session.get(Scan, scan_id, populate_existing=True)

    def request_cancel(
        self,
        scope: Scope,
        scan_id: uuid.UUID,
        *,
        request_id: str | None = None,
    ) -> CancelResult:
        """Cancel a pending scan immediately or mark a running scan for worker cancellation."""
        now = self._clock()
        for _ in range(2):
            pending_stmt = (
                update(Scan)
                .where(
                    Scan.id == scan_id,
                    Scan.organization_id == scope.organization_id,
                    Scan.status == ScanState.PENDING.value,
                )
                .values(
                    status=ScanState.CANCELLED.value,
                    finished_at=now,
                    cancel_requested_at=now,
                    cancelled_by=scope.user_id,
                )
                .returning(Scan.id)
                .execution_options(synchronize_session=False)
            )
            pending_id = self._session.scalar(pending_stmt)
            if pending_id is not None:
                scan = self._reload_scan(scan_id)
                if scan is None:  # pragma: no cover - defensive
                    raise NotFoundError("Scan not found.")
                self._audit.record(
                    organization_id=scope,
                    action=AuditAction.SCAN_CANCEL_REQUESTED,
                    target_type="scan",
                    target_id=str(scan.id),
                    metadata={"scan_id": str(scan.id), "was_running": False},
                    request_id=request_id,
                )
                self._lifecycle.cancel(scan, at=now, already_marked_cancelled=True)
                self._session.flush()
                return CancelResult(scan=scan, outcome="cancelled")

            running_stmt = (
                update(Scan)
                .where(
                    Scan.id == scan_id,
                    Scan.organization_id == scope.organization_id,
                    Scan.status == ScanState.RUNNING.value,
                    Scan.cancel_requested_at.is_(None),
                )
                .values(cancel_requested_at=now, cancelled_by=scope.user_id)
                .returning(Scan.id)
                .execution_options(synchronize_session=False)
            )
            running_id = self._session.scalar(running_stmt)
            if running_id is not None:
                scan = self._reload_scan(scan_id)
                if scan is None:  # pragma: no cover - defensive
                    raise NotFoundError("Scan not found.")
                self._audit.record(
                    organization_id=scope,
                    action=AuditAction.SCAN_CANCEL_REQUESTED,
                    target_type="scan",
                    target_id=str(scan.id),
                    metadata={"scan_id": str(scan.id), "was_running": True},
                    request_id=request_id,
                )
                self._session.flush()
                return CancelResult(scan=scan, outcome="cancel_requested")

            existing = self._scans.get(scope.organization_id, scan_id)
            if existing is None:
                raise NotFoundError("Scan not found.")
            existing = self._reload_scan(existing.id) or existing
            state = ScanState(existing.status)
            if state == ScanState.PENDING:
                continue
            if state == ScanState.CANCELLED:
                return CancelResult(scan=existing, outcome="already_cancelled")
            if state == ScanState.RUNNING and existing.cancel_requested_at is not None:
                return CancelResult(scan=existing, outcome="already_requested")
            raise ConflictError("This scan has already finished and cannot be cancelled.")

        raise ConflictError("This scan has already finished and cannot be cancelled.")
