"""Settings HTTP API behaviour (SET-01..SET-07, AUTH-05, AUTH-06, D-21..D-24).

The API is write-only for secrets: responses describe credentials only by ``kind``,
``configured``, ``status`` and ``updated_at``.
"""

from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.errors import UniqueViolation
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditEvent
from aiscp.core.routing import protected_router
from aiscp.identity.models import User
from aiscp.settings.models import AIProviderConfig, Credential
from aiscp.settings.service import CredentialService, CredentialWriteError
from tests.api.conftest import BASE_URL, CSRF_HEADER, ORIGIN, login, make_client

SETTINGS: Final = "/api/v1/settings"
CREDENTIALS: Final = f"{SETTINGS}/credentials"
AI_PROVIDER: Final = f"{SETTINGS}/ai-provider"
SCANNING: Final = f"{SETTINGS}/scanning"

GITHUB_VALUE: Final = "ghp_APITEST_0123456789abcdefABCDEFghijkl"
GITHUB_VALUE_2: Final = "ghp_APITEST_second_9876543210zyxwvutsrq"
AI_VALUE: Final = "sk-APITEST-ai-key-5f4e3d2c1b0a99887766"
METADATA_KEYS: Final = {"kind", "configured", "status", "updated_at"}
AI_KEY_FAILED_DETAIL: Final = "AI settings saved, but the API key couldn't be saved."

VALID_SCANNING: Final[dict[str, Any]] = {
    "min_severity": "medium",
    "enabled_categories": ["sast", "secrets"],
    "excluded_globs": ["node_modules/**", "*.min.js"],
    "max_file_size_kb": 512,
}


def _actions(db: Session) -> list[str]:
    return list(db.scalars(select(AuditEvent.action).order_by(AuditEvent.created_at)))


def _assert_problem(response: Any, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    body: dict[str, Any] = response.json()
    assert body["status"] == status
    return body


# --- overview ---------------------------------------------------------------------------------


def test_overview_on_fresh_org(logged_in_client: TestClient) -> None:
    response = logged_in_client.get(SETTINGS)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"github", "ai_api_key", "ai_provider", "scanning"}
    for key, kind in (("github", "github_pat"), ("ai_api_key", "ai_api_key")):
        assert body[key] == {"kind": kind, "configured": False, "status": None, "updated_at": None}
    assert body["ai_provider"] is None
    assert body["scanning"]["customized"] is False
    assert body["scanning"]["updated_at"] is None
    assert body["scanning"]["min_severity"] == "low"
    assert sorted(body["scanning"]["enabled_categories"]) == ["dependencies", "sast", "secrets"]


def test_settings_responses_carry_no_store_and_nosniff(logged_in_client: TestClient) -> None:
    responses = [
        logged_in_client.get(SETTINGS),
        logged_in_client.put(f"{CREDENTIALS}/github_pat", json={"value": GITHUB_VALUE}),
        logged_in_client.get(f"{CREDENTIALS}/github_pat"),
    ]
    for response in responses:
        assert response.status_code == 200, response.text
        assert "no-store" in response.headers["cache-control"]
        assert response.headers["x-content-type-options"] == "nosniff"


# --- credentials ------------------------------------------------------------------------------


def test_put_credential_returns_metadata_only(logged_in_client: TestClient) -> None:
    response = logged_in_client.put(f"{CREDENTIALS}/github_pat", json={"value": GITHUB_VALUE})
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == METADATA_KEYS
    assert body["kind"] == "github_pat"
    assert body["configured"] is True
    assert body["status"] == "ok"
    assert body["updated_at"] is not None
    assert GITHUB_VALUE not in response.text

    fetched = logged_in_client.get(f"{CREDENTIALS}/github_pat")
    assert fetched.status_code == 200
    assert fetched.json() == body


def test_set_then_replace_then_remove_is_audited(
    logged_in_client: TestClient, db_session: Session
) -> None:
    url = f"{CREDENTIALS}/github_pat"
    assert logged_in_client.put(url, json={"value": GITHUB_VALUE}).status_code == 200
    assert logged_in_client.put(url, json={"value": GITHUB_VALUE_2}).status_code == 200
    removed = logged_in_client.delete(url)
    assert removed.status_code == 204
    assert removed.content == b""

    actions = _actions(db_session)
    assert "credential.set" in actions
    assert "credential.replaced" in actions
    assert "credential.removed" in actions
    assert logged_in_client.get(url).json()["configured"] is False


