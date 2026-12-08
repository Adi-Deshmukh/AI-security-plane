"""Shared real-PostgreSQL fixtures (registered once via ``pytest_plugins`` in tests/conftest.py).

Every fixture here is defined exactly once. Defining or importing them in a second conftest would
create a second session-scoped ``_test_db_lock`` that blocks forever on the advisory lock held by
the first.

Nothing here is autouse: unit tests never need Postgres. Integration tests pull the chain in by
requesting ``migrated_database`` or ``db_session``:

    _test_db_lock  ->  migrated_database  ->  db_session

The advisory lock is taken before any downgrade/upgrade and held for the whole pytest session, so
concurrent test or gate runs against the shared ``aiscp_test`` database are serialised.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from aiscp.core.db import create_db_engine
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID
from aiscp.devtools.with_db_lock import (
    MIGRATION_URL_VAR,
    TEST_DB_LOCK_KEY,
    TestDatabaseUrlError,
    resolve_test_database_url,
)

BACKEND_ROOT = Path(__file__).resolve().parent.parent


def alembic_config() -> Config:
    """Alembic config for this backend (the URL is supplied via ``MIGRATION_URL_VAR``)."""
    return Config(str(BACKEND_ROOT / "alembic.ini"))


def run_alembic(url: str, action: str, revision: str = "head") -> None:
    """Run ``alembic upgrade|downgrade|check`` in-process against ``url``."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(MIGRATION_URL_VAR, url)
        config = alembic_config()
        if action == "upgrade":
            command.upgrade(config, revision)
        elif action == "downgrade":
            command.downgrade(config, revision)
        elif action == "check":
            command.check(config)
        else:
            raise ValueError(f"unknown alembic action {action!r}")


@pytest.fixture(scope="session")
def test_database_url() -> str:
    try:
        return resolve_test_database_url()
    except TestDatabaseUrlError as err:
        pytest.fail(str(err), pytrace=False)


@pytest.fixture(scope="session")
def _test_db_lock(test_database_url: str) -> Iterator[Connection]:
    """Hold ``pg_advisory_lock(TEST_DB_LOCK_KEY)`` on a dedicated connection for the session."""
    engine = create_engine(
        test_database_url, isolation_level="AUTOCOMMIT", poolclass=NullPool, hide_parameters=True
    )
    connection = engine.connect()
    try:
        connection.execute(text("SELECT pg_advisory_lock(:k)"), {"k": TEST_DB_LOCK_KEY})
        yield connection
        connection.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": TEST_DB_LOCK_KEY})
    finally:
        connection.close()
        engine.dispose()


@pytest.fixture(scope="session")
def migrated_database(_test_db_lock: Connection, test_database_url: str) -> str:
    """Reset ``aiscp_test`` to an empty schema and migrate it to head (under the lock)."""
    run_alembic(test_database_url, "downgrade", "base")
    run_alembic(test_database_url, "upgrade", "head")
    return test_database_url


@pytest.fixture(scope="session")
def _db_engine(migrated_database: str) -> Iterator[Engine]:
    engine = create_db_engine(migrated_database)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(_db_engine: Engine) -> Iterator[Session]:
    """A session inside an outer transaction that is rolled back after the test.

    ``join_transaction_mode="create_savepoint"`` turns commits in code under test into savepoint
    releases, so nothing a test writes survives it.
    """
    connection = _db_engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        if outer.is_active:
            outer.rollback()
        connection.close()


@pytest.fixture
def default_org_id() -> uuid.UUID:
    return DEFAULT_ORGANIZATION_ID

