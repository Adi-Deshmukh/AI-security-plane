"""Finding and finding-history persistence models."""

import uuid
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Final

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from aiscp.core.base import Base, CreatedAtMixin, TimestampMixin, sql_in_list, uuid_pk


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


SEVERITY_RANK: Final[Mapping[str, int]] = {
    Severity.CRITICAL.value: 4,
    Severity.HIGH.value: 3,
    Severity.MEDIUM.value: 2,
    Severity.LOW.value: 1,
    Severity.INFO.value: 0,
}


class FindingStatus(StrEnum):
    OPEN = "open"
    FIXED = "fixed"
    REOPENED = "reopened"
    REMOVED = "removed"
    IGNORED = "ignored"


class Finding(TimestampMixin, Base):
    __tablename__ = "findings"
    __table_args__ = (
        UniqueConstraint(
            "repository_id", "fingerprint", name="uq_findings_repository_id_fingerprint"
        ),
        Index(
            "ix_findings_organization_id_status_severity", "organization_id", "status", "severity"
        ),
        Index(
            "ix_findings_organization_id_repository_id_status",
            "organization_id",
            "repository_id",
            "status",
        ),
        Index("ix_findings_organization_id_rule_id", "organization_id", "rule_id"),
        Index("ix_findings_first_seen_scan_id", "first_seen_scan_id"),
        CheckConstraint(sql_in_list("severity", [s.value for s in Severity]), name="severity"),
        CheckConstraint(sql_in_list("status", [s.value for s in FindingStatus]), name="status"),
        CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint_hex64"),
        CheckConstraint("commit_sha ~ '^[0-9a-f]{40}$'", name="commit_sha_hex40"),
        CheckConstraint("line >= 1", name="line_positive"),
        CheckConstraint("end_line IS NULL OR end_line >= line", name="end_line_valid"),
        CheckConstraint("char_length(evidence) <= 1000", name="evidence_length"),
        CheckConstraint(
            "evidence_key IS NULL OR evidence_key ~ '^[0-9a-f]{64}$'", name="evidence_key_hex64"
        ),
        CheckConstraint(
            "(status = 'ignored') = (ignored_reason IS NOT NULL)",
            name="ignored_requires_reason",
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    rule_id: Mapped[str] = mapped_column(Text, nullable=False)
    rule_name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    cwe: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    scanner: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    line: Mapped[int] = mapped_column(Integer, nullable=False)
    end_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, nullable=False)
    # sha256 of the normalized evidence line (aiscp-llm findings only; ADR 0007).
    evidence_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    remediation: Mapped[str] = mapped_column(Text, nullable=False)
    commit_sha: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen_scan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scans.id", ondelete="SET NULL"), nullable=True
    )
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_scan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scans.id", ondelete="SET NULL"), nullable=True
    )
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    status_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ignored_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ignored_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    ignored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FindingHistory(CreatedAtMixin, Base):
    __tablename__ = "finding_history"
    __table_args__ = (
        Index("ix_finding_history_finding_id_created_at", "finding_id", "created_at"),
        CheckConstraint(
            "from_status IS NULL OR "
            + sql_in_list("from_status", [s.value for s in FindingStatus]),
            name="from_status",
        ),
        CheckConstraint(
            sql_in_list("to_status", [s.value for s in FindingStatus]), name="to_status"
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False
    )
    scan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scans.id", ondelete="SET NULL"), nullable=True
    )
    from_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
