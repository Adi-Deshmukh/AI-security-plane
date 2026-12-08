"""Unit tests for GitHub provider client and strict clone URL validation."""

from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr

from aiscp.providers.base import (
    InvalidCloneUrlError,
    ProviderAuthError,
    ProviderNotFoundError,
    ProviderPermissionError,
    ProviderRateLimitedError,
    ProviderTokenFormatError,
    ProviderUnavailableError,
)
from aiscp.providers.github.client import GitHubClient
from aiscp.providers.github.validation import (
    parse_github_repo_full_name,
    validate_github_clone_url,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://github.com/octocat/hello-world", "https://github.com/octocat/hello-world.git"),
        (
            "https://github.com/octocat/hello-world.git",
            "https://github.com/octocat/hello-world.git",
        ),
        (
            "  https://GITHUB.COM/my-org/my.repo_1/  ",
            "https://github.com/my-org/my.repo_1.git",
        ),
    ],
)
def test_validate_github_clone_url_accepts_canonical_github_urls(raw: str, expected: str) -> None:
    assert validate_github_clone_url(raw) == expected


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "http://github.com/octocat/hello-world.git",
        "git://github.com/octocat/hello-world.git",
        "ssh://git@github.com/octocat/hello-world.git",
        "file:///etc/passwd",
        "https://gitlab.com/octocat/hello-world.git",
        "https://github.com.evil.example/octocat/hello-world.git",
        "https://127.0.0.1/octocat/hello-world.git",
        "https://github.com:8443/octocat/hello-world.git",
        "https://ghp_secret@github.com/octocat/hello-world.git",
        "https://user:pass@github.com/octocat/hello-world.git",
        "https://github.com/octocat/hello-world.git?foo=bar",
        "https://github.com/octocat/hello-world.git#frag",
        "https://github.com/../secret/repo.git",
        "https://github.com/octocat/..",
        "https://github.com/octocat/repo/extra/path",
        "https://github.com/octocat",
        "https://github.com/octocat/repo\n.git",
    ],
)
def test_validate_github_clone_url_rejects_arbitrary_or_unsafe_urls(bad_url: str) -> None:
    with pytest.raises(InvalidCloneUrlError):
        validate_github_clone_url(bad_url)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("octocat/hello-world", ("octocat", "hello-world")),
        ("my-org/app.api_v2", ("my-org", "app.api_v2")),
    ],
)
def test_parse_github_repo_full_name_valid(raw: str, expected: tuple[str, str]) -> None:
    assert parse_github_repo_full_name(raw) == expected


@pytest.mark.parametrize(
    "bad_name",
    [
        "",
        "just-a-repo",
        "a/b/c",
        "../secret",
        "owner/..",
        "owner/repo.git",
        "owner/repo name",
    ],
)
def test_parse_github_repo_full_name_invalid(bad_name: str) -> None:
    with pytest.raises(InvalidCloneUrlError):
        parse_github_repo_full_name(bad_name)


def test_validate_token_fine_grained_with_expiration() -> None:
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers["Authorization"])
        assert request.url.path == "/user"
        return httpx.Response(
            200,
            json={"login": "alice"},
            headers={"github-authentication-token-expiration": "2027-01-15 12:30:00 UTC"},
        )

    client = GitHubClient(transport=httpx.MockTransport(handler))
    secret = SecretStr("github_pat_1234567890abcdef1234567890abcdef")
    result = client.validate_token(secret)
    assert seen_auth == ["Bearer github_pat_1234567890abcdef1234567890abcdef"]
    assert result.valid is True
    assert result.status == "valid"
    assert result.login == "alice"
    assert result.token_type == "fine_grained"
    assert result.expires_at == datetime(2027, 1, 15, 12, 30, 0, tzinfo=UTC)
    assert result.scopes == ()


def test_validate_token_classic_with_scopes() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"login": "bob"},
            headers={"X-OAuth-Scopes": "repo, read:org"},
        )

    client = GitHubClient(transport=httpx.MockTransport(handler))
    result = client.validate_token(SecretStr("ghp_1234567890abcdef1234567890abcdef"))
    assert result.valid is True
    assert result.token_type == "classic"
    assert result.scopes == ("repo", "read:org")
    assert result.expires_at is None


def test_validate_token_invalid_401_and_unreachable() -> None:
    def bad_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    invalid = GitHubClient(transport=httpx.MockTransport(bad_handler)).validate_token(
        SecretStr("ghp_invalid00000000000000000000000000")
    )
    assert invalid.valid is False
    assert invalid.status == "invalid"
    assert invalid.login is None

    def down_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    unreachable = GitHubClient(transport=httpx.MockTransport(down_handler)).validate_token(
        SecretStr("ghp_valid0000000000000000000000000000")
    )
    assert unreachable.valid is False
    assert unreachable.status == "unreachable"


