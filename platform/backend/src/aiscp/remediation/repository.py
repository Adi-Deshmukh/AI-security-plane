"""Remediation attempt data access.

Every query filters by ``organization_id`` (tenant isolation). The repository flushes nothing
on reads and never commits; the caller owns the transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aiscp.remediation.codes import ACTIVE_REMEDIATION_STATES
from aiscp.remediation.models import Remediation

_ACTIVE_VALUES = tuple(state.value for state in ACTIVE_REMEDIATION_STATES)


class RemediationRepository:
    """Tenant-scoped reads and inserts for ``remediations`` rows."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, organization_id: uuid.UUID, remediation_id: uuid.UUID) -> Remediation | None:
        stmt = select(Remediation).where(
            Remediation.id == remediation_id,
            Remediation.organization_id == organization_id,
        )
        return self._session.scalar(stmt)

    def lock_for_update(
        self, organization_id: uuid.UUID, remediation_id: uuid.UUID
    ) -> Remediation | None:
        """Row-lock and re-read an attempt (``populate_existing`` refreshes a cached object)."""
        stmt = (
            select(Remediation)
            .where(
                Remediation.id == remediation_id,
                Remediation.organization_id == organization_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self._session.scalar(stmt)

    def list_for_finding(
        self, organization_id: uuid.UUID, finding_id: uuid.UUID
    ) -> Sequence[Remediation]:
        stmt = (
            select(Remediation)
            .where(
                Remediation.organization_id == organization_id,
                Remediation.finding_id == finding_id,
            )
            .order_by(Remediation.attempt_number.desc())
        )
        return self._session.scalars(stmt).all()

    def count_for_finding(self, organization_id: uuid.UUID, finding_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Remediation)
            .where(
                Remediation.organization_id == organization_id,
                Remediation.finding_id == finding_id,
            )
        )
        return int(self._session.scalar(stmt) or 0)

    def find_active(self, organization_id: uuid.UUID, finding_id: uuid.UUID) -> Remediation | None:
        stmt = select(Remediation).where(
            Remediation.organization_id == organization_id,
            Remediation.finding_id == finding_id,
            Remediation.status.in_(_ACTIVE_VALUES),
        )
        return self._session.scalar(stmt)

    def find_current(
        self, organization_id: uuid.UUID, finding_id: uuid.UUID, *, for_update: bool = False
    ) -> Remediation | None:
        """The attempt with the highest ``attempt_number`` for a finding, if any."""
        stmt = (
            select(Remediation)
            .where(
                Remediation.organization_id == organization_id,
                Remediation.finding_id == finding_id,
            )
            .order_by(Remediation.attempt_number.desc())
            .limit(1)
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self._session.scalar(stmt)

    def add(self, remediation: Remediation) -> None:
        self._session.add(remediation)
