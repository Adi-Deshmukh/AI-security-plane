"""Built-in code pattern ruleset ported and reviewed from the reference rules."""

from __future__ import annotations

from typing import Final

from aiscp.scanner.engine import ruleset_hash
from aiscp.scanner.rules import crypto_auth, injection, platform_misc, secrets, web_api
from aiscp.scanner.types import Rule

RULESET_VERSION: Final[str] = "2026.12.1"

ALL_RULES: Final[tuple[Rule, ...]] = (
    *injection.RULES,
    *secrets.RULES,
    *crypto_auth.RULES,
    *web_api.RULES,
    *platform_misc.RULES,
)

RULESET_HASH: Final[str] = ruleset_hash(ALL_RULES)


def default_ruleset() -> tuple[Rule, ...]:
    """Return the built-in immutable tuple of pattern rules."""
    return ALL_RULES


__all__ = [
    "ALL_RULES",
    "RULESET_HASH",
    "RULESET_VERSION",
    "default_ruleset",
]
