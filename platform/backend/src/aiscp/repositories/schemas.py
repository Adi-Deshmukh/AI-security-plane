"""Request and response schemas for repository management."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aiscp.providers.base import InvalidCloneUrlError
from aiscp.providers.github.validation import (
    extract_owner_repo_from_clone_url,
    parse_github_repo_full_name,
    validate_github_clone_url,
)

ProviderName = Literal["github"]
ConnectionStatusName = Literal[
    "connected", "access_denied", "not_found", "token_missing", "token_invalid", "error"
]
ScanStatusName = Literal["not_scanned", "pending", "running", "completed", "failed", "cancelled"]
CiStatusName = Literal["not_installed", "installed", "failed"]
TokenTypeName = Literal["classic", "fine_grained", "oauth", "unknown"]
TokenStatusName = Literal["valid", "invalid", "not_configured", "undecryptable", "unreachable"]


class GitHubTokenValidationOut(BaseModel):
    configured: bool
    decryptable: bool
    valid: bool
    status: TokenStatusName
    login: str | None = None
    token_type: TokenTypeName | None = None
    expires_at: datetime | None = None
    scopes: list[str] = Field(default_factory=list)
    detail: str | None = None


class GitHubRepositoryCandidateOut(BaseModel):
    provider: ProviderName = "github"
    provider_repo_id: int
    owner: str
    name: str
    full_name: str
    clone_url: str
    html_url: str | None = None
    default_branch: str
    is_private: bool
    can_read: bool
    can_write: bool | None = Field(
        description=(
            "Whether the token can write to the repository. null = unknown (fine-grained PATs "
            "do not expose per-repository token permissions); verified when a write is attempted."
        )
    )
    already_added: bool


class GitHubRepositoryListOut(BaseModel):
    items: list[GitHubRepositoryCandidateOut]
    total: int


class RepositoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: ProviderName = "github"
    provider_repo_id: int | None = Field(default=None, gt=0)
    full_name: str | None = Field(default=None, min_length=3, max_length=200)
    clone_url: str | None = Field(default=None, min_length=1, max_length=512)

    @field_validator("full_name")
    @classmethod
    def _check_full_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        try:
            owner, repo = parse_github_repo_full_name(stripped)
        except InvalidCloneUrlError as exc:
            raise ValueError(str(exc)) from None
        return f"{owner}/{repo}"

    @field_validator("clone_url")
    @classmethod
    def _check_clone_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        try:
            return validate_github_clone_url(stripped)
        except InvalidCloneUrlError as exc:
            raise ValueError(str(exc)) from None

    @model_validator(mode="after")
    def _require_identifier(self) -> RepositoryCreate:
        if self.provider_repo_id is None and self.full_name is None and self.clone_url is None:
            raise ValueError("Provide a GitHub repository ID, owner/name, or HTTPS clone URL.")
        if self.full_name is not None and self.clone_url is not None:
            owner_from_url, repo_from_url = extract_owner_repo_from_clone_url(self.clone_url)
            if f"{owner_from_url}/{repo_from_url}".lower() != self.full_name.lower():
                raise ValueError("full_name and clone_url must refer to the same repository.")
        return self


class RepositoryCommitOut(BaseModel):
    sha: str
    message: str
    author: str | None = None
    committed_at: datetime | None = None


class RepositoryOut(BaseModel):
    id: uuid.UUID
    provider: ProviderName
    provider_repo_id: int
    owner: str
    name: str
    full_name: str
    clone_url: str
    html_url: str | None = None
    default_branch: str
    is_private: bool
    connection_status: ConnectionStatusName
    can_read: bool
    can_write: bool | None = Field(
        description=(
            "Whether the token can write to the repository. null = unknown (fine-grained PATs "
            "do not expose per-repository token permissions); verified when a write is attempted."
        )
    )
    last_commit: RepositoryCommitOut | None = None
    last_scan_status: ScanStatusName
    last_scanned_at: datetime | None = None
    last_scanned_sha: str | None = None
    # ai_status of the latest completed scan (quick task 261209-0o7); null otherwise.
    last_scan_ai_status: str | None = None
    last_synced_at: datetime | None = None
    # GitHub Actions push trigger (quick 261210-1uq). The token hash is never exposed.
    ci_status: CiStatusName = "not_installed"
    ci_error: str | None = Field(default=None, description="Fixed error code of the last install.")
    ci_installed_at: datetime | None = None
    ci_token_last4: str | None = None
    created_at: datetime
    updated_at: datetime


class RepositoryListOut(BaseModel):
    items: list[RepositoryOut]
    total: int
