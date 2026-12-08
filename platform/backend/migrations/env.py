"""Alembic environment for the aiscp schema (online mode only).

The database URL comes from ``AISCP_MIGRATION_DATABASE_URL`` when set (tests and the quality
gate use it to target ``aiscp_test``), otherwise from the application settings. The URL is never
written to ``alembic.ini`` and never logged.
"""

import os

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

import aiscp.models  # noqa: F401  (registers every table on Base.metadata)
from aiscp.core.base import Base
from aiscp.core.config import get_settings

MIGRATION_URL_VAR = "AISCP_MIGRATION_DATABASE_URL"

target_metadata = Base.metadata


def _database_url() -> str:
    override = os.environ.get(MIGRATION_URL_VAR)
    if override:
        return override
    return get_settings().database_url.get_secret_value()


def run_migrations_online() -> None:
    engine = create_engine(_database_url(), poolclass=NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
                transaction_per_migration=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline (--sql) migrations are not supported for aiscp")

run_migrations_online()
