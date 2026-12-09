"""PostgreSQL SKIP LOCKED job queue for scan claiming, heartbeats, recovery, and release."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from aiscp.core.config import Settings
from aiscp.repositories.models import Repository, ScanStatus
from aiscp.scans.lifecycle import ScanLifecycle
from aiscp.scans.models import Scan, ScanFailureCode, ScanState


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class ClaimedScan:
    """Lease token representing a claimed running scan attempt."""

    scan_id: uuid.UUID
    attempt: int
    organization_id: uuid.UUID
    repository_id: uuid.UUID
    triggered_by: uuid.UUID | None
    requested_mode: str
    requested_before_sha: str | None
    requested_after_sha: str | None
    hard_deadline_utc: datetime


class JobQueue:
    """Coordinates distributed scan claiming and lease lifecycle in PostgreSQL."""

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
        """Recover running scans whose lease has expired via SKIP LOCKED."""
        now = self._clock()
        recovered = 0
        with self._session_factory() as session:
            while True:
                stmt = (
                    select(Scan)
                    .where(
                        Scan.status == ScanState.RUNNING.value,
                        Scan.lease_expires_at < now,
                    )
                    .order_by(Scan.lease_expires_at.asc(), Scan.id.asc())
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                scan = session.scalar(stmt)
                if scan is None:
                    break

                lifecycle = ScanLifecycle(session, clock=self._clock)
                scan.lease_owner = None
                scan.lease_expires_at = None
                scan.heartbeat_at = None

                if scan.cancel_requested_at is not None:
                    lifecycle.cancel(scan, at=now)
                elif scan.attempts < scan.max_attempts:
                    lifecycle.transition(scan, ScanState.PENDING, at=now)
                    repo = session.get(Repository, scan.repository_id)
                    if repo is not None:
                        repo.last_scan_status = ScanStatus.PENDING.value
                else:
                    lifecycle.fail(scan, ScanFailureCode.WORKER_LOST, at=now)
                session.commit()
                recovered += 1
        return recovered

    def claim(self) -> ClaimedScan | None:
        """Claim the oldest pending scan using FOR UPDATE SKIP LOCKED."""
        now = self._clock()
        with self._session_factory() as session:
            stmt = (
                select(Scan)
                .where(Scan.status == ScanState.PENDING.value)
                .order_by(Scan.created_at.asc(), Scan.id.asc())
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            scan = session.scalar(stmt)
            if scan is None:
                return None

            lifecycle = ScanLifecycle(session, clock=self._clock)
            lifecycle.transition(scan, ScanState.RUNNING, at=now)
            scan.attempts += 1
            scan.lease_owner = self._worker_id
            scan.heartbeat_at = now
            scan.lease_expires_at = now + timedelta(seconds=self._settings.scan_lease_seconds)

            repo = session.get(Repository, scan.repository_id)
            if repo is not None:
                repo.last_scan_status = ScanStatus.RUNNING.value

            claimed = ClaimedScan(
                scan_id=scan.id,
                attempt=scan.attempts,
                organization_id=scan.organization_id,
                repository_id=scan.repository_id,
                triggered_by=scan.triggered_by,
                requested_mode=scan.requested_mode,
                requested_before_sha=scan.requested_before_sha,
                requested_after_sha=scan.requested_after_sha,
                hard_deadline_utc=now + timedelta(seconds=self._settings.scan_timeout_seconds + 30),
            )
            session.commit()
            return claimed

    def heartbeat(self, claimed: ClaimedScan) -> bool:
        """Extend the lease iff this worker+attempt still owns it and before hard deadline."""
        now = self._clock()
        if now >= claimed.hard_deadline_utc:
            return False
        new_expiry = now + timedelta(seconds=self._settings.scan_lease_seconds)
        with self._session_factory() as session:
            stmt = (
                update(Scan)
                .where(
                    Scan.id == claimed.scan_id,
                    Scan.status == ScanState.RUNNING.value,
                    Scan.lease_owner == self._worker_id,
                    Scan.attempts == claimed.attempt,
                )
                .values(heartbeat_at=now, lease_expires_at=new_expiry)
                .returning(Scan.id)
                .execution_options(synchronize_session=False)
            )
            updated_id = session.scalar(stmt)
            session.commit()
            return updated_id is not None

    def cancel_requested(self, claimed: ClaimedScan) -> bool:
        """Check whether cancellation has been requested for this owned attempt."""
        with self._session_factory() as session:
            stmt = select(Scan.cancel_requested_at).where(
                Scan.id == claimed.scan_id,
                Scan.status == ScanState.RUNNING.value,
                Scan.lease_owner == self._worker_id,
                Scan.attempts == claimed.attempt,
            )
            ts = session.scalar(stmt)
            return ts is not None

    def release(self, claimed: ClaimedScan) -> None:
        """Return an owned scan to pending (refunding the attempt) or cancel if requested."""
        now = self._clock()
        with self._session_factory() as session:
            scan = ScanLifecycle(session, clock=self._clock)
            row = session.scalar(select(Scan).where(Scan.id == claimed.scan_id).with_for_update())
            if (
                row is None
                or row.status != ScanState.RUNNING.value
                or row.lease_owner != self._worker_id
                or row.attempts != claimed.attempt
            ):
                return

            row.lease_owner = None
            row.lease_expires_at = None
            row.heartbeat_at = None

            if row.cancel_requested_at is not None:
                scan.cancel(row, at=now)
                session.commit()
                return

            scan.transition(row, ScanState.PENDING, at=now)
            row.attempts = max(0, row.attempts - 1)
            repo = session.get(Repository, row.repository_id)
            if repo is not None:
                repo.last_scan_status = ScanStatus.PENDING.value
            session.commit()
