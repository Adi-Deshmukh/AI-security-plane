"""``aiscp`` command-line entry point.

Subcommands register themselves through ``REGISTRARS``; each sets a ``handler`` default that
returns the process exit code.
"""

import argparse
import getpass
import sys
from collections.abc import Callable, Sequence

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


def _create_admin(args: argparse.Namespace) -> int:
    """Create the single admin. The password is read with getpass only, never argv or env."""
    try:
        email = normalize_email(args.email)
        password = getpass.getpass("Password: ")
        confirmation = getpass.getpass("Confirm password: ")
        if password != confirmation:
            print("Passwords do not match.", file=sys.stderr)
            return EXIT_CONFIG_ERROR
        validate_password_policy(password, email)
        settings = load_settings()
        with session_scope(settings) as session:
            user = AdminBootstrapService(session).create_admin(email, password)
            created_email = user.email
    except (ConfigError, InvalidEmailError, WeakPasswordError, AdminExistsError) as err:
        print(str(err), file=sys.stderr)
        return EXIT_CONFIG_ERROR
    print(f"Admin created: {created_email}")
    return 0


def _register_create_admin(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser(
        "create-admin", help="create the admin user (prompts for the password)"
    )
    parser.add_argument("--email", required=True, help="admin email address")
    parser.set_defaults(handler=_create_admin)


REGISTRARS: list[Callable[[Subparsers], None]] = [_register_check_config, _register_create_admin]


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
