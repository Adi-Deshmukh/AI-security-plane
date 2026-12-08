"""Run a command against the isolated end-to-end database (dev tooling only).

Usage::

    python -m aiscp.devtools.with_e2e_db -- <command> [args...]

A leading ``python`` in ``<command>`` runs this same interpreter (the project venv).

The command runs (without a shell) with ``AISCP_DATABASE_URL`` and
``AISCP_MIGRATION_DATABASE_URL`` set to the e2e database URL, so the backend, Alembic and
``aiscp create-admin`` all target ``aiscp_e2e`` instead of the development database. The URL
contains credentials and is never printed; this process exits with the command's return code.

The URL comes from ``AISCP_E2E_DATABASE_URL`` (environment, else the env file named by
``AISCP_ENV_FILE``). If that is unset it is derived from ``AISCP_TEST_DATABASE_URL`` by replacing
the trailing ``_test`` of the database name with ``_e2e``. Anything not ending in ``_e2e`` is
refused, so an e2e run can never reset the development database. The application never imports
this module.
"""

import os
import subprocess
import sys
from collections.abc import Sequence
from typing import Final

from dotenv import dotenv_values
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

E2E_URL_VAR: Final[str] = "AISCP_E2E_DATABASE_URL"
TEST_URL_VAR: Final[str] = "AISCP_TEST_DATABASE_URL"
ENV_FILE_VAR: Final[str] = "AISCP_ENV_FILE"
INJECTED_VARS: Final[tuple[str, ...]] = ("AISCP_DATABASE_URL", "AISCP_MIGRATION_DATABASE_URL")
USAGE: Final[str] = "usage: python -m aiscp.devtools.with_e2e_db -- <command> [args...]"


class E2EDatabaseUrlError(Exception):
    """The e2e database URL is missing or unsafe. Messages never contain the URL."""


def _lookup(name: str) -> str | None:
    value = os.environ.get(name)
    if value:
        return value
    env_file = os.environ.get(ENV_FILE_VAR)
    if env_file and os.path.isfile(env_file):
        return dotenv_values(env_file, encoding="utf-8").get(name) or None
    return None


def _parse(url: str, var: str) -> URL:
    try:
        return make_url(url)
    except ArgumentError:
        raise E2EDatabaseUrlError(f"{var} is not a valid database URL") from None


def resolve_e2e_database_url() -> str:
    """Return the e2e DB URL (explicit or derived from the test URL); refuse non-_e2e DBs."""
    explicit = _lookup(E2E_URL_VAR)
    if explicit:
        url = _parse(explicit, E2E_URL_VAR)
        source = E2E_URL_VAR
    else:
        test_url = _lookup(TEST_URL_VAR)
        if not test_url:
            raise E2EDatabaseUrlError(
                f"neither {E2E_URL_VAR} nor {TEST_URL_VAR} is set (environment or the file "
                f"named by {ENV_FILE_VAR})"
            )
        parsed = _parse(test_url, TEST_URL_VAR)
        name = parsed.database or ""
        if not name.endswith("_test"):
            raise E2EDatabaseUrlError(
                f"cannot derive the e2e database: {TEST_URL_VAR} must name a database ending "
                "in '_test'"
            )
        url = parsed.set(database=name.removesuffix("_test") + "_e2e")
        source = f"{TEST_URL_VAR} (derived)"
    if not (url.database or "").endswith("_e2e"):
        raise E2EDatabaseUrlError(
            f"{source} must name a database ending in '_e2e'; refusing to run"
        )
    return url.render_as_string(hide_password=False)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "--" or len(args) < 2:
        print(USAGE, file=sys.stderr)
        return 2
    command = args[1:]
    if command[0] == "python":
        # On Windows, CreateProcess resolves a bare "python" against the parent's image
        # directory (the base interpreter), not the venv on PATH; pin it to this interpreter.
        command[0] = sys.executable
    try:
        url = resolve_e2e_database_url()
    except E2EDatabaseUrlError as err:
        print(f"with_e2e_db: {err}", file=sys.stderr)
        return 2
    env = dict(os.environ)
    for name in INJECTED_VARS:
        env[name] = url
    # Trusted developer-supplied argv, run without a shell.
    completed = subprocess.run(command, env=env, check=False)  # noqa: S603
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
