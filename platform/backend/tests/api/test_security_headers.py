"""Security headers on /api responses (ASVS L1 V14.4, T-01-37, T-01-38)."""

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aiscp.core.routing import public_router
from aiscp.main import create_app
from tests.api.conftest import BASE_URL, ORIGIN, SettingsFactory, make_client
from tests.api.test_csrf_origin import DUMMY_PATH, mount_dummy_routes

UNREACHABLE_URL = "postgresql+psycopg://u:pw@127.0.0.1:1/aiscp_unreachable_test"


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    mount_dummy_routes(app)
    validating = public_router(prefix="/api/v1/_test")

    @validating.get("/validate")
    def validate(n: int) -> dict[str, int]:
        return {"n": n}

    app.include_router(validating)
    return TestClient(app, base_url=BASE_URL, headers={"Origin": ORIGIN})


def _nosniff(response: httpx.Response) -> None:
    assert response.headers.get("x-content-type-options") == "nosniff"


@pytest.mark.parametrize(
    ("method", "path", "headers", "status"),
    [
        ("GET", "/api/v1/health/live", {}, 200),
        ("GET", DUMMY_PATH, {}, 401),
        ("POST", DUMMY_PATH, {"Origin": "http://evil.example"}, 403),
        ("GET", "/api/v1/does-not-exist", {}, 404),
        ("GET", "/api/v1/_test/validate?n=abc", {}, 422),
    ],
)
def test_every_api_response_has_nosniff(
    client: TestClient, method: str, path: str, headers: dict[str, str], status: int
) -> None:
    response = client.request(method, path, headers=headers)
    assert response.status_code == status
    _nosniff(response)


def test_503_readiness_has_nosniff(make_settings: SettingsFactory, migrated_database: str) -> None:
    client = make_client(create_app(make_settings(database_url=UNREACHABLE_URL)))
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    _nosniff(response)


def test_origin_rejection_has_nosniff_and_request_id(client: TestClient) -> None:
    response = client.post(DUMMY_PATH, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    _nosniff(response)
    assert response.headers["x-request-id"] == response.json()["request_id"]


def test_origin_rejection_of_auth_route_is_not_cacheable(client: TestClient) -> None:
    response = client.post("/api/v1/auth/logout", headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    _nosniff(response)


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/me",
        "/api/v1/auth/csrf",
        "/api/v1/settings",
        "/api/v1/settings/ai",
        "/api/v1/scans/01970000-0000-7000-8000-000000000001",
        "/api/v1/scans/01970000-0000-7000-8000-000000000001/report",
        "/api/v1/repositories/01970000-0000-7000-8000-000000000001/scans",
        "/api/v1/findings",
        "/api/v1/findings/summary",
        "/api/v1/findings/01970000-0000-7000-8000-000000000001",
    ],
)
def test_auth_and_settings_responses_are_not_cacheable(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.headers["cache-control"] == "no-store"


def test_health_live_is_not_marked_no_store(client: TestClient) -> None:
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert "no-store" not in response.headers.get("cache-control", "")


def test_lookalike_prefix_is_not_marked_no_store(client: TestClient) -> None:
    response = client.get("/api/v1/authority")
    assert "no-store" not in response.headers.get("cache-control", "")


def test_headers_are_not_duplicated(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me")
    assert len(response.headers.get_list("x-content-type-options")) == 1
    assert len(response.headers.get_list("cache-control")) == 1
