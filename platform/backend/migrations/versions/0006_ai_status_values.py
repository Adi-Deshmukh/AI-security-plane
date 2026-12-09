"""Honest AI statuses for the hybrid scanner (quick task 261209-0o7, review WR-03).

Widens the ``scans.ai_status`` and ``repositories.last_scan_ai_status`` CHECK constraints with
``none_analyzed`` (AI configured, files to analyze, none analyzed) and ``config_invalid`` (the
stored provider configuration cannot build a client). A separate revision, rather than an edit to
0005, so databases already at 0005 receive the wider constraint.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_AI_STATUSES = (
    "ran",
    "partial",
    "not_configured",
    "key_undecryptable",
    "auth_failed",
    "not_requested",
)
NEW_AI_STATUSES = (*OLD_AI_STATUSES, "none_analyzed", "config_invalid")


def _in_list(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _replace_checks(values: Sequence[str]) -> None:
    op.drop_constraint(op.f("ck_scans_ai_status"), "scans", type_="check")
    op.create_check_constraint(
        op.f("ck_scans_ai_status"),
        "scans",
        f"ai_status IS NULL OR {_in_list('ai_status', values)}",
    )
    op.drop_constraint(op.f("ck_repositories_last_scan_ai_status"), "repositories", type_="check")
    op.create_check_constraint(
        op.f("ck_repositories_last_scan_ai_status"),
        "repositories",
        f"last_scan_ai_status IS NULL OR {_in_list('last_scan_ai_status', values)}",
    )


def upgrade() -> None:
    _replace_checks(NEW_AI_STATUSES)


def downgrade() -> None:
    # Data loss, documented: the two new statuses have no pre-0006 equivalent. Rows are mapped to
    # 'partial' (scan rows also keep their ai_summary JSON, which still says what happened).
    for table, column in (("scans", "ai_status"), ("repositories", "last_scan_ai_status")):
        op.execute(
            f"UPDATE {table} SET {column} = 'partial' "  # noqa: S608 - constant identifiers
            f"WHERE {column} IN ('none_analyzed', 'config_invalid')"
        )
    _replace_checks(OLD_AI_STATUSES)
