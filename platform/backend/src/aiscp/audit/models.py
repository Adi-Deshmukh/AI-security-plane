"""Append-only audit event table.

Migration 0001 installs a trigger that rejects every UPDATE and DELETE on ``audit_events``;
the ORM layer exposes inserts only (see ``aiscp.audit.repository``).
"""

import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from aiscp.core.base import Base, CreatedAtMixin, sql_in_list, uuid_pk


class AuditAction(StrEnum):
    LOGIN_SUCCEEDED = "auth.login.succeeded"
    LOGIN_FAILED = "auth.login.failed"
    LOCKOUT = "auth.lockout"
    LOGOUT = "auth.logout"
    CREDENTIAL_SET = "credential.set"
    CREDENTIAL_REPLACED = "credential.replaced"
    CREDENTIAL_REMOVED = "credential.removed"
    AI_CONFIG_UPDATED = "ai_config.updated"
    SCANNING_PREFERENCES_UPDATED = "scanning_preferences.updated"
    GITHUB_TOKEN_VALIDATED = "github.token.validated"  # noqa: S105
    REPOSITORY_ADDED = "repository.added"
    REPOSITORY_SYNCED = "repository.synced"
    REPOSITORY_REMOVED = "repository.removed"
    SCAN_TRIGGERED = "scan.triggered"
    SCAN_COMPLETED = "scan.completed"
    SCAN_FAILED = "scan.failed"
    SCAN_CANCEL_REQUESTED = "scan.cancel_requested"
    SCAN_CANCELLED = "scan.cancelled"
    FINDING_IGNORED = "finding.ignored"
    FINDING_UNIGNORED = "finding.unignored"
    REMEDIATION_REQUESTED = "remediation.requested"
    REMEDIATION_PROPOSED = "remediation.proposed"
    REMEDIATION_REJECTED = "remediation.rejected"
    REMEDIATION_FAILED = "remediation.failed"
    REMEDIATION_ACCEPTED = "remediation.accepted"
    REMEDIATION_DISMISSED = "remediation.dismissed"
    REMEDIATION_PR_OPENED = "remediation.pr_opened"
    REMEDIATION_PR_REBUILT = "remediation.pr_rebuilt"
    REMEDIATION_PR_MERGED = "remediation.pr_merged"
    REMEDIATION_PR_CLOSED = "remediation.pr_closed"
    REPOSITORY_CI_INSTALLED = "repository.ci_installed"


class AuditEvent(CreatedAtMixin, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(sql_in_list("action", [a.value for a in AuditAction]), name="action"),
        Index(
            "ix_audit_events_organization_id_created_at", "organization_id", text("created_at DESC")
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    # No foreign key: audit history must survive the deletion of the acting user.
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ``metadata`` is reserved on declarative classes; the DB column keeps the name ``metadata``.
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    request_id: Mapped[str | None] = mapped_column(Text, nullable=True)