def test_list_repositories_and_query_filter() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/user/repos"
        return httpx.Response(
            200,
            json=[
                {
                    "id": 101,
                    "name": "api-gateway",
                    "full_name": "acme/api-gateway",
                    "owner": {"login": "acme"},
                    "clone_url": "https://github.com/acme/api-gateway.git",
                    "html_url": "https://github.com/acme/api-gateway",
                    "default_branch": "main",
                    "private": True,
                    "permissions": {"pull": True, "push": True},
                },
                {
                    "id": 202,
                    "name": "docs-site",
                    "full_name": "acme/docs-site",
                    "owner": {"login": "acme"},
                    "clone_url": "https://github.com/acme/docs-site.git",
                    "html_url": "https://github.com/acme/docs-site",
                    "default_branch": "master",
                    "private": False,
                    "permissions": {"pull": True, "push": False},
                },
            ],
        )

    client = GitHubClient(transport=httpx.MockTransport(handler))
    all_repos = client.list_repositories(SecretStr("ghp_abc"))
    assert len(all_repos) == 2
    assert all_repos[0].can_read is True
    # WR-01: no X-OAuth-Scopes header -> the token's write capability is unknown, even though
    # the user's role on the repository allows push.
    assert all_repos[0].can_write is None
    # The user's role cannot push, so no token for this user can write.
    assert all_repos[1].can_write is False

    filtered = client.list_repositories(SecretStr("ghp_abc"), query="gateway")
    assert [r.full_name for r in filtered] == ["acme/api-gateway"]


def test_list_repositories_rejects_unsafe_upstream_clone_url() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {
                    "id": 101,
                    "name": "evil",
                    "full_name": "acme/evil",
                    "owner": {"login": "acme"},
                    "clone_url": "http://169.254.169.254/latest/meta-data",
                    "default_branch": "main",
                    "private": False,
                    "permissions": {"pull": True, "push": False},
                }
            ],
        )

    client = GitHubClient(transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderUnavailableError):
        client.list_repositories(SecretStr("ghp_abc"))


@pytest.mark.parametrize(
    ("status_code", "expected_exc"),
    [
        (401, ProviderAuthError),
        (403, ProviderPermissionError),
        (404, ProviderNotFoundError),
        (500, ProviderUnavailableError),
    ],
)
def test_get_repository_maps_upstream_errors(
    status_code: int, expected_exc: type[Exception]
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"message": "error"})

    client = GitHubClient(transport=httpx.MockTransport(handler))
    with pytest.raises(expected_exc):
        client.get_repository_by_id(SecretStr("ghp_abc"), 999)


def test_get_latest_commit_and_empty_repo() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "empty" in request.url.path:
            return httpx.Response(409, json={"message": "Git Repository is empty."})
        return httpx.Response(
            200,
            json=[
                {
                    "sha": "0123456789abcdef0123456789abcdef01234567",
                    "commit": {
                        "message": "fix: harden auth\n\nLong body ignored",
                        "author": {
                            "name": "Alice",
                            "date": "2026-12-08T10:00:00Z",
                        },
                    },
                    "author": {"login": "alice"},
                }
            ],
        )

    client = GitHubClient(transport=httpx.MockTransport(handler))
    commit = client.get_latest_commit(SecretStr("ghp_abc"), "acme", "app", "main")
    assert commit is not None
    assert commit.sha == "0123456789abcdef0123456789abcdef01234567"
    assert commit.message == "fix: harden auth"
    assert commit.author == "Alice"
    assert commit.committed_at == datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)

    assert client.get_latest_commit(SecretStr("ghp_abc"), "acme", "empty", "main") is None


def _repo_item(*, private: bool, push: bool) -> dict[str, object]:
    return {
        "id": 777,
        "name": "svc",
        "full_name": "acme/svc",
        "owner": {"login": "acme"},
        "clone_url": "https://github.com/acme/svc.git",
        "html_url": "https://github.com/acme/svc",
        "default_branch": "main",
        "private": private,
        "permissions": {"pull": True, "push": push, "admin": push},
    }


