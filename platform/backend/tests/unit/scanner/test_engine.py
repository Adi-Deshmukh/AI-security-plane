"""Unit tests for PatternRuleEngine, ruleset_hash, deadlines and error boundaries."""

import inspect
import pkgutil
import re
from pathlib import Path

import pytest

import aiscp.scanner as scanner_pkg
from aiscp.scanner.engine import (
    DEFAULT_FILE_BUDGET_SECONDS,
    ENGINE_VERSION,
    MAX_LINE_CHARS,
    SCANNER_NAME,
    PatternRuleEngine,
    ruleset_hash,
)
from aiscp.scanner.types import Deadline, Rule, RuleCategory, ScanAborted


def _rule(
    rule_id: str = "TEST-PY-01",
    *,
    patterns: tuple[re.Pattern[str], ...] = (re.compile(r"eval\("),),
    extensions: frozenset[str] = frozenset({".py"}),
    category: RuleCategory = RuleCategory.INJECTION,
) -> Rule:
    return Rule(
        id=rule_id,
        cwe="CWE-94",
        category=category,
        name="Test rule",
        severity="high",
        patterns=patterns,
        extensions=extensions,
        description="Pattern may indicate a risky construct.",
        remediation="Avoid dynamic evaluation.",
        examples=("eval(x)",),
        counter_examples=("print(x)",),
    )


def _ok_deadline() -> Deadline:
    return Deadline(monotonic_deadline=1e12, should_stop=lambda: False)


def test_extension_scoping_and_wildcard() -> None:
    py_rule = _rule("PY-01", extensions=frozenset({".py"}))
    any_rule = _rule("ANY-01", extensions=frozenset({"*"}))
    engine = PatternRuleEngine([py_rule, any_rule])

    assert [r.id for r in engine.rules_for("app.py")] == ["PY-01", "ANY-01"]
    assert [r.id for r in engine.rules_for("APP.PY")] == ["PY-01", "ANY-01"]
    assert [r.id for r in engine.rules_for("app.js")] == ["ANY-01"]
    # Extension-less files receive wildcard rules only
    assert [r.id for r in engine.rules_for("Dockerfile")] == ["ANY-01"]


def test_line_matching_blank_lines_and_max_line_chars() -> None:
    r1 = _rule("R1", patterns=(re.compile(r"first"), re.compile(r"second")))
    r2 = _rule("R2", patterns=(re.compile(r"first"),))
    engine = PatternRuleEngine([r1, r2])

    long_tail = " " * (MAX_LINE_CHARS + 10) + "first"
    text = "\n   \nfirst second\n" + long_tail + "\n"
    res = engine.scan_text("a.py", text, deadline=_ok_deadline())
    assert res.error is None
    # Blank lines skipped, line 3 matched once per rule
    assert [(m.rule.id, m.line) for m in res.matches] == [("R1", 3), ("R2", 3)]


def test_per_file_engine_error_is_isolated() -> None:
    class ExplodingPattern:
        pattern = "boom"
        flags = 0

        def search(self, _text: str) -> None:
            raise RuntimeError("regex failure with secret line content")

    bad_rule = _rule("BAD-01", patterns=(ExplodingPattern(),))  # type: ignore[arg-type]
    good_rule = _rule("GOOD-01")
    engine = PatternRuleEngine([bad_rule, good_rule])

    res1 = engine.scan_text("bad.py", "eval(x)", deadline=_ok_deadline())
    assert res1.error is not None
    assert res1.error.code == "engine_error"
    assert res1.matches == ()

    engine2 = PatternRuleEngine([good_rule])
    res2 = engine2.scan_text("ok.py", "eval(x)", deadline=_ok_deadline())
    assert res2.error is None
    assert len(res2.matches) == 1


def test_file_time_budget_returns_per_file_error() -> None:
    ticks = iter([0.0, 0.1, DEFAULT_FILE_BUDGET_SECONDS + 1.0])
    engine = PatternRuleEngine([_rule("R1")])
    res = engine.scan_text(
        "slow.py",
        "eval(x)\neval(y)\n",
        deadline=_ok_deadline(),
        clock=lambda: next(ticks, 100.0),
    )
    assert res.error is not None
    assert res.error.code == "file_time_budget"
    assert res.matches == ()


def test_deadline_and_shutdown_abort_whole_scan() -> None:
    engine = PatternRuleEngine([_rule("R1")])
    expired = Deadline(monotonic_deadline=1.0, should_stop=lambda: False, clock=lambda: 2.0)
    with pytest.raises(ScanAborted) as exc1:
        engine.scan_text("a.py", "x\n" * 300, deadline=expired)
    assert exc1.value.reason == "timeout"

    calls = 0

    def flip_on_second_check() -> bool:
        nonlocal calls
        calls += 1
        return calls >= 2

    stopped = Deadline(
        monotonic_deadline=1e12,
        should_stop=flip_on_second_check,
        clock=lambda: 0.0,
    )
    with pytest.raises(ScanAborted) as exc2:
        # 300 non-empty lines triggers check at line 1 and line 257
        engine.scan_text("a.py", "safe\n" * 300, deadline=stopped)
    assert exc2.value.reason == "shutdown"


def test_ruleset_hash_stability_and_honest_naming() -> None:
    r1 = _rule("A-1")
    r2 = _rule("B-2", patterns=(re.compile(r"system\("),))
    assert ruleset_hash([r1, r2]) == ruleset_hash([r2, r1])

    r2_changed = _rule("B-2", patterns=(re.compile(r"popen\("),))
    assert ruleset_hash([r1, r2]) != ruleset_hash([r1, r2_changed])
    assert SCANNER_NAME == "aiscp-pattern-rules"
    assert ENGINE_VERSION == "1.0.0"

    # Honest naming: no "SAST" or "semantic" in scanner modules (except preference_category "sast").
    pkg_dir = Path(inspect.getfile(scanner_pkg)).parent
    for mod in pkgutil.iter_modules([str(pkg_dir)]):
        if mod.ispkg:
            continue
        source = (pkg_dir / f"{mod.name}.py").read_text(encoding="utf-8")
        cleaned = source.replace('"sast"', "").replace("'sast'", "")
        assert "sast" not in cleaned.lower(), f"SAST wording found in {mod.name}.py"
        assert "semantic" not in cleaned.lower(), f"semantic wording found in {mod.name}.py"
