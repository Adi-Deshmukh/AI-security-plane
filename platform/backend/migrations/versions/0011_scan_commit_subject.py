"""Display-safe commit subject on scans (quick 261210-3ng).

The worker stores the sanitized subject line of the scanned commit, so the UI can label
incremental (push) scans and their findings with the commit that triggered them.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "scans"
CHECK = "commit_subject_length"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("commit_subject", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f(f"ck_{TABLE}_{CHECK}"),
        TABLE,
        "commit_subject IS NULL OR char_length(commit_subject) <= 200",
    )


def downgrade() -> None:
    op.drop_constraint(op.f(f"ck_{TABLE}_{CHECK}"), TABLE, type_="check")
    op.drop_column(TABLE, "commit_subject")
