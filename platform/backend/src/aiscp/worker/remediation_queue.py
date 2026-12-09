"""PostgreSQL SKIP LOCKED job queue for remediation attempts (ADR 0006 semantics).

This is a parallel class to :class:`aiscp.worker.queue.JobQueue` rather than a generalization of
it: ``JobQueue`` is typed to ``Scan``/``ScanLifecycle``/``Repository.last_scan_status`` and the
scan path stays untouched. Claims use ``FOR UPDATE SKIP LOCKED``; heartbeats, release and the
``is_owned`` finalize check are fenced on ``(status='running', lease_owner, attempts)``.

Lock order: whenever both rows are needed, the finding row is locked before the remediation row
(the same order the remediation API uses). The claim/recover paths lock only the remediation row
and never wait on a lock (SKIP LOCKED), so they cannot take part in a deadlock cycle.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from aiscp.core.config import Settings
from aiscp.core.logging import get_logger
from aiscp.findings.models import Finding
from aiscp.remediation.codes import RemediationReasonCode, RemediationState
from aiscp.remediation.lifecycle import RemediationLifecycle
from aiscp.remediation.models import Remediation

_log = get_logger(__name__)

# Slack between the job timeout and the hard deadline after which heartbeats stop extending.
_HARD_DEADLINE_SLACK_SECONDS = 30


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class ClaimedRemediation:
    """Lease token representing a claimed running remediation attempt."""

    remediation_id: uuid.UUID
    attempt: int
    organization_id: uuid.UUID
    repository_id: uuid.UUID
    finding_id: uuid.UUID
    requested_by: uuid.UUID | None
    hard_deadline_utc: datetime


class RemediationQueue:
    """Coordinates remediation claiming and the lease lifecycle in PostgreSQL."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        settings: Settings,
        worker_id: str,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._worker_id = worker_id
        self._clock = clock

    def recover_expired(self) -> int:
        """Requeue (or fail with ``worker_lost``) running attempts whose lease has expired."""
        now = self._clock()
        recovered = 0
        lifecycle = RemediationLifecycle(clock=self._clock)
        with self._session_factory() as session:
            while True:
                stmt = (
                    select(Remediation)
                    .where(
                        Remediation.status == RemediationState.RUNNING.value,
                        Remediation.lease_expires_at < now,
                    )
                    .order_by(Remediation.lease_expires_at.asc(), Remediation.id.asc())
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                remediation = session.scalar(stmt)
                if remediation is None:
                    break

                if remediation.attempts < remediation.max_attempts:
                    lifecycle.requeue(remediation)
                    outcome = RemediationState.QUEUED.value
                else:
                    lifecycle.fail(remediation, RemediationReasonCode.WORKER_LOST)
                    outcome = RemediationState.FAILED.value
                session.commit()
                recovered += 1
                _log.info(
                    "remediation.queue.recovered",
                    remediation_id=str(remediation.id),
                    finding_id=str(remediation.finding_id),
                    outcome=outcome,
                )
        return recovered

    def claim(self) -> ClaimedRemediation | None:
        """Claim the oldest queued remediation using FOR UPDATE SKIP LOCKED."""
        now = self._clock()
        with self._session_factory() as session:
            stmt = (
                select(Remediation)
                .where(Remediation.status == RemediationState.QUEUED.value)
                .order_by(Remediation.created_at.asc(), Remediation.id.asc())
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            remediation = session.scalar(stmt)
            if remediation is None:
                return None

            RemediationLifecycle(clock=self._clock).start(remediation)
            remediation.attempts += 1
            remediation.lease_owner = self._worker_id
            remediation.heartbeat_at = now
            remediation.lease_expires_at = now + timedelta(
                seconds=self._settings.remediation_lease_seconds
            )

            claimed = ClaimedRemediation(
                remediation_id=remediation.id,
                attempt=remediation.attempts,
                organization_id=remediation.organization_id,
                repository_id=remediation.repository_id,
                finding_id=remediation.finding_id,
                requested_by=remediation.requested_by,
                hard_deadline_utc=now
                + timedelta(
                    seconds=self._settings.remediation_timeout_seconds
                    + _HARD_DEADLINE_SLACK_SECONDS
                ),
            )
            session.commit()
        _log.info(
            "remediation.queue.claimed",
            remediation_id=str(claimed.remediation_id),
            finding_id=str(claimed.finding_id),
            attempt=claimed.attempt,
        )
        return claimed

    def heartbeat(self, claimed: ClaimedRemediation) -> bool:
        """Extend the lease iff this worker+attempt still owns it and before the hard deadline."""
        now = self._clock()
        if now >= claimed.hard_deadline_utc:
            return False
        new_expiry = now + timedelta(seconds=self._settings.remediation_lease_seconds)
        with self._session_factory() as session:
            stmt = (
                update(Remediation)
                .where(
                    Remediation.id == claimed.remediation_id,
                    Remediation.status == RemediationState.RUNNING.value,
                    Remediation.lease_owner == self._worker_id,
                    Remediation.attempts == claimed.attempt,
                )
                .values(heartbeat_at=now, lease_expires_at=new_expiry)
                .returning(Remediation.id)
                .execution_options(synchronize_session=False)
            )
            updated_id = session.scalar(stmt)
            session.commit()
            return updated_id is not None

    def is_owned(self, session: Session, claimed: ClaimedRemediation) -> Remediation | None:
        """Lock the finding then the attempt; return the attempt only if this lease still owns it.

        Used by the runner's fenced finalize: the caller writes the terminal state in the same
        transaction while holding both row locks, then commits.
        """
        session.scalar(
            select(Finding.id)
            .where(
                Finding.id == claimed.finding_id,
                Finding.organization_id == claimed.organization_id,
            )
            .with_for_update()
        )
        row = session.scalar(
            select(Remediation)
            .where(
                Remediation.id == claimed.remediation_id,
                Remediation.organization_id == claimed.organization_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            row is None
            or row.status != RemediationState.RUNNING.value
            or row.lease_owner != self._worker_id
            or row.attempts != claimed.attempt
        ):
            return None
        return row

    def release(self, claimed: ClaimedRemediation) -> None:
        """Return an owned attempt to queued, refunding the job attempt (graceful shutdown)."""
        with self._session_factory() as session:
            row = session.scalar(
                select(Remediation)
                .where(Remediation.id == claimed.remediation_id)
                .with_for_update()
            )
            if (
                row is None
                or row.status != RemediationState.RUNNING.value
                or row.lease_owner != self._worker_id
                or row.attempts != claimed.attempt
            ):
                return
            RemediationLifecycle(clock=self._clock).requeue(row)
            row.attempts = max(0, row.attempts - 1)
            session.commit()
        _log.info(
            "remediation.queue.released",
            remediation_id=str(claimed.remediation_id),
            finding_id=str(claimed.finding_id),
        )
