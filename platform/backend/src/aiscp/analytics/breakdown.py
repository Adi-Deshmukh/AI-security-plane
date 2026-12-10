"""Analytics breakdowns: hotspots, AI stage totals and fix-proposal roll-ups.

Every query filters ``organization_id == scope.organization_id`` (tenant isolation).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Integer, func, or_, select
from sqlalchemy.orm import Session

from aiscp.ai.types import AiStatus
from aiscp.analytics.schemas import (
    AiStatsOut,
    HotspotRowOut,
    HotspotsOut,
    RemediationStatsOut,
    TopRuleOut,
)
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding, FindingStatus, Severity
from aiscp.remediation.codes import CheckResult
from aiscp.remediation.models import Remediation
from aiscp.remediation.pr_models import RemediationPullRequest
from aiscp.remediation.schemas import parse_checks
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan, ScanState

LIVE_STATUSES = (FindingStatus.OPEN.value, FindingStatus.REOPENED.value)
HOTSPOT_ROW_LIMIT = 20
TOP_RULE_LIMIT = 10
AI_SUMMARY_KEYS = (
    "files_analyzed",
    "findings_reported",
    "findings_rejected",
    "hints_confirmed",
    "hints_rejected",
)
_AI_RAN = (AiStatus.RAN.value, AiStatus.PARTIAL.value)


def hotspots(session: Session, scope: Scope) -> HotspotsOut:
    """Live (open + reopened) findings per repository x severity, plus the top rules."""
    live = (Finding.organization_id == scope.organization_id, Finding.status.in_(LIVE_STATUSES))
    grouped = session.execute(
        select(Finding.repository_id, Repository.full_name, Finding.severity, func.count())
        .join(Repository, Repository.id == Finding.repository_id)
        .where(*live, Repository.organization_id == scope.organization_id)
        .group_by(Finding.repository_id, Repository.full_name, Finding.severity)
    ).all()
    pivot: dict[tuple[uuid.UUID, str], dict[str, int]] = {}
    for repo_id, full_name, severity, count in grouped:
        cells = pivot.setdefault((repo_id, full_name), {s.value: 0 for s in Severity})
        cells[severity] = int(count)
    rows = [
        HotspotRowOut(
            repository_id=repo_id,
            repository_full_name=full_name,
            total=sum(cells.values()),
            **cells,
        )
        for (repo_id, full_name), cells in pivot.items()
    ]
    rows.sort(key=lambda r: (-r.total, r.repository_full_name))

    count_col = func.count().label("n")
    rules = session.execute(
        select(Finding.rule_id, func.min(Finding.rule_name), count_col)
        .where(*live)
        .group_by(Finding.rule_id)
        .order_by(count_col.desc(), Finding.rule_id)
        .limit(TOP_RULE_LIMIT)
    ).all()
    top = [TopRuleOut(rule_id=rid, rule_name=name, count=int(n)) for rid, name, n in rules]
    return HotspotsOut(rows=rows[:HOTSPOT_ROW_LIMIT], top_rules=top)


def ai_stats(session: Session, scope: Scope, start: datetime, end: datetime) -> AiStatsOut:
    """Sum the AI stage counters of completed scans that finished in ``[start, end]``."""
    in_range = (
        Scan.organization_id == scope.organization_id,
        Scan.status == ScanState.COMPLETED.value,
        Scan.finished_at >= start,
        Scan.finished_at <= end,
    )
    sums = [
        func.coalesce(func.sum(Scan.ai_summary[key].astext.cast(Integer)), 0)
        for key in AI_SUMMARY_KEYS
    ]
    without_ai = func.count().filter(or_(Scan.ai_status.is_(None), Scan.ai_status.not_in(_AI_RAN)))
    row = session.execute(select(*sums, without_ai).where(*in_range)).one()
    values = dict(zip(AI_SUMMARY_KEYS, (int(v) for v in row[:-1]), strict=True))
    return AiStatsOut(**values, scans_without_ai=int(row[-1]))


def remediation_stats(
    session: Session, scope: Scope, start: datetime, end: datetime
) -> RemediationStatsOut:
    """Roll up static check verdicts per proposal and count PRs opened/merged in range."""
    passed = failed = not_applicable = 0
    raw_checks = session.scalars(
        select(Remediation.checks).where(
            Remediation.organization_id == scope.organization_id,
            Remediation.checks.is_not(None),
            Remediation.created_at >= start,
            Remediation.created_at <= end,
        )
    ).all()
    for raw in raw_checks:
        parsed = parse_checks(raw)
        if parsed is None or not parsed.checks:
            continue
        results = {check.result for check in parsed.checks}
        if CheckResult.FAILED.value in results:
            failed += 1
        elif CheckResult.PASSED.value in results:
            passed += 1
        else:
            not_applicable += 1

    pr = RemediationPullRequest
    opened, merged = session.execute(
        select(
            func.count().filter(pr.created_at >= start, pr.created_at <= end),
            func.count().filter(pr.merged_at >= start, pr.merged_at <= end),
        ).where(pr.organization_id == scope.organization_id)
    ).one()
    return RemediationStatsOut(
        passed=passed,
        failed=failed,
        not_applicable=not_applicable,
        prs_opened=int(opened),
        prs_merged=int(merged),
    )
