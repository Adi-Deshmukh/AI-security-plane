"""``aiscp`` command-line entry point.

Subcommands register themselves through ``REGISTRARS``; each sets a ``handler`` default that
returns the process exit code.
"""

import argparse
import sys
from collections.abc import Callable, Sequence

from aiscp.core.config import ConfigError, load_settings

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


REGISTRARS: list[Callable[[Subparsers], None]] = [_register_check_config]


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
