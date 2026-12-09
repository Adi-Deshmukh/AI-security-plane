"""API-test fixtures.

Uses the global DB fixtures (``test_database_url``, ``migrated_database``, ``db_session``) that
``tests/conftest.py`` registers from ``tests/fixtures_db.py``. Nothing is imported from that
module and no DB fixture is redefined here (a second session-scoped lock fixture would deadlock).

Settings are built in memory (never from the real env file) with recognisable canary values so
tests can assert that no configuration value leaks into a response.
"""

import base64
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from aiscp.core.config import Settings
from aiscp.core.db import get_db
from aiscp.identity.models import User
from aiscp.identity.service import AdminBootstrapService
from aiscp.main import create_app

ORIGIN = "http://localhost:3000"
BASE_URL = "http://localhost"
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "a-long-and-unusual-api-passphrase"
SECRET_CANARY = "CANARYSESSIONSECRET"
CSRF_HEADER = "X-CSRF-Token"

type SettingsFactory = Callable[..., Settings]

_API_DIR = Path(__file__).resolve().parent


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # The hook sees every collected item in the session, so filter to this package.
    for item in items:
        if item.path.resolve().is_relative_to(_API_DIR):
            item.add_marker(pytest.mark.db)


def _key_b64() -> str:
    return base64.b64encode(os.urandom(32)).decode("ascii")


@pytest.fixture
def make_settings(test_database_url: str) -> SettingsFactory:
    """Build in-memory test Settings; keyword overrides replace individual fields."""

    def factory(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "env": "test",
            "database_url": test_database_url,
            "encryption_keys": f"k1:{_key_b64()}",
            "active_key_id": "k1",
            "session_secret": SECRET_CANARY + _key_b64(),
            "allowed_origins": [ORIGIN],
            "allowed_hosts": ["localhost", "127.0.0.1"],
            "cookie_secure": False,
            "lockout_threshold": 5,
            "lockout_window_minutes": 15,
            "lockout_duration_minutes": 15,
            "session_idle_minutes": 720,
            "session_absolute_days": 7,
            "remediation_auto_publish": False,
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)

    return factory


@pytest.fixture
def api_settings(make_settings: SettingsFactory, migrated_database: str) -> Settings:
    return make_settings()


def override_db(app: FastAPI, session: Session) -> None:
    """Route every ``get_db`` dependency to the rollback-scoped test session.

    Mirrors ``get_db`` exactly: commit on success, roll back when the handler raises. With the
    fixture's ``join_transaction_mode="create_savepoint"`` a commit releases a savepoint and a
    rollback discards only work since the last commit, so tests can prove that a route
    committed before raising (the outer test transaction still rolls everything back).
    """

    def _get_test_db() -> Iterator[Session]:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise

    app.dependency_overrides[get_db] = _get_test_db


@pytest.fixture
def app(api_settings: Settings, db_session: Session) -> FastAPI:
    application = create_app(api_settings)
    override_db(application, db_session)
    return application


def make_client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url=BASE_URL, headers={"Origin": ORIGIN})


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return make_client(app)


@pytest.fixture
def admin(db_session: Session) -> User:
    user = AdminBootstrapService(db_session).create_admin(ADMIN_EMAIL, ADMIN_PASSWORD)
    db_session.flush()
    return user


def login(client: TestClient, email: str = ADMIN_EMAIL, password: str = ADMIN_PASSWORD) -> str:
    """Log in through the API, install the CSRF header on the client and return the token."""
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    csrf_token: str = response.json()["csrf_token"]
    client.headers[CSRF_HEADER] = csrf_token
    return csrf_token


@pytest.fixture
def logged_in_client(client: TestClient, admin: User) -> TestClient:
    login(client)
    return client
