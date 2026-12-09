"""API tests for /api/v1/repositories endpoints (discovery, import, search, sync, removal)."""

import io
import json
import sys
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import update
from sqlalchemy.orm import Session

from aiscp.core.scope import DEFAULT_ORGANIZATION_ID, Scope
from aiscp.identity.models import User
from aiscp.main import create_app
from aiscp.providers.github.client import GitHubClient
from aiscp.repositories.dependencies import get_github_provider
from aiscp.settings.models import Credential
from aiscp.settings.service import CredentialService
from tests.api.conftest import SettingsFactory, login, make_client, override_db

REPOS = "/api/v1/repositories"
VALIDATE = f"{REPOS}/github/validate"
AVAILABLE = f"{REPOS}/github/available"
CREDENTIALS = "/api/v1/settings/credentials/github_pat"


class MockGitHubState:
    def __init__(self) -> None:
        self.expected_token = "github_pat_valid_token_0123456789abcdef"
        self.user_status = 200
        self.user_login = "octocat"
        self.repos_status = 200
        self.unreachable = False
        # When set, every GitHub call answers 403 with these headers (rate limit).
        self.rate_limit_headers: dict[str, str] | None = None
        self.repos: list[dict[str, Any]] = [
            {
                "id": 4242,
                "name": "sec-api",
                "full_name": "octocat/sec-api",
                "owner": {"login": "octocat"},
                "clone_url": "https://github.com/octocat/sec-api.git",
                "html_url": "https://github.com/octocat/sec-api",
                "default_branch": "main",
                "private": True,
                "permissions": {"pull": True, "push": True},
            },
            {
                "id": 4243,
                "name": "sec-web",
                "full_name": "octocat/sec-web",
                "owner": {"login": "octocat"},
                "clone_url": "https://github.com/octocat/sec-web.git",
                "html_url": "https://github.com/octocat/sec-web",
                "default_branch": "develop",
                "private": False,
                "permissions": {"pull": True, "push": False},
            },
        ]
        self.commits: dict[str, list[dict[str, Any]]] = {
            "octocat/sec-api": [
                {
                    "sha": "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
                    "commit": {
                        "message": "feat: add repository management",
                        "author": {
                            "name": "Octo Cat",
                            "date": "2026-12-08T11:15:00Z",
                        },
                    },
                    "author": {"login": "octocat"},
                }
            ]
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.unreachable:
            raise httpx.ConnectError("network down", request=request)

        if self.rate_limit_headers is not None:
            return httpx.Response(
                403,
                json={"message": "API rate limit exceeded"},
                headers=self.rate_limit_headers,
            )
        auth = request.headers.get("Authorization", "")
        if auth != f"Bearer {self.expected_token}":
            return httpx.Response(401, json={"message": "Bad credentials"})

        path = request.url.path
        if path == "/user":
            if self.user_status != 200:
                return httpx.Response(self.user_status, json={"message": "User error"})
            return httpx.Response(
                200,
                json={"login": self.user_login},
                headers={"github-authentication-token-expiration": "2027-06-01 00:00:00 UTC"},
            )
        if path == "/user/repos":
            if self.repos_status != 200:
                return httpx.Response(self.repos_status, json={"message": "Repo error"})
            return httpx.Response(200, json=self.repos)
        if path.startswith("/repositories/"):
            repo_id = int(path.rsplit("/", 1)[-1])
            for repo in self.repos:
                if repo["id"] == repo_id:
                    return httpx.Response(200, json=repo)
            return httpx.Response(404, json={"message": "Not Found"})
        if path.startswith("/repos/") and path.endswith("/commits"):
            parts = path.split("/")
            full = f"{parts[2]}/{parts[3]}"
            if full in self.commits:
                return httpx.Response(200, json=self.commits[full])
            return httpx.Response(409, json={"message": "Git Repository is empty."})
        if path.startswith("/repos/"):
            parts = path.split("/")
            full = f"{parts[2]}/{parts[3]}".lower()
            for repo in self.repos:
                if repo["full_name"].lower() == full:
                    return httpx.Response(200, json=repo)
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github_mock(app: FastAPI) -> MockGitHubState:
    state = MockGitHubState()
    app.dependency_overrides[get_github_provider] = lambda: GitHubClient(
        transport=httpx.MockTransport(state.handler)
    )
    return state


def _save_pat(client: TestClient, token: str) -> None:
    resp = client.put(CREDENTIALS, json={"value": token})
    assert resp.status_code == 200, resp.text


def test_token_validation_lifecycle_never_returns_401(
    logged_in_client: TestClient, db_session: Session, github_mock: MockGitHubState
) -> None:
    # 1. Not configured
    r1 = logged_in_client.post(VALIDATE)
    assert r1.status_code == 200
    assert r1.json()["status"] == "not_configured"
    assert r1.json()["valid"] is False

    # 2. Invalid token rejected by GitHub -> 200 with valid=false (never 401!)
    _save_pat(logged_in_client, "ghp_wrong_token_000000000000000000000000")
    r2 = logged_in_client.post(VALIDATE)
    assert r2.status_code == 200
    assert r2.json()["valid"] is False
    assert r2.json()["status"] == "invalid"

    # 3. Unreachable upstream
    _save_pat(logged_in_client, github_mock.expected_token)
    github_mock.unreachable = True
    r3 = logged_in_client.post(VALIDATE)
    assert r3.status_code == 200
    assert r3.json()["status"] == "unreachable"

    # 4. Valid token
    github_mock.unreachable = False
    r4 = logged_in_client.post(VALIDATE)
    assert r4.status_code == 200
    body = r4.json()
    assert body["valid"] is True
    assert body["status"] == "valid"
    assert body["login"] == "octocat"
    assert body["token_type"] == "fine_grained"
    assert body["expires_at"] is not None
    assert github_mock.expected_token not in json.dumps(body)

    # 5. Undecryptable token
    db_session.execute(update(Credential).values(key_id="k99"))
    db_session.flush()
    r5 = logged_in_client.post(VALIDATE)
    assert r5.status_code == 200
    assert r5.json()["status"] == "undecryptable"
    assert r5.json()["decryptable"] is False


def test_repository_discovery_search_import_detail_sync_and_removal(
    logged_in_client: TestClient, github_mock: MockGitHubState
) -> None:
    _save_pat(logged_in_client, github_mock.expected_token)

    # Discovery + search
    avail = logged_in_client.get(AVAILABLE, params={"q": "sec-api"})
    assert avail.status_code == 200
    assert avail.json()["total"] == 1
    assert avail.json()["items"][0]["full_name"] == "octocat/sec-api"
    assert avail.json()["items"][0]["already_added"] is False

    # Add repository by provider_repo_id
    created = logged_in_client.post(REPOS, json={"provider_repo_id": 4242})
    assert created.status_code == 201, created.text
    repo = created.json()
    repo_id = repo["id"]
    assert repo["provider_repo_id"] == 4242
    assert repo["owner"] == "octocat"
    assert repo["name"] == "sec-api"
    assert repo["full_name"] == "octocat/sec-api"
    assert repo["clone_url"] == "https://github.com/octocat/sec-api.git"
    assert repo["default_branch"] == "main"
    assert repo["provider"] == "github"
    assert repo["connection_status"] == "connected"
    assert repo["can_read"] is True
    # WR-01: fine-grained PAT -> GitHub does not expose the token's write capability.
    assert repo["can_write"] is None
    assert repo["last_commit"]["sha"] == "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
    assert repo["last_commit"]["message"] == "feat: add repository management"
    assert repo["last_scan_status"] == "not_scanned"
    # Quick task 261209-0o7: no completed scan yet, so no AI status (set by test_scans_api).
    assert repo["last_scan_ai_status"] is None
    assert repo["created_at"] is not None

    # Duplicate import -> 409
    dup = logged_in_client.post(REPOS, json={"full_name": "octocat/sec-api"})
    assert dup.status_code == 409

    # Add second repository by validated clone_url
    second = logged_in_client.post(REPOS, json={"clone_url": "https://github.com/octocat/sec-web"})
    assert second.status_code == 201
    assert second.json()["clone_url"] == "https://github.com/octocat/sec-web.git"
    assert second.json()["last_commit"] is None

    # List & search connected repositories
    listed = logged_in_client.get(REPOS, params={"q": "sec-web"})
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["full_name"] == "octocat/sec-web"

    # Detail page GET
    detail = logged_in_client.get(f"{REPOS}/{repo_id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == repo_id
    assert detail.headers["cache-control"] == "no-store"

    # Sync updates default_branch and commit
    github_mock.repos[0]["default_branch"] = "trunk"
    github_mock.commits["octocat/sec-api"] = [
        {
            "sha": "cafebabecafebabecafebabecafebabecafebabe",
            "commit": {
                "message": "fix: trunk commit",
                "author": {"name": "Octo", "date": "2026-12-08T12:00:00Z"},
            },
            "author": {"login": "octocat"},
        }
    ]
    synced = logged_in_client.post(f"{REPOS}/{repo_id}/sync")
    assert synced.status_code == 200
    assert synced.json()["default_branch"] == "trunk"
    assert synced.json()["last_commit"]["sha"] == "cafebabecafebabecafebabecafebabecafebabe"

    # Remove repository
    deleted = logged_in_client.delete(f"{REPOS}/{repo_id}")
    assert deleted.status_code == 204
    assert logged_in_client.get(f"{REPOS}/{repo_id}").status_code == 404
    assert logged_in_client.delete(f"{REPOS}/{repo_id}").status_code == 404


def test_security_rejects_arbitrary_clone_urls_and_bad_credentials_never_return_401(
    logged_in_client: TestClient, github_mock: MockGitHubState
) -> None:
    _save_pat(logged_in_client, "ghp_bad_token_000000000000000000000000000")

    # Bad PAT on discovery/import returns 400 (never 401 so browser session stays intact)
    avail = logged_in_client.get(AVAILABLE)
    assert avail.status_code == 400
    imp = logged_in_client.post(REPOS, json={"provider_repo_id": 4242})
    assert imp.status_code == 400

    # Arbitrary clone URLs rejected with 422 without echoing input
    _save_pat(logged_in_client, github_mock.expected_token)
    for bad_url in (
        "file:///etc/passwd",
        "http://github.com/octocat/sec-api.git",
        "https://evil.example/octocat/sec-api.git",
        "https://ghp_secret@github.com/octocat/sec-api.git",
        "ssh://git@github.com/octocat/sec-api.git",
    ):
        resp = logged_in_client.post(REPOS, json={"clone_url": bad_url})
        assert resp.status_code == 422
        assert bad_url not in resp.text

    # Inaccessible repository -> 404
    missing = logged_in_client.post(REPOS, json={"full_name": "octocat/does-not-exist"})
    assert missing.status_code == 404

    # Unknown UUID -> 404
    assert logged_in_client.get(f"{REPOS}/{uuid.uuid4()}").status_code == 404


def test_rate_limit_returns_429_with_retry_after_and_keeps_repository(
    logged_in_client: TestClient, github_mock: MockGitHubState
) -> None:
    """WR-02: GitHub throttling is a 429 problem (never 401/403) and changes nothing stored."""
    _save_pat(logged_in_client, github_mock.expected_token)
    created = logged_in_client.post(REPOS, json={"provider_repo_id": 4242})
    assert created.status_code == 201
    before = created.json()

    github_mock.rate_limit_headers = {"x-ratelimit-remaining": "0", "retry-after": "60"}
    for method, url in (
        ("POST", VALIDATE),
        ("GET", AVAILABLE),
        ("POST", f"{REPOS}/{before['id']}/sync"),
        ("POST", REPOS),
    ):
        kwargs: dict[str, Any] = {"json": {"provider_repo_id": 4243}} if url == REPOS else {}
        resp = logged_in_client.request(method, url, **kwargs)
        assert resp.status_code == 429, (url, resp.text)
        assert resp.headers["retry-after"] == "60"
        assert resp.headers["content-type"].startswith("application/problem+json")
        assert resp.json()["code"] == "github_rate_limited"
        assert "rate limit" in resp.json()["detail"].lower()

    github_mock.rate_limit_headers = None
    after = logged_in_client.get(f"{REPOS}/{before['id']}").json()
    assert after["connection_status"] == "connected"
    assert after["can_read"] is True
    assert after["last_commit"] == before["last_commit"]
    assert after["last_synced_at"] == before["last_synced_at"]


def test_saving_a_pat_with_invalid_characters_is_422_without_echo(
    logged_in_client: TestClient,
) -> None:
    """WR-09: a token that cannot be sent as an HTTP header is rejected when it is saved."""
    for bad in ("ghp_canary\u2019SAVE", "ghp_canary INNER", "ghp_canary\x07BEL"):
        resp = logged_in_client.put(CREDENTIALS, json={"value": bad})
        assert resp.status_code == 422, resp.text
        assert "canary" not in resp.text
        assert "printable ASCII" in resp.text


def test_stored_non_ascii_pat_never_500s_or_leaks_into_logs(
    make_settings: SettingsFactory,
    db_session: Session,
    admin: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WR-09 canary: a non-ASCII PAT saved before validation existed must not cause a 500.

    No endpoint may fail with an encoding error, and no log line, response or audit row may
    contain any part of the token (including the offending character or its position).
    """
    captured_logs = io.StringIO()
    monkeypatch.setattr(sys, "stderr", captured_logs)
    settings = make_settings(log_level="DEBUG")
    app = create_app(settings)
    override_db(app, db_session)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={})

    app.dependency_overrides[get_github_provider] = lambda: GitHubClient(
        transport=httpx.MockTransport(handler)
    )
    client = make_client(app)
    login(client)

    canary = "ghp_CANARYwr09\u2019tail"
    # Bypass the API validation, as a token stored before the fix would.
    CredentialService(db_session, settings).put(
        Scope(organization_id=DEFAULT_ORGANIZATION_ID, user_id=admin.id),
        "github_pat",
        SecretStr(canary),
    )
    db_session.flush()

    validate = client.post(VALIDATE)
    assert validate.status_code == 200
    assert validate.json()["valid"] is False
    assert validate.json()["status"] == "invalid"
    assert "invalid characters" in validate.json()["detail"]

    for method, url, body in (
        ("GET", AVAILABLE, None),
        ("POST", REPOS, {"provider_repo_id": 4242}),
    ):
        resp = client.request(method, url, json=body)
        assert resp.status_code == 400, (url, resp.text)
        assert resp.json()["code"] == "github_token_invalid"
        assert "invalid characters" in resp.json()["detail"]

    responses = [validate.text]
    assert calls == []
    logs = captured_logs.getvalue()
    for needle in ("CANARY", "wr09", "\u2019", "position", "UnicodeEncodeError"):
        assert needle not in logs, needle
        for text_ in responses:
            assert needle not in text_, needle
