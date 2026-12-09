"""On-demand JSON and Markdown scan report builders reading exclusively from PostgreSQL."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Final, Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy import ColumnElement, case, select
from sqlalchemy.orm import Session

from aiscp.core.errors import NotFoundError
from aiscp.core.logging import get_logger
from aiscp.core.scope import Scope
from aiscp.findings.models import SEVERITY_RANK, Finding, FindingHistory
from aiscp.identity.models import Membership, User
from aiscp.repositories.models import Repository
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scans.models import Scan, ScanState
from aiscp.scans.repository import ScanRepository
from aiscp.scans.schemas import ScanAiAnalysisOut, ScanCountsOut, ScanOut, counts_from_scan

_log = get_logger(__name__)

ScannerKind = Literal["hybrid llm + pattern rules", "regex pattern rules (AI analysis did not run)"]
KIND_HYBRID: ScannerKind = "hybrid llm + pattern rules"
KIND_REGEX_ONLY: ScannerKind = "regex pattern rules (AI analysis did not run)"


class ReportScannerOut(BaseModel):
    """Scanner metadata included in generated reports."""

    name: str
    kind: ScannerKind = KIND_REGEX_ONLY
    engine_version: str | None
    ruleset_hash: str | None


class ReportFindingOut(BaseModel):
    """Sanitized finding entry included inside a scan report."""

    id: uuid.UUID
    rule_id: str
    rule_name: str
    category: str
    cwe: str | None
    severity: str
    status: str
    file_path: str
    line: int
    end_line: int | None
    description: str
    evidence: str
    remediation: str


class ScanReportOut(BaseModel):
    """Structured scan report payload exported as JSON or rendered to Markdown."""

    report_version: int = 1
    generated_at: datetime
    scan: ScanOut
    scanner: ReportScannerOut
    summary: ScanCountsOut | None
    findings_complete: bool
    findings_note: str | None
    findings: list[ReportFindingOut]


def ai_analysis_out(scan: Scan) -> ScanAiAnalysisOut | None:
    """Build the API view of ``scans.ai_summary``; None when absent or unreadable."""
    if scan.ai_status is None:
        return None
    summary = dict(scan.ai_summary or {})
    summary["status"] = scan.ai_status
    try:
        return ScanAiAnalysisOut.model_validate(summary)
    except ValidationError:
        _log.warning("scan.ai_summary.invalid", scan_id=str(scan.id))
        return None


def scanner_kind(ai: ScanAiAnalysisOut | None) -> ScannerKind:
    """Hybrid whenever the LLM analyzed at least one file, whatever the final AI status."""
    return KIND_HYBRID if ai is not None and ai.files_analyzed > 0 else KIND_REGEX_ONLY


def scan_to_out(
    scan: Scan,
    *,
    repository_full_name: str,
    cancelled_by_email: str | None,
) -> ScanOut:
    """Convert an ORM Scan row and org-scoped joins into ``ScanOut``."""
    duration_seconds: float | None = None
    if scan.started_at is not None and scan.finished_at is not None:
        duration_seconds = max(0.0, (scan.finished_at - scan.started_at).total_seconds())
    raw_counts: dict[str, int | None] = {
        "findings_count": scan.findings_count,
        "critical_count": scan.critical_count,
        "high_count": scan.high_count,
        "medium_count": scan.medium_count,
        "low_count": scan.low_count,
        "info_count": scan.info_count,
        "new_count": scan.new_count,
        "fixed_count": scan.fixed_count,
        "reopened_count": scan.reopened_count,
        "removed_count": scan.removed_count,
        "files_scanned": scan.files_scanned,
        "files_skipped": scan.files_skipped,
        "error_count": scan.error_count,
    }
    return ScanOut(
        id=scan.id,
        repository_id=scan.repository_id,
        repository_full_name=repository_full_name,
        requested_mode=scan.requested_mode,
        mode=scan.mode,
        status=scan.status,
        requested_before_sha=scan.requested_before_sha,
        requested_after_sha=scan.requested_after_sha,
        before_sha=scan.before_sha,
        commit_sha=scan.commit_sha,
        commit_subject=scan.commit_subject,
        fallback_reason=scan.fallback_reason,
        failure_code=scan.failure_code,
        failure_reason=scan.failure_reason,
        attempts=scan.attempts,
        max_attempts=scan.max_attempts,
        created_at=scan.created_at,
        started_at=scan.started_at,
        finished_at=scan.finished_at,
        requeued_at=scan.requeued_at,
        cancel_requested_at=scan.cancel_requested_at,
        cancelled_by_email=cancelled_by_email,
        duration_seconds=duration_seconds,
        scanner=scan.scanner,
        engine_version=scan.engine_version,
        ruleset_hash=scan.ruleset_hash,
        counts=counts_from_scan(scan.status, raw_counts),
        ai_analysis=ai_analysis_out(scan),
    )


def load_scan_with_context(
    session: Session,
    scope: Scope,
    scan_id: uuid.UUID,
) -> tuple[Scan, str, str | None]:
    """Load scan + repo full_name + org-scoped cancelled_by email."""
    stmt = (
        select(Scan, Repository.full_name, User.email)
        .join(Repository, Repository.id == Scan.repository_id)
        .outerjoin(
            Membership,
            (Membership.user_id == Scan.cancelled_by)
            & (Membership.organization_id == Scan.organization_id),
        )
        .outerjoin(User, User.id == Membership.user_id)
        .where(
            Scan.id == scan_id,
            Scan.organization_id == scope.organization_id,
        )
    )
    row = session.execute(stmt).first()
    if row is None:
        raise NotFoundError("Scan not found.")
    return row[0], row[1], row[2]


def _severity_order_expr() -> ColumnElement[int]:
    return case(SEVERITY_RANK, value=Finding.severity, else_=0)


def build_report(session: Session, scope: Scope, scan_id: uuid.UUID) -> ScanReportOut:
    """Assemble an honest JSON report for ``scan_id`` within ``scope``."""
    scan, full_name, cancelled_by_email = load_scan_with_context(session, scope, scan_id)
    scan_out = scan_to_out(
        scan,
        repository_full_name=full_name,
        cancelled_by_email=cancelled_by_email,
    )
    scanner_out = ReportScannerOut(
        name=scan.scanner or SCANNER_NAME,
        kind=scanner_kind(scan_out.ai_analysis),
        engine_version=scan.engine_version,
        ruleset_hash=scan.ruleset_hash,
    )

    findings_out: list[ReportFindingOut] = []
    findings_complete = False
    findings_note: str | None = None

    if scan.status == ScanState.CANCELLED.value:
        findings_note = "This scan was cancelled before it finished; it recorded no findings."
    elif scan.status == ScanState.FAILED.value:
        findings_note = "This scan failed before completion; no findings were recorded."
    elif scan.status != ScanState.COMPLETED.value:
        findings_note = "This scan has not completed yet; no findings have been recorded."
    else:
        latest = ScanRepository(session).last_completed_for_repository(scan.repository_id)
        is_latest = latest is not None and latest.id == scan.id
        history_ids = select(FindingHistory.finding_id).where(
            FindingHistory.scan_id == scan.id,
            FindingHistory.organization_id == scope.organization_id,
        )
        if is_latest:
            findings_complete = True
            condition = (Finding.last_seen_scan_id == scan.id) | Finding.id.in_(history_ids)
        else:
            findings_complete = False
            findings_note = (
                "Partial list: only findings first seen, last seen, or transitioned by this scan "
                "are shown because a newer scan has updated finding states."
            )
            condition = (
                (Finding.first_seen_scan_id == scan.id)
                | (Finding.last_seen_scan_id == scan.id)
                | Finding.id.in_(history_ids)
            )
        rows = list(
            session.scalars(
                select(Finding)
                .where(Finding.organization_id == scope.organization_id, condition)
                .order_by(
                    _severity_order_expr().desc(),
                    Finding.file_path.asc(),
                    Finding.line.asc(),
                    Finding.id.asc(),
                )
            )
        )
        findings_out = [
            ReportFindingOut(
                id=f.id,
                rule_id=f.rule_id,
                rule_name=f.rule_name,
                category=f.category,
                cwe=f.cwe,
                severity=f.severity,
                status=f.status,
                file_path=f.file_path,
                line=f.line,
                end_line=f.end_line,
                description=f.description,
                evidence=f.evidence,
                remediation=f.remediation,
            )
            for f in rows
        ]

    return ScanReportOut(
        generated_at=datetime.now(UTC),
        scan=scan_out,
        scanner=scanner_out,
        summary=scan_out.counts,
        findings_complete=findings_complete,
        findings_note=findings_note,
        findings=findings_out,
    )


def _escape_md_cell(value: str) -> str:
    cleaned = value.replace("\r", " ").replace("\n", " ")
    return cleaned.replace("<", "&lt;").replace(">", "&gt;").replace("|", "\\|")


# Bare URLs and www. hosts are auto-linked by GitHub-flavoured Markdown; defang them.
_URL_SCHEME_RE: Final = re.compile(r"(?i)\b(https?|ftp|file|javascript|data|mailto)(:)")
_WWW_RE: Final = re.compile(r"(?i)\bwww\.")
_MD_META_RE: Final = re.compile(r"([\\`*_\[\]()!#~{}+])")


def _escape_md_text(value: str) -> str:
    """Escape untrusted prose (LLM-authored titles, descriptions, remediation; review WR-08).

    Neutralizes links, images, emphasis, code spans, headings, raw HTML and auto-links, in
    addition to the table-cell escaping of ``_escape_md_cell``. The text stays readable.
    """
    defanged = _WWW_RE.sub("www[.]", _URL_SCHEME_RE.sub(r"\1[:]", value))
    return _escape_md_cell(_MD_META_RE.sub(r"\\\1", defanged))


def _safe_fenced_block(content: str) -> str:
    longest = 0
    current = 0
    for ch in content:
        if ch == "`":
            current += 1
            if current > longest:
                longest = current
        else:
            current = 0
    fence = "`" * max(3, longest + 1)
    safe_body = content.replace("\r", "")
    return f"{fence}text\n{safe_body}\n{fence}"


def render_markdown(report: ScanReportOut) -> str:
    """Render ``ScanReportOut`` to a sanitized, fence-safe Markdown report."""
    s = report.scan
    if report.scanner.kind == KIND_HYBRID:
        engine_line = (
            "Generated by the AI Security Control Plane hybrid scanner: LLM analysis grounded "
            "against the source lines, plus regex pattern rules. LLM findings are model output "
            "and can be incomplete or wrong."
        )
    else:
        engine_line = (
            "Generated by the AI Security Control Plane regex pattern-rule engine "
            "(not semantic analysis). AI analysis did not run for this scan."
        )
    lines: list[str] = [
        f"# Security Scan Report: {_escape_md_cell(s.repository_full_name)}",
        "",
        engine_line,
        "",
        f"- **Report version:** {report.report_version}",
        f"- **Generated at:** {report.generated_at.isoformat()}",
        f"- **Scan ID:** `{s.id}`",
        f"- **Status:** `{s.status}`",
        f"- **Requested mode:** `{s.requested_mode}`",
        f"- **Effective mode:** `{s.mode or 'n/a'}`",
        f"- **Commit SHA:** `{s.commit_sha or 'n/a'}`",
        f"- **Scanner:** `{report.scanner.name}` ({report.scanner.kind})",
        f"- **Engine version:** `{report.scanner.engine_version or 'n/a'}`",
        f"- **Ruleset hash:** `{report.scanner.ruleset_hash or 'n/a'}`",
    ]
    ai = s.ai_analysis
    if ai is not None:
        ran_some = ai.status in ("ran", "partial") or ai.files_analyzed > 0
        if ran_some and ai.provider and ai.model:
            ai_text = (
                f"AI analysis: {_escape_md_cell(ai.provider)}/{_escape_md_cell(ai.model)}, "
                f"{ai.files_analyzed} files (prompt {_escape_md_cell(ai.prompt_version or 'n/a')})"
            )
            if ai.notices:
                ai_text += " - " + _escape_md_cell(" ".join(ai.notices))
        else:
            ai_text = _escape_md_cell(" ".join(ai.notices) or f"AI analysis status: {ai.status}")
        lines.append(f"- **AI analysis:** {ai_text}")
    if s.fallback_reason:
        lines.append(f"- **Fallback reason:** {_escape_md_cell(s.fallback_reason)}")
    if s.status == ScanState.CANCELLED.value:
        who = _escape_md_cell(s.cancelled_by_email or "operator")
        when = s.cancel_requested_at.isoformat() if s.cancel_requested_at else "unknown"
        lines.append(f"- **Cancelled by:** {who} at {when}")
    if s.failure_reason:
        lines.append(f"- **Failure reason:** {_escape_md_cell(s.failure_reason)}")

    lines.append("")
    if report.summary is not None:
        c = report.summary
        lines.extend(
            [
                "## Summary",
                "",
                "| Metric | Value |",
                "| --- | --- |",
                f"| Observed findings | {c.findings} |",
                f"| Critical / High / Medium / Low / Info | "
                f"{c.critical} / {c.high} / {c.medium} / {c.low} / {c.info} |",
                f"| New / Reopened / Fixed / Removed | "
                f"{c.new} / {c.reopened} / {c.fixed} / {c.removed} |",
                f"| Files scanned / skipped / errors | "
                f"{c.files_scanned} / {c.files_skipped} / {c.error_count} |",
                "",
            ]
        )
    else:
        lines.extend(["## Summary", "", "_No summary counts were recorded._", ""])

    if report.findings_note:
        lines.extend([f"> **Note:** {_escape_md_cell(report.findings_note)}", ""])

    lines.append("## Findings")
    lines.append("")
    if not report.findings:
        lines.append("No findings to display for this scan.")
    else:
        lines.extend(
            [
                "| Severity | Status | Rule | Location | Description |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for item in report.findings:
            loc = _escape_md_cell(f"{item.file_path}:{item.line}")
            rule_label = f"{_escape_md_cell(item.rule_id)} ({_escape_md_text(item.rule_name)})"
            desc = _escape_md_text(item.description)
            lines.append(
                f"| {_escape_md_cell(item.severity)} | {_escape_md_cell(item.status)} "
                f"| {rule_label} | `{loc}` | {desc} |"
            )
        lines.append("")
        lines.append("### Evidence Snippets")
        lines.append("")
        for item in report.findings:
            loc_label = f"{_escape_md_cell(item.file_path)}:{item.line}"
            lines.append(f"#### {_escape_md_cell(item.rule_id)} — `{loc_label}`")
            lines.append("")
            lines.append(_safe_fenced_block(item.evidence))
            lines.append("")
            lines.append(f"**Remediation:** {_escape_md_text(item.remediation)}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"
