"""Health endpoints (D-12, T-01-34): fixed vocabulary, no configuration values in responses."""

import pytest
from fastapi.testclient import TestClient

from aiscp.health import service as health_service
from aiscp.main import create_app
from tests.api.conftest import SECRET_CANARY, SettingsFactory, make_client

UNREACHABLE_URL = "postgresql+psycopg://canaryuser:canarypw@127.0.0.1:1/aiscp_canary_test"


def _assert_no_config_leak(text: str) -> None:
    for fragment in (
        SECRET_CANARY,
        "canaryuser",
        "canarypw",
        "127.0.0.1",
        "aiscp_canary",
        "psycopg",
    ):
        assert fragment not in text


def test_live_returns_ok_without_cookies(client: TestClient) -> None:
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    _assert_no_config_leak(response.text)


def test_ready_reports_ready_at_head(client: TestClient) -> None:
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok", "migrations": "ok"},
    }
    _assert_no_config_leak(response.text)


def test_ready_reports_database_error_when_unreachable(
    make_settings: SettingsFactory, migrated_database: str
) -> None:
    client = make_client(create_app(make_settings(database_url=UNREACHABLE_URL)))
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "error", "migrations": "error"},
    }
    _assert_no_config_leak(response.text)
    assert "OperationalError" not in response.text
    assert "connection" not in response.text.lower()


def test_ready_reports_pending_migrations(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health_service, "script_heads", lambda: ("ffffffffffff",))
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "ok", "migrations": "pending"},
    }


def test_script_heads_resolves_the_backend_alembic_ini() -> None:
    heads = health_service.script_heads()
    assert len(heads) == 1
    assert health_service.ALEMBIC_INI.name == "alembic.ini"
    assert health_service.ALEMBIC_INI.is_file()


def test_health_get_is_not_origin_checked(client: TestClient) -> None:
    response = client.get("/api/v1/health/live", headers={"Origin": "http://evil.example"})
    assert response.status_code == 200
