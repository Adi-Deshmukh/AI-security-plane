"""Remediation attempt persistence model.

The CHECK constraints tie ``status`` to the columns each state requires, so buggy code cannot
store a proposal without a diff, a rejection without a reason code, or an operator decision
without a timestamp. Constraint SQL is mirrored byte-for-byte in migration 0007.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from aiscp.core.base import Base, CreatedAtMixin, sql_in_list, uuid_pk
from aiscp.remediation.codes import RemediationReasonCode, RemediationState


class Remediation(CreatedAtMixin, Base):
    __tablename__ = "remediations"
    __table_args__ = (
        UniqueConstraint(
            "finding_id",
            "attempt_number",
            name="uq_remediations_finding_id_attempt_number",
        ),
        Index(
            "uq_remediations_finding_id_active",
            "finding_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index(
            "ix_remediations_status_created_at",
            "status",
            "created_at",
            postgresql_where=text("status = 'queued'"),
        ),
        Index(
            "ix_remediations_lease_expires_at",
            "lease_expires_at",
            postgresql_where=text("status = 'running'"),
        ),
        Index(
            "ix_remediations_organization_id_finding_id",
            "organization_id",
            "finding_id",
        ),
        CheckConstraint(sql_in_list("status", [s.value for s in RemediationState]), name="status"),
        CheckConstraint(
            "reason_code IS NULL OR "
            + sql_in_list("reason_code", [c.value for c in RemediationReasonCode]),
            name="reason_code",
        ),
        CheckConstraint(
            "(status IN ('rejected', 'failed')) = (reason_code IS NOT NULL)",
            name="rejected_or_failed_requires_code",
        ),
        CheckConstraint(
            "(status NOT IN ('proposed', 'accepted', 'dismissed', 'superseded')) OR "
            "(diff IS NOT NULL AND diff_sha256 IS NOT NULL AND checks IS NOT NULL)",
            name="patch_states_require_diff",
        ),
        CheckConstraint(
            "(status IN ('queued', 'running')) = (finished_at IS NULL)",
            name="terminal_requires_finished_at",
        ),
        CheckConstraint(
            "(status IN ('accepted', 'dismissed')) = (decided_at IS NOT NULL)",
            name="decided_requires_actor_time",
        ),
        CheckConstraint("commit_sha ~ '^[0-9a-f]{40}$'", name="commit_sha_hex40"),
        CheckConstraint("auto_publish_attempts >= 0", name="auto_publish_attempts_nonnegative"),
        CheckConstraint("blob_sha IS NULL OR blob_sha ~ '^[0-9a-f]{40}$'", name="blob_sha_hex40"),
        CheckConstraint(
            "diff_sha256 IS NULL OR diff_sha256 ~ '^[0-9a-f]{64}$'", name="diff_sha256_hex64"
        ),
        CheckConstraint("diff IS NULL OR char_length(diff) <= 262144", name="diff_length"),
        CheckConstraint(
            "explanation IS NULL OR char_length(explanation) <= 8000",
            name="explanation_length",
        ),
        CheckConstraint("attempt_number >= 1", name="attempt_number_positive"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("max_attempts >= 1", name="max_attempts_positive"),
        CheckConstraint(
            "edit_start_line IS NULL OR "
            "(edit_start_line >= 1 AND edit_end_line >= edit_start_line)",
            name="edit_range_valid",
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), nullable=False
    )
    # Operator-facing attempt counter (1..cap); distinct from the job lease ``attempts``.
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    reason_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    commit_sha: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    blob_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    window_start_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    window_end_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    edit_start_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    edit_end_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    diff: Mapped[str | None] = mapped_column(Text, nullable=True)
    diff_sha256: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_confidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # none_as_null: Python None must be SQL NULL (not JSON 'null') so the
    # patch_states_require_diff CHECK cannot be bypassed by an unset checks payload.
    checks: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Quick 261210-0z1: persisted retry state for the worker's automatic PR publish.
    auto_publish_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    auto_publish_next_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    auto_publish_error: Mapped[str | None] = mapped_column(Text, nullable=True)
