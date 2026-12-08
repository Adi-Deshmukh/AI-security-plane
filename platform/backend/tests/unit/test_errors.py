"""RFC 9457 problem+json error handling (D-10, T-01-05, T-01-07)."""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from aiscp.core.config import load_settings
from aiscp.core.errors import (
    PROBLEM_MEDIA_TYPE,
    AppError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    TooManyRequestsError,
    UnauthorizedError,
)
from aiscp.main import create_app

CANARY = "CANARY-ghp_" + "Zz09" * 8
SK_ANT = "sk-ant-" + "api03-" + "Q" * 40
PROBLEM_KEYS = {"type", "title", "status", "detail", "request_id"}


class Item(BaseModel):
    count: int


class StrictItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int


@pytest.fixture
def app(valid_env: dict[str, str]) -> FastAPI:
    application = create_app(load_settings())

    @application.get("/t/not-found")
    def _not_found() -> None:
        raise NotFoundError("Thing x does not exist.")

    @application.get("/t/rate-limited")
    def _rate_limited() -> None:
        raise TooManyRequestsError(retry_after_seconds=90)

    @application.get("/t/boom")
    def _boom() -> None:
        raise RuntimeError(f"secret {SK_ANT}")

    @application.post("/t/items")
    def _items(item: Item) -> dict[str, int]:
        return {"count": item.count}

    @application.post("/t/strict-items")
    def _strict_items(item: StrictItem) -> dict[str, int]:
        return {"count": item.count}

    @application.get("/t/with-extra")
    def _with_extra() -> None:
        raise BadRequestError("Partly saved.", extra={"config_saved": True})

    return application


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url="http://localhost")


def _assert_problem(response_ct: str) -> None:
    assert response_ct.split(";")[0].strip() == PROBLEM_MEDIA_TYPE


@pytest.mark.parametrize(
    ("cls", "status", "slug"),
    [
        (BadRequestError, 400, "bad-request"),
        (UnauthorizedError, 401, "unauthorized"),
        (ForbiddenError, 403, "forbidden"),
        (NotFoundError, 404, "not-found"),
        (ConflictError, 409, "conflict"),
        (TooManyRequestsError, 429, "too-many-requests"),
    ],
)
def test_error_hierarchy_contract(cls: type[AppError], status: int, slug: str) -> None:
    assert issubclass(cls, AppError)
    assert cls.status == status
    assert cls.type_slug == slug
    assert cls.title
    assert UnauthorizedError.title == "Authentication required"


def test_app_error_becomes_problem_document(client: TestClient) -> None:
    response = client.get("/t/not-found")
    assert response.status_code == 404
    _assert_problem(response.headers["content-type"])
    body = response.json()
    assert set(body) == PROBLEM_KEYS
    assert body["type"] == "urn:aiscp:problem:not-found"
    assert body["status"] == 404
    assert body["detail"] == "Thing x does not exist."
    assert body["request_id"] == response.headers["x-request-id"]


def test_unknown_path_is_a_problem_document(client: TestClient) -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    _assert_problem(response.headers["content-type"])
    body = response.json()
    assert set(body) == PROBLEM_KEYS
    assert body["type"] == "urn:aiscp:problem:not-found"
    assert body["request_id"] == response.headers["x-request-id"]


def test_method_not_allowed_keeps_allow_header(client: TestClient) -> None:
    response = client.delete("/t/not-found")
    assert response.status_code == 405
    _assert_problem(response.headers["content-type"])
    assert "GET" in response.headers["allow"]


def test_malformed_json_never_echoes_input(client: TestClient) -> None:
    response = client.post(
        "/t/items",
        content=f'{{"count": "{CANARY}"',
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    _assert_problem(response.headers["content-type"])
    assert CANARY not in response.text
    assert "input" not in response.text
    body = response.json()
    assert body["type"] == "urn:aiscp:problem:validation-error"
    assert body["request_id"] == response.headers["x-request-id"]
    assert body["errors"]
    for error in body["errors"]:
        assert set(error) == {"loc", "msg"}


def test_schema_invalid_body_reports_only_loc_and_msg(client: TestClient) -> None:
    response = client.post("/t/items", json={"count": CANARY})
    assert response.status_code == 422
    assert CANARY not in response.text
    body = response.json()
    assert set(body) == PROBLEM_KEYS | {"errors"}
    assert body["errors"][0]["loc"] == ["body", "count"]
    for error in body["errors"]:
        assert set(error) == {"loc", "msg"}
    assert '"input"' not in response.text
    assert '"ctx"' not in response.text
    assert '"url"' not in response.text


def test_unhandled_exception_is_generic_500_and_logged_redacted(
    capsys: pytest.CaptureFixture[str], client: TestClient
) -> None:
    capsys.readouterr()
    # The default TestClient re-raises server exceptions: passing proves none escapes the app.
    response = client.get("/t/boom")
    assert response.status_code == 500
    _assert_problem(response.headers["content-type"])
    body = response.json()
    assert set(body) == PROBLEM_KEYS
    assert body["detail"] == "An unexpected error occurred."
    assert body["request_id"] == response.headers["x-request-id"]
    for leaked in ("RuntimeError", "Traceback", "secret", SK_ANT):
        assert leaked not in response.text

    err = capsys.readouterr().err
    assert SK_ANT not in err
    records = [json.loads(line) for line in err.splitlines() if line.strip()]
    failures = [r for r in records if r["event"] == "unhandled_error"]
    assert len(failures) == 1
    assert "RuntimeError" in failures[0]["exception"]
    assert failures[0]["request_id"] == body["request_id"]


def test_too_many_requests_sets_retry_after(client: TestClient) -> None:
    response = client.get("/t/rate-limited")
    assert response.status_code == 429
    assert response.headers["retry-after"] == "90"
    assert set(response.json()) == PROBLEM_KEYS


def test_too_many_requests_rejects_negative_retry_after() -> None:
    with pytest.raises(ValueError, match="retry_after_seconds"):
        TooManyRequestsError(retry_after_seconds=-1)


def test_app_error_default_detail_and_headers() -> None:
    error = ForbiddenError(headers={"X-Extra": "1"})
    assert error.detail == ForbiddenError.title
    assert error.headers == {"X-Extra": "1"}


def test_extra_field_key_is_not_echoed(client: TestClient) -> None:
    response = client.post("/t/strict-items", json={"count": 1, CANARY: "x"})
    assert response.status_code == 422
    assert CANARY not in response.text
    body = response.json()
    assert body["errors"] == [{"loc": ["body"], "msg": "Extra inputs are not permitted"}]


def test_app_error_extra_members_are_rendered(client: TestClient) -> None:
    response = client.get("/t/with-extra")
    assert response.status_code == 400
    body = response.json()
    assert body["detail"] == "Partly saved."
    assert body["config_saved"] is True
    assert set(body) == PROBLEM_KEYS | {"config_saved"}


@pytest.mark.parametrize("key", sorted(PROBLEM_KEYS))
def test_app_error_extra_cannot_override_standard_members(key: str) -> None:
    with pytest.raises(ValueError, match="standard problem members"):
        BadRequestError("x", extra={key: "spoofed"})
