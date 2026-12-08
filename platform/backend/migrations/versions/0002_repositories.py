"""Phase 2 repository management schema.

Creates ``repositories`` table and extends ``audit_events`` action check constraint with
GitHub token validation and repository lifecycle audit actions.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PHASE1_AUDIT_ACTIONS = (
    "auth.login.succeeded",
    "auth.login.failed",
    "auth.lockout",
    "auth.logout",
    "credential.set",
    "credential.replaced",
    "credential.removed",
    "ai_config.updated",
    "scanning_preferences.updated",
)

PHASE2_AUDIT_ACTIONS = (
    *PHASE1_AUDIT_ACTIONS,
    "github.token.validated",
    "repository.added",
    "repository.synced",
    "repository.removed",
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


def upgrade() -> None:
    op.create_table(
        "repositories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_repo_id", sa.BigInteger(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("clone_url", sa.Text(), nullable=False),
        sa.Column("html_url", sa.Text(), nullable=True),
        sa.Column("default_branch", sa.Text(), nullable=False),
        sa.Column("is_private", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("connection_status", sa.Text(), nullable=False),
        sa.Column("can_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("can_write", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_commit_sha", sa.Text(), nullable=True),
        sa.Column("last_commit_message", sa.Text(), nullable=True),
        sa.Column("last_commit_author", sa.Text(), nullable=True),
        _tz("last_commit_at", nullable=True),
        sa.Column(
            "last_scan_status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'not_scanned'"),
        ),
        _tz("last_scanned_at", nullable=True),
        sa.Column("last_scanned_sha", sa.Text(), nullable=True),
        _tz("last_synced_at", nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _tz("created_at", now=True),
        _tz("updated_at", now=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_repositories")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_repositories_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_repositories_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "provider",
            "provider_repo_id",
            name=op.f("uq_repositories_org_provider_repo_id"),
        ),
        sa.CheckConstraint(
            _in_list("provider", ["github"]),
            name=op.f("ck_repositories_provider"),
        ),
        sa.CheckConstraint(
            _in_list(
                "connection_status",
                ["connected", "access_denied", "not_found", "token_missing", "error"],
            ),
            name=op.f("ck_repositories_connection_status"),
        ),
        sa.CheckConstraint(
            _in_list("last_scan_status", ["not_scanned"]),
            name=op.f("ck_repositories_last_scan_status"),
        ),
        sa.CheckConstraint(
            "provider_repo_id > 0",
            name=op.f("ck_repositories_provider_repo_id_positive"),
        ),
    )
    op.create_index(
        op.f("ix_repositories_organization_id_full_name"),
        "repositories",
        ["organization_id", "full_name"],
    )

    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_events_action"),
        "audit_events",
        _in_list("action", PHASE2_AUDIT_ACTIONS),
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_events_action"),
        "audit_events",
        _in_list("action", PHASE1_AUDIT_ACTIONS),
    )
    op.drop_index(op.f("ix_repositories_organization_id_full_name"), table_name="repositories")
    op.drop_table("repositories")
