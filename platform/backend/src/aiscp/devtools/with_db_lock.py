"""Run a command while holding the shared test-database advisory lock (dev tooling only).

Usage::

    python -m aiscp.devtools.with_db_lock -- <command> [args...]

The test suite (tests/fixtures_db.py) holds ``pg_advisory_lock(TEST_DB_LOCK_KEY)`` for a whole
pytest session; the quality gates wrap their ``alembic`` steps in this helper. Together this
serialises every run that migrates or resets the shared ``aiscp_test`` database.

The test database URL comes from ``AISCP_TEST_DATABASE_URL`` in the environment, else from the
env file named by ``AISCP_ENV_FILE``. It must name a database ending in ``_test`` and is never
printed. The command runs without a shell; this process exits with the command's return code.
The application never imports this module.
"""

import os
import subprocess
import sys
from collections.abc import Sequence
from typing import Final

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.pool import NullPool

# "AISC" in ASCII followed by 0x0001: a fixed, documented 64-bit advisory-lock key.
TEST_DB_LOCK_KEY: Final[int] = 0x41495343_0001

TEST_URL_VAR: Final[str] = "AISCP_TEST_DATABASE_URL"
ENV_FILE_VAR: Final[str] = "AISCP_ENV_FILE"
MIGRATION_URL_VAR: Final[str] = "AISCP_MIGRATION_DATABASE_URL"

USAGE: Final[str] = "usage: python -m aiscp.devtools.with_db_lock -- <command> [args...]"


class TestDatabaseUrlError(Exception):
    """The test database URL is missing or unsafe. Messages never contain the URL."""

    __test__ = False  # not a pytest test class


def resolve_test_database_url() -> str:
    """Return the test DB URL from the environment or ``AISCP_ENV_FILE``; refuse non-_test DBs."""
    url = os.environ.get(TEST_URL_VAR)
    if not url:
        env_file = os.environ.get(ENV_FILE_VAR)
        if env_file and os.path.isfile(env_file):
            url = dotenv_values(env_file, encoding="utf-8").get(TEST_URL_VAR) or None
    if not url:
        raise TestDatabaseUrlError(
            f"{TEST_URL_VAR} is not set (neither in the environment nor in the file named by "
            f"{ENV_FILE_VAR})"
        )
    try:
        database = make_url(url).database
    except ArgumentError:
        raise TestDatabaseUrlError(f"{TEST_URL_VAR} is not a valid database URL") from None
    if not database or not database.endswith("_test"):
        raise TestDatabaseUrlError(
            f"{TEST_URL_VAR} must name a database ending in '_test'; refusing to run"
        )
    return url


def main(argv: Sequence[str] | None = None, *, lock_key: int = TEST_DB_LOCK_KEY) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "--" or len(args) < 2:
        print(USAGE, file=sys.stderr)
        return 2
    command = args[1:]

    try:
        url = resolve_test_database_url()
    except TestDatabaseUrlError as err:
        print(f"with_db_lock: {err}", file=sys.stderr)
        return 2

    engine = create_engine(
        url, isolation_level="AUTOCOMMIT", poolclass=NullPool, hide_parameters=True
    )
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT pg_advisory_lock(:k)"), {"k": lock_key})
            try:
                # Trusted developer-supplied argv, run without a shell.
                completed = subprocess.run(command, check=False)  # noqa: S603
            finally:
                connection.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": lock_key})
    finally:
        engine.dispose()
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
