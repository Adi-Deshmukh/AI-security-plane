"""Request/response schemas for the CI push trigger (quick 261210-1uq)."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from aiscp.repositories.schemas import RepositoryOut

Sha40 = Annotated[str, Field(min_length=40, max_length=40, pattern=r"^[0-9a-f]{40}$")]


class CiPushIn(BaseModel):
    """Body sent by the installed workflow. Bounded fields keep the request small."""

    model_config = ConfigDict(extra="forbid")

    before: Sha40
    after: Sha40
    ref: Annotated[str, Field(min_length=1, max_length=255, pattern=r"^refs/[\x21-\x7e]+$")]


class CiPushOut(BaseModel):
    status: Literal["queued", "coalesced", "ignored"]
    scan_id: uuid.UUID | None = None


class CiInstallOut(BaseModel):
    repository: RepositoryOut
    workflow: Literal["created", "updated", "unchanged"]
