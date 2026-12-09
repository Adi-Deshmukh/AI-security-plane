"""Finding and finding-history persistence repository."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from aiscp.findings.models import Finding, FindingHistory, FindingStatus

_LIVE_STATUSES = (FindingStatus.OPEN.value, FindingStatus.REOPENED.value)


class FindingRepository:
    """Bulk data-access helpers used by finding reconciliation and queries."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def by_fingerprints(
        self,
        repository_id: uuid.UUID,
        fingerprints: Sequence[str],
    ) -> list[Finding]:
        if not fingerprints:
            return []
        stmt = select(Finding).where(
            Finding.repository_id == repository_id,
            Finding.fingerprint.in_(fingerprints),
        )
        return list(self._session.scalars(stmt))

    def live_in_paths(
        self,
        repository_id: uuid.UUID,
        paths: Sequence[str],
    ) -> list[Finding]:
        if not paths:
            return []
        stmt = select(Finding).where(
            Finding.repository_id == repository_id,
            Finding.status.in_(_LIVE_STATUSES),
            Finding.file_path.in_(paths),
        )
        return list(self._session.scalars(stmt))

    def live_for_repository(self, repository_id: uuid.UUID) -> list[Finding]:
        stmt = select(Finding).where(
            Finding.repository_id == repository_id,
            Finding.status.in_(_LIVE_STATUSES),
        )
        return list(self._session.scalars(stmt))

    def live_llm_paths(self, repository_id: uuid.UUID, scanner: str) -> frozenset[str]:
        """Distinct file paths of live findings produced by ``scanner`` (the LLM scanner)."""
        stmt = (
            select(Finding.file_path)
            .where(
                Finding.repository_id == repository_id,
                Finding.scanner == scanner,
                Finding.status.in_(_LIVE_STATUSES),
            )
            .distinct()
        )
        return frozenset(self._session.scalars(stmt))

    def ignored_fingerprints(self, repository_id: uuid.UUID) -> frozenset[str]:
        """Fingerprints of findings a user marked IGNORED in this repository."""
        stmt = select(Finding.fingerprint).where(
            Finding.repository_id == repository_id,
            Finding.status == FindingStatus.IGNORED.value,
        )
        return frozenset(self._session.scalars(stmt))

    def add(self, finding: Finding) -> None:
        self._session.add(finding)

    def add_history(self, entry: FindingHistory) -> None:
        self._session.add(entry)
