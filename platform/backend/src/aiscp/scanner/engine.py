"""Regex pattern-matching rule engine.

It matches lines against compiled regular expressions. It does not parse source code, build
syntax trees, track data flow or perform full-program analysis.
"""

import hashlib
import json
import posixpath
import time
from collections.abc import Callable, Sequence
from typing import Final

import structlog

from aiscp.scanner.types import (
    FILE_ERROR_MESSAGES,
    Deadline,
    FileError,
    FileScanResult,
    RawMatch,
    Rule,
    ScanAborted,
)

_log = structlog.get_logger(__name__)

SCANNER_NAME: Final = "aiscp-pattern-rules"
ENGINE_VERSION: Final = "1.0.0"
MAX_LINE_CHARS: Final = 4000
DEFAULT_FILE_BUDGET_SECONDS: Final = 5.0
_DEADLINE_LINE_STRIDE: Final = 256


def ruleset_hash(rules: Sequence[Rule]) -> str:
    """Compute a deterministic sha256 digest of a rule collection."""
    serial = [
        {
            "id": rule.id,
            "severity": rule.severity,
            "category": rule.category.value,
            "extensions": sorted(rule.extensions),
            "patterns": [[p.pattern, p.flags] for p in rule.patterns],
        }
        for rule in sorted(rules, key=lambda r: r.id)
    ]
    encoded = json.dumps(serial, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _extension_for(path: str) -> str:
    base = posixpath.basename(path)
    _, ext = posixpath.splitext(base)
    return ext.lower()


class PatternRuleEngine:
    """Evaluates compiled line-level pattern rules against repository text."""

    def __init__(self, rules: Sequence[Rule]) -> None:
        self._rules = tuple(rules)
        by_ext: dict[str, list[Rule]] = {}
        wildcard: list[Rule] = []
        for rule in self._rules:
            if "*" in rule.extensions:
                wildcard.append(rule)
            for ext in rule.extensions:
                if ext != "*":
                    by_ext.setdefault(ext.lower(), []).append(rule)
        self._wildcard = tuple(wildcard)
        self._by_ext = {ext: tuple(items) for ext, items in by_ext.items()}

    def rules_for(self, path: str) -> tuple[Rule, ...]:
        ext = _extension_for(path)
        if not ext:
            return self._wildcard
        specific = self._by_ext.get(ext, ())
        if not self._wildcard:
            return specific
        seen: set[str] = set()
        merged: list[Rule] = []
        for rule in (*specific, *self._wildcard):
            if rule.id not in seen:
                seen.add(rule.id)
                merged.append(rule)
        return tuple(merged)

    def scan_text(
        self,
        path: str,
        text: str,
        *,
        deadline: Deadline,
        file_budget_seconds: float = DEFAULT_FILE_BUDGET_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> FileScanResult:
        applicable = self.rules_for(path)
        if not applicable:
            return FileScanResult(path=path, matches=(), error=None)

        deadline.check()
        file_start = clock()
        matches: list[RawMatch] = []

        for line_no, raw_line in enumerate(text.splitlines(), start=1):
            if (line_no - 1) % _DEADLINE_LINE_STRIDE == 0:
                deadline.check()
            if not raw_line.strip():
                continue
            bounded_line = raw_line[:MAX_LINE_CHARS]

            for rule in applicable:
                if clock() - file_start > file_budget_seconds:
                    return FileScanResult(
                        path=path,
                        matches=(),
                        error=FileError(
                            path=path,
                            code="file_time_budget",
                            message=FILE_ERROR_MESSAGES["file_time_budget"],
                        ),
                    )
                for pattern in rule.patterns:
                    try:
                        found = pattern.search(bounded_line)
                    except ScanAborted:
                        raise
                    except Exception as exc:
                        _log.warning(
                            "scanner_rule_error",
                            rule_id=rule.id,
                            error_class=type(exc).__name__,
                        )
                        return FileScanResult(
                            path=path,
                            matches=(),
                            error=FileError(
                                path=path,
                                code="engine_error",
                                message=FILE_ERROR_MESSAGES["engine_error"],
                            ),
                        )
                    if found is not None:
                        matches.append(
                            RawMatch(
                                rule=rule,
                                line=line_no,
                                line_text=raw_line,
                                span=found.span(),
                            )
                        )
                        break

        return FileScanResult(path=path, matches=tuple(matches), error=None)
