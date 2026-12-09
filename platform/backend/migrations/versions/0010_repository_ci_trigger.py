"""GitHub Actions push trigger state on repositories (quick 261210-1uq).

Adds the CI install status, a fixed error code, the install time and the SHA-256 hash (plus the
last four characters) of the per-repository trigger token. The raw token is never stored.
Extends ``audit_events.action`` with ``repository.ci_installed``.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Literal copies. Never import app enums.
PR_AUDIT_ACTIONS = (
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
    "remediation.pr_opened",
    "remediation.pr_rebuilt",
    "remediation.pr_merged",
    "remediation.pr_closed",
)
CI_AUDIT_ACTIONS = (*PR_AUDIT_ACTIONS, "repository.ci_installed")
CI_STATUSES = ("not_installed", "installed", "failed")
TABLE = "repositories"


def _in_list(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column(
            "ci_status", sa.Text(), nullable=False, server_default=sa.text("'not_installed'")
        ),
    )
    op.add_column(TABLE, sa.Column("ci_error", sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column("ci_installed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(TABLE, sa.Column("ci_token_hash", sa.LargeBinary(), nullable=True))
    op.add_column(TABLE, sa.Column("ci_token_last4", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_repositories_ci_status"), TABLE, _in_list("ci_status", CI_STATUSES)
    )
    op.create_check_constraint(
        op.f("ck_repositories_ci_token_hash_length"),
        TABLE,
        "ci_token_hash IS NULL OR octet_length(ci_token_hash) = 32",
    )
    op.create_index(op.f("uq_repositories_ci_token_hash"), TABLE, ["ci_token_hash"], unique=True)

    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    op.create_check_constraint(
        op.f("ck_audit_events_action"), "audit_events", _in_list("action", CI_AUDIT_ACTIONS)
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_audit_events_action"), "audit_events", type_="check")
    # NOT VALID: audit rows are append-only and may already hold the newer action.
    op.execute(
        "ALTER TABLE audit_events ADD CONSTRAINT ck_audit_events_action "
        f"CHECK ({_in_list('action', PR_AUDIT_ACTIONS)}) NOT VALID"
    )
    op.drop_index(op.f("uq_repositories_ci_token_hash"), table_name=TABLE)
    op.drop_constraint(op.f("ck_repositories_ci_token_hash_length"), TABLE, type_="check")
    op.drop_constraint(op.f("ck_repositories_ci_status"), TABLE, type_="check")
    op.drop_column(TABLE, "ci_token_last4")
    op.drop_column(TABLE, "ci_token_hash")
    op.drop_column(TABLE, "ci_installed_at")
    op.drop_column(TABLE, "ci_error")
    op.drop_column(TABLE, "ci_status")
