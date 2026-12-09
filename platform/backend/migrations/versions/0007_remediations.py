"""Phase 4 AI remediation schema.

Creates ``remediations`` (one row per AI remediation attempt, with provenance, the proposed diff,
static check results and a job lease) and extends ``audit_events.action`` with the six
``remediation.*`` audit actions. Constraint SQL mirrors ``aiscp.remediation.models`` exactly so
``alembic check`` reports no drift.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Literal copies of the Phase 3 list (0005 and 0006 did not change it). Never import app enums.
PHASE3_AUDIT_ACTIONS = (
    "auth.login.succeeded",
    "auth.login.failed",
    "auth.lockout",
    "auth.logout",
    "credential.set",
    "credential.replaced",
    "credential.removed",
    "ai_config.updated",
    "scanning_preferences.updated",
    "github.token.validated",
    "repository.added",
    "repository.synced",
    "repository.removed",
    "scan.triggered",
    "scan.completed",
    "scan.failed",
    "scan.cancel_requested",
    "scan.cancelled",
    "finding.ignored",
    "finding.unignored",
)

PHASE4_AUDIT_ACTIONS = (
    *PHASE3_AUDIT_ACTIONS,
    "remediation.requested",
    "remediation.proposed",
    "remediation.rejected",
    "remediation.failed",
    "remediation.accepted",
    "remediation.dismissed",
)

REMEDIATION_STATES = (
    "queued",
    "running",
    "proposed",
    "rejected",
    "failed",
    "accepted",
    "dismissed",
    "superseded",
)
REMEDIATION_REASON_CODES = (
    "schema_invalid",
    "range_outside_window",
    "redacted_range",
    "path_mismatch",
    "path_escape",
    "path_denied",
    "binary_file",
    "size_limit",
    "apply_mismatch",
    "non_utf8",
    "redaction_placeholder",
    "no_op",
    "ai_not_configured",
    "provider_error",
    "provider_timeout",
    "source_unavailable",
    "worker_lost",
    "internal_error",
)


def _in_list(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _tz(name: str, *, nullable: bool = False, now: bool = False) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.text("now()") if now else None,
    )


def _org_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def upgrade() -> None:
    op.create_table(
        "remediations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reason_code", sa.Text(), nullable=True),
        sa.Column("commit_sha", sa.Text(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("blob_sha", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.Text(), nullable=True),
        sa.Column("window_start_line", sa.Integer(), nullable=True),
        sa.Column("window_end_line", sa.Integer(), nullable=True),
        sa.Column("edit_start_line", sa.Integer(), nullable=True),
        sa.Column("edit_end_line", sa.Integer(), nullable=True),
        sa.Column("diff", sa.Text(), nullable=True),
        sa.Column("diff_sha256", sa.Text(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("model_confidence", sa.Text(), nullable=True),
        sa.Column("model_notes", sa.Text(), nullable=True),
        sa.Column("checks", postgresql.JSONB(), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        _tz("decided_at", nullable=True),
        _tz("started_at", nullable=True),
        _tz("finished_at", nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        _tz("lease_expires_at", nullable=True),
        _tz("heartbeat_at", nullable=True),
        _tz("created_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_remediations")),
        _org_fk("remediations"),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_remediations_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["findings.id"],
            name=op.f("fk_remediations_finding_id_findings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_remediations_requested_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.id"],
            name=op.f("fk_remediations_decided_by_users"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "finding_id",
            "attempt_number",
            name=op.f("uq_remediations_finding_id_attempt_number"),
        ),
        sa.CheckConstraint(
            _in_list("status", REMEDIATION_STATES), name=op.f("ck_remediations_status")
        ),
        sa.CheckConstraint(
            f"reason_code IS NULL OR {_in_list('reason_code', REMEDIATION_REASON_CODES)}",
            name=op.f("ck_remediations_reason_code"),
        ),
        sa.CheckConstraint(
            "(status IN ('rejected', 'failed')) = (reason_code IS NOT NULL)",
            name=op.f("ck_remediations_rejected_or_failed_requires_code"),
        ),
        sa.CheckConstraint(
            "(status NOT IN ('proposed', 'accepted', 'dismissed', 'superseded')) OR "
            "(diff IS NOT NULL AND diff_sha256 IS NOT NULL AND checks IS NOT NULL)",
            name=op.f("ck_remediations_patch_states_require_diff"),
        ),
        sa.CheckConstraint(
            "(status IN ('queued', 'running')) = (finished_at IS NULL)",
            name=op.f("ck_remediations_terminal_requires_finished_at"),
        ),
        sa.CheckConstraint(
            "(status IN ('accepted', 'dismissed')) = (decided_at IS NOT NULL)",
            name=op.f("ck_remediations_decided_requires_actor_time"),
        ),
        sa.CheckConstraint(
            "commit_sha ~ '^[0-9a-f]{40}$'", name=op.f("ck_remediations_commit_sha_hex40")
        ),
        sa.CheckConstraint(
            "blob_sha IS NULL OR blob_sha ~ '^[0-9a-f]{40}$'",
            name=op.f("ck_remediations_blob_sha_hex40"),
        ),
        sa.CheckConstraint(
            "diff_sha256 IS NULL OR diff_sha256 ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_remediations_diff_sha256_hex64"),
        ),
        sa.CheckConstraint(
            "diff IS NULL OR char_length(diff) <= 262144",
            name=op.f("ck_remediations_diff_length"),
        ),
        sa.CheckConstraint(
            "explanation IS NULL OR char_length(explanation) <= 8000",
            name=op.f("ck_remediations_explanation_length"),
        ),
        sa.CheckConstraint(
            "attempt_number >= 1", name=op.f("ck_remediations_attempt_number_positive")
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_remediations_attempts_non_negative")),
        sa.CheckConstraint("max_attempts >= 1", name=op.f("ck_remediations_max_attempts_positive")),
        sa.CheckConstraint(
            "edit_start_line IS NULL OR "
            "(edit_start_line >= 1 AND edit_end_line >= edit_start_line)",
            name=op.f("ck_remediations_edit_range_valid"),
        ),
    )
    op.create_index(
        op.f("uq_remediations_finding_id_active"),
        "remediations",
        ["finding_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_index(
        op.f("ix_remediations_status_created_at"),
        "remediations",
        ["status", "created_at"],
        postgresql_where=sa.text("status = 'queued'"),
    )
    op.create_index(
        op.f("ix_remediations_lease_expires_at"),
        "remediations",
        ["lease_expires_at"],
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index(
        op.f("ix_remediations_organization_id_finding_id"),
        "remediations",
        ["organization_id", "finding_id"],
    )

    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_events_action"),
        "audit_events",
        _in_list("action", PHASE4_AUDIT_ACTIONS),
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    # Append-only audit_events rows written in Phase 4 cannot be deleted, so restore NOT VALID.
    op.execute(
        "ALTER TABLE audit_events ADD CONSTRAINT ck_audit_events_action "
        f"CHECK ({_in_list('action', PHASE3_AUDIT_ACTIONS)}) NOT VALID"
    )

    op.drop_index(op.f("ix_remediations_organization_id_finding_id"), table_name="remediations")
    op.drop_index(op.f("ix_remediations_lease_expires_at"), table_name="remediations")
    op.drop_index(op.f("ix_remediations_status_created_at"), table_name="remediations")
    op.drop_index(op.f("uq_remediations_finding_id_active"), table_name="remediations")
    op.drop_table("remediations")
