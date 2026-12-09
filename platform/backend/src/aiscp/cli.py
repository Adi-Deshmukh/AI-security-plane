"""``aiscp`` command-line entry point.

Subcommands register themselves through ``REGISTRARS``; each sets a ``handler`` default that
returns the process exit code.
"""

import argparse
import getpass
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from aiscp.core.config import ConfigError, load_settings
from aiscp.core.db import session_scope
from aiscp.identity.passwords import WeakPasswordError, validate_password_policy
from aiscp.identity.service import (
    AdminBootstrapService,
    AdminExistsError,
    InvalidEmailError,
    normalize_email,
)

EXIT_CONFIG_ERROR = 2

type Subparsers = argparse._SubParsersAction[argparse.ArgumentParser]
type Handler = Callable[[argparse.Namespace], int]


def _check_config(_args: argparse.Namespace) -> int:
    try:
        load_settings()
    except ConfigError as err:
        print(str(err), file=sys.stderr)
        return EXIT_CONFIG_ERROR
    print("configuration OK")
    return 0


def _register_check_config(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "check-config", help="validate configuration without printing any values"
    )
    parser.set_defaults(handler=_check_config)


class PasswordInputError(ValueError):
    """The password could not be read (empty stdin or mismatched confirmation)."""


def _read_password_stdin() -> str:
    """Read exactly one line from stdin and strip only its line terminator."""
    line = sys.stdin.readline()
    line = line.removesuffix("\n").removesuffix("\r")
    if line == "":
        raise PasswordInputError("No password received on stdin.")
    return line


def _prompt_password() -> str:
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise PasswordInputError("Passwords do not match.")
    return password


def _create_admin(args: argparse.Namespace) -> int:
    """Create the single admin.

    The password comes from getpass, or from one stdin line with ``--password-stdin`` (for
    automation, like ``docker login --password-stdin``). Never argv or env.
    """
    try:
        email = normalize_email(args.email)
        password = _read_password_stdin() if args.password_stdin else _prompt_password()
        validate_password_policy(password, email)
        settings = load_settings()
        with session_scope(settings) as session:
            user = AdminBootstrapService(session).create_admin(email, password)
            created_email = user.email
    except (
        ConfigError,
        InvalidEmailError,
        WeakPasswordError,
        AdminExistsError,
        PasswordInputError,
    ) as err:
        print(str(err), file=sys.stderr)
        return EXIT_CONFIG_ERROR
    print(f"Admin created: {created_email}")
    return 0


def _register_create_admin(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "create-admin",
        help="create the admin user (prompts for the password)",
        # No prefix matching: an abbreviated "--password" must never be accepted.
        allow_abbrev=False,
    )
    parser.add_argument("--email", required=True, help="admin email address")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the password from the first line of stdin instead of prompting",
    )
    parser.set_defaults(handler=_create_admin)


def _export_openapi(args: argparse.Namespace) -> int:
    """Write the OpenAPI document (sorted keys, LF). Builds the app only; never touches the DB."""
    from aiscp.main import create_app  # deferred: the other subcommands do not need FastAPI

    try:
        settings = load_settings()
    except ConfigError as err:
        print(str(err), file=sys.stderr)
        return EXIT_CONFIG_ERROR
    document = create_app(settings).openapi()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"OpenAPI document written to {out}")
    return 0


def _register_export_openapi(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "export-openapi", help="write the API's OpenAPI JSON (for frontend type generation)"
    )
    parser.add_argument("--out", required=True, help="output file path")
    parser.set_defaults(handler=_export_openapi)


def _worker(args: argparse.Namespace) -> int:
    """Run the scan job queue worker in a dedicated process."""
    from aiscp.worker.main import run_worker  # deferred: keep web/admin commands lightweight

    try:
        settings = load_settings()
    except ConfigError as err:
        print(str(err), file=sys.stderr)
        return EXIT_CONFIG_ERROR
    return run_worker(settings, once=bool(args.once))


def _register_worker(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "worker",
        help="run the background scan worker process",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="recover expired leases, run at most one pending scan, and exit",
    )
    parser.set_defaults(handler=_worker)


def _ai_selftest(args: argparse.Namespace) -> int:
    """Run the LLM analyzer on synthetic snippets with the stored provider config and key."""
    from aiscp.ai.selftest import run_selftest  # deferred: only this command needs the AI stack

    return run_selftest(as_json=bool(args.json), out=sys.stdout, err=sys.stderr)


def _register_ai_selftest(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "ai-selftest",
        help=(
            "send 3 synthetic vulnerable snippets to the configured AI provider and print the "
            "grounded findings (never prints the API key)"
        ),
        allow_abbrev=False,
    )
    parser.add_argument("--json", action="store_true", help="print a JSON object")
    parser.set_defaults(handler=_ai_selftest)


REGISTRARS: list[Callable[[Subparsers], None]] = [
    _register_check_config,
    _register_create_admin,
    _register_export_openapi,
    _register_worker,
    _register_ai_selftest,
]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aiscp", description="AI Security Control Plane")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for register in REGISTRARS:
        register(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler: Handler = args.handler
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