@pytest.mark.parametrize(
    ("token", "scopes_header", "private", "push", "expected"),
    [
        # Classic PAT: the X-OAuth-Scopes header tells us what the token itself may do.
        ("ghp_classic", "repo, read:org", True, True, True),
        ("ghp_classic", "repo", False, True, True),
        ("ghp_classic", "public_repo", False, True, True),
        ("ghp_classic", "public_repo", True, True, False),
        ("ghp_classic", "read:org", False, True, False),
        ("ghp_classic", "", False, True, False),
        ("ghp_classic", "repo", True, False, False),
        # Classic PAT whose response lacks the scopes header: capability unknown.
        ("ghp_classic", None, True, True, None),
        # Fine-grained PAT: role says admin/push, but GitHub does not expose the token's
        # per-repository permissions, so write capability is unknown (never True).
        ("github_pat_fine", "", True, True, None),
        ("github_pat_fine", None, True, True, None),
        ("github_pat_fine", None, True, False, False),
        # GitHub App user/server tokens: no scopes model, unknown.
        ("ghu_app", None, True, True, None),
    ],
)
def test_can_write_reflects_token_capability_not_user_role(
    token: str, scopes_header: str | None, private: bool, push: bool, expected: bool | None
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        headers = {} if scopes_header is None else {"X-OAuth-Scopes": scopes_header}
        return httpx.Response(200, json=_repo_item(private=private, push=push), headers=headers)

    client = GitHubClient(transport=httpx.MockTransport(handler))
    by_id = client.get_repository_by_id(SecretStr(token), 777)
    by_name = client.get_repository_by_name(SecretStr(token), "acme", "svc")

    def list_handler(_request: httpx.Request) -> httpx.Response:
        headers = {} if scopes_header is None else {"X-OAuth-Scopes": scopes_header}
        return httpx.Response(200, json=[_repo_item(private=private, push=push)], headers=headers)

    listed = GitHubClient(transport=httpx.MockTransport(list_handler)).list_repositories(
        SecretStr(token)
    )
    assert by_id.can_write is expected
    assert by_name.can_write is expected
    assert listed[0].can_write is expected
    # Visibility to the token means it can read the repository.
    assert by_id.can_read is True


# --- WR-02: rate limiting is not access denial --------------------------------------------


@pytest.mark.parametrize(
    ("status_code", "headers", "body", "retry_after"),
    [
        (403, {"x-ratelimit-remaining": "0", "retry-after": "42"}, {"message": "x"}, 42),
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "FUTURE"}, {}, "reset"),
        (403, {"x-ratelimit-remaining": "17", "retry-after": "60"}, {}, 60),
        (
            403,
            {},
            {"message": "You have exceeded a secondary rate limit. Please wait."},
            None,
        ),
        (429, {}, {"message": "Too many requests"}, None),
        (429, {"retry-after": "5"}, {}, 5),
    ],
)
def test_rate_limits_raise_provider_rate_limited_error(
    status_code: int, headers: dict[str, str], body: dict[str, str], retry_after: object
) -> None:
    reset_at = int(datetime.now(UTC).timestamp()) + 120
    resolved = {k: (str(reset_at) if v == "FUTURE" else v) for k, v in headers.items()}

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=body, headers=resolved)

    client = GitHubClient(transport=httpx.MockTransport(handler))
    calls: list[Callable[[], object]] = [
        lambda: client.get_repository_by_id(SecretStr("ghp_abc"), 1),
        lambda: client.get_repository_by_name(SecretStr("ghp_abc"), "acme", "app"),
        lambda: client.list_repositories(SecretStr("ghp_abc")),
        lambda: client.get_latest_commit(SecretStr("ghp_abc"), "acme", "app", "main"),
        lambda: client.validate_token(SecretStr("ghp_abc")),
    ]
    for call in calls:
        with pytest.raises(ProviderRateLimitedError) as info:
            call()
        assert not isinstance(info.value, ProviderPermissionError)
        assert "rate limit" in str(info.value).lower()
        if retry_after == "reset":
            assert info.value.retry_after is not None
            assert 100 <= info.value.retry_after <= 121
        else:
            assert info.value.retry_after == retry_after


def test_plain_403_is_still_permission_denied() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"message": "Resource not accessible by personal access token"},
            headers={"x-ratelimit-remaining": "4999"},
        )

    client = GitHubClient(transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderPermissionError):
        client.get_repository_by_id(SecretStr("ghp_abc"), 1)
    # WR-03: a denied commit lookup is an error, not "no commits".
    with pytest.raises(ProviderPermissionError):
        client.get_latest_commit(SecretStr("ghp_abc"), "acme", "app", "main")
    denied = client.validate_token(SecretStr("ghp_abc"))
    assert denied.status == "invalid"


# --- WR-09: a token that cannot be sent as a header -----------------------------------------


@pytest.mark.parametrize(
    "bad_token",
    [
        "ghp_canary\u2019QUOTE",  # smart quote from a paste
        "ghp_canary\u00e9ACCENT",
        "ghp_canary SPACE",
        "ghp_canary\x00NUL",
        "ghp_canary\nNEWLINE",
    ],
)
def test_token_with_invalid_characters_is_rejected_before_any_request(bad_token: str) -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={})

    client = GitHubClient(transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderTokenFormatError) as info:
        client.get_repository_by_id(SecretStr(bad_token), 1)
    assert isinstance(info.value, ProviderAuthError)
    message = str(info.value)
    assert "canary" not in message
    assert "position" not in message
    assert info.value.__cause__ is None
    assert info.value.__context__ is None

    result = client.validate_token(SecretStr(bad_token))
    assert result.valid is False
    assert result.status == "invalid"
    assert result.detail is not None
    assert "canary" not in result.detail
    assert calls == []
