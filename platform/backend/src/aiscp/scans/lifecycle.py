"""Scan state machine, terminal outcome persistence, and fixed failure messages."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Final

from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.findings.reconcile import FindingReconciler, ReconcileCounts
from aiscp.repositories.models import Repository, ScanStatus
from aiscp.scans.models import (
    TERMINAL_SCAN_STATES,
    Scan,
    ScanFailureCode,
    ScanFileError,
    ScanState,
)
from aiscp.scans.outcome import ScanOutcome
from aiscp.scans.repository import ScanRepository

MAX_STORED_FILE_ERRORS: Final = 200


class InvalidScanTransition(Exception):
    """Raised when an illegal scan state transition is requested."""


ALLOWED_TRANSITIONS: Final[Mapping[ScanState, frozenset[ScanState]]] = {
    ScanState.PENDING: frozenset({ScanState.RUNNING, ScanState.FAILED, ScanState.CANCELLED}),
    ScanState.RUNNING: frozenset(
        {ScanState.COMPLETED, ScanState.FAILED, ScanState.PENDING, ScanState.CANCELLED}
    ),
    ScanState.COMPLETED: frozenset(),
    ScanState.FAILED: frozenset(),
    ScanState.CANCELLED: frozenset(),
}

FAILURE_MESSAGES: Final[Mapping[ScanFailureCode, str]] = {
    ScanFailureCode.TOKEN_MISSING: (
        "No valid GitHub access token is configured for this organization."
    ),
    ScanFailureCode.NOT_READABLE: (
        "The configured GitHub access token does not have read permission for this repository."
    ),
    ScanFailureCode.GIT_AUTH: (
        "GitHub rejected the configured token while fetching the repository."
    ),
    ScanFailureCode.GIT_NOT_FOUND: (
        "The repository or configured default branch could not be found on GitHub."
    ),
    ScanFailureCode.COMMIT_NOT_FOUND: (
        "The requested commit could not be fetched from the repository."
    ),
    ScanFailureCode.GIT_FAILED: ("Git failed while retrieving repository contents."),
    ScanFailureCode.GIT_TIMEOUT: ("Git timed out while retrieving repository contents."),
    ScanFailureCode.REPO_TOO_LARGE: ("The repository exceeds the configured maximum size limit."),
    ScanFailureCode.TOO_MANY_FILES: (
        "The repository exceeds the configured maximum scanned file limit."
    ),
    ScanFailureCode.SCAN_TIMEOUT: ("The scan exceeded its configured maximum execution time."),
    ScanFailureCode.ENGINE_ERROR: (
        "The pattern matching engine encountered an unexpected internal error."
    ),
    ScanFailureCode.WORKER_LOST: (
        "The worker stopped while running this scan and the retry limit was reached."
    ),
    ScanFailureCode.INTERNAL_ERROR: (
        "An unexpected internal error occurred while running the scan."
    ),
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ScanLifecycle:
    """Enforces scan state transitions and persists terminal scan outcomes atomically."""

    def __init__(self, session: Session, clock: Callable[[], datetime] = _utcnow) -> None:
        self._session = session
        self._clock = clock
        self._scans = ScanRepository(session)
        self._reconciler = FindingReconciler(session)
        self._audit = AuditService(session)

    def transition(self, scan: Scan, to: ScanState, *, at: datetime | None = None) -> None:
        """Transition ``scan`` to state ``to`` while enforcing ALLOWED_TRANSITIONS."""
        current = ScanState(scan.status)
        if to not in ALLOWED_TRANSITIONS[current]:
            raise InvalidScanTransition(
                f"Cannot transition scan {scan.id} from {current.value} to {to.value}."
            )
        now = at or self._clock()
        scan.status = to.value
        if current == ScanState.PENDING and to == ScanState.RUNNING and scan.started_at is None:
            scan.started_at = now
        elif current == ScanState.RUNNING and to == ScanState.PENDING:
            scan.requeued_at = now
        elif to in TERMINAL_SCAN_STATES:
            scan.finished_at = now

    def complete(
        self,
        scan: Scan,
        outcome: ScanOutcome,
        *,
        at: datetime | None = None,
    ) -> ReconcileCounts:
        """Finalize a running scan as completed and reconcile all findings."""
        now = at or self._clock()
        self.transition(scan, ScanState.COMPLETED, at=now)
        counts = self._reconciler.apply(scan, outcome, at=now)

        scan.mode = outcome.effective_mode.value
        scan.commit_sha = outcome.commit_sha
        scan.commit_subject = outcome.commit_subject
        scan.before_sha = outcome.before_sha
        scan.fallback_reason = outcome.fallback_reason
        scan.engine_version = outcome.engine_version
        scan.ruleset_hash = outcome.ruleset_hash
        scan.config_snapshot = dict(outcome.config_snapshot)
        scan.findings_count = counts.observed
        scan.critical_count = counts.by_severity.get("critical", 0)
        scan.high_count = counts.by_severity.get("high", 0)
        scan.medium_count = counts.by_severity.get("medium", 0)
        scan.low_count = counts.by_severity.get("low", 0)
        scan.info_count = counts.by_severity.get("info", 0)
        scan.new_count = counts.new
        scan.fixed_count = counts.fixed
        scan.reopened_count = counts.reopened
        scan.removed_count = counts.removed
        scan.files_scanned = len(outcome.scanned_paths)
        scan.files_skipped = outcome.files_skipped
        scan.error_count = len(outcome.file_errors)
        scan.scanner = outcome.scanner_label
        scan.ai_status = outcome.ai.status.value
        scan.ai_summary = outcome.ai.to_json()

        stored_errors = [
            ScanFileError(
                id=uuid.uuid7(),
                organization_id=scan.organization_id,
                scan_id=scan.id,
                file_path=err.path,
                code=err.code,
                message=err.message,
            )
            for err in outcome.file_errors[:MAX_STORED_FILE_ERRORS]
        ]
        self._scans.add_file_errors(stored_errors)

        repo = self._session.get(Repository, scan.repository_id)
        if repo is not None:
            repo.last_scan_status = ScanStatus.COMPLETED.value
            repo.last_scan_ai_status = outcome.ai.status.value
            repo.last_scanned_at = now
            repo.last_scanned_sha = outcome.commit_sha

        self._session.flush()
        self._audit.record(
            organization_id=scan.organization_id,
            action=AuditAction.SCAN_COMPLETED,
            actor_user_id=None,
            target_type="scan",
            target_id=str(scan.id),
            metadata={
                "scan_id": str(scan.id),
                "mode": outcome.effective_mode.value,
                "counts": {
                    "observed": counts.observed,
                    "new": counts.new,
                    "fixed": counts.fixed,
                    "reopened": counts.reopened,
                    "removed": counts.removed,
                },
                "error_count": len(outcome.file_errors),
                "ai_status": outcome.ai.status.value,
                "ai_provider": outcome.ai.provider,
                "ai_model": outcome.ai.model,
            },
        )
        self._session.flush()
        return counts

    def fail(
        self,
        scan: Scan,
        code: ScanFailureCode,
        *,
        at: datetime | None = None,
    ) -> None:
        """Finalize a scan as failed with fixed per-code messaging and NULL counters."""
        now = at or self._clock()
        self.transition(scan, ScanState.FAILED, at=now)
        scan.failure_code = code.value
        scan.failure_reason = FAILURE_MESSAGES[code]
        scan.findings_count = None
        scan.critical_count = None
        scan.high_count = None
        scan.medium_count = None
        scan.low_count = None
        scan.info_count = None
        scan.new_count = None
        scan.fixed_count = None
        scan.reopened_count = None
        scan.removed_count = None
        scan.files_scanned = None
        scan.files_skipped = None
        scan.error_count = None

        repo = self._session.get(Repository, scan.repository_id)
        if repo is not None:
            repo.last_scan_status = ScanStatus.FAILED.value
            repo.last_scan_ai_status = None

        self._session.flush()
        self._audit.record(
            organization_id=scan.organization_id,
            action=AuditAction.SCAN_FAILED,
            actor_user_id=None,
            target_type="scan",
            target_id=str(scan.id),
            metadata={"scan_id": str(scan.id), "failure_code": code.value},
        )
        self._session.flush()

    def cancel(
        self,
        scan: Scan,
        *,
        at: datetime | None = None,
        already_marked_cancelled: bool = False,
    ) -> None:
        """Finalize a cancellation-requested scan without reconciling findings or counts."""
        if scan.cancel_requested_at is None:
            raise InvalidScanTransition(
                f"Cannot cancel scan {scan.id} without cancel_requested_at."
            )
        was_running = ScanState(scan.status) == ScanState.RUNNING
        now = at or self._clock()
        if not already_marked_cancelled:
            self.transition(scan, ScanState.CANCELLED, at=now)
        else:
            was_running = False
            scan.finished_at = scan.finished_at or now
        scan.failure_code = None
        scan.failure_reason = None
        scan.findings_count = None
        scan.critical_count = None
        scan.high_count = None
        scan.medium_count = None
        scan.low_count = None
        scan.info_count = None
        scan.new_count = None
        scan.fixed_count = None
        scan.reopened_count = None
        scan.removed_count = None
        scan.files_scanned = None
        scan.files_skipped = None
        scan.error_count = None

        repo = self._session.get(Repository, scan.repository_id)
        if repo is not None:
            repo.last_scan_status = ScanStatus.CANCELLED.value
            repo.last_scan_ai_status = None

        self._session.flush()
        self._audit.record(
            organization_id=scan.organization_id,
            action=AuditAction.SCAN_CANCELLED,
            actor_user_id=None,
            target_type="scan",
            target_id=str(scan.id),
            metadata={
                "scan_id": str(scan.id),
                "cancelled_by": str(scan.cancelled_by) if scan.cancelled_by else None,
                "was_running": was_running,
            },
        )
        self._session.flush()
