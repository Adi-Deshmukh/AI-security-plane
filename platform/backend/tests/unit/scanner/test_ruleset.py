"""Table-driven verification of the built-in code pattern ruleset."""

from __future__ import annotations

import re

import pytest

from aiscp.core.redaction import REDACTED
from aiscp.scanner.engine import DEFAULT_FILE_BUDGET_SECONDS, PatternRuleEngine, ruleset_hash
from aiscp.scanner.normalize import mask_secrets
from aiscp.scanner.rules import ALL_RULES, RULESET_HASH, RULESET_VERSION, default_ruleset
from aiscp.scanner.types import SEVERITY_ORDER, Deadline, Rule, RuleCategory

_RULE_ID_RE = re.compile(r"^[A-Z0-9]+(?:-[A-Z0-9]+)+$")


def _sample_path(rule: Rule) -> str:
    concrete = sorted(ext for ext in rule.extensions if ext != "*")
    return "x" + (concrete[0] if concrete else ".txt")


def _deadline() -> Deadline:
    return Deadline(monotonic_deadline=1e12, should_stop=lambda: False)


def test_ruleset_metadata_and_uniqueness() -> None:
    assert ALL_RULES
    assert default_ruleset() is ALL_RULES
    assert RULESET_VERSION
    assert ruleset_hash(ALL_RULES) == RULESET_HASH

    ids = [r.id for r in ALL_RULES]
    assert len(ids) == len(set(ids)), "Duplicate rule IDs detected"

    for rule in ALL_RULES:
        assert _RULE_ID_RE.fullmatch(rule.id), rule.id
        assert rule.severity in SEVERITY_ORDER, rule.id
        assert rule.extensions, rule.id
        for ext in rule.extensions:
            assert ext == "*" or ext.startswith("."), (rule.id, ext)
        assert rule.examples, f"{rule.id} missing examples"
        assert rule.counter_examples, f"{rule.id} missing counter_examples"
        text = f"{rule.name} {rule.description} {rule.remediation}".lower()
        assert "sast" not in text, rule.id
        assert "semantic" not in text, rule.id


@pytest.mark.parametrize("rule", ALL_RULES, ids=lambda r: r.id)
def test_rule_matches_examples_and_rejects_counter_examples(rule: Rule) -> None:
    engine = PatternRuleEngine([rule])
    path = _sample_path(rule)
    for example in rule.examples:
        res = engine.scan_text(
            path, example, deadline=_deadline(), file_budget_seconds=DEFAULT_FILE_BUDGET_SECONDS
        )
        assert res.error is None, rule.id
        assert res.matches, f"{rule.id} failed to match example: {example!r}"
    for counter in rule.counter_examples:
        res = engine.scan_text(
            path, counter, deadline=_deadline(), file_budget_seconds=DEFAULT_FILE_BUDGET_SECONDS
        )
        assert res.error is None, rule.id
        assert not res.matches, f"{rule.id} unexpectedly matched counter-example: {counter!r}"


@pytest.mark.parametrize(
    "rule",
    [r for r in ALL_RULES if r.category == RuleCategory.SECRETS],
    ids=lambda r: r.id,
)
def test_secret_rules_define_secret_group_and_preserve_context(rule: Rule) -> None:
    for pattern in rule.patterns:
        assert "secret" in pattern.groupindex, f"{rule.id} pattern lacks (?P<secret>...)"
    for example in rule.examples:
        masked = mask_secrets(example, [rule])
        assert REDACTED in masked, f"{rule.id} example was not masked: {example!r}"
        assert masked != REDACTED, f"{rule.id} masked the entire line instead of just secret"
