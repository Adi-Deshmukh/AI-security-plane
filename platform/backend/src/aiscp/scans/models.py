"""Scan and scan-file-error persistence models."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from aiscp.ai.types import AiStatus
from aiscp.core.base import Base, CreatedAtMixin, sql_in_list, uuid_pk


class ScanState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_SCAN_STATES: Final[frozenset[ScanState]] = frozenset({ScanState.PENDING, ScanState.RUNNING})
TERMINAL_SCAN_STATES: Final[frozenset[ScanState]] = frozenset(
    {ScanState.COMPLETED, ScanState.FAILED, ScanState.CANCELLED}
)


class ScanMode(StrEnum):
    FULL = "full"
    INCREMENTAL = "incremental"


class ScanFailureCode(StrEnum):
    TOKEN_MISSING = "token_missing"  # noqa: S105
    NOT_READABLE = "not_readable"
    GIT_AUTH = "git_auth"
    GIT_NOT_FOUND = "git_not_found"
    COMMIT_NOT_FOUND = "commit_not_found"
    GIT_FAILED = "git_failed"
    GIT_TIMEOUT = "git_timeout"
    REPO_TOO_LARGE = "repo_too_large"
    TOO_MANY_FILES = "too_many_files"
    SCAN_TIMEOUT = "scan_timeout"
    ENGINE_ERROR = "engine_error"
    WORKER_LOST = "worker_lost"
    INTERNAL_ERROR = "internal_error"


class ScanFileErrorCode(StrEnum):
    ENGINE_ERROR = "engine_error"
    FILE_TIME_BUDGET = "file_time_budget"
    INVALID_PATH = "invalid_path"
    READ_ERROR = "read_error"
    AI_ERROR = "ai_error"


class Scan(Base):
    __tablename__ = "scans"
    __table_args__ = (
        Index(
            "uq_scans_repository_id_active",
            "repository_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
        Index(
            "ix_scans_status_created_at",
            "status",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_scans_organization_id_repository_id_created_at",
            "organization_id",
            "repository_id",
            text("created_at DESC"),
        ),
        Index(
            "ix_scans_lease_expires_at",
            "lease_expires_at",
            postgresql_where=text("status = 'running'"),
        ),
        CheckConstraint(sql_in_list("status", [s.value for s in ScanState]), name="status"),
        CheckConstraint(
            sql_in_list("requested_mode", [m.value for m in ScanMode]), name="requested_mode"
        ),
        CheckConstraint(
            f"mode IS NULL OR {sql_in_list('mode', [m.value for m in ScanMode])}", name="mode"
        ),
        CheckConstraint(
            "failure_code IS NULL OR "
            + sql_in_list("failure_code", [c.value for c in ScanFailureCode]),
            name="failure_code",
        ),
        CheckConstraint(
            "(status = 'failed') = (failure_code IS NOT NULL)",
            name="failed_requires_code",
        ),
        CheckConstraint(
            "(status IN ('completed', 'failed', 'cancelled')) = (finished_at IS NOT NULL)",
            name="terminal_requires_finished_at",
        ),
        CheckConstraint(
            "status = 'completed' OR findings_count IS NULL",
            name="findings_count_only_completed",
        ),
        CheckConstraint(
            "status <> 'cancelled' OR (cancel_requested_at IS NOT NULL AND failure_code IS NULL)",
            name="cancelled_requires_request",
        ),
        CheckConstraint(
            "cancelled_by IS NULL OR cancel_requested_at IS NOT NULL",
            name="cancelled_by_requires_request",
        ),
        CheckConstraint(
            "cancel_requested_at IS NULL OR status IN ('running', 'cancelled')",
            name="cancel_request_valid_status",
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("max_attempts >= 1", name="max_attempts_positive"),
        CheckConstraint(
            "requested_before_sha IS NULL OR requested_before_sha ~ '^[0-9a-f]{40}$'",
            name="requested_before_sha_hex40",
        ),
        CheckConstraint(
            "requested_after_sha IS NULL OR requested_after_sha ~ '^[0-9a-f]{40}$'",
            name="requested_after_sha_hex40",
        ),
        CheckConstraint(
            "before_sha IS NULL OR before_sha ~ '^[0-9a-f]{40}$'",
            name="before_sha_hex40",
        ),
        CheckConstraint(
            "commit_sha IS NULL OR commit_sha ~ '^[0-9a-f]{40}$'",
            name="commit_sha_hex40",
        ),
        CheckConstraint(
            "commit_subject IS NULL OR char_length(commit_subject) <= 200",
            name="commit_subject_length",
        ),
        CheckConstraint(
            "ai_status IS NULL OR " + sql_in_list("ai_status", [s.value for s in AiStatus]),
            name="ai_status",
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    requested_mode: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    requested_before_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_after_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    before_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    commit_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Untrusted, sanitized commit subject for display only (quick 261210-3ng).
    commit_subject: Mapped[str | None] = mapped_column(Text, nullable=True)
    fallback_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    requeued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    scanner: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'aiscp-pattern-rules'")
    )
    engine_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    ruleset_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    findings_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    critical_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    high_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    medium_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    low_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    info_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fixed_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reopened_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    removed_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    files_scanned: Mapped[int | None] = mapped_column(Integer, nullable=True)
    files_skipped: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Hybrid scanner provenance (quick task 261209-0o7, ADR 0007). Never holds a key.
    ai_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class ScanFileError(CreatedAtMixin, Base):
    __tablename__ = "scan_file_errors"
    __table_args__ = (
        Index("ix_scan_file_errors_scan_id", "scan_id"),
        CheckConstraint(sql_in_list("code", [c.value for c in ScanFileErrorCode]), name="code"),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    scan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
