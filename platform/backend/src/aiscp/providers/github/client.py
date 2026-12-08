"""Synchronous GitHub REST API client (httpx).

Tokens are passed as ``SecretStr``, injected only into outbound request headers, and never
logged, persisted or returned. Error paths emit generic messages without upstream headers.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final

import httpx
import structlog
from pydantic import SecretStr

from aiscp.providers.base import (
    GitHubTokenValidation,
    InvalidCloneUrlError,
    ProviderAuthError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderUnavailableError,
    RemoteCommit,
    RemoteRepository,
    TokenKind,
)
from aiscp.providers.github.validation import (
    validate_github_clone_url,
    validate_github_html_url,
)

_log = structlog.get_logger(__name__)

GITHUB_API_BASE_URL: Final = "https://api.github.com"
GITHUB_API_VERSION: Final = "2022-11-28"
DEFAULT_TIMEOUT_SECONDS: Final = 10.0
DEFAULT_CONNECT_TIMEOUT_SECONDS: Final = 5.0
MAX_COMMIT_MESSAGE_LENGTH: Final = 500
_PER_PAGE: Final = 100


def _classify_token(token: SecretStr) -> TokenKind:
    """Classify the token format in memory without retaining or logging the secret."""
    raw = token.get_secret_value()
    try:
        if raw.startswith("github_pat_"):
            return "fine_grained"
        if raw.startswith("ghp_"):
            return "classic"
        if raw.startswith(("gho_", "ghu_", "ghs_", "ghr_")):
            return "oauth"
        return "unknown"
    finally:
        del raw


def _parse_expiration_header(raw: str | None) -> datetime | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.lower() == "none":
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S UTC"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parse_scopes_header(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _parse_iso_datetime(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _sanitize_commit_message(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    first_line = raw.splitlines()[0] if raw.splitlines() else raw
    cleaned = "".join(ch for ch in first_line if ch.isprintable()).strip()
    if len(cleaned) > MAX_COMMIT_MESSAGE_LENGTH:
        return cleaned[: MAX_COMMIT_MESSAGE_LENGTH - 1].rstrip() + "…"
    return cleaned


def _token_can_write(
    *,
    role_can_write: bool,
    is_private: bool,
    token_kind: TokenKind,
    scopes_header: str | None,
) -> bool | None:
    """Combine the user's repository role with what the token itself is allowed to do (WR-01).

    GitHub's ``permissions`` object describes the authenticated *user's* role, not the token.
    Only classic PATs (and OAuth tokens) report their capability, through ``X-OAuth-Scopes``.
    For fine-grained PATs and GitHub App tokens the per-repository token permissions are not
    exposed without attempting a write, so the capability is unknown (``None``), never ``True``.
    """
    if not role_can_write:
        return False
    if token_kind not in ("classic", "oauth") or scopes_header is None:
        return None
    scopes = set(_parse_scopes_header(scopes_header))
    if "repo" in scopes:
        return True
    return "public_repo" in scopes and not is_private


def _parse_repository(
    item: Mapping[str, Any],
    *,
    token_kind: TokenKind,
    scopes_header: str | None,
) -> RemoteRepository:
    repo_id = item.get("id")
    owner_obj = item.get("owner")
    owner = owner_obj.get("login") if isinstance(owner_obj, Mapping) else None
    name = item.get("name")
    full_name = item.get("full_name")
    raw_clone_url = item.get("clone_url")
    raw_html_url = item.get("html_url")
    default_branch = item.get("default_branch") or "main"

    if (
        not isinstance(repo_id, int)
        or repo_id <= 0
        or not isinstance(owner, str)
        or not owner
        or not isinstance(name, str)
        or not name
        or not isinstance(full_name, str)
        or not full_name
        or not isinstance(raw_clone_url, str)
    ):
        raise ProviderUnavailableError("GitHub returned an unexpected repository payload.")

    try:
        clone_url = validate_github_clone_url(raw_clone_url)
        html_url = validate_github_html_url(raw_html_url) if isinstance(raw_html_url, str) else None
    except InvalidCloneUrlError as exc:
        raise ProviderUnavailableError(
            "GitHub returned a repository URL that failed validation."
        ) from exc

    is_private = bool(item.get("private", False))
    permissions = item.get("permissions")
    if isinstance(permissions, Mapping):
        can_read = bool(permissions.get("pull", False))
        role_can_write = bool(
            permissions.get("push", False)
            or permissions.get("maintain", False)
            or permissions.get("admin", False)
        )
    else:
        # Public repositories without explicit permissions metadata are readable if visible.
        can_read = not is_private
        role_can_write = False
    can_write = _token_can_write(
        role_can_write=role_can_write,
        is_private=is_private,
        token_kind=token_kind,
        scopes_header=scopes_header,
    )

    return RemoteRepository(
        provider="github",
        provider_repo_id=repo_id,
        owner=owner,
        name=name,
        full_name=full_name,
        clone_url=clone_url,
        html_url=html_url,
        default_branch=str(default_branch),
        is_private=is_private,
        can_read=can_read,
        can_write=can_write,
    )


class GitHubClient:
    """Outbound GitHub REST API client implementing ``SourceControlProvider``."""

    def __init__(
        self,
        *,
        base_url: str = GITHUB_API_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = httpx.Timeout(timeout, connect=DEFAULT_CONNECT_TIMEOUT_SECONDS)
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self._base_url,
            timeout=self._timeout,
            transport=self._transport,
            follow_redirects=False,
        )

    @staticmethod
    def _headers(token: SecretStr) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token.get_secret_value()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "User-Agent": "AI-Security-Control-Plane/0.1",
        }

    def _request(
        self,
        client: httpx.Client,
        method: str,
        path: str,
        token: SecretStr,
        *,
        params: Mapping[str, str | int] | None = None,
    ) -> httpx.Response:
        try:
            response = client.request(method, path, headers=self._headers(token), params=params)
        except httpx.HTTPError as exc:
            _log.warning("github_api_network_error", path=path, error_type=type(exc).__name__)
            raise ProviderUnavailableError("Could not reach GitHub API.") from None

        _log.info("github_api_response", path=path, status_code=response.status_code)
        return response

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        if response.status_code == 401:
            raise ProviderAuthError(
                "GitHub rejected the configured token. Check that it is valid and not expired."
            )
        if response.status_code == 403:
            if response.headers.get("x-ratelimit-remaining") == "0":
                raise ProviderPermissionError("GitHub API rate limit exceeded. Try again later.")
            raise ProviderPermissionError("GitHub denied access with the configured token.")
        if response.status_code == 404:
            raise ProviderNotFoundError(
                "Repository not found on GitHub or not accessible with the configured token."
            )
        if response.status_code >= 500 or response.status_code >= 400:
            raise ProviderUnavailableError(
                f"GitHub API returned an unexpected status ({response.status_code})."
            )

    def validate_token(self, token: SecretStr) -> GitHubTokenValidation:
        token_kind = _classify_token(token)
        try:
            with self._client() as client:
                response = self._request(client, "GET", "/user", token)
        except ProviderUnavailableError as exc:
            return GitHubTokenValidation(valid=False, status="unreachable", detail=str(exc))

        if response.status_code == 401:
            return GitHubTokenValidation(
                valid=False,
                status="invalid",
                detail=(
                    "GitHub rejected the configured token. Check that it is valid and not expired."
                ),
            )
        if response.status_code == 403:
            detail = (
                "GitHub API rate limit exceeded. Try again later."
                if response.headers.get("x-ratelimit-remaining") == "0"
                else "GitHub denied access with the configured token."
            )
            return GitHubTokenValidation(valid=False, status="invalid", detail=detail)
        if response.status_code >= 400:
            return GitHubTokenValidation(
                valid=False,
                status="unreachable",
                detail=f"GitHub API returned an unexpected status ({response.status_code}).",
            )

        try:
            payload = response.json()
        except ValueError:
            return GitHubTokenValidation(
                valid=False,
                status="unreachable",
                detail="GitHub API returned an invalid JSON response.",
            )

        login = payload.get("login") if isinstance(payload, Mapping) else None
        if not isinstance(login, str) or not login:
            return GitHubTokenValidation(
                valid=False,
                status="unreachable",
                detail="GitHub API response did not include an account login.",
            )

        scopes = _parse_scopes_header(response.headers.get("x-oauth-scopes"))
        expires_at = _parse_expiration_header(
            response.headers.get("github-authentication-token-expiration")
        )
        return GitHubTokenValidation(
            valid=True,
            status="valid",
            login=login,
            token_type=token_kind,
            expires_at=expires_at,
            scopes=scopes,
            detail=None,
        )

    def list_repositories(
        self, token: SecretStr, *, query: str | None = None, max_pages: int = 5
    ) -> list[RemoteRepository]:
        repos: list[RemoteRepository] = []
        token_kind = _classify_token(token)
        with self._client() as client:
            for page in range(1, max_pages + 1):
                response = self._request(
                    client,
                    "GET",
                    "/user/repos",
                    token,
                    params={
                        "sort": "updated",
                        "direction": "desc",
                        "per_page": _PER_PAGE,
                        "page": page,
                        "affiliation": "owner,collaborator,organization_member",
                    },
                )
                self._raise_for_status(response)
                try:
                    payload = response.json()
                except ValueError:
                    raise ProviderUnavailableError(
                        "GitHub API returned an invalid JSON response."
                    ) from None
                if not isinstance(payload, list):
                    raise ProviderUnavailableError(
                        "GitHub API returned an unexpected repository list format."
                    )
                scopes_header = response.headers.get("x-oauth-scopes")
                for item in payload:
                    if isinstance(item, Mapping):
                        repos.append(
                            _parse_repository(
                                item, token_kind=token_kind, scopes_header=scopes_header
                            )
                        )
                if len(payload) < _PER_PAGE:
                    break

        if query is not None and query.strip():
            needle = query.strip().lower()
            repos = [
                repo
                for repo in repos
                if needle in repo.full_name.lower() or needle in repo.default_branch.lower()
            ]
        return repos

    def get_repository_by_id(self, token: SecretStr, provider_repo_id: int) -> RemoteRepository:
        with self._client() as client:
            response = self._request(client, "GET", f"/repositories/{provider_repo_id}", token)
            self._raise_for_status(response)
            try:
                payload = response.json()
            except ValueError:
                raise ProviderUnavailableError(
                    "GitHub API returned an invalid JSON response."
                ) from None
            if not isinstance(payload, Mapping):
                raise ProviderUnavailableError("GitHub returned an unexpected repository payload.")
            return _parse_repository(
                payload,
                token_kind=_classify_token(token),
                scopes_header=response.headers.get("x-oauth-scopes"),
            )

    def get_repository_by_name(self, token: SecretStr, owner: str, name: str) -> RemoteRepository:
        with self._client() as client:
            response = self._request(client, "GET", f"/repos/{owner}/{name}", token)
            self._raise_for_status(response)
            try:
                payload = response.json()
            except ValueError:
                raise ProviderUnavailableError(
                    "GitHub API returned an invalid JSON response."
                ) from None
            if not isinstance(payload, Mapping):
                raise ProviderUnavailableError("GitHub returned an unexpected repository payload.")
            return _parse_repository(
                payload,
                token_kind=_classify_token(token),
                scopes_header=response.headers.get("x-oauth-scopes"),
            )

    def get_latest_commit(
        self, token: SecretStr, owner: str, name: str, branch: str
    ) -> RemoteCommit | None:
        with self._client() as client:
            response = self._request(
                client,
                "GET",
                f"/repos/{owner}/{name}/commits",
                token,
                params={"sha": branch, "per_page": 1},
            )
            # 409 ("Git Repository is empty.") or 404 (empty/unborn branch) -> no commits yet.
            if response.status_code in {404, 409}:
                return None
            self._raise_for_status(response)
            try:
                payload = response.json()
            except ValueError:
                raise ProviderUnavailableError(
                    "GitHub API returned an invalid JSON response."
                ) from None
            if not isinstance(payload, list) or not payload:
                return None
            first = payload[0]
            if not isinstance(first, Mapping):
                return None
            sha = first.get("sha")
            if not isinstance(sha, str) or not sha:
                return None
            commit_obj = first.get("commit")
            commit_map = commit_obj if isinstance(commit_obj, Mapping) else {}
            author_obj = commit_map.get("author")
            author_map = author_obj if isinstance(author_obj, Mapping) else {}
            gh_author_obj = first.get("author")
            gh_author_map = gh_author_obj if isinstance(gh_author_obj, Mapping) else {}

            author_name = author_map.get("name")
            gh_login = gh_author_map.get("login")
            author = (
                str(author_name)
                if isinstance(author_name, str) and author_name
                else (str(gh_login) if isinstance(gh_login, str) and gh_login else None)
            )
            committed_at = _parse_iso_datetime(author_map.get("date"))
            message = _sanitize_commit_message(commit_map.get("message"))
            return RemoteCommit(sha=sha, message=message, author=author, committed_at=committed_at)
