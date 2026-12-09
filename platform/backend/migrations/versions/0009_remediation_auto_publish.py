"""Persisted auto-publish retry state on remediations (quick 261210-0z1).

The worker opens a fix's pull request automatically and retries a failed publish with
backoff. The retry count, the next try time and the last error code survive worker restarts.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "remediations",
        sa.Column(
            "auto_publish_attempts", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
    )
    op.add_column(
        "remediations",
        sa.Column("auto_publish_next_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("remediations", sa.Column("auto_publish_error", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_remediations_auto_publish_attempts_nonnegative"),
        "remediations",
        "auto_publish_attempts >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_remediations_auto_publish_attempts_nonnegative"), "remediations", type_="check"
    )
    op.drop_column("remediations", "auto_publish_error")
    op.drop_column("remediations", "auto_publish_next_at")
    op.drop_column("remediations", "auto_publish_attempts")
