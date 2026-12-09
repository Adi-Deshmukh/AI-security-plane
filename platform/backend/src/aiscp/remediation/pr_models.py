"""Remediation pull-request persistence (quick 261209-u41).

One row per accepted remediation that was published to GitHub. ``head_sha`` is the PR head the
platform itself produced (its commit, or GitHub's update-branch merge commit); a merge is only
issued when GitHub still reports that exact head, so commits pushed by anyone else are never
merged unseen.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from aiscp.core.base import Base, TimestampMixin, sql_in_list, uuid_pk


class PullRequestState(StrEnum):
    OPEN = "open"
    MERGED = "merged"
    CLOSED = "closed"


class RemediationPullRequest(TimestampMixin, Base):
    __tablename__ = "remediation_pull_requests"
    __table_args__ = (
        Index(
            "uq_remediation_pull_requests_remediation_id",
            "remediation_id",
            unique=True,
        ),
        Index(
            "ix_remediation_pull_requests_organization_id_repository_id",
            "organization_id",
            "repository_id",
        ),
        CheckConstraint(sql_in_list("status", [s.value for s in PullRequestState]), name="status"),
        CheckConstraint("pr_number >= 1", name="pr_number_positive"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint("base_sha ~ '^[0-9a-f]{40}$'", name="base_sha_hex40"),
        CheckConstraint("head_sha ~ '^[0-9a-f]{40}$'", name="head_sha_hex40"),
        CheckConstraint(
            "(status = 'merged') = (merged_at IS NOT NULL AND merge_commit_sha IS NOT NULL)",
            name="merged_requires_commit",
        ),
    )

    id: Mapped[uuid_pk]
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), nullable=False
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    remediation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("remediations.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    branch_name: Mapped[str] = mapped_column(Text, nullable=False)
    base_branch: Mapped[str] = mapped_column(Text, nullable=False)
    base_sha: Mapped[str] = mapped_column(Text, nullable=False)
    head_sha: Mapped[str] = mapped_column(Text, nullable=False)
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    pr_url: Mapped[str] = mapped_column(Text, nullable=False)
    merge_commit_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    branch_deleted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    merged_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
