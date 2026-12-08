"""Provider-agnostic source-control interfaces, DTOs and errors."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from pydantic import SecretStr

TokenKind = Literal["classic", "fine_grained", "oauth", "unknown"]
TokenValidationStatus = Literal["valid", "invalid", "unreachable"]
ProviderKind = Literal["github"]


class ProviderError(Exception):
    """Base error for outbound source-control provider failures."""


class ProviderAuthError(ProviderError):
    """The configured provider credential was rejected (HTTP 401)."""


class ProviderTokenFormatError(ProviderAuthError):
    """The stored token contains characters that cannot be sent in an HTTP header (WR-09).

    Raised before any request is built. The message is fixed and never contains token text.
    """

    def __init__(self) -> None:
        super().__init__(
            "The configured GitHub token contains invalid characters. Re-enter it in Settings."
        )


class ProviderPermissionError(ProviderError):
    """The credential lacks permission for the resource (HTTP 403, not a rate limit)."""


class ProviderRateLimitedError(ProviderError):
    """The provider throttled the request (primary/secondary rate limit, HTTP 403/429).

    This is temporary: it must never be recorded as lost access or an invalid token (WR-02).
    ``retry_after`` is the number of seconds to wait, when the provider says so.
    """

    def __init__(
        self,
        message: str = "GitHub API rate limit exceeded. Try again later.",
        *,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ProviderNotFoundError(ProviderError):
    """The requested upstream repository or resource was not found or is inaccessible (HTTP 404)."""


class ProviderUnavailableError(ProviderError):
    """The provider API could not be reached or returned an unexpected upstream error."""


class InvalidCloneUrlError(ValueError):
    """A clone URL failed strict provider validation."""


@dataclass(frozen=True, slots=True)
class GitHubTokenValidation:
    valid: bool
    status: TokenValidationStatus
    login: str | None = None
    token_type: TokenKind | None = None
    expires_at: datetime | None = None
    scopes: tuple[str, ...] = ()
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class RemoteCommit:
    sha: str
    message: str
    author: str | None
    committed_at: datetime | None


@dataclass(frozen=True, slots=True)
class RemoteRepository:
    provider: ProviderKind
    provider_repo_id: int
    owner: str
    name: str
    full_name: str
    clone_url: str
    html_url: str | None
    default_branch: str
    is_private: bool
    can_read: bool
    # None = the token's write capability is unknown (fine-grained PAT / GitHub App token);
    # it is verified only when a write is actually attempted (Phase 5).
    can_write: bool | None


class SourceControlProvider(Protocol):
    """Abstraction over a source-control provider (GitHub PAT now, GitHub App/GitLab later)."""

    def validate_token(self, token: SecretStr) -> GitHubTokenValidation: ...

    def list_repositories(
        self, token: SecretStr, *, query: str | None = None, max_pages: int = 5
    ) -> list[RemoteRepository]: ...

    def get_repository_by_id(self, token: SecretStr, provider_repo_id: int) -> RemoteRepository: ...

    def get_repository_by_name(
        self, token: SecretStr, owner: str, name: str
    ) -> RemoteRepository: ...

    def get_latest_commit(
        self, token: SecretStr, owner: str, name: str, branch: str
    ) -> RemoteCommit | None: ...
