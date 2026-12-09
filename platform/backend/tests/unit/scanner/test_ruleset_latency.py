"""ReDoS latency harness verifying every rule pattern stays bounded on adversarial input."""

from __future__ import annotations

import time

import pytest

from aiscp.scanner.engine import (
    DEFAULT_FILE_BUDGET_SECONDS,
    MAX_LINE_CHARS,
    PatternRuleEngine,
)
from aiscp.scanner.rules import ALL_RULES
from aiscp.scanner.types import Deadline, Rule

_ADVERSARIAL_LINES: tuple[str, ...] = (
    "a" * MAX_LINE_CHARS,
    " " * MAX_LINE_CHARS,
    '"' * MAX_LINE_CHARS,
    "{x}" * (MAX_LINE_CHARS // 3),
    ("$ {" * (MAX_LINE_CHARS // 3))[:MAX_LINE_CHARS],
    ("execute(" + '"%s"' * 2000)[:MAX_LINE_CHARS],
    ("AbCdEf0123456789+/" * 300)[:MAX_LINE_CHARS],
    ('= "' * 2000)[:MAX_LINE_CHARS],
)

_MAX_PATTERN_SECONDS = 0.1


@pytest.mark.parametrize("rule", ALL_RULES, ids=lambda r: r.id)
def test_rule_patterns_finish_within_redos_budget(rule: Rule) -> None:
    prefix = rule.examples[0][:24]
    padded_prefix = (prefix + ("a" * MAX_LINE_CHARS))[:MAX_LINE_CHARS]
    inputs = (*_ADVERSARIAL_LINES, padded_prefix)

    for pattern in rule.patterns:
        for line in inputs:
            timings: list[float] = []
            for _ in range(3):
                t0 = time.perf_counter()
                pattern.search(line)
                timings.append(time.perf_counter() - t0)
            best = min(timings)
            assert best < _MAX_PATTERN_SECONDS, (
                f"{rule.id} took {best:.4f}s on adversarial input {line[:40]!r}"
            )


def test_full_ruleset_scans_2000_adversarial_lines_within_file_budget() -> None:
    lines = [_ADVERSARIAL_LINES[i % len(_ADVERSARIAL_LINES)] for i in range(2000)]
    payload = "\n".join(lines)
    engine = PatternRuleEngine(ALL_RULES)
    deadline = Deadline(
        monotonic_deadline=time.monotonic() + 60.0,
        should_stop=lambda: False,
    )

    for path in ("sample.py", "sample.js"):
        res = engine.scan_text(
            path,
            payload,
            deadline=deadline,
            file_budget_seconds=DEFAULT_FILE_BUDGET_SECONDS,
        )
        assert res.error is None
