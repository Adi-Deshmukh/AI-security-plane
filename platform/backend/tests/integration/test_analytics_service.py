"""Integration tests for the analytics overview aggregation against real PostgreSQL."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from aiscp.analytics.service import AnalyticsService
from aiscp.core.scope import Scope
from aiscp.findings.models import Finding
from aiscp.identity.models import Organization
from aiscp.remediation.codes import CHECKS_SCHEMA_VERSION, VALIDATION_NOTICE
from aiscp.remediation.models import Remediation
from aiscp.remediation.pr_models import RemediationPullRequest
from aiscp.repositories.models import Repository
from aiscp.scans.models import Scan

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
TODAY = date(2026, 12, 10)
SHA = "a" * 40
_CHECK_NAMES = ("patch_guards", "originating_rule", "new_findings")


def _scope(org_id: uuid.UUID) -> Scope:
    return Scope(organization_id=org_id, user_id=uuid.uuid7())


def _org(db: Session, name: str) -> uuid.UUID:
    org_id = uuid.uuid7()
    db.add(Organization(id=org_id, name=name))
    db.flush()
    return org_id


def _repo(db: Session, org_id: uuid.UUID, num: int) -> Repository:
    repo = Repository(
        id=uuid.uuid7(),
        organization_id=org_id,
        provider="github",
        provider_repo_id=num,
        owner="acme",
        name=f"an-{num}",
        full_name=f"acme/an-{num}",
        clone_url=f"https://github.com/acme/an-{num}.git",
        html_url=None,
        default_branch="main",
        connection_status="connected",
        can_read=True,
    )
    db.add(repo)
    db.flush()
    return repo


def _scan(
    db: Session,
    repo: Repository,
    *,
    status: str = "completed",
    finished_at: datetime,
    duration_s: float = 10.0,
    mode: str = "full",
    new: int = 0,
    fixed: int = 0,
    reopened: int = 0,
    files: int = 0,
    errors: int = 0,
    ai_status: str | None = "ran",
    ai_summary: dict[str, Any] | None = None,
) -> Scan:
    scan = Scan(
        id=uuid.uuid7(),
        organization_id=repo.organization_id,
        repository_id=repo.id,
        requested_mode=mode,
        mode=mode,
        status=status,
        max_attempts=3,
        started_at=finished_at - timedelta(seconds=duration_s),
        finished_at=finished_at,
    )
    if status == "completed":
        scan.findings_count = new
        scan.new_count = new
        scan.fixed_count = fixed
        scan.reopened_count = reopened
        scan.files_scanned = files
        scan.error_count = errors
        scan.ai_status = ai_status
        scan.ai_summary = ai_summary
    if status == "failed":
        scan.failure_code = "engine_error"
    if status == "cancelled":
        scan.cancel_requested_at = finished_at
    db.add(scan)
    db.flush()
    return scan


def _finding(
    db: Session, repo: Repository, *, severity: str, status: str = "open", rule: str = "R-1"
) -> Finding:
    finding = Finding(
        id=uuid.uuid7(),
        organization_id=repo.organization_id,
        repository_id=repo.id,
        fingerprint=uuid.uuid4().hex + uuid.uuid4().hex,
        rule_id=rule,
        rule_name=f"name {rule}",
        category="injection",
        cwe="CWE-94",
        severity=severity,
        scanner="aiscp-rules",
        file_path="app/main.py",
        line=1,
        end_line=1,
        description="d",
        evidence="e",
        remediation="r",
        commit_sha=SHA,
        first_seen_at=NOW,
        last_seen_at=NOW,
        status=status,
        status_changed_at=NOW,
        ignored_reason="noise" if status == "ignored" else None,
    )
    db.add(finding)
    db.flush()
    return finding


def _checks(results: list[str]) -> dict[str, Any]:
    return {
        "schema_version": CHECKS_SCHEMA_VERSION,
        "static_only": True,
        "notice": VALIDATION_NOTICE,
        "threshold_severity": "high",
        "checks": [{"name": _CHECK_NAMES[i], "result": r} for i, r in enumerate(results)],
    }


def _remediation(
    db: Session, finding: Finding, num: int, checks: dict[str, Any] | None, created_at: datetime
) -> Remediation:
    r = Remediation(
        id=uuid.uuid7(),
        organization_id=finding.organization_id,
        repository_id=finding.repository_id,
        finding_id=finding.id,
        attempt_number=num,
        status="proposed" if checks is not None else "failed",
        commit_sha=finding.commit_sha,
        file_path=finding.file_path,
        max_attempts=20,
        finished_at=created_at,
        created_at=created_at,
    )
    if checks is not None:
        r.diff = "--- a/x\n+++ b/x\n"
        r.diff_sha256 = "d" * 64
        r.explanation = "x"
        r.checks = checks
        r.edit_start_line = 1
        r.edit_end_line = 1
    else:
        r.reason_code = "provider_error"
    db.add(r)
    db.flush()
    return r


def _pr(
    db: Session, rem: Remediation, num: int, created_at: datetime, merged_at: datetime | None
) -> None:
    db.add(
        RemediationPullRequest(
            id=uuid.uuid7(),
            organization_id=rem.organization_id,
            repository_id=rem.repository_id,
            remediation_id=rem.id,
            status="merged" if merged_at else "open",
            branch_name=f"aiscp/fix-{num}",
            base_branch="main",
            base_sha=SHA,
            head_sha="b" * 40,
            pr_number=num,
            pr_url=f"https://github.com/acme/x/pull/{num}",
            merge_commit_sha="c" * 40 if merged_at else None,
            merged_at=merged_at,
            created_at=created_at,
        )
    )
    db.flush()


def test_empty_database_zero_fills(db_session: Session, default_org_id: uuid.UUID) -> None:
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 90, NOW)
    assert out.range.days == 90
    assert len(out.daily) == 90
    assert out.daily[-1].date == TODAY
    assert out.daily[0].date == TODAY - timedelta(days=89)
    assert all(d.scans == d.new == d.fixed == d.reopened == 0 for d in out.daily)
    for period in (out.totals.current, out.totals.previous):
        assert period.scans_completed == period.scans_failed == 0
        assert period.findings_new == period.findings_fixed == period.files_scanned == 0
        assert period.median_duration_seconds is None
    assert out.duration_points == []
    assert out.outcomes.model_dump() == {
        "completed": 0,
        "completed_with_errors": 0,
        "failed": 0,
        "cancelled": 0,
    }
    assert out.hotspots.rows == []
    assert out.hotspots.top_rules == []
    assert out.ai.files_analyzed == 0
    assert out.ai.scans_without_ai == 0
    assert out.remediation.model_dump() == {
        "passed": 0,
        "failed": 0,
        "not_applicable": 0,
        "prs_opened": 0,
        "prs_merged": 0,
    }


def test_daily_buckets_use_utc_dates(db_session: Session, default_org_id: uuid.UUID) -> None:
    repo = _repo(db_session, default_org_id, 9001)
    late_today = datetime(2026, 12, 10, 23, 30, tzinfo=UTC)
    _scan(db_session, repo, finished_at=late_today, new=3, fixed=2, reopened=1, files=40)
    _scan(db_session, repo, finished_at=datetime(2026, 12, 9, 0, 10, tzinfo=UTC), new=1)
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 90, late_today)
    today, yesterday = out.daily[-1], out.daily[-2]
    assert (today.scans, today.new, today.fixed, today.reopened) == (1, 3, 2, 1)
    assert (yesterday.scans, yesterday.new) == (1, 1)
    assert out.totals.current.files_scanned == 40
    assert out.totals.current.findings_new == 4
    assert out.totals.current.findings_fixed == 2


def test_failed_scans_count_as_activity_but_not_findings(
    db_session: Session, default_org_id: uuid.UUID
) -> None:
    repo = _repo(db_session, default_org_id, 9002)
    _scan(db_session, repo, status="failed", finished_at=NOW - timedelta(hours=1))
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 30, NOW)
    assert out.daily[-1].scans == 1
    assert out.daily[-1].new == 0
    assert out.totals.current.scans_failed == 1
    assert out.totals.current.scans_completed == 0


def test_previous_period_and_out_of_range(db_session: Session, default_org_id: uuid.UUID) -> None:
    repo = _repo(db_session, default_org_id, 9003)
    _scan(db_session, repo, finished_at=NOW - timedelta(days=100), new=5)
    _scan(db_session, repo, finished_at=NOW - timedelta(days=200), new=7)
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 90, NOW)
    assert out.totals.current.scans_completed == 0
    assert out.totals.previous.scans_completed == 1
    assert out.totals.previous.findings_new == 5
    assert sum(d.scans for d in out.daily) == 0


def test_median_duration_excludes_failed_and_cancelled(
    db_session: Session, default_org_id: uuid.UUID
) -> None:
    repo = _repo(db_session, default_org_id, 9004)
    for secs in (10, 20, 60):
        _scan(db_session, repo, finished_at=NOW - timedelta(hours=secs), duration_s=secs)
    _scan(db_session, repo, status="failed", finished_at=NOW - timedelta(hours=1), duration_s=999)
    _scan(
        db_session, repo, status="cancelled", finished_at=NOW - timedelta(hours=2), duration_s=999
    )
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 30, NOW)
    assert out.totals.current.median_duration_seconds == 20.0
    assert [p.duration_seconds for p in out.duration_points] == [60.0, 20.0, 10.0]
    assert out.duration_points[0].repository_full_name == "acme/an-9004"
    assert out.duration_points[0].mode == "full"


def test_outcomes_classification(db_session: Session, default_org_id: uuid.UUID) -> None:
    repo = _repo(db_session, default_org_id, 9005)
    at = NOW - timedelta(hours=3)
    _scan(db_session, repo, finished_at=at, ai_status="ran")
    _scan(db_session, repo, finished_at=at, errors=2)
    _scan(db_session, repo, finished_at=at, ai_status="auth_failed")
    _scan(db_session, repo, status="failed", finished_at=at)
    _scan(db_session, repo, status="cancelled", finished_at=at)
    db_session.add(
        Scan(
            id=uuid.uuid7(),
            organization_id=default_org_id,
            repository_id=_repo(db_session, default_org_id, 9006).id,
            requested_mode="full",
            status="pending",
            max_attempts=3,
        )
    )
    db_session.flush()
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 30, NOW)
    assert out.outcomes.model_dump() == {
        "completed": 1,
        "completed_with_errors": 2,
        "failed": 1,
        "cancelled": 1,
    }


def test_ai_stats(db_session: Session, default_org_id: uuid.UUID) -> None:
    repo = _repo(db_session, default_org_id, 9007)
    summary = {
        "files_analyzed": 4,
        "files_skipped": 1,
        "files_failed": 0,
        "findings_reported": 3,
        "findings_rejected": 1,
        "hints_confirmed": 2,
        "hints_rejected": 5,
        "hints_unanswered": 0,
    }
    at = NOW - timedelta(hours=1)
    _scan(db_session, repo, finished_at=at, ai_status="ran", ai_summary=summary)
    _scan(db_session, repo, finished_at=at, ai_status="partial", ai_summary=summary)
    _scan(db_session, repo, finished_at=at, ai_status="not_configured")
    _scan(db_session, repo, finished_at=at, ai_status=None)
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 30, NOW)
    assert out.ai.files_analyzed == 8
    assert out.ai.findings_reported == 6
    assert out.ai.findings_rejected == 2
    assert out.ai.hints_confirmed == 4
    assert out.ai.hints_rejected == 10
    assert out.ai.scans_without_ai == 2


def test_hotspots_live_findings_only(db_session: Session, default_org_id: uuid.UUID) -> None:
    a = _repo(db_session, default_org_id, 9010)
    b = _repo(db_session, default_org_id, 9011)
    _finding(db_session, a, severity="high", rule="R-B")
    _finding(db_session, a, severity="high", status="reopened", rule="R-B")
    _finding(db_session, a, severity="critical", rule="R-A")
    _finding(db_session, b, severity="low", rule="R-C")
    for st in ("fixed", "ignored", "removed"):
        _finding(db_session, b, severity="critical", status=st, rule="R-Z")
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 30, NOW)
    rows = out.hotspots.rows
    assert [r.repository_full_name for r in rows] == ["acme/an-9010", "acme/an-9011"]
    assert (rows[0].critical, rows[0].high, rows[0].medium, rows[0].total) == (1, 2, 0, 3)
    assert (rows[1].critical, rows[1].low, rows[1].total) == (0, 1, 1)
    assert [(t.rule_id, t.count) for t in out.hotspots.top_rules] == [
        ("R-B", 2),
        ("R-A", 1),
        ("R-C", 1),
    ]


def test_top_rules_capped_at_ten(db_session: Session, default_org_id: uuid.UUID) -> None:
    repo = _repo(db_session, default_org_id, 9012)
    for i in range(12):
        _finding(db_session, repo, severity="medium", rule=f"R-{i:02d}")
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 30, NOW)
    assert len(out.hotspots.top_rules) == 10
    assert out.hotspots.top_rules[0].rule_id == "R-00"


def test_remediation_rollup_and_prs(db_session: Session, default_org_id: uuid.UUID) -> None:
    repo = _repo(db_session, default_org_id, 9020)
    finding = _finding(db_session, repo, severity="high")
    at = NOW - timedelta(days=1)
    failed = _remediation(db_session, finding, 1, _checks(["passed", "failed"]), at)
    passed = _remediation(db_session, finding, 2, _checks(["passed", "not_applicable"]), at)
    _remediation(db_session, finding, 3, _checks(["not_applicable"]), at)
    _remediation(db_session, finding, 4, None, at)
    old = _remediation(db_session, finding, 5, _checks(["passed"]), NOW - timedelta(days=60))
    _pr(db_session, passed, 1, at, merged_at=NOW - timedelta(hours=2))
    _pr(db_session, failed, 2, at, merged_at=None)
    _pr(db_session, old, 3, NOW - timedelta(days=60), merged_at=None)
    out = AnalyticsService(db_session).overview(_scope(default_org_id), 30, NOW)
    assert out.remediation.model_dump() == {
        "passed": 1,
        "failed": 1,
        "not_applicable": 1,
        "prs_opened": 2,
        "prs_merged": 1,
    }


def test_tenant_isolation(db_session: Session, default_org_id: uuid.UUID) -> None:
    other = _org(db_session, "other-org-analytics")
    repo = _repo(db_session, other, 9030)
    _scan(db_session, repo, finished_at=NOW - timedelta(hours=1), new=9, files=9)
    finding = _finding(db_session, repo, severity="critical")
    rem = _remediation(db_session, finding, 1, _checks(["passed"]), NOW - timedelta(hours=1))
    _pr(db_session, rem, 1, NOW - timedelta(hours=1), merged_at=None)
    mine = AnalyticsService(db_session).overview(_scope(default_org_id), 30, NOW)
    assert sum(d.scans for d in mine.daily) == 0
    assert mine.totals.current.files_scanned == 0
    assert mine.hotspots.rows == []
    assert mine.remediation.passed == mine.remediation.prs_opened == 0
    theirs = AnalyticsService(db_session).overview(_scope(other), 30, NOW)
    assert theirs.daily[-1].new == 9
    assert theirs.hotspots.rows[0].critical == 1
    assert theirs.remediation.passed == 1
