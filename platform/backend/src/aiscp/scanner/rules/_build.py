"""Shared typed builder for code pattern rules."""

from __future__ import annotations

import re
from collections.abc import Sequence

from aiscp.scanner.types import SEVERITY_ORDER, Rule, RuleCategory, SeverityName

_RULE_ID_RE = re.compile(r"^[A-Z0-9]+(?:-[A-Z0-9]+)+$")


def _normalize_cwe(cwe: str | None) -> str | None:
    if cwe is None:
        return None
    cleaned = cwe.strip()
    if not cleaned:
        return None
    return cleaned if cleaned.upper().startswith("CWE-") else f"CWE-{cleaned}"


def _validate_severity(severity: str) -> SeverityName:
    lowered = severity.strip().lower()
    if lowered not in SEVERITY_ORDER:
        raise ValueError(f"Unsupported rule severity: {severity!r}")
    return lowered


def _normalize_extensions(extensions: Sequence[str]) -> frozenset[str]:
    if not extensions:
        raise ValueError("Rule must declare at least one target extension or '*'.")
    normalized: list[str] = []
    for raw in extensions:
        ext = raw.strip().lower()
        if ext != "*" and not ext.startswith("."):
            raise ValueError(f"Extension {raw!r} must start with '.' or be '*'.")
        normalized.append(ext)
    return frozenset(normalized)


def _anchor_word_boundary(pattern: str) -> str:
    """Rewrite a leading ``\\bX`` as ``X(?<=\\bX)`` so CPython ``re`` fast-scans ``X``."""
    if (
        pattern.startswith(r"\b")
        and len(pattern) >= 3
        and pattern[2].isascii()
        and pattern[2].isalpha()
        and (len(pattern) == 3 or pattern[3] not in "?*+{")
    ):
        ch = pattern[2]
        return f"{ch}(?<=\\b{ch}){pattern[3:]}"
    return pattern


def rule(
    *,
    id: str,
    cwe: str | None,
    category: RuleCategory,
    name: str,
    severity: str,
    patterns: Sequence[str],
    extensions: Sequence[str],
    description: str,
    remediation: str,
    examples: Sequence[str],
    counter_examples: Sequence[str],
    ignore_case: bool = False,
) -> Rule:
    """Compile and validate a single pattern rule."""
    if not _RULE_ID_RE.fullmatch(id):
        raise ValueError(f"Invalid rule id format: {id!r}")
    if not patterns:
        raise ValueError(f"Rule {id} must define at least one regex pattern.")
    if not examples:
        raise ValueError(f"Rule {id} must define at least one example.")
    if not counter_examples:
        raise ValueError(f"Rule {id} must define at least one counter-example.")

    flags = re.IGNORECASE if ignore_case else 0
    compiled = tuple(re.compile(_anchor_word_boundary(pattern), flags) for pattern in patterns)
    return Rule(
        id=id,
        cwe=_normalize_cwe(cwe),
        category=category,
        name=name,
        severity=_validate_severity(severity),
        patterns=compiled,
        extensions=_normalize_extensions(extensions),
        description=description,
        remediation=remediation,
        examples=tuple(examples),
        counter_examples=tuple(counter_examples),
    )
