"""Read-only analytics overview: what the scanner did over a UTC day range.

Every query filters ``organization_id == scope.organization_id``; this module and
``breakdown`` are the single tenant-filter point for analytics.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, Literal, cast

from sqlalchemy import ColumnElement, Date, Float, and_, case, func, or_, select
from sqlalchemy.orm import Session

from aiscp.ai.types import AI_DEGRADED_STATUSES
from aiscp.analytics import breakdown
from aiscp.analytics.schemas import (
    AnalyticsOverviewOut,
    DailyBucketOut,
    DurationPointOut,
    OutcomesOut,
    PeriodTotalsOut,
    RangeOut,
    TotalsOut,
)
from aiscp.core.scope import Scope
from aiscp.repositories.models import Repository
from aiscp.scans.models import TERMINAL_SCAN_STATES, Scan, ScanState

DURATION_POINT_LIMIT: Final = 500
_DEGRADED_AI: Final = tuple(sorted(s.value for s in AI_DEGRADED_STATUSES))
_TERMINAL: Final = tuple(sorted(s.value for s in TERMINAL_SCAN_STATES))
_COMPLETED = ScanState.COMPLETED.value


def _completed_sum(column: ColumnElement[Any] | Any) -> ColumnElement[Any]:
    return func.coalesce(func.sum(case((Scan.status == _COMPLETED, column), else_=0)), 0)


class AnalyticsService:
    """Aggregates persisted scan, finding and remediation state for one organization."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def overview(self, scope: Scope, days: int, now: datetime) -> AnalyticsOverviewOut:
        today = now.astimezone(UTC).date()
        start = datetime.combine(today - timedelta(days=days - 1), time.min, UTC)
        end = now
        previous_start = start - timedelta(days=days)
        return AnalyticsOverviewOut(
            range=RangeOut(days=days, start=start, end=end),
            totals=TotalsOut(
                current=self._period_totals(scope, start, end, include_end=True),
                previous=self._period_totals(scope, previous_start, start, include_end=False),
            ),
            daily=self._daily(scope, start, end, today),
            duration_points=self._duration_points(scope, start, end),
            outcomes=self._outcomes(scope, start, end),
            hotspots=breakdown.hotspots(self._session, scope),
            ai=breakdown.ai_stats(self._session, scope, start, end),
            remediation=breakdown.remediation_stats(self._session, scope, start, end),
        )

    def _finished_in(
        self, scope: Scope, start: datetime, end: datetime, *, include_end: bool
    ) -> ColumnElement[bool]:
        upper = Scan.finished_at <= end if include_end else Scan.finished_at < end
        return and_(
            Scan.organization_id == scope.organization_id,
            Scan.status.in_(_TERMINAL),
            Scan.finished_at >= start,
            upper,
        )

    def _period_totals(
        self, scope: Scope, start: datetime, end: datetime, *, include_end: bool
    ) -> PeriodTotalsOut:
        window = self._finished_in(scope, start, end, include_end=include_end)
        is_completed = Scan.status == _COMPLETED
        row = self._session.execute(
            select(
                func.count().filter(is_completed),
                func.count().filter(Scan.status == ScanState.FAILED.value),
                _completed_sum(Scan.new_count),
                _completed_sum(Scan.fixed_count),
                _completed_sum(Scan.files_scanned),
            ).where(window)
        ).one()
        seconds = func.extract("epoch", Scan.finished_at - Scan.started_at)
        median = self._session.execute(
            select(func.percentile_cont(0.5).within_group(seconds)).where(
                window, is_completed, Scan.started_at.is_not(None)
            )
        ).scalar_one()
        return PeriodTotalsOut(
            scans_completed=int(row[0]),
            scans_failed=int(row[1]),
            findings_new=int(row[2]),
            findings_fixed=int(row[3]),
            files_scanned=int(row[4]),
            median_duration_seconds=None if median is None else float(median),
        )

    def _daily(
        self, scope: Scope, start: datetime, end: datetime, today: date
    ) -> list[DailyBucketOut]:
        day = func.cast(func.timezone("UTC", Scan.finished_at), Date).label("day")
        rows = self._session.execute(
            select(
                day,
                func.count(),
                _completed_sum(Scan.new_count),
                _completed_sum(Scan.fixed_count),
                _completed_sum(Scan.reopened_count),
            )
            .where(self._finished_in(scope, start, end, include_end=True))
            .group_by(day)
        ).all()
        by_day = {r[0]: r for r in rows}
        out: list[DailyBucketOut] = []
        current = start.date()
        while current <= today:
            r = by_day.get(current)
            out.append(
                DailyBucketOut(
                    date=current,
                    scans=int(r[1]) if r else 0,
                    new=int(r[2]) if r else 0,
                    fixed=int(r[3]) if r else 0,
                    reopened=int(r[4]) if r else 0,
                )
            )
            current += timedelta(days=1)
        return out

    def _duration_points(
        self, scope: Scope, start: datetime, end: datetime
    ) -> list[DurationPointOut]:
        seconds = func.cast(func.extract("epoch", Scan.finished_at - Scan.started_at), Float)
        rows = self._session.execute(
            select(
                Scan.finished_at,
                seconds,
                func.coalesce(Scan.mode, Scan.requested_mode),
                Repository.full_name,
            )
            .join(Repository, Repository.id == Scan.repository_id)
            .where(
                Scan.organization_id == scope.organization_id,
                Scan.status == _COMPLETED,
                Scan.started_at.is_not(None),
                Scan.started_at >= start,
                Scan.finished_at <= end,
            )
            .order_by(Scan.finished_at.desc())
            .limit(DURATION_POINT_LIMIT)
        ).all()
        return [
            DurationPointOut(
                finished_at=finished_at,
                duration_seconds=float(secs),
                mode=cast(Literal["full", "incremental"], mode),
                repository_full_name=full_name,
            )
            for finished_at, secs, mode, full_name in reversed(rows)
        ]

    def _outcomes(self, scope: Scope, start: datetime, end: datetime) -> OutcomesOut:
        is_completed = Scan.status == _COMPLETED
        degraded = or_(
            func.coalesce(Scan.error_count, 0) > 0,
            func.coalesce(Scan.ai_status, "").in_(_DEGRADED_AI),
        )
        row = self._session.execute(
            select(
                func.count().filter(is_completed, ~degraded),
                func.count().filter(is_completed, degraded),
                func.count().filter(Scan.status == ScanState.FAILED.value),
                func.count().filter(Scan.status == ScanState.CANCELLED.value),
            ).where(self._finished_in(scope, start, end, include_end=True))
        ).one()
        return OutcomesOut(
            completed=int(row[0]),
            completed_with_errors=int(row[1]),
            failed=int(row[2]),
            cancelled=int(row[3]),
        )
