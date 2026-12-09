"""Remediation pull requests (quick 261209-u41).

Creates ``remediation_pull_requests`` and extends ``audit_events.action`` with the
``remediation.pr_*`` actions. Constraint SQL mirrors ``aiscp.remediation.pr_models`` exactly.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Literal copies. Never import app enums.
PHASE4_AUDIT_ACTIONS = (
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
    "remediation.requested",
    "remediation.proposed",
    "remediation.rejected",
    "remediation.failed",
    "remediation.accepted",
    "remediation.dismissed",
)
PR_AUDIT_ACTIONS = (
    *PHASE4_AUDIT_ACTIONS,
    "remediation.pr_opened",
    "remediation.pr_rebuilt",
    "remediation.pr_merged",
    "remediation.pr_closed",
)
PR_STATES = ("open", "merged", "closed")
TABLE = "remediation_pull_requests"


def _in_list(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _tz(name: str, *, nullable: bool = False, now: bool = False) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.text("now()") if now else None,
    )


def _fk(column: str, target: str, *, ondelete: str | None = None) -> sa.ForeignKeyConstraint:
    table = target.split(".")[0]
    return sa.ForeignKeyConstraint(
        [column], [target], name=op.f(f"fk_{TABLE}_{column}_{table}"), ondelete=ondelete
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("repository_id", sa.Uuid(), nullable=False),
        sa.Column("remediation_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("branch_name", sa.Text(), nullable=False),
        sa.Column("base_branch", sa.Text(), nullable=False),
        sa.Column("base_sha", sa.Text(), nullable=False),
        sa.Column("head_sha", sa.Text(), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("pr_url", sa.Text(), nullable=False),
        sa.Column("merge_commit_sha", sa.Text(), nullable=True),
        _tz("merged_at", nullable=True),
        sa.Column("branch_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("merged_by", sa.Uuid(), nullable=True),
        _tz("created_at", now=True),
        _tz("updated_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        _fk("organization_id", "organizations.id"),
        _fk("repository_id", "repositories.id", ondelete="CASCADE"),
        _fk("remediation_id", "remediations.id", ondelete="CASCADE"),
        _fk("created_by", "users.id", ondelete="SET NULL"),
        _fk("merged_by", "users.id", ondelete="SET NULL"),
        sa.CheckConstraint(_in_list("status", PR_STATES), name=op.f(f"ck_{TABLE}_status")),
        sa.CheckConstraint("pr_number >= 1", name=op.f(f"ck_{TABLE}_pr_number_positive")),
        sa.CheckConstraint("revision >= 1", name=op.f(f"ck_{TABLE}_revision_positive")),
        sa.CheckConstraint("base_sha ~ '^[0-9a-f]{40}$'", name=op.f(f"ck_{TABLE}_base_sha_hex40")),
        sa.CheckConstraint("head_sha ~ '^[0-9a-f]{40}$'", name=op.f(f"ck_{TABLE}_head_sha_hex40")),
        sa.CheckConstraint(
            "(status = 'merged') = (merged_at IS NOT NULL AND merge_commit_sha IS NOT NULL)",
            name=op.f(f"ck_{TABLE}_merged_requires_commit"),
        ),
    )
    op.create_index(
        op.f("uq_remediation_pull_requests_remediation_id"),
        TABLE,
        ["remediation_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_remediation_pull_requests_organization_id_repository_id"),
        TABLE,
        ["organization_id", "repository_id"],
    )

    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_events_action"), "audit_events", _in_list("action", PR_AUDIT_ACTIONS)
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    # Append-only audit rows written after this revision cannot be deleted: restore NOT VALID.
    op.execute(
        "ALTER TABLE audit_events ADD CONSTRAINT ck_audit_events_action "
        f"CHECK ({_in_list('action', PHASE4_AUDIT_ACTIONS)}) NOT VALID"
    )
    op.drop_index(
        op.f("ix_remediation_pull_requests_organization_id_repository_id"), table_name=TABLE
    )
    op.drop_index(op.f("uq_remediation_pull_requests_remediation_id"), table_name=TABLE)
    op.drop_table(TABLE)
