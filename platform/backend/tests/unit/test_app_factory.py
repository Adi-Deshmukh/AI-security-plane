"""create_app factory, request-ID middleware and host check (D-10, D-11, T-01-08..10)."""

import json
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aiscp.core.config import load_settings
from aiscp.core.errors import PROBLEM_MEDIA_TYPE
from aiscp.main import create_app

HEX32 = re.compile(r"^[0-9a-f]{32}$")


@pytest.fixture
def app(valid_env: dict[str, str]) -> FastAPI:
    application = create_app(load_settings())

    @application.get("/t/ok")
    def _ok() -> dict[str, str]:
        return {"ok": "yes"}

    return application


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url="http://localhost")


def test_every_response_has_a_generated_request_id(client: TestClient) -> None:
    response = client.get("/t/ok")
    assert response.status_code == 200
    assert HEX32.match(response.headers["x-request-id"])
    assert len(response.headers.get_list("x-request-id")) == 1


def test_valid_incoming_request_id_is_reused(client: TestClient) -> None:
    response = client.get("/t/ok", headers={"X-Request-ID": "abcDEF12-3456"})
    assert response.headers["x-request-id"] == "abcDEF12-3456"


@pytest.mark.parametrize(
    "bad",
    ["short", "a" * 65, "has space 12345", "inject\\nline12", "semi;colon1234", "ünïcode-12345"],
)
def test_invalid_incoming_request_id_is_replaced(client: TestClient, bad: str) -> None:
    response = client.get("/t/ok", headers={"X-Request-ID": bad.encode("utf-8").decode("latin-1")})
    assert response.headers["x-request-id"] != bad
    assert HEX32.match(response.headers["x-request-id"])


def test_request_completed_is_logged_without_query_or_headers(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    response = client.get("/t/ok?token=QUERYSECRET", headers={"X-Custom": "HEADERVALUE"})
    err = capsys.readouterr().err
    assert "QUERYSECRET" not in err
    assert "HEADERVALUE" not in err
    records = [json.loads(line) for line in err.splitlines() if line.strip()]
    done = [r for r in records if r["event"] == "request_completed"]
    assert len(done) == 1
    record = done[0]
    assert record["request_id"] == response.headers["x-request-id"]
    assert record["method"] == "GET"
    assert record["path"] == "/t/ok"
    assert record["status"] == 200
    assert isinstance(record["duration_ms"], (int, float))


def test_disallowed_host_is_400_problem_with_request_id(client: TestClient) -> None:
    response = client.get("/t/ok", headers={"Host": "evil.example"})
    assert response.status_code == 400
    assert response.headers["content-type"].split(";")[0] == PROBLEM_MEDIA_TYPE
    body = response.json()
    assert body["type"] == "urn:aiscp:problem:bad-request"
    assert HEX32.match(response.headers["x-request-id"])
    assert body["request_id"] == response.headers["x-request-id"]


def test_allowed_host_with_port_is_accepted(client: TestClient) -> None:
    response = client.get("/t/ok", headers={"Host": "127.0.0.1:8000"})
    assert response.status_code == 200


def test_settings_are_stored_on_app_state(app: FastAPI) -> None:
    assert app.state.settings.env == "test"


def test_development_keeps_openapi(valid_env: dict[str, str]) -> None:
    app = create_app(load_settings(env="development"))
    client = TestClient(app, base_url="http://localhost")
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json()["info"]["title"] == "AI Security Control Plane API"


def test_production_disables_docs(valid_env: dict[str, str]) -> None:
    app = create_app(load_settings(env="production", cookie_secure=True))
    client = TestClient(app, base_url="http://localhost")
    for path in ("/docs", "/redoc", "/openapi.json"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert response.headers["content-type"].split(";")[0] == PROBLEM_MEDIA_TYPE


def test_create_app_without_settings_uses_get_settings(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from aiscp import main

    sentinel = load_settings()
    monkeypatch.setattr(main, "get_settings", lambda: sentinel)
    assert create_app().state.settings is sentinel


def test_importing_main_does_not_build_an_app() -> None:
    from aiscp import main

    assert not hasattr(main, "app")
