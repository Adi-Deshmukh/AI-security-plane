"""Origin allow-list middleware and session/CSRF dependencies (D-15, D-16, T-01-30, T-01-31).

Real unsafe routes arrive with the auth router, so these behaviours are asserted against a
test-only ``protected_router`` route mounted on an app built by ``create_app``.
"""

import uuid
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, Response
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from aiscp.core.config import Settings
from aiscp.core.routing import protected_router
from aiscp.core.scope import Scope
from aiscp.identity.dependencies import get_scope
from aiscp.identity.models import User
from aiscp.identity.service import AuthService, IssuedSession
from tests.api.conftest import BASE_URL, CSRF_HEADER, ORIGIN

DUMMY_PATH = "/api/v1/_test/protected"
UNSAFE_METHODS = ["POST", "PUT", "DELETE"]


def mount_dummy_routes(app: FastAPI) -> None:
    router = protected_router(prefix="/api/v1/_test")

    @router.get("/protected")
    def read_scope(scope: Annotated[Scope, Depends(get_scope)]) -> dict[str, str]:
        return {"organization_id": str(scope.organization_id), "user_id": str(scope.user_id)}

    @router.post("/protected", status_code=204)
    def create_thing() -> Response:
        return Response(status_code=204)

    @router.put("/protected", status_code=204)
    def replace_thing() -> Response:
        return Response(status_code=204)

    @router.delete("/protected", status_code=204)
    def delete_thing() -> Response:
        return Response(status_code=204)

    app.include_router(router)


@pytest.fixture
def guarded_app(app: FastAPI) -> FastAPI:
    mount_dummy_routes(app)
    return app


@pytest.fixture
def bare_client(guarded_app: FastAPI) -> TestClient:
    """A client that sends no Origin header by default."""
    return TestClient(guarded_app, base_url=BASE_URL)


@pytest.fixture
def client(guarded_app: FastAPI) -> TestClient:
    return TestClient(guarded_app, base_url=BASE_URL, headers={"Origin": ORIGIN})


@pytest.fixture
def issued(db_session: Session, api_settings: Settings, admin: User) -> IssuedSession:
    issued = AuthService(db_session, api_settings).create_session(admin)
    db_session.flush()
    return issued


@pytest.fixture
def session_client(client: TestClient, api_settings: Settings, issued: IssuedSession) -> TestClient:
    client.cookies.set(api_settings.session_cookie_name, issued.raw_token)
    return client


# --- Origin allow-list ----------------------------------------------------------------------


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_unsafe_request_from_foreign_origin_is_rejected(client: TestClient, method: str) -> None:
    response = client.request(method, DUMMY_PATH, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    body = response.json()
    assert body["type"] == "urn:aiscp:problem:origin-rejected"
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["x-request-id"] == body["request_id"]


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_unsafe_request_without_origin_or_referer_is_rejected(
    bare_client: TestClient, method: str
) -> None:
    response = bare_client.request(method, DUMMY_PATH)
    assert response.status_code == 403
    assert response.json()["type"] == "urn:aiscp:problem:origin-rejected"


def test_patch_is_also_origin_checked(client: TestClient) -> None:
    response = client.patch(DUMMY_PATH, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403


@pytest.mark.parametrize(
    "origin",
    [
        "null",
        "http://localhost:3000.evil.example",
        "http://localhost:3001",
        "https://localhost:3000",
        "http://evil.example/http://localhost:3000",
        "",
    ],
)
def test_lookalike_origins_are_rejected(client: TestClient, origin: str) -> None:
    response = client.post(DUMMY_PATH, headers={"Origin": origin})
    assert response.status_code == 403


def test_allowed_referer_passes_the_middleware_without_origin(bare_client: TestClient) -> None:
    # No session: reaching the 401 proves the origin middleware let the request through.
    response = bare_client.post(DUMMY_PATH, headers={"Referer": f"{ORIGIN}/login"})
    assert response.status_code == 401


def test_foreign_referer_is_rejected(bare_client: TestClient) -> None:
    response = bare_client.post(DUMMY_PATH, headers={"Referer": "http://evil.example/login"})
    assert response.status_code == 403


def test_foreign_origin_wins_over_allowed_referer(bare_client: TestClient) -> None:
    response = bare_client.post(
        DUMMY_PATH, headers={"Origin": "http://evil.example", "Referer": f"{ORIGIN}/login"}
    )
    assert response.status_code == 403


def test_safe_methods_are_not_origin_checked(client: TestClient) -> None:
    response = client.get(DUMMY_PATH, headers={"Origin": "http://evil.example"})
    assert response.status_code == 401


def test_login_is_origin_checked(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "a@example.com", "password": "x"},
        headers={"Origin": "http://evil.example"},
    )
    assert response.status_code == 403
    assert response.json()["type"] == "urn:aiscp:problem:origin-rejected"


def test_host_rejection_carries_request_id(client: TestClient) -> None:
    response = client.get("/api/v1/health/live", headers={"Host": "evil.example"})
    assert response.status_code == 400
    assert response.headers["x-request-id"] == response.json()["request_id"]


# --- session ----------------------------------------------------------------------------------


def test_protected_get_without_session_is_401(client: TestClient) -> None:
    response = client.get(DUMMY_PATH)
    assert response.status_code == 401
    assert response.json()["type"] == "urn:aiscp:problem:unauthorized"


def test_unknown_session_cookie_is_401(client: TestClient, api_settings: Settings) -> None:
    client.cookies.set(api_settings.session_cookie_name, "not-a-real-session-token")
    assert client.get(DUMMY_PATH).status_code == 401


def test_unsafe_request_without_session_is_401_not_403(client: TestClient) -> None:
    response = client.post(DUMMY_PATH, headers={CSRF_HEADER: "anything"})
    assert response.status_code == 401


def test_session_resolves_scope(session_client: TestClient, issued: IssuedSession) -> None:
    response = session_client.get(DUMMY_PATH)
    assert response.status_code == 200
    assert response.json() == {
        "organization_id": str(issued.scope.organization_id),
        "user_id": str(issued.scope.user_id),
    }
    uuid.UUID(response.json()["user_id"])


# --- CSRF -------------------------------------------------------------------------------------


def test_get_needs_no_csrf_token(session_client: TestClient) -> None:
    assert CSRF_HEADER not in session_client.headers
    assert session_client.get(DUMMY_PATH).status_code == 200


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_unsafe_request_without_csrf_token_is_403(session_client: TestClient, method: str) -> None:
    response = session_client.request(method, DUMMY_PATH)
    assert response.status_code == 403
    assert response.json()["detail"] == "CSRF token missing or invalid."


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_unsafe_request_with_wrong_csrf_token_is_403(
    session_client: TestClient, issued: IssuedSession, method: str
) -> None:
    wrong = issued.csrf_token[:-1] + ("A" if issued.csrf_token[-1] != "A" else "B")
    response = session_client.request(method, DUMMY_PATH, headers={CSRF_HEADER: wrong})
    assert response.status_code == 403


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_unsafe_request_with_correct_csrf_token_passes(
    session_client: TestClient, issued: IssuedSession, method: str
) -> None:
    response = session_client.request(method, DUMMY_PATH, headers={CSRF_HEADER: issued.csrf_token})
    assert response.status_code == 204


def test_csrf_token_of_another_session_is_rejected(
    session_client: TestClient, db_session: Session, api_settings: Settings, admin: User
) -> None:
    other = AuthService(db_session, api_settings).create_session(admin)
    db_session.flush()
    response = session_client.post(DUMMY_PATH, headers={CSRF_HEADER: other.csrf_token})
    assert response.status_code == 403
