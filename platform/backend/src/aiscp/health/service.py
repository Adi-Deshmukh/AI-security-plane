"""Readiness checks with a fixed status vocabulary (D-12, T-01-34).

Results never contain hostnames, URLs or exception text; failures are logged with the exception
class name only.
"""

from pathlib import Path
from typing import Final, Literal

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from aiscp.core.logging import get_logger

# src/aiscp/health/service.py -> parents[3] is the backend root that holds alembic.ini and
# migrations/. The backend is installed editable (uv sync), so this resolves to the checkout.
ALEMBIC_INI: Final = Path(__file__).resolve().parents[3] / "alembic.ini"
STATEMENT_TIMEOUT_MS: Final = 2000

type DatabaseStatus = Literal["ok", "error"]
type MigrationStatus = Literal["ok", "pending", "error"]

_log = get_logger("aiscp.health")


class HealthLive(BaseModel):
    status: Literal["ok"] = "ok"


class HealthChecks(BaseModel):
    database: DatabaseStatus
    migrations: MigrationStatus


class HealthReady(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: HealthChecks


def script_heads() -> tuple[str, ...]:
    """Head revisions of the Alembic scripts shipped with this backend."""
    return tuple(ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_heads())


def check_database(engine: Engine) -> DatabaseStatus:
    """``SELECT 1`` with a 2 s statement timeout."""
    try:
        with engine.begin() as connection:
            connection.execute(text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        _log.warning("health_database_failed", error_type=type(exc).__name__)
        return "error"
    return "ok"


def check_migrations(engine: Engine) -> MigrationStatus:
    """Compare the database's Alembic heads with the shipped script heads."""
    try:
        expected = set(script_heads())
        with engine.connect() as connection:
            current = set(MigrationContext.configure(connection).get_current_heads())
    except (SQLAlchemyError, CommandError, OSError) as exc:
        _log.warning("health_migrations_failed", error_type=type(exc).__name__)
        return "error"
    return "ok" if current == expected else "pending"


def readiness(engine: Engine) -> HealthReady:
    database = check_database(engine)
    migrations = check_migrations(engine) if database == "ok" else "error"
    status: Literal["ready", "not_ready"] = (
        "ready" if database == "ok" and migrations == "ok" else "not_ready"
    )
    return HealthReady(status=status, checks=HealthChecks(database=database, migrations=migrations))
