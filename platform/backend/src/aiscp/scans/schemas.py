"""Pydantic schemas for scans API endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aiscp.gitsource.acquire import validate_sha
from aiscp.scans.models import ScanMode, ScanState


class ScanTriggerIn(BaseModel):
    """Request body for triggering a full or incremental repository scan."""

    model_config = ConfigDict(extra="forbid")

    mode: ScanMode = ScanMode.FULL
    before_sha: str | None = None
    after_sha: str | None = None

    @field_validator("before_sha", "after_sha")
    @classmethod
    def _validate_optional_sha(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return validate_sha(value)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def _validate_mode_and_shas(self) -> ScanTriggerIn:
        if self.before_sha is not None and self.mode != ScanMode.INCREMENTAL:
            raise ValueError("before_sha may only be specified with incremental scan mode.")
        return self


class ScanCountsOut(BaseModel):
    """Summary counters exposed only once a scan completes."""

    findings: int
    critical: int
    high: int
    medium: int
    low: int
    info: int
    new: int
    fixed: int
    reopened: int
    removed: int
    files_scanned: int
    files_skipped: int
    error_count: int


class ScanAiAnalysisOut(BaseModel):
    """What the AI stage of the hybrid scanner did (quick task 261209-0o7). Never holds a key."""

    status: str
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    files_analyzed: int = 0
    files_skipped: int = 0
    files_failed: int = 0
    findings_reported: int = 0
    findings_rejected: int = 0
    hints_confirmed: int = 0
    hints_rejected: int = 0
    hints_unanswered: int = 0
    notices: list[str] = Field(default_factory=list)


class ScanOut(BaseModel):
    """Public representation of a scan job without worker-internal fields."""

    id: uuid.UUID
    repository_id: uuid.UUID
    repository_full_name: str
    requested_mode: str
    mode: str | None
    status: str
    requested_before_sha: str | None
    requested_after_sha: str | None
    before_sha: str | None
    commit_sha: str | None
    # Sanitized subject line of commit_sha; untrusted text, render as plain text only.
    commit_subject: str | None = None
    fallback_reason: str | None
    failure_code: str | None
    failure_reason: str | None
    attempts: int
    max_attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    requeued_at: datetime | None
    cancel_requested_at: datetime | None
    cancelled_by_email: str | None
    duration_seconds: float | None
    scanner: str
    engine_version: str | None
    ruleset_hash: str | None
    counts: ScanCountsOut | None
    # Null for pending/running/failed/cancelled scans and scans that predate the hybrid scanner.
    ai_analysis: ScanAiAnalysisOut | None = None


class ScanFileErrorOut(BaseModel):
    """Per-file failure entry attached to a completed scan detail response."""

    file_path: str
    code: str
    message: str


class ScanDetailOut(ScanOut):
    """Detailed scan response including bounded persisted per-file errors."""

    file_errors: list[ScanFileErrorOut]


class ScanTriggerOut(BaseModel):
    """Response wrapper distinguishing newly created vs deduplicated active scans."""

    scan: ScanOut
    created: bool


class ScanListOut(BaseModel):
    """Keyset-paginated list of scans for a repository."""

    items: list[ScanOut]
    next_before: Annotated[datetime | None, Field()] = None


def counts_from_scan(scan_status: str, counts: dict[str, int | None]) -> ScanCountsOut | None:
    """Return ScanCountsOut iff ``scan_status`` is completed and counts are populated."""
    if scan_status != ScanState.COMPLETED.value or counts.get("findings_count") is None:
        return None
    return ScanCountsOut(
        findings=int(counts["findings_count"] or 0),
        critical=int(counts["critical_count"] or 0),
        high=int(counts["high_count"] or 0),
        medium=int(counts["medium_count"] or 0),
        low=int(counts["low_count"] or 0),
        info=int(counts["info_count"] or 0),
        new=int(counts["new_count"] or 0),
        fixed=int(counts["fixed_count"] or 0),
        reopened=int(counts["reopened_count"] or 0),
        removed=int(counts["removed_count"] or 0),
        files_scanned=int(counts["files_scanned"] or 0),
        files_skipped=int(counts["files_skipped"] or 0),
        error_count=int(counts["error_count"] or 0),
    )
