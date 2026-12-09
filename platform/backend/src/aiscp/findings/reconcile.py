"""Finding lifecycle reconciliation applied inside the scan-completion transaction."""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from aiscp.ai.types import LLM_SCANNER_NAME
from aiscp.findings.models import Finding, FindingHistory, FindingStatus, Severity
from aiscp.findings.repository import FindingRepository
from aiscp.scanner.normalize import NormalizedFinding
from aiscp.scans.models import Scan, ScanMode
from aiscp.scans.outcome import ScanOutcome


@dataclass(frozen=True, slots=True)
class ReconcileCounts:
    """Summary counters produced by reconciling a completed scan's findings."""

    new: int
    fixed: int
    reopened: int
    removed: int
    observed: int
    by_severity: Mapping[str, int]


def _make_history(
    *,
    scan: Scan,
    finding_id: uuid.UUID,
    from_status: str | None,
    to_status: str,
) -> FindingHistory:
    return FindingHistory(
        id=uuid.uuid7(),
        organization_id=scan.organization_id,
        finding_id=finding_id,
        scan_id=scan.id,
        from_status=from_status,
        to_status=to_status,
        actor_user_id=None,
        reason=None,
    )


class FindingReconciler:
    """Reconciles normalized scan matches against persisted repository findings."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._repo = FindingRepository(session)

    def apply(
        self,
        scan: Scan,
        outcome: ScanOutcome,
        *,
        at: datetime | None = None,
    ) -> ReconcileCounts:
        """Apply ``outcome`` to repository findings in the caller's open transaction."""
        now = at or datetime.now(UTC)

        # Deduplicate observed findings by fingerprint while preserving deterministic first match.
        unique_observed: dict[str, NormalizedFinding] = {}
        for item in outcome.findings:
            unique_observed.setdefault(item.fingerprint, item)

        existing_rows = self._repo.by_fingerprints(scan.repository_id, list(unique_observed.keys()))
        by_fp = {row.fingerprint: row for row in existing_rows}

        if outcome.effective_mode == ScanMode.FULL:
            live_rows = self._repo.live_for_repository(scan.repository_id)
        else:
            touched_paths = list(outcome.scanned_paths | outcome.deleted_paths)
            live_rows = self._repo.live_in_paths(scan.repository_id, touched_paths)

        sev_counts: Counter[str] = Counter({sev.value: 0 for sev in Severity})
        new_count = 0
        fixed_count = 0
        reopened_count = 0
        removed_count = 0
        observed_count = 0

        for item in unique_observed.values():
            observed_count += 1
            sev_counts[item.severity] += 1
            existing = by_fp.get(item.fingerprint)
            if existing is None:
                finding_id = uuid.uuid7()
                created = Finding(
                    id=finding_id,
                    organization_id=scan.organization_id,
                    repository_id=scan.repository_id,
                    fingerprint=item.fingerprint,
                    rule_id=item.rule_id,
                    rule_name=item.rule_name,
                    category=item.category,
                    cwe=item.cwe,
                    severity=item.severity,
                    scanner=item.scanner,
                    file_path=item.file_path,
                    line=item.line,
                    end_line=item.end_line,
                    description=item.description,
                    evidence=item.evidence,
                    evidence_key=item.evidence_key,
                    remediation=item.remediation,
                    commit_sha=outcome.commit_sha,
                    first_seen_scan_id=scan.id,
                    first_seen_at=now,
                    last_seen_scan_id=scan.id,
                    last_seen_at=now,
                    status=FindingStatus.OPEN.value,
                    status_changed_at=now,
                )
                self._repo.add(created)
                self._repo.add_history(
                    _make_history(
                        scan=scan,
                        finding_id=finding_id,
                        from_status=None,
                        to_status=FindingStatus.OPEN.value,
                    )
                )
                new_count += 1
                continue

            existing.rule_id = item.rule_id
            existing.rule_name = item.rule_name
            existing.category = item.category
            existing.cwe = item.cwe
            existing.severity = item.severity
            existing.scanner = item.scanner
            existing.file_path = item.file_path
            existing.line = item.line
            existing.end_line = item.end_line
            existing.description = item.description
            existing.evidence = item.evidence
            existing.evidence_key = item.evidence_key
            existing.remediation = item.remediation
            existing.commit_sha = outcome.commit_sha
            existing.last_seen_scan_id = scan.id
            existing.last_seen_at = now

            old_status = existing.status
            if old_status == FindingStatus.IGNORED.value:
                continue
            if old_status in (FindingStatus.FIXED.value, FindingStatus.REMOVED.value):
                existing.status = FindingStatus.REOPENED.value
                existing.status_changed_at = now
                self._repo.add_history(
                    _make_history(
                        scan=scan,
                        finding_id=existing.id,
                        from_status=old_status,
                        to_status=FindingStatus.REOPENED.value,
                    )
                )
                reopened_count += 1

        observed_fps = frozenset(unique_observed.keys())
        for live in live_rows:
            if live.fingerprint in observed_fps:
                continue
            if live.status == FindingStatus.IGNORED.value:
                continue
            is_deleted = (
                outcome.tree_paths is not None and live.file_path not in outcome.tree_paths
                if outcome.effective_mode == ScanMode.FULL
                else live.file_path in outcome.deleted_paths
            )
            old_status = live.status
            if is_deleted:
                live.status = FindingStatus.REMOVED.value
                live.status_changed_at = now
                self._repo.add_history(
                    _make_history(
                        scan=scan,
                        finding_id=live.id,
                        from_status=old_status,
                        to_status=FindingStatus.REMOVED.value,
                    )
                )
                removed_count += 1
                continue
            if live.fingerprint in outcome.hint_fingerprints:
                # Regex SAST finding replaced by the aiscp-llm finding of a CONFIRMED hint this
                # scan; the LLM can never change finding status, so the row is left untouched.
                # Rejected hints are not here: their regex findings are emitted (and observed)
                # with an AI triage note, so they follow the normal lifecycle (ADR 0007, CR-03).
                continue
            if live.scanner == LLM_SCANNER_NAME:
                # LLM output is non-deterministic: FIXED only when the evidence line is gone.
                # A path without line keys (for example a finding unignored after the scan was
                # claimed) is unknown, not absent, so it is never marked FIXED (review IN-05).
                present = outcome.llm_present_line_keys.get(live.file_path)
                if not (
                    present is not None
                    and live.file_path in outcome.scanned_paths
                    and live.evidence_key is not None
                    and live.evidence_key not in present
                ):
                    continue
                self._mark_fixed(scan, live, old_status, now)
                fixed_count += 1
            elif (
                live.file_path in outcome.scanned_paths and live.rule_id in outcome.active_rule_ids
            ):
                self._mark_fixed(scan, live, old_status, now)
                fixed_count += 1

        self._session.flush()
        return ReconcileCounts(
            new=new_count,
            fixed=fixed_count,
            reopened=reopened_count,
            removed=removed_count,
            observed=observed_count,
            by_severity=dict(sev_counts),
        )

    def _mark_fixed(self, scan: Scan, live: Finding, old_status: str, now: datetime) -> None:
        live.status = FindingStatus.FIXED.value
        live.status_changed_at = now
        self._repo.add_history(
            _make_history(
                scan=scan,
                finding_id=live.id,
                from_status=old_status,
                to_status=FindingStatus.FIXED.value,
            )
        )
