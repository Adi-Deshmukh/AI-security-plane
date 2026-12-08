"""Auth routes over HTTP (D-15, D-16, D-17, AUTH-02..AUTH-08, T-01-33, T-01-36)."""

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aiscp.audit.models import AuditEvent
from aiscp.cli import main as cli_main
from aiscp.core.config import Settings
from aiscp.identity.models import User, UserSession
from aiscp.main import create_app
from tests.api.conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    BASE_URL,
    CSRF_HEADER,
    ORIGIN,
    SettingsFactory,
    login,
    make_client,
    override_db,
)

LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"
CSRF = "/api/v1/auth/csrf"


def _cookie_header(response_headers: list[str], name: str) -> str:
    matches = [header for header in response_headers if header.startswith(f"{name}=")]
    assert len(matches) == 1, response_headers
    return matches[0]


def _attributes(header: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for part in header.split(";")[1:]:
        key, _, value = part.strip().partition("=")
        attrs[key.lower()] = value
    return attrs


def _audit_count(db: Session, action: str) -> int:
    db.expire_all()
    return db.execute(
        select(func.count()).select_from(AuditEvent).where(AuditEvent.action == action)
    ).scalar_one()


def _session_count(db: Session, user: User) -> int:
    return db.execute(
        select(func.count()).select_from(UserSession).where(UserSession.user_id == user.id)
    ).scalar_one()


# --- login ------------------------------------------------------------------------------------


def test_login_success_sets_hardened_cookie(
    client: TestClient, admin: User, api_settings: Settings
) -> None:
    response = client.post(LOGIN, json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"email", "csrf_token"}
    assert body["email"] == ADMIN_EMAIL
    assert len(body["csrf_token"]) >= 40

    header = _cookie_header(response.headers.get_list("set-cookie"), "aiscp_session")
    attrs = _attributes(header)
    assert "httponly" in attrs
    assert attrs["samesite"].lower() == "lax"
    assert attrs["path"] == "/"
    assert attrs["max-age"] == str(api_settings.session_absolute_days * 86400)
    assert "secure" not in attrs
    assert "domain" not in attrs
    assert ADMIN_PASSWORD not in response.text


def test_login_cookie_is_secure_when_configured(
    make_settings: SettingsFactory, db_session: Session, admin: User
) -> None:
    app = create_app(make_settings(cookie_secure=True))
    override_db(app, db_session)
    response = make_client(app).post(LOGIN, json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert response.status_code == 200
    header = _cookie_header(response.headers.get_list("set-cookie"), "aiscp_session")
    assert "secure" in _attributes(header)


def test_login_email_is_case_insensitive(client: TestClient, admin: User) -> None:
    response = client.post(LOGIN, json={"email": ADMIN_EMAIL.upper(), "password": ADMIN_PASSWORD})
    assert response.status_code == 200
    assert response.json()["email"] == ADMIN_EMAIL


def test_me_and_csrf_with_session(logged_in_client: TestClient, app: FastAPI) -> None:
    csrf_token = logged_in_client.headers[CSRF_HEADER]
    me = logged_in_client.get(ME)
    assert me.status_code == 200
    assert me.json() == {"email": ADMIN_EMAIL, "csrf_token": csrf_token}
    csrf = logged_in_client.get(CSRF)
    assert csrf.status_code == 200
    assert csrf.json() == {"csrf_token": csrf_token}

    # Simulated page refresh: a fresh client with only the cookie jar.
    refreshed = TestClient(app, base_url=BASE_URL, cookies=logged_in_client.cookies)
    again = refreshed.get(ME)
    assert again.status_code == 200
    assert again.json()["email"] == ADMIN_EMAIL


def test_me_and_csrf_without_session_are_401(client: TestClient) -> None:
    assert client.get(ME).status_code == 401
    assert client.get(CSRF).status_code == 401


def test_wrong_password_and_unknown_email_look_identical(client: TestClient, admin: User) -> None:
    wrong = client.post(LOGIN, json={"email": ADMIN_EMAIL, "password": "not-the-password-123"})
    unknown = client.post(
        LOGIN, json={"email": "nobody@example.com", "password": "not-the-password-123"}
    )
    assert wrong.status_code == unknown.status_code == 401
    wrong_body, unknown_body = wrong.json(), unknown.json()
    assert wrong_body.pop("request_id") != unknown_body.pop("request_id")
    assert wrong_body == unknown_body
    assert wrong_body["detail"] == "Invalid email or password."
    assert "set-cookie" not in wrong.headers
    assert "not-the-password" not in wrong.text


def test_failed_login_is_committed_before_the_401(
    client: TestClient, admin: User, db_session: Session
) -> None:
    response = client.post(LOGIN, json={"email": ADMIN_EMAIL, "password": "not-the-password-123"})
    assert response.status_code == 401
    db_session.expire_all()
    user = db_session.get(User, admin.id)
    assert user is not None
    assert user.failed_login_count == 1
    assert _audit_count(db_session, "auth.login.failed") == 1


def test_unknown_account_failure_is_audited(client: TestClient, db_session: Session) -> None:
    response = client.post(LOGIN, json={"email": "nobody@example.com", "password": "whatever-123"})
    assert response.status_code == 401
    assert _audit_count(db_session, "auth.login.failed") == 1


def test_lockout_returns_429_with_retry_after(
    client: TestClient, admin: User, db_session: Session, api_settings: Settings
) -> None:
    for _ in range(api_settings.lockout_threshold):
        response = client.post(LOGIN, json={"email": ADMIN_EMAIL, "password": "bad-password-123"})
        assert response.status_code == 401
    locked = client.post(LOGIN, json={"email": ADMIN_EMAIL, "password": "bad-password-123"})
    assert locked.status_code == 429
    retry_after = int(locked.headers["retry-after"])
    assert 0 < retry_after <= api_settings.lockout_duration_minutes * 60
    assert locked.json()["type"] == "urn:aiscp:problem:too-many-requests"

    correct_while_locked = client.post(
        LOGIN, json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    assert correct_while_locked.status_code == 429
    assert "set-cookie" not in correct_while_locked.headers
    assert _audit_count(db_session, "auth.lockout") == 1
    # 5 bad passwords + 2 attempts while locked.
    assert _audit_count(db_session, "auth.login.failed") == api_settings.lockout_threshold + 2


@pytest.mark.parametrize(
    "payload",
    [
        {"email": ADMIN_EMAIL},
        {"password": "x"},
        {"email": "not-an-email", "password": "x"},
        {"email": ADMIN_EMAIL, "password": "p" * 1025},
    ],
)
def test_malformed_login_is_422_without_echo(client: TestClient, payload: dict[str, str]) -> None:
    response = client.post(LOGIN, json=payload)
    assert response.status_code == 422
    assert "p" * 1025 not in response.text
    assert "not-an-email" not in response.text


# --- logout -----------------------------------------------------------------------------------


def test_logout_revokes_session_and_clears_cookie(
    logged_in_client: TestClient, admin: User, db_session: Session, api_settings: Settings
) -> None:
    raw_token = logged_in_client.cookies[api_settings.session_cookie_name]
    response = logged_in_client.post(LOGOUT)
    assert response.status_code == 204
    header = _cookie_header(response.headers.get_list("set-cookie"), "aiscp_session")
    attrs = _attributes(header)
    assert attrs["max-age"] == "0"
    assert "httponly" in attrs
    assert attrs["samesite"].lower() == "lax"
    assert attrs["path"] == "/"
    db_session.expire_all()
    assert _session_count(db_session, admin) == 0
    assert _audit_count(db_session, "auth.logout") == 1

    # Replaying the old cookie no longer works.
    replay = TestClient(logged_in_client.app, base_url=BASE_URL, headers={"Origin": ORIGIN})
    replay.cookies.set(api_settings.session_cookie_name, raw_token)
    assert replay.get(ME).status_code == 401


def test_logout_requires_csrf_token(logged_in_client: TestClient) -> None:
    del logged_in_client.headers[CSRF_HEADER]
    response = logged_in_client.post(LOGOUT)
    assert response.status_code == 403
    assert logged_in_client.get(ME).status_code == 200


def test_logout_without_session_is_401(client: TestClient) -> None:
    assert client.post(LOGOUT).status_code == 401


# --- dead session cookie (review FE-CR-01) ---------------------------------------------------


def _assert_clears_session_cookie(response_headers: list[str], *, secure: bool = False) -> None:
    attrs = _attributes(_cookie_header(response_headers, "aiscp_session"))
    assert attrs["max-age"] == "0"
    assert attrs["path"] == "/"
    assert "httponly" in attrs
    assert attrs["samesite"].lower() == "lax"
    assert ("secure" in attrs) is secure


def _dead_cookie_client(app: FastAPI, api_settings: Settings) -> TestClient:
    dead = make_client(app)
    dead.cookies.set(api_settings.session_cookie_name, "not-a-live-session-token")
    return dead


@pytest.mark.parametrize("path", [ME, CSRF, "/api/v1/settings"])
def test_dead_session_cookie_401_clears_the_cookie(
    app: FastAPI, api_settings: Settings, path: str
) -> None:
    response = _dead_cookie_client(app, api_settings).get(path)
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    _assert_clears_session_cookie(response.headers.get_list("set-cookie"))


def test_revoked_session_cookie_401_clears_the_cookie(
    logged_in_client: TestClient, api_settings: Settings
) -> None:
    raw_token = logged_in_client.cookies[api_settings.session_cookie_name]
    assert logged_in_client.post(LOGOUT).status_code == 204
    replay = make_client(logged_in_client.app)  # type: ignore[arg-type]
    replay.cookies.set(api_settings.session_cookie_name, raw_token)

    response = replay.get(ME)

    assert response.status_code == 401
    _assert_clears_session_cookie(response.headers.get_list("set-cookie"))


def test_missing_session_cookie_401_also_clears(client: TestClient) -> None:
    response = client.get(ME)
    assert response.status_code == 401
    _assert_clears_session_cookie(response.headers.get_list("set-cookie"))


def test_logout_with_dead_session_is_401_and_clears_the_cookie(
    app: FastAPI, api_settings: Settings
) -> None:
    dead = _dead_cookie_client(app, api_settings)
    dead.headers[CSRF_HEADER] = "irrelevant"
    response = dead.post(LOGOUT)
    assert response.status_code == 401
    _assert_clears_session_cookie(response.headers.get_list("set-cookie"))


def test_dead_session_clearing_cookie_is_secure_when_configured(
    make_settings: SettingsFactory, db_session: Session, api_settings: Settings
) -> None:
    app = create_app(make_settings(cookie_secure=True))
    override_db(app, db_session)
    response = _dead_cookie_client(app, api_settings).get(ME)
    assert response.status_code == 401
    _assert_clears_session_cookie(response.headers.get_list("set-cookie"), secure=True)


def test_multiple_sessions_are_independent(
    app: FastAPI, admin: User, api_settings: Settings
) -> None:
    first, second = make_client(app), make_client(app)
    login(first)
    login(second)
    name = api_settings.session_cookie_name
    assert first.cookies[name] != second.cookies[name]
    assert first.headers[CSRF_HEADER] != second.headers[CSRF_HEADER]
    assert first.get(ME).status_code == 200
    assert second.get(ME).status_code == 200

    assert first.post(LOGOUT).status_code == 204
    assert second.get(ME).status_code == 200


# --- export-openapi ---------------------------------------------------------------------------


def test_export_openapi_writes_sorted_lf_json(valid_env: dict[str, str], tmp_path: Path) -> None:
    out = tmp_path / "nested" / "openapi.json"
    assert cli_main(["export-openapi", "--out", str(out)]) == 0
    raw = out.read_bytes()
    assert b"\r\n" not in raw
    assert raw.endswith(b"\n")
    document = json.loads(raw)
    assert "/api/v1/auth/login" in document["paths"]
    assert "/api/v1/health/ready" in document["paths"]
    assert raw.decode("utf-8") == json.dumps(document, indent=2, sort_keys=True) + "\n"
    for secret in (valid_env["AISCP_SESSION_SECRET"], "pw@127.0.0.1"):
        assert secret not in raw.decode("utf-8")


def test_export_openapi_fails_cleanly_without_config(
    clean_env: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "openapi.json"
    assert cli_main(["export-openapi", "--out", str(out)]) == 2
    assert not out.exists()
    assert "invalid configuration" in capsys.readouterr().err
