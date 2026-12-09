"""Phase 3 scanning and findings schema.

Creates ``scans``, ``scan_file_errors``, ``findings`` and ``finding_history``; widens
``repositories.last_scan_status``; and extends ``audit_events.action`` with scan and finding
audit actions.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PHASE2_AUDIT_ACTIONS = (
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
)

PHASE3_AUDIT_ACTIONS = (
    *PHASE2_AUDIT_ACTIONS,
    "scan.triggered",
    "scan.completed",
    "scan.failed",
    "scan.cancel_requested",
    "scan.cancelled",
    "finding.ignored",
    "finding.unignored",
)

SCAN_STATES = ("pending", "running", "completed", "failed", "cancelled")
SCAN_MODES = ("full", "incremental")
SCAN_FAILURE_CODES = (
    "token_missing",
    "not_readable",
    "git_auth",
    "git_not_found",
    "commit_not_found",
    "git_failed",
    "git_timeout",
    "repo_too_large",
    "too_many_files",
    "scan_timeout",
    "engine_error",
    "worker_lost",
    "internal_error",
)
FILE_ERROR_CODES = ("engine_error", "file_time_budget", "invalid_path", "read_error")
SEVERITIES = ("critical", "high", "medium", "low", "info")
FINDING_STATUSES = ("open", "fixed", "reopened", "removed", "ignored")
REPO_SCAN_STATUSES_P3 = ("not_scanned", *SCAN_STATES)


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
        "scans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("requested_mode", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("requested_before_sha", sa.Text(), nullable=True),
        sa.Column("requested_after_sha", sa.Text(), nullable=True),
        sa.Column("before_sha", sa.Text(), nullable=True),
        sa.Column("commit_sha", sa.Text(), nullable=True),
        sa.Column("fallback_reason", sa.Text(), nullable=True),
        sa.Column("failure_code", sa.Text(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        _tz("lease_expires_at", nullable=True),
        _tz("heartbeat_at", nullable=True),
        _tz("created_at", now=True),
        _tz("started_at", nullable=True),
        _tz("finished_at", nullable=True),
        _tz("requeued_at", nullable=True),
        _tz("cancel_requested_at", nullable=True),
        sa.Column("cancelled_by", sa.Uuid(), nullable=True),
        sa.Column("triggered_by", sa.Uuid(), nullable=True),
        sa.Column(
            "scanner",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'aiscp-pattern-rules'"),
        ),
        sa.Column("engine_version", sa.Text(), nullable=True),
        sa.Column("ruleset_hash", sa.Text(), nullable=True),
        sa.Column("config_snapshot", postgresql.JSONB(), nullable=True),
        sa.Column("findings_count", sa.Integer(), nullable=True),
        sa.Column("critical_count", sa.Integer(), nullable=True),
        sa.Column("high_count", sa.Integer(), nullable=True),
        sa.Column("medium_count", sa.Integer(), nullable=True),
        sa.Column("low_count", sa.Integer(), nullable=True),
        sa.Column("info_count", sa.Integer(), nullable=True),
        sa.Column("new_count", sa.Integer(), nullable=True),
        sa.Column("fixed_count", sa.Integer(), nullable=True),
        sa.Column("reopened_count", sa.Integer(), nullable=True),
        sa.Column("removed_count", sa.Integer(), nullable=True),
        sa.Column("files_scanned", sa.Integer(), nullable=True),
        sa.Column("files_skipped", sa.Integer(), nullable=True),
        sa.Column("error_count", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scans")),
        _org_fk("scans"),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_scans_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["cancelled_by"],
            ["users.id"],
            name=op.f("fk_scans_cancelled_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["triggered_by"],
            ["users.id"],
            name=op.f("fk_scans_triggered_by_users"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(_in_list("status", SCAN_STATES), name=op.f("ck_scans_status")),
        sa.CheckConstraint(
            _in_list("requested_mode", SCAN_MODES), name=op.f("ck_scans_requested_mode")
        ),
        sa.CheckConstraint(
            f"mode IS NULL OR {_in_list('mode', SCAN_MODES)}", name=op.f("ck_scans_mode")
        ),
        sa.CheckConstraint(
            f"failure_code IS NULL OR {_in_list('failure_code', SCAN_FAILURE_CODES)}",
            name=op.f("ck_scans_failure_code"),
        ),
        sa.CheckConstraint(
            "(status = 'failed') = (failure_code IS NOT NULL)",
            name=op.f("ck_scans_failed_requires_code"),
        ),
        sa.CheckConstraint(
            "(status IN ('completed', 'failed', 'cancelled')) = (finished_at IS NOT NULL)",
            name=op.f("ck_scans_terminal_requires_finished_at"),
        ),
        sa.CheckConstraint(
            "status = 'completed' OR findings_count IS NULL",
            name=op.f("ck_scans_findings_count_only_completed"),
        ),
        sa.CheckConstraint(
            "status <> 'cancelled' OR (cancel_requested_at IS NOT NULL AND failure_code IS NULL)",
            name=op.f("ck_scans_cancelled_requires_request"),
        ),
        sa.CheckConstraint(
            "cancelled_by IS NULL OR cancel_requested_at IS NOT NULL",
            name=op.f("ck_scans_cancelled_by_requires_request"),
        ),
        sa.CheckConstraint(
            "cancel_requested_at IS NULL OR status IN ('running', 'cancelled')",
            name=op.f("ck_scans_cancel_request_valid_status"),
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_scans_attempts_non_negative")),
        sa.CheckConstraint("max_attempts >= 1", name=op.f("ck_scans_max_attempts_positive")),
        sa.CheckConstraint(
            "requested_before_sha IS NULL OR requested_before_sha ~ '^[0-9a-f]{40}$'",
            name=op.f("ck_scans_requested_before_sha_hex40"),
        ),
        sa.CheckConstraint(
            "requested_after_sha IS NULL OR requested_after_sha ~ '^[0-9a-f]{40}$'",
            name=op.f("ck_scans_requested_after_sha_hex40"),
        ),
        sa.CheckConstraint(
            "before_sha IS NULL OR before_sha ~ '^[0-9a-f]{40}$'",
            name=op.f("ck_scans_before_sha_hex40"),
        ),
        sa.CheckConstraint(
            "commit_sha IS NULL OR commit_sha ~ '^[0-9a-f]{40}$'",
            name=op.f("ck_scans_commit_sha_hex40"),
        ),
    )
    op.create_index(
        op.f("uq_scans_repository_id_active"),
        "scans",
        ["repository_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )
    op.create_index(
        op.f("ix_scans_status_created_at"),
        "scans",
        ["status", "created_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        op.f("ix_scans_organization_id_repository_id_created_at"),
        "scans",
        ["organization_id", "repository_id", sa.text("created_at DESC")],
    )
    op.create_index(
        op.f("ix_scans_lease_expires_at"),
        "scans",
        ["lease_expires_at"],
        postgresql_where=sa.text("status = 'running'"),
    )

    op.create_table(
        "scan_file_errors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("scan_id", sa.Uuid(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        _tz("created_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scan_file_errors")),
        _org_fk("scan_file_errors"),
        sa.ForeignKeyConstraint(
            ["scan_id"],
            ["scans.id"],
            name=op.f("fk_scan_file_errors_scan_id_scans"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            _in_list("code", FILE_ERROR_CODES), name=op.f("ck_scan_file_errors_code")
        ),
    )
    op.create_index(op.f("ix_scan_file_errors_scan_id"), "scan_file_errors", ["scan_id"])

    op.create_table(
        "findings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("rule_name", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("cwe", sa.Text(), nullable=True),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("scanner", sa.Text(), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("remediation", sa.Text(), nullable=False),
        sa.Column("commit_sha", sa.Text(), nullable=False),
        sa.Column("first_seen_scan_id", sa.Uuid(), nullable=True),
        _tz("first_seen_at"),
        sa.Column("last_seen_scan_id", sa.Uuid(), nullable=True),
        _tz("last_seen_at"),
        sa.Column("status", sa.Text(), nullable=False),
        _tz("status_changed_at"),
        sa.Column("ignored_reason", sa.Text(), nullable=True),
        sa.Column("ignored_by", sa.Uuid(), nullable=True),
        _tz("ignored_at", nullable=True),
        _tz("created_at", now=True),
        _tz("updated_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_findings")),
        _org_fk("findings"),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_findings_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["first_seen_scan_id"],
            ["scans.id"],
            name=op.f("fk_findings_first_seen_scan_id_scans"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["last_seen_scan_id"],
            ["scans.id"],
            name=op.f("fk_findings_last_seen_scan_id_scans"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["ignored_by"],
            ["users.id"],
            name=op.f("fk_findings_ignored_by_users"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "repository_id", "fingerprint", name=op.f("uq_findings_repository_id_fingerprint")
        ),
        sa.CheckConstraint(_in_list("severity", SEVERITIES), name=op.f("ck_findings_severity")),
        sa.CheckConstraint(_in_list("status", FINDING_STATUSES), name=op.f("ck_findings_status")),
        sa.CheckConstraint(
            "fingerprint ~ '^[0-9a-f]{64}$'", name=op.f("ck_findings_fingerprint_hex64")
        ),
        sa.CheckConstraint(
            "commit_sha ~ '^[0-9a-f]{40}$'", name=op.f("ck_findings_commit_sha_hex40")
        ),
        sa.CheckConstraint("line >= 1", name=op.f("ck_findings_line_positive")),
        sa.CheckConstraint(
            "end_line IS NULL OR end_line >= line", name=op.f("ck_findings_end_line_valid")
        ),
        sa.CheckConstraint(
            "char_length(evidence) <= 1000", name=op.f("ck_findings_evidence_length")
        ),
        sa.CheckConstraint(
            "(status = 'ignored') = (ignored_reason IS NOT NULL)",
            name=op.f("ck_findings_ignored_requires_reason"),
        ),
    )
    op.create_index(
        op.f("ix_findings_organization_id_status_severity"),
        "findings",
        ["organization_id", "status", "severity"],
    )
    op.create_index(
        op.f("ix_findings_organization_id_repository_id_status"),
        "findings",
        ["organization_id", "repository_id", "status"],
    )
    op.create_index(
        op.f("ix_findings_organization_id_rule_id"),
        "findings",
        ["organization_id", "rule_id"],
    )
    op.create_index(
        op.f("ix_findings_first_seen_scan_id"),
        "findings",
        ["first_seen_scan_id"],
    )

    op.create_table(
        "finding_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("scan_id", sa.Uuid(), nullable=True),
        sa.Column("from_status", sa.Text(), nullable=True),
        sa.Column("to_status", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        _tz("created_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_finding_history")),
        _org_fk("finding_history"),
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["findings.id"],
            name=op.f("fk_finding_history_finding_id_findings"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["scan_id"],
            ["scans.id"],
            name=op.f("fk_finding_history_scan_id_scans"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_finding_history_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            f"from_status IS NULL OR {_in_list('from_status', FINDING_STATUSES)}",
            name=op.f("ck_finding_history_from_status"),
        ),
        sa.CheckConstraint(
            _in_list("to_status", FINDING_STATUSES),
            name=op.f("ck_finding_history_to_status"),
        ),
    )
    op.create_index(
        op.f("ix_finding_history_finding_id_created_at"),
        "finding_history",
        ["finding_id", "created_at"],
    )

    op.drop_constraint(op.f("ck_repositories_last_scan_status"), "repositories", type_="check")
    op.create_check_constraint(
        op.f("ck_repositories_last_scan_status"),
        "repositories",
        _in_list("last_scan_status", REPO_SCAN_STATUSES_P3),
    )

    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_events_action"),
        "audit_events",
        _in_list("action", PHASE3_AUDIT_ACTIONS),
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    # Append-only audit_events rows written in Phase 3 cannot be deleted, so restore NOT VALID.
    op.execute(
        "ALTER TABLE audit_events ADD CONSTRAINT ck_audit_events_action "
        f"CHECK ({_in_list('action', PHASE2_AUDIT_ACTIONS)}) NOT VALID"
    )

    op.drop_constraint(op.f("ck_repositories_last_scan_status"), "repositories", type_="check")
    op.execute(
        "UPDATE repositories SET last_scan_status = 'not_scanned' "
        "WHERE last_scan_status <> 'not_scanned'"
    )
    op.execute(
        "ALTER TABLE repositories ADD CONSTRAINT ck_repositories_last_scan_status "
        f"CHECK ({_in_list('last_scan_status', ['not_scanned'])}) NOT VALID"
    )

    op.drop_index(op.f("ix_finding_history_finding_id_created_at"), table_name="finding_history")
    op.drop_table("finding_history")
    op.drop_index(op.f("ix_findings_first_seen_scan_id"), table_name="findings")
    op.drop_index(op.f("ix_findings_organization_id_rule_id"), table_name="findings")
    op.drop_index(op.f("ix_findings_organization_id_repository_id_status"), table_name="findings")
    op.drop_index(op.f("ix_findings_organization_id_status_severity"), table_name="findings")
    op.drop_table("findings")
    op.drop_index(op.f("ix_scan_file_errors_scan_id"), table_name="scan_file_errors")
    op.drop_table("scan_file_errors")
    op.drop_index(op.f("ix_scans_lease_expires_at"), table_name="scans")
    op.drop_index(op.f("ix_scans_organization_id_repository_id_created_at"), table_name="scans")
    op.drop_index(op.f("ix_scans_status_created_at"), table_name="scans")
    op.drop_index(op.f("uq_scans_repository_id_active"), table_name="scans")
    op.drop_table("scans")
