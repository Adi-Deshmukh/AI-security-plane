"""Tenant-scoped findings query, summary, and human-only ignore/unignore service."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditAction
from aiscp.audit.service import AuditService
from aiscp.core.errors import ConflictError, NotFoundError
from aiscp.core.scope import Scope
from aiscp.findings.models import (
    SEVERITY_RANK,
    Finding,
    FindingHistory,
    FindingStatus,
    Severity,
)
from aiscp.findings.repository import FindingRepository
from aiscp.findings.schemas import (
    FindingDetailOut,
    FindingHistoryOut,
    FindingListOut,
    FindingOriginOut,
    FindingOut,
    FindingSummaryOut,
)
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan

_LIVE_STATUSES = (FindingStatus.OPEN.value, FindingStatus.REOPENED.value)


@dataclass(frozen=True, slots=True)
class FindingFilters:
    """Validated optional filter criteria for listing findings."""

    repository_id: uuid.UUID | None = None
    severities: tuple[str, ...] = ()
    statuses: tuple[str, ...] = ()
    rule_id: str | None = None
    scanner: str | None = None
    new_in_scan: uuid.UUID | None = None


def _origin(scan: Scan | None) -> FindingOriginOut | None:
    if scan is None:
        return None
    return FindingOriginOut(
        scan_mode=scan.mode, commit_sha=scan.commit_sha, commit_subject=scan.commit_subject
    )


def _to_finding_out(
    finding: Finding, *, full_name: str, origin_scan: Scan | None = None
) -> FindingOut:
    return FindingOut(
        id=finding.id,
        repository_id=finding.repository_id,
        repository_full_name=full_name,
        rule_id=finding.rule_id,
        rule_name=finding.rule_name,
        category=finding.category,
        cwe=finding.cwe,
        severity=finding.severity,
        scanner=finding.scanner,
        file_path=finding.file_path,
        line=finding.line,
        end_line=finding.end_line,
        status=finding.status,
        commit_sha=finding.commit_sha,
        first_seen_at=finding.first_seen_at,
        last_seen_at=finding.last_seen_at,
        first_seen_scan_id=finding.first_seen_scan_id,
        last_seen_scan_id=finding.last_seen_scan_id,
        origin=_origin(origin_scan),
    )


def _source_url(html_url: str | None, commit_sha: str, file_path: str) -> str | None:
    if not html_url:
        return None
    encoded_path = quote(file_path, safe="/")
    return f"{html_url.rstrip('/')}/blob/{commit_sha}/{encoded_path}"


class FindingService:
    """Coordinates scoped findings queries and human ignore/unignore lifecycle transitions."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._repo = FindingRepository(session)
        self._audit = AuditService(session)

    def _filter_clauses(self, scope: Scope, filters: FindingFilters) -> list[ColumnElement[bool]]:
        clauses: list[ColumnElement[bool]] = [Finding.organization_id == scope.organization_id]
        if filters.repository_id is not None:
            clauses.append(Finding.repository_id == filters.repository_id)
        if filters.severities:
            clauses.append(Finding.severity.in_(filters.severities))
        if filters.statuses:
            clauses.append(Finding.status.in_(filters.statuses))
        if filters.rule_id is not None:
            clauses.append(Finding.rule_id == filters.rule_id)
        if filters.scanner is not None:
            clauses.append(Finding.scanner == filters.scanner)
        if filters.new_in_scan is not None:
            clauses.append(Finding.first_seen_scan_id == filters.new_in_scan)
        return clauses

    def list(
        self,
        scope: Scope,
        filters: FindingFilters,
        *,
        page: int,
        page_size: int,
    ) -> FindingListOut:
        """Return paginated findings ordered by severity rank desc, last_seen desc."""
        clauses = self._filter_clauses(scope, filters)
        count_stmt = select(func.count()).select_from(Finding).where(*clauses)
        total = int(self._session.scalar(count_stmt) or 0)

        severity_order = case(SEVERITY_RANK, value=Finding.severity, else_=0)
        offset = (page - 1) * page_size
        list_stmt = (
            select(Finding, Repository.full_name, Scan)
            .join(Repository, Repository.id == Finding.repository_id)
            .outerjoin(
                Scan,
                (Scan.id == Finding.first_seen_scan_id)
                & (Scan.organization_id == Finding.organization_id),
            )
            .where(*clauses)
            .order_by(
                severity_order.desc(),
                Finding.last_seen_at.desc(),
                Finding.id.asc(),
            )
            .offset(offset)
            .limit(page_size)
        )
        rows = self._session.execute(list_stmt).all()
        items = [_to_finding_out(row[0], full_name=row[1], origin_scan=row[2]) for row in rows]
        return FindingListOut(items=items, total=total, page=page, page_size=page_size)

    def summary(self, scope: Scope) -> FindingSummaryOut:
        """Aggregate open finding severities and status counts across the organization."""
        open_by_sev: dict[str, int] = {sev.value: 0 for sev in Severity}
        sev_rows = self._session.execute(
            select(Finding.severity, func.count())
            .where(
                Finding.organization_id == scope.organization_id,
                Finding.status.in_(_LIVE_STATUSES),
            )
            .group_by(Finding.severity)
        ).all()
        for sev_name, count in sev_rows:
            open_by_sev[str(sev_name)] = int(count)

        by_status: dict[str, int] = {st.value: 0 for st in FindingStatus}
        status_rows = self._session.execute(
            select(Finding.status, func.count())
            .where(Finding.organization_id == scope.organization_id)
            .group_by(Finding.status)
        ).all()
        for st_name, count in status_rows:
            by_status[str(st_name)] = int(count)

        repos_with_open = int(
            self._session.scalar(
                select(func.count(func.distinct(Finding.repository_id))).where(
                    Finding.organization_id == scope.organization_id,
                    Finding.status.in_(_LIVE_STATUSES),
                )
            )
            or 0
        )
        return FindingSummaryOut(
            open_by_severity=open_by_sev,
            by_status=by_status,
            repositories_with_open=repos_with_open,
        )

    def get(self, scope: Scope, finding_id: uuid.UUID) -> FindingDetailOut:
        """Return a single tenant-scoped finding with chronological history."""
        stmt = (
            select(Finding, Repository.full_name, Repository.html_url, Scan)
            .join(Repository, Repository.id == Finding.repository_id)
            .outerjoin(
                Scan,
                (Scan.id == Finding.first_seen_scan_id)
                & (Scan.organization_id == Finding.organization_id),
            )
            .where(
                Finding.id == finding_id,
                Finding.organization_id == scope.organization_id,
            )
        )
        row = self._session.execute(stmt).first()
        if row is None:
            raise NotFoundError("Finding not found.")
        finding: Finding = row[0]
        full_name: str = row[1]
        html_url: str | None = row[2]

        history_rows = list(
            self._session.scalars(
                select(FindingHistory)
                .where(
                    FindingHistory.finding_id == finding.id,
                    FindingHistory.organization_id == scope.organization_id,
                )
                .order_by(FindingHistory.created_at.asc(), FindingHistory.id.asc())
            )
        )
        history_out = [
            FindingHistoryOut(
                from_status=h.from_status,
                to_status=h.to_status,
                scan_id=h.scan_id,
                actor="user" if h.actor_user_id is not None else "worker",
                reason=h.reason,
                created_at=h.created_at,
            )
            for h in history_rows
        ]
        base = _to_finding_out(finding, full_name=full_name, origin_scan=row[3])
        return FindingDetailOut(
            **base.model_dump(),
            description=finding.description,
            evidence=finding.evidence,
            remediation=finding.remediation,
            ignored_reason=finding.ignored_reason,
            ignored_at=finding.ignored_at,
            source_url=_source_url(html_url, finding.commit_sha, finding.file_path),
            history=history_out,
        )

    def ignore(
        self,
        scope: Scope,
        finding_id: uuid.UUID,
        *,
        reason: str,
        request_id: str | None,
    ) -> FindingDetailOut:
        """Transition a finding to ``ignored`` under a row lock with reason and audit."""
        finding = self._session.scalar(
            select(Finding)
            .where(Finding.id == finding_id, Finding.organization_id == scope.organization_id)
            .with_for_update()
        )
        if finding is None:
            raise NotFoundError("Finding not found.")
        if finding.status == FindingStatus.IGNORED.value:
            raise ConflictError("Finding is already ignored.")

        now = datetime.now(UTC)
        old_status = finding.status
        finding.status = FindingStatus.IGNORED.value
        finding.status_changed_at = now
        finding.ignored_reason = reason
        finding.ignored_by = scope.user_id
        finding.ignored_at = now

        self._repo.add_history(
            FindingHistory(
                id=uuid.uuid7(),
                organization_id=scope.organization_id,
                finding_id=finding.id,
                scan_id=None,
                from_status=old_status,
                to_status=FindingStatus.IGNORED.value,
                actor_user_id=scope.user_id,
                reason=reason,
            )
        )
        self._audit.record(
            organization_id=scope,
            action=AuditAction.FINDING_IGNORED,
            target_type="finding",
            target_id=str(finding.id),
            metadata={"finding_id": str(finding.id), "from_status": old_status},
            request_id=request_id,
        )
        self._session.flush()
        return self.get(scope, finding_id)

    def unignore(
        self,
        scope: Scope,
        finding_id: uuid.UUID,
        *,
        reason: str | None,
        request_id: str | None,
    ) -> FindingDetailOut:
        """Restore an ``ignored`` finding to its pre-ignored status under a row lock."""
        finding = self._session.scalar(
            select(Finding)
            .where(Finding.id == finding_id, Finding.organization_id == scope.organization_id)
            .with_for_update()
        )
        if finding is None:
            raise NotFoundError("Finding not found.")
        if finding.status != FindingStatus.IGNORED.value:
            raise ConflictError("Finding is not ignored.")

        prev_ignore = self._session.scalar(
            select(FindingHistory)
            .where(
                FindingHistory.finding_id == finding.id,
                FindingHistory.organization_id == scope.organization_id,
                FindingHistory.to_status == FindingStatus.IGNORED.value,
            )
            .order_by(FindingHistory.created_at.desc(), FindingHistory.id.desc())
            .limit(1)
        )
        target_status = (
            prev_ignore.from_status
            if prev_ignore is not None and prev_ignore.from_status is not None
            else FindingStatus.OPEN.value
        )

        now = datetime.now(UTC)
        finding.status = target_status
        finding.status_changed_at = now
        finding.ignored_reason = None
        finding.ignored_by = None
        finding.ignored_at = None

        self._repo.add_history(
            FindingHistory(
                id=uuid.uuid7(),
                organization_id=scope.organization_id,
                finding_id=finding.id,
                scan_id=None,
                from_status=FindingStatus.IGNORED.value,
                to_status=target_status,
                actor_user_id=scope.user_id,
                reason=reason,
            )
        )
        self._audit.record(
            organization_id=scope,
            action=AuditAction.FINDING_UNIGNORED,
            target_type="finding",
            target_id=str(finding.id),
            metadata={"finding_id": str(finding.id), "to_status": target_status},
            request_id=request_id,
        )
        self._session.flush()
        return self.get(scope, finding_id)
