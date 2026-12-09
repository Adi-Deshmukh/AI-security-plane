"""Scan and scan-file-error persistence repository."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.scans.models import ACTIVE_SCAN_STATES, Scan, ScanFileError, ScanState

_ACTIVE_VALUES = tuple(state.value for state in ACTIVE_SCAN_STATES)


class ScanRepository:
    """Data-access helpers for scans and bounded file errors."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, organization_id: uuid.UUID, scan_id: uuid.UUID) -> Scan | None:
        stmt = select(Scan).where(
            Scan.id == scan_id,
            Scan.organization_id == organization_id,
        )
        return self._session.scalar(stmt)

    def lock_for_update(self, scan_id: uuid.UUID) -> Scan | None:
        stmt = select(Scan).where(Scan.id == scan_id).with_for_update()
        return self._session.scalar(stmt)

    def find_active(self, repository_id: uuid.UUID) -> Scan | None:
        stmt = select(Scan).where(
            Scan.repository_id == repository_id,
            Scan.status.in_(_ACTIVE_VALUES),
        )
        return self._session.scalar(stmt)

    def last_completed_for_repository(self, repository_id: uuid.UUID) -> Scan | None:
        stmt = (
            select(Scan)
            .where(
                Scan.repository_id == repository_id,
                Scan.status == ScanState.COMPLETED.value,
                Scan.commit_sha.is_not(None),
            )
            .order_by(Scan.finished_at.desc(), Scan.id.desc())
            .limit(1)
        )
        return self._session.scalar(stmt)

    def list_for_repository(
        self,
        organization_id: uuid.UUID,
        repository_id: uuid.UUID,
        *,
        limit: int = 20,
        before: datetime | None = None,
    ) -> list[Scan]:
        stmt = select(Scan).where(
            Scan.organization_id == organization_id,
            Scan.repository_id == repository_id,
        )
        if before is not None:
            stmt = stmt.where(Scan.created_at < before)
        stmt = stmt.order_by(Scan.created_at.desc(), Scan.id.desc()).limit(limit)
        return list(self._session.scalars(stmt))

    def add(self, scan: Scan) -> None:
        self._session.add(scan)

    def add_file_errors(self, errors: Sequence[ScanFileError]) -> None:
        if errors:
            self._session.add_all(errors)

    def list_file_errors(
        self,
        organization_id: uuid.UUID,
        scan_id: uuid.UUID,
        *,
        limit: int = 50,
    ) -> list[ScanFileError]:
        stmt = (
            select(ScanFileError)
            .where(
                ScanFileError.organization_id == organization_id,
                ScanFileError.scan_id == scan_id,
            )
            .order_by(ScanFileError.created_at.asc(), ScanFileError.id.asc())
            .limit(limit)
        )
        return list(self._session.scalars(stmt))