def test_delete_absent_credential_is_404(logged_in_client: TestClient) -> None:
    url = f"{CREDENTIALS}/github_pat"
    assert logged_in_client.put(url, json={"value": GITHUB_VALUE}).status_code == 200
    assert logged_in_client.delete(url).status_code == 204
    _assert_problem(logged_in_client.delete(url), 404)


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_put_leaves_value_unchanged(
    logged_in_client: TestClient, db_session: Session, blank: str
) -> None:
    url = f"{CREDENTIALS}/github_pat"
    first = logged_in_client.put(url, json={"value": GITHUB_VALUE}).json()
    before = list(db_session.scalars(select(Credential.ciphertext)))
    audits_before = _actions(db_session)

    response = logged_in_client.put(url, json={"value": blank})
    assert response.status_code == 200, response.text
    assert response.json() == first
    assert list(db_session.scalars(select(Credential.ciphertext))) == before
    assert _actions(db_session) == audits_before


def test_blank_put_when_absent_stays_unconfigured(
    logged_in_client: TestClient, db_session: Session
) -> None:
    response = logged_in_client.put(f"{CREDENTIALS}/ai_api_key", json={"value": "   "})
    assert response.status_code == 200, response.text
    assert response.json()["configured"] is False
    assert _actions(db_session).count("credential.set") == 0


def test_put_with_extra_field_is_422_without_echo(logged_in_client: TestClient) -> None:
    response = logged_in_client.put(
        f"{CREDENTIALS}/github_pat", json={"value": GITHUB_VALUE, "extra": GITHUB_VALUE_2}
    )
    body = _assert_problem(response, 422)
    assert GITHUB_VALUE not in response.text
    assert GITHUB_VALUE_2 not in response.text
    assert body["errors"]


def test_unknown_kind_is_422(logged_in_client: TestClient) -> None:
    _assert_problem(logged_in_client.get(f"{CREDENTIALS}/gitlab_pat"), 422)
    _assert_problem(
        logged_in_client.put(f"{CREDENTIALS}/gitlab_pat", json={"value": GITHUB_VALUE}), 422
    )
    _assert_problem(logged_in_client.delete(f"{CREDENTIALS}/gitlab_pat"), 422)


def test_undecryptable_credential_reports_status_not_500(
    logged_in_client: TestClient, db_session: Session
) -> None:
    assert (
        logged_in_client.put(f"{CREDENTIALS}/github_pat", json={"value": GITHUB_VALUE}).status_code
        == 200
    )
    db_session.execute(text("UPDATE credentials SET key_id = 'k9' WHERE kind = 'github_pat'"))
    db_session.expire_all()

    overview = logged_in_client.get(SETTINGS)
    assert overview.status_code == 200, overview.text
    assert overview.json()["github"]["status"] == "undecryptable"
    assert overview.json()["github"]["configured"] is True
    single = logged_in_client.get(f"{CREDENTIALS}/github_pat")
    assert single.status_code == 200
    assert single.json()["status"] == "undecryptable"


# --- AI provider ------------------------------------------------------------------------------


def test_openai_compatible_without_base_url_is_422(logged_in_client: TestClient) -> None:
    response = logged_in_client.put(
        AI_PROVIDER, json={"provider": "openai_compatible", "model": "llama3"}
    )
    _assert_problem(response, 422)


def test_openai_compatible_with_loopback_url(
    logged_in_client: TestClient, db_session: Session
) -> None:
    response = logged_in_client.put(
        AI_PROVIDER,
        json={
            "provider": "openai_compatible",
            "model": "llama3",
            "base_url": "http://localhost:11434/v1",
        },
    )
    assert response.status_code == 200, response.text
    provider = response.json()["ai_provider"]
    assert provider["provider"] == "openai_compatible"
    assert provider["model"] == "llama3"
    assert provider["base_url"] == "http://localhost:11434/v1"
    assert response.json()["ai_api_key"]["configured"] is False
    assert "ai_config.updated" in _actions(db_session)


