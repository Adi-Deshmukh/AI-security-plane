"""The request transaction commits before the response is sent (review BE-CR-01, BE-WR-06).

A yield dependency with FastAPI's default ``scope="request"`` is closed only after the response
has been written, so a failed ``COMMIT`` would follow a 2xx the client already received. These
tests make ``Session.commit`` fail and assert that the client sees a 500 problem instead.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Final, NoReturn

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.requests import Request

from aiscp.core import db as core_db
from aiscp.core.config import Settings
from aiscp.identity.models import User
from tests.api.conftest import BASE_URL, ORIGIN, login

SCANNING: Final = "/api/v1/settings/scanning"
VALID_SCANNING: Final = {
    "min_severity": "medium",
    "enabled_categories": ["sast", "secrets"],
    "excluded_globs": ["node_modules/**"],
    "max_file_size_kb": 512,
}


class CommitFailedError(RuntimeError):
    """Stands in for a lost connection or serialization failure at COMMIT time."""


def _failing_commit() -> NoReturn:
    raise CommitFailedError("simulated commit failure")


@pytest.fixture
def lenient_client(app: FastAPI, admin: User) -> TestClient:
    """A logged-in client that reports server errors as responses instead of raising them."""
    client = TestClient(
        app, base_url=BASE_URL, headers={"Origin": ORIGIN}, raise_server_exceptions=False
    )
    login(client)
    return client


def test_commit_failure_on_settings_write_is_500_not_2xx(
    lenient_client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db_session, "commit", _failing_commit)

    response = lenient_client.put(SCANNING, json=VALID_SCANNING)

    assert response.status_code == 500, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert "simulated" not in response.text


def test_commit_failure_on_logout_is_500_not_204(
    lenient_client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db_session, "commit", _failing_commit)

    response = lenient_client.post("/api/v1/auth/logout")

    assert response.status_code == 500, response.text
    assert response.headers["content-type"].startswith("application/problem+json")


def test_login_then_me_immediately_succeeds(client: TestClient, admin: User) -> None:
    login(client)

    response = client.get("/api/v1/auth/me")

    assert response.status_code == 200, response.text
    assert response.json()["email"] == admin.email


def test_get_db_uses_the_app_settings_not_the_environment(
    api_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Settings | None] = []
    sentinel = object()

    @contextmanager
    def fake_scope(settings: Settings | None = None) -> Iterator[object]:
        seen.append(settings)
        yield sentinel

    monkeypatch.setattr(core_db, "session_scope", fake_scope)
    app = FastAPI()
    app.state.settings = api_settings
    request = Request({"type": "http", "app": app, "headers": []})

    generator = core_db.get_db(request)
    assert next(generator) is sentinel
    with pytest.raises(StopIteration):
        next(generator)

    assert seen == [api_settings]


def _db_dependency_scopes(dependant: Dependant) -> list[str | None]:
    scopes: list[str | None] = []
    for sub in dependant.dependencies:
        if sub.call is core_db.get_db:
            scopes.append(sub.scope)
        scopes.extend(_db_dependency_scopes(sub))
    return scopes


def test_every_route_session_is_function_scoped(app: FastAPI) -> None:
    """A request-scoped ``get_db`` anywhere would commit after the response again."""
    checked = 0
    # FastAPI >= 0.137 keeps included routers as a tree; the effective route carries the
    # router-level dependencies (require_session) as well as the handler's own.
    for context in iter_route_contexts(app.routes):
        dependant = getattr(context, "dependant", None)
        if not isinstance(dependant, Dependant):
            continue
        for scope in _db_dependency_scopes(dependant):
            assert scope == "function", f"{context.path}: get_db scope {scope!r}"
            checked += 1
    assert checked >= 17, "router-level require_session dependencies were not walked"
