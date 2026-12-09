"""Hybrid LLM-led scanner (quick task 261209-0o7, ADR 0007).

Adds ``scans.ai_status`` / ``scans.ai_summary``, ``findings.evidence_key``,
``repositories.last_scan_ai_status`` and the ``ai_error`` scan file-error code.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AI_STATUSES = (
    "ran",
    "partial",
    "not_configured",
    "key_undecryptable",
    "auth_failed",
    "not_requested",
)
OLD_FILE_ERROR_CODES = ("engine_error", "file_time_budget", "invalid_path", "read_error")
NEW_FILE_ERROR_CODES = (*OLD_FILE_ERROR_CODES, "ai_error")


def _in_list(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.add_column("scans", sa.Column("ai_status", sa.Text(), nullable=True))
    op.add_column(
        "scans",
        sa.Column("ai_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_scans_ai_status"),
        "scans",
        f"ai_status IS NULL OR {_in_list('ai_status', AI_STATUSES)}",
    )

    op.add_column("findings", sa.Column("evidence_key", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_findings_evidence_key_hex64"),
        "findings",
        "evidence_key IS NULL OR evidence_key ~ '^[0-9a-f]{64}$'",
    )

    op.add_column("repositories", sa.Column("last_scan_ai_status", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_repositories_last_scan_ai_status"),
        "repositories",
        f"last_scan_ai_status IS NULL OR {_in_list('last_scan_ai_status', AI_STATUSES)}",
    )

    op.drop_constraint(op.f("ck_scan_file_errors_code"), "scan_file_errors", type_="check")
    op.create_check_constraint(
        op.f("ck_scan_file_errors_code"),
        "scan_file_errors",
        _in_list("code", NEW_FILE_ERROR_CODES),
    )


def downgrade() -> None:
    op.execute("DELETE FROM scan_file_errors WHERE code = 'ai_error'")
    op.drop_constraint(op.f("ck_scan_file_errors_code"), "scan_file_errors", type_="check")
    op.create_check_constraint(
        op.f("ck_scan_file_errors_code"),
        "scan_file_errors",
        _in_list("code", OLD_FILE_ERROR_CODES),
    )

    op.drop_constraint(op.f("ck_repositories_last_scan_ai_status"), "repositories", type_="check")
    op.drop_column("repositories", "last_scan_ai_status")

    op.drop_constraint(op.f("ck_findings_evidence_key_hex64"), "findings", type_="check")
    op.drop_column("findings", "evidence_key")

    op.drop_constraint(op.f("ck_scans_ai_status"), "scans", type_="check")
    op.drop_column("scans", "ai_summary")
    op.drop_column("scans", "ai_status")
