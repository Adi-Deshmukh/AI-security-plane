"""Repository persistence model.

Every repository belongs to an organization (``organization_id``), is keyed per provider by
its immutable upstream numeric identifier (``provider_repo_id``), and stores validated clone
metadata, default branch, latest commit snapshot and scan status.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from aiscp.ai.types import AiStatus
from aiscp.core.base import Base, TimestampMixin, sql_in_list, uuid_pk


class RepositoryProvider(StrEnum):
    GITHUB = "github"


class ConnectionStatus(StrEnum):
    CONNECTED = "connected"
    ACCESS_DENIED = "access_denied"
    NOT_FOUND = "not_found"
    TOKEN_MISSING = "token_missing"  # noqa: S105
    TOKEN_INVALID = "token_invalid"  # noqa: S105  (GitHub rejected the token: invalid/expired)
    ERROR = "error"


class ScanStatus(StrEnum):
    NOT_SCANNED = "not_scanned"
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Repository(TimestampMixin, Base):
    __tablename__ = "repositories"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "provider",
            "provider_repo_id",
            name="uq_repositories_org_provider_repo_id",
        ),
        Index("ix_repositories_organization_id_full_name", "organization_id", "full_name"),
        CheckConstraint(
            sql_in_list("provider", [p.value for p in RepositoryProvider]), name="provider"
        ),
        CheckConstraint(
            sql_in_list("connection_status", [s.value for s in ConnectionStatus]),
            name="connection_status",
        ),
        CheckConstraint(
            sql_in_list("last_scan_status", [s.value for s in ScanStatus]),
            name="last_scan_status",
        ),
        CheckConstraint("provider_repo_id > 0", name="provider_repo_id_positive"),
        CheckConstraint(
            "last_scan_ai_status IS NULL OR "
            + sql_in_list("last_scan_ai_status", [s.value for s in AiStatus]),
            name="last_scan_ai_status",
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_repo_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    clone_url: Mapped[str] = mapped_column(Text, nullable=False)
    html_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_branch: Mapped[str] = mapped_column(Text, nullable=False)
    is_private: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    connection_status: Mapped[str] = mapped_column(Text, nullable=False)
    can_read: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # NULL = unknown: the token's write capability cannot be read from GitHub (WR-01).
    can_write: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_commit_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_commit_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_commit_author: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_commit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_scan_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'not_scanned'")
    )
    last_scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_scanned_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ai_status of the latest completed scan (quick task 261209-0o7); NULL otherwise.
    last_scan_ai_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
