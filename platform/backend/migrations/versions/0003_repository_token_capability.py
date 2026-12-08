"""Honest repository token capability and token-rejected status (Phase 2 review WR-01/WR-10).

- ``repositories.can_write`` becomes nullable (NULL = the token's write capability is unknown).
  Phase 2 stored the user's *role* there, so existing ``true`` values are reset to NULL; they are
  recomputed from the token on the next sync. ``false`` (the user's role cannot push) stays.
- ``connection_status`` accepts ``token_invalid`` (GitHub rejected the token: invalid/expired).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PHASE2_CONNECTION_STATUSES = ("connected", "access_denied", "not_found", "token_missing", "error")
CONNECTION_STATUSES = (
    "connected",
    "access_denied",
    "not_found",
    "token_missing",
    "token_invalid",
    "error",
)


def _in_list(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.alter_column(
        "repositories",
        "can_write",
        existing_type=sa.Boolean(),
        nullable=True,
        server_default=None,
        existing_server_default=sa.text("false"),
    )
    op.execute("UPDATE repositories SET can_write = NULL WHERE can_write IS TRUE")
    op.drop_constraint(op.f("ck_repositories_connection_status"), "repositories", type_="check")
    op.create_check_constraint(
        op.f("ck_repositories_connection_status"),
        "repositories",
        _in_list("connection_status", CONNECTION_STATUSES),
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_repositories_connection_status"), "repositories", type_="check")
    op.execute(
        "UPDATE repositories SET connection_status = 'error' "
        "WHERE connection_status = 'token_invalid'"
    )
    op.create_check_constraint(
        op.f("ck_repositories_connection_status"),
        "repositories",
        _in_list("connection_status", PHASE2_CONNECTION_STATUSES),
    )
    # Unknown capability is not write access: downgrade NULL to false, never to true.
    op.execute("UPDATE repositories SET can_write = false WHERE can_write IS NULL")
    op.alter_column(
        "repositories",
        "can_write",
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.text("false"),
    )