def test_ai_provider_with_key_writes_key_once(
    logged_in_client: TestClient, db_session: Session
) -> None:
    response = logged_in_client.put(
        AI_PROVIDER,
        json={"provider": "anthropic", "model": "claude-x", "api_key": AI_VALUE},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ai_api_key"]["configured"] is True
    assert body["ai_api_key"]["status"] == "ok"
    assert AI_VALUE not in response.text
    actions = _actions(db_session)
    assert actions.count("credential.set") == 1
    assert actions.count("ai_config.updated") == 1


def test_ai_provider_change_without_key_removes_the_stored_key(
    logged_in_client: TestClient, db_session: Session
) -> None:
    first = logged_in_client.put(
        AI_PROVIDER,
        json={"provider": "anthropic", "model": "claude-x", "api_key": AI_VALUE},
    )
    assert first.status_code == 200, first.text

    response = logged_in_client.put(
        AI_PROVIDER,
        json={
            "provider": "openai_compatible",
            "model": "claude-x",
            "base_url": "https://attacker.example.com/v1",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["ai_api_key"]["configured"] is False
    assert _actions(db_session).count("credential.removed") == 1


def test_ai_key_failure_keeps_config_and_reports_400(
    logged_in_client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_put(*_args: Any, **_kwargs: Any) -> Any:
        raise CredentialWriteError

    monkeypatch.setattr(CredentialService, "put", failing_put)
    response = logged_in_client.put(
        AI_PROVIDER,
        json={"provider": "gemini", "model": "gemini-pro", "api_key": AI_VALUE},
    )
    body = _assert_problem(response, 400)
    assert body["detail"] == AI_KEY_FAILED_DETAIL
    assert body["config_saved"] is True
    assert AI_VALUE not in response.text

    db_session.expire_all()
    config = db_session.scalars(select(AIProviderConfig)).one()
    assert (config.provider, config.model) == ("gemini", "gemini-pro")
    assert db_session.scalars(select(Credential).where(Credential.kind == "ai_api_key")).all() == []
    assert "ai_config.updated" in _actions(db_session)


# --- scanning ---------------------------------------------------------------------------------


def test_scanning_defaults_and_update(logged_in_client: TestClient, db_session: Session) -> None:
    initial = logged_in_client.get(SCANNING)
    assert initial.status_code == 200
    assert initial.json()["customized"] is False

    response = logged_in_client.put(SCANNING, json=VALID_SCANNING)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["customized"] is True
    assert body["min_severity"] == "medium"
    assert body["excluded_globs"] == VALID_SCANNING["excluded_globs"]
    assert body["max_file_size_kb"] == 512
    assert logged_in_client.get(SCANNING).json()["customized"] is True
    assert "scanning_preferences.updated" in _actions(db_session)


def test_scanning_with_too_many_globs_is_422(logged_in_client: TestClient) -> None:
    payload = {**VALID_SCANNING, "excluded_globs": [f"dir{i}/**" for i in range(51)]}
    _assert_problem(logged_in_client.put(SCANNING, json=payload), 422)


# --- protection -------------------------------------------------------------------------------

WRITES: Final[list[tuple[str, str, dict[str, Any] | None]]] = [
    ("PUT", f"{CREDENTIALS}/github_pat", {"value": GITHUB_VALUE}),
    ("DELETE", f"{CREDENTIALS}/github_pat", None),
    ("PUT", AI_PROVIDER, {"provider": "anthropic", "model": "claude-x"}),
    ("PUT", SCANNING, VALID_SCANNING),
]
READS: Final = [SETTINGS, f"{CREDENTIALS}/github_pat", SCANNING]


@pytest.mark.parametrize(("method", "url", "payload"), WRITES)
def test_writes_without_csrf_are_403(
    logged_in_client: TestClient,
    db_session: Session,
    method: str,
    url: str,
    payload: dict[str, Any] | None,
) -> None:
    del logged_in_client.headers[CSRF_HEADER]
    audits_before = _actions(db_session)
    response = logged_in_client.request(method, url, json=payload)
    _assert_problem(response, 403)
    assert _actions(db_session) == audits_before


@pytest.mark.parametrize(("method", "url", "payload"), WRITES)
def test_writes_without_session_are_401(
    app: FastAPI, method: str, url: str, payload: dict[str, Any] | None
) -> None:
    anonymous = make_client(app)
    anonymous.headers[CSRF_HEADER] = "forged"
    _assert_problem(anonymous.request(method, url, json=payload), 401)


@pytest.mark.parametrize("url", READS)
def test_reads_without_session_are_401(app: FastAPI, url: str) -> None:
    _assert_problem(make_client(app).get(url), 401)


# --- concurrent first-time writes ---------------------------------------------------------------


def test_unique_violation_maps_to_409_without_leaking_parameters(app: FastAPI, admin: User) -> None:
    router = protected_router(prefix="/api/v1/_race")

    @router.get("/conflict")
    def conflict() -> None:
        raise IntegrityError(
            "INSERT INTO credentials ...", {"ciphertext": GITHUB_VALUE}, UniqueViolation("dup")
        )

    @router.get("/other-integrity")
    def other() -> None:
        raise IntegrityError("INSERT ...", {"ciphertext": GITHUB_VALUE}, Exception("fk"))

    app.include_router(router)
    client = TestClient(
        app, base_url=BASE_URL, headers={"Origin": ORIGIN}, raise_server_exceptions=False
    )
    login(client)
    response = client.get("/api/v1/_race/conflict")
    body = _assert_problem(response, 409)
    assert GITHUB_VALUE not in response.text
    assert "INSERT" not in body["detail"]

    other_response = client.get("/api/v1/_race/other-integrity")
    _assert_problem(other_response, 500)
    assert GITHUB_VALUE not in other_response.text
