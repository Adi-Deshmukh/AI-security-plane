"""Pydantic schemas for findings list, summary, detail, and human-only ignore routes."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator


def _clean_reason_text(raw: str, *, min_len: int, max_len: int = 500) -> str:
    normalized = raw.replace("\r\n", "\n").strip()
    if len(normalized) < min_len or len(normalized) > max_len:
        raise ValueError(f"Reason must be between {min_len} and {max_len} characters.")
    if any((ord(ch) < 32 and ch != "\n") or ord(ch) == 127 for ch in normalized):
        raise ValueError("Reason must not contain control characters.")
    return normalized


class FindingOriginOut(BaseModel):
    """Mode and commit of the scan that first detected a finding (quick 261210-3ng)."""

    scan_mode: str | None
    commit_sha: str | None
    # Sanitized, untrusted commit subject: render as plain text only.
    commit_subject: str | None


class FindingOut(BaseModel):
    """Summary finding row returned by list queries."""

    id: uuid.UUID
    repository_id: uuid.UUID
    repository_full_name: str
    rule_id: str
    rule_name: str
    category: str
    cwe: str | None
    severity: str
    scanner: str
    file_path: str
    line: int
    end_line: int | None
    status: str
    commit_sha: str
    first_seen_at: datetime
    last_seen_at: datetime
    first_seen_scan_id: uuid.UUID | None
    last_seen_scan_id: uuid.UUID | None
    # The scan that first detected this finding; null when that scan was deleted.
    origin: FindingOriginOut | None = None


class FindingListOut(BaseModel):
    """Paginated list of findings scoped to the caller's organization."""

    items: list[FindingOut]
    total: int
    page: int
    page_size: int


class FindingSummaryOut(BaseModel):
    """Dashboard summary counters for live and historical organization findings."""

    open_by_severity: dict[str, int]
    by_status: dict[str, int]
    repositories_with_open: int


class FindingHistoryOut(BaseModel):
    """Single lifecycle transition entry ordered chronologically."""

    from_status: str | None
    to_status: str
    scan_id: uuid.UUID | None
    actor: Literal["worker", "user"]
    reason: str | None
    created_at: datetime


class FindingDetailOut(FindingOut):
    """Detailed finding representation including redacted evidence and history."""

    description: str
    evidence: str
    remediation: str
    ignored_reason: str | None
    ignored_at: datetime | None
    source_url: str | None
    history: list[FindingHistoryOut]


class IgnoreFindingIn(BaseModel):
    """Request body for marking a finding as ignored."""

    model_config = ConfigDict(extra="forbid")

    reason: str

    @field_validator("reason")
    @classmethod
    def _validate_reason(cls, value: str) -> str:
        return _clean_reason_text(value, min_len=3)


class UnignoreFindingIn(BaseModel):
    """Optional request body for restoring an ignored finding."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = None

    @field_validator("reason")
    @classmethod
    def _validate_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.replace("\r\n", "\n").strip()
        if not stripped:
            return None
        return _clean_reason_text(stripped, min_len=1)
