"""Response schema for remediation pull requests (quick 261209-u41)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from aiscp.remediation.pr_models import RemediationPullRequest


class PullRequestOut(BaseModel):
    id: uuid.UUID
    remediation_id: uuid.UUID
    status: Literal["open", "merged", "closed"]
    revision: int
    pr_number: int
    pr_url: str
    branch_name: str
    base_branch: str
    base_sha: str
    head_sha: str
    merge_commit_sha: str | None
    merged_at: datetime | None
    branch_deleted: bool
    created_at: datetime
    updated_at: datetime
    notice: str | None = None

    @classmethod
    def from_model(cls, row: RemediationPullRequest, notice: str | None = None) -> PullRequestOut:
        return cls(
            id=row.id,
            remediation_id=row.remediation_id,
            status=row.status,  # type: ignore[arg-type]  # CHECK constraint limits the values
            revision=row.revision,
            pr_number=row.pr_number,
            pr_url=row.pr_url,
            branch_name=row.branch_name,
            base_branch=row.base_branch,
            base_sha=row.base_sha,
            head_sha=row.head_sha,
            merge_commit_sha=row.merge_commit_sha,
            merged_at=row.merged_at,
            branch_deleted=row.branch_deleted,
            created_at=row.created_at,
            updated_at=row.updated_at,
            notice=notice,
        )
