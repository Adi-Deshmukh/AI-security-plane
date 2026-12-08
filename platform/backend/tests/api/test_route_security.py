"""Deny-by-default route enumeration (D-18, T-01-32).

Every ``/api`` route answers 401 without a session unless it is listed in ``PUBLIC``. Adding a
public route therefore needs an explicit, reviewed change to this file.
"""

import re
import uuid

import pytest
from fastapi import FastAPI, Response
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from aiscp.core.routing import protected_router
from aiscp.main import create_app
from tests.api.conftest import SettingsFactory

PUBLIC: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/health/live"),
        ("GET", "/api/v1/health/ready"),
        ("POST", "/api/v1/auth/login"),
    }
)
# Public routes that must already be mounted (extended as routers land).
MOUNTED_PUBLIC: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/health/live"),
        ("GET", "/api/v1/health/ready"),
    }
)
# Lower bound on protected endpoints actually exercised (raised as protected routers land).
MIN_PROTECTED_ENDPOINTS = 0
DOCS_PATHS = frozenset({"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"})
_PARAM = re.compile(r"\{([^}:]+)(?::[^}]*)?\}")


def _fill(path: str) -> str:
    def value(match: re.Match[str]) -> str:
        return "github_pat" if "kind" in match.group(1) else str(uuid.uuid4())

    return _PARAM.sub(value, path)


def api_endpoints(app: FastAPI) -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api")
        for method in route.methods
    }


def test_public_set_is_mounted(app: FastAPI) -> None:
    endpoints = api_endpoints(app)
    assert endpoints, "no /api routes found"
    assert endpoints >= MOUNTED_PUBLIC


def test_every_non_public_api_route_requires_a_session(client: TestClient, app: FastAPI) -> None:
    checked = 0
    for method, path in sorted(api_endpoints(app)):
        if (method, path) in PUBLIC:
            continue
        body = {} if method in {"POST", "PUT", "PATCH", "DELETE"} else None
        response = client.request(method, _fill(path), json=body)
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
        checked += 1
    assert checked >= MIN_PROTECTED_ENDPOINTS


def test_protected_router_routes_are_401_automatically(app: FastAPI, client: TestClient) -> None:
    router = protected_router(prefix="/api/v1/_test")

    @router.get("/items/{item_id}")
    def read_item(item_id: uuid.UUID) -> dict[str, str]:
        return {"id": str(item_id)}

    @router.post("/items", status_code=204)
    def create_item() -> Response:
        return Response(status_code=204)

    app.include_router(router)
    endpoints = api_endpoints(app)
    assert ("GET", "/api/v1/_test/items/{item_id}") in endpoints
    for method, path in [("GET", "/api/v1/_test/items/{item_id}"), ("POST", "/api/v1/_test/items")]:
        response = client.request(method, _fill(path))
        assert response.status_code == 401


def test_non_api_routes_are_only_docs(app: FastAPI) -> None:
    other = {route.path for route in app.routes if not route.path.startswith("/api")}
    assert other <= DOCS_PATHS


def test_production_exposes_no_non_api_routes(
    make_settings: SettingsFactory, migrated_database: str
) -> None:
    production = create_app(make_settings(env="production", cookie_secure=True))
    other = {route.path for route in production.routes if not route.path.startswith("/api")}
    assert other == set()


@pytest.mark.parametrize(("method", "path"), sorted(PUBLIC))
def test_public_entries_are_well_formed(method: str, path: str) -> None:
    assert method in {"GET", "POST"}
    assert path.startswith("/api/v1/")
