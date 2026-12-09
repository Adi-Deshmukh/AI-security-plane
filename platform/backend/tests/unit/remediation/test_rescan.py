"""In-process static re-scan of patched content (plan 04-03, VAL-03)."""

from __future__ import annotations

import re
import time
from typing import Any

import pytest

from aiscp.ai.types import LLM_SCANNER_NAME
from aiscp.remediation.codes import CHECKS_SCHEMA_VERSION, VALIDATION_NOTICE
from aiscp.remediation.rescan import static_rescan
from aiscp.scanner.engine import SCANNER_NAME
from aiscp.scanner.rules import default_ruleset
from aiscp.scanner.types import Deadline, Rule, RuleCategory, SeverityName


def _rule(rule_id: str, severity: SeverityName, pattern: str, ext: str = "*") -> Rule:
    return Rule(
        id=rule_id,
        cwe=None,
        category=RuleCategory.SECRETS if rule_id.startswith("T-SEC") else RuleCategory.INJECTION,
        name=rule_id,
        severity=severity,
        patterns=(re.compile(pattern),),
        extensions=frozenset({ext}),
        description="test rule",
        remediation="test remediation",
        examples=(),
        counter_examples=(),
    )


SECRET = _rule("T-SEC-AWS", "critical", r"AKIA[0-9A-Z]{16}")
EVAL = _rule("T-EVAL", "high", r"\beval\(")
NOTE = _rule("T-NOTE", "info", r"\bTODO\b")
RULES = (SECRET, EVAL, NOTE)

KEY = "AKIACANARYTEST000001"
ORIGINAL = "".join(f"value_{i} = compute({i})\n" for i in range(1, 21)).replace(
    "value_10 = compute(10)", f'API_KEY = "{KEY}"'
)


def _deadline(*, expired: bool = False, stop: bool = False) -> Deadline:
    at = time.monotonic() + (-1.0 if expired else 30.0)
    return Deadline(monotonic_deadline=at, should_stop=lambda: stop)


def _patch(replacement: str) -> str:
    lines = ORIGINAL.splitlines()
    lines[9:10] = replacement.splitlines()
    return "\n".join(lines) + "\n"


def _run(
    patched: str,
    *,
    rule_id: str = "T-SEC-AWS",
    scanner: str = SCANNER_NAME,
    new_end_line: int = 10,
    threshold: str = "low",
    rules: tuple[Rule, ...] = RULES,
    deadline: Deadline | None = None,
    original: str = ORIGINAL,
    path: str = "src/app.py",
) -> dict[str, Any]:
    return static_rescan(
        finding_rule_id=rule_id,
        finding_scanner=scanner,
        finding_severity="critical",
        file_path=path,
        original_text=original,
        patched_text=patched,
        edit_start=10,
        new_end_line=new_end_line,
        near_lines=3,
        threshold_severity=threshold,
        rules=rules,
        deadline=deadline or _deadline(),
    )


def _check(result: dict[str, Any], name: str) -> dict[str, Any]:
    matching = [c for c in result["checks"] if c["name"] == name]
    assert len(matching) == 1
    check: dict[str, Any] = matching[0]
    return check


def test_envelope_shape() -> None:
    result = _run(_patch('API_KEY = os.environ["API_KEY"]'))
    assert result["schema_version"] == CHECKS_SCHEMA_VERSION == 1
    assert result["static_only"] is True
    assert result["notice"] == VALIDATION_NOTICE
    assert result["threshold_severity"] == "low"
    assert [c["name"] for c in result["checks"]] == [
        "patch_guards",
        "originating_rule",
        "new_findings",
    ]
    assert result["checks"][0] == {"name": "patch_guards", "result": "passed"}


def test_originating_rule_passed_when_patched_line_no_longer_matches() -> None:
    result = _run(_patch('API_KEY = os.environ["API_KEY"]'))
    assert _check(result, "originating_rule") == {
        "name": "originating_rule",
        "result": "passed",
        "rule_id": "T-SEC-AWS",
        "line": 10,
    }


def test_originating_rule_failed_when_still_matching_in_new_range() -> None:
    result = _run(_patch(f'# moved\nAPI_KEY = "{KEY}"'), new_end_line=11)
    check = _check(result, "originating_rule")
    assert check["result"] == "failed"
    assert check["line"] == 11
    assert check["rule_id"] == "T-SEC-AWS"


def test_originating_rule_failed_when_match_moves_just_below_edit() -> None:
    # The model deleted the line but the same secret now sits within near_lines of the edit.
    patched = _patch("").replace("value_12 = compute(12)", f'K = "{KEY}"')
    result = _run(patched, new_end_line=9)
    assert _check(result, "originating_rule")["result"] == "failed"


def test_originating_rule_ignores_matches_far_from_edit() -> None:
    patched = _patch('API_KEY = os.environ["API_KEY"]').replace(
        "value_20 = compute(20)", f'OTHER = "{KEY}"'
    )
    result = _run(patched)
    assert _check(result, "originating_rule")["result"] == "passed"


def test_originating_rule_not_applicable_for_llm_findings() -> None:
    result = _run(_patch('API_KEY = os.environ["API_KEY"]'), scanner=LLM_SCANNER_NAME)
    assert _check(result, "originating_rule") == {
        "name": "originating_rule",
        "result": "not_applicable",
        "rule_id": None,
        "line": None,
    }


def test_originating_rule_not_applicable_for_unknown_rule() -> None:
    result = _run(_patch('API_KEY = os.environ["API_KEY"]'), rule_id="T-DOES-NOT-EXIST")
    check = _check(result, "originating_rule")
    assert check["result"] == "not_applicable"
    assert check["rule_id"] is None


def test_originating_rule_not_applicable_when_rule_does_not_cover_file_type() -> None:
    js_only = _rule("T-SEC-JS", "critical", r"AKIA[0-9A-Z]{16}", ext=".js")
    result = _run(
        _patch('API_KEY = os.environ["API_KEY"]'), rule_id="T-SEC-JS", rules=(js_only,)
    )
    assert _check(result, "originating_rule")["result"] == "not_applicable"


def test_new_findings_none_introduced_passes() -> None:
    result = _run(_patch('API_KEY = os.environ["API_KEY"]'))
    assert _check(result, "new_findings") == {
        "name": "new_findings",
        "result": "passed",
        "new_findings": [],
    }


def test_new_high_severity_match_fails() -> None:
    result = _run(_patch('API_KEY = eval(os.environ["API_KEY"])'))
    check = _check(result, "new_findings")
    assert check["result"] == "failed"
    assert check["new_findings"] == [{"rule_id": "T-EVAL", "severity": "high", "line": 10}]


def test_new_info_match_below_threshold_is_listed_but_passes() -> None:
    result = _run(_patch('API_KEY = os.environ["API_KEY"]  # TODO rotate'))
    check = _check(result, "new_findings")
    assert check["result"] == "passed"
    assert check["new_findings"] == [{"rule_id": "T-NOTE", "severity": "info", "line": 10}]


def test_new_info_match_fails_when_threshold_is_info() -> None:
    result = _run(_patch('API_KEY = os.environ["API_KEY"]  # TODO rotate'), threshold="info")
    assert _check(result, "new_findings")["result"] == "failed"


def test_pre_existing_matches_are_not_new_even_if_they_move() -> None:
    original = ORIGINAL.replace("value_3 = compute(3)", "x = eval(y)")
    lines = original.splitlines()
    lines[9:10] = ["# comment", 'API_KEY = os.environ["API_KEY"]']
    patched = "\n".join(lines) + "\n"
    result = _run(patched, original=original, new_end_line=11)
    assert _check(result, "new_findings")["new_findings"] == []


def test_duplicate_of_existing_match_is_new() -> None:
    # Multiset difference: a second identical eval line is a new occurrence.
    original = ORIGINAL.replace("value_3 = compute(3)", "x = eval(y)")
    lines = original.splitlines()
    lines[9:10] = ["x = eval(y)"]
    patched = "\n".join(lines) + "\n"
    check = _check(_run(patched, original=original), "new_findings")
    assert check["result"] == "failed"
    assert check["new_findings"] == [{"rule_id": "T-EVAL", "severity": "high", "line": 10}]


@pytest.mark.parametrize("deadline_kwargs", [{"expired": True}, {"stop": True}])
def test_engine_abort_fails_both_checks_never_passes(deadline_kwargs: dict[str, bool]) -> None:
    result = _run(_patch('API_KEY = os.environ["API_KEY"]'), deadline=_deadline(**deadline_kwargs))
    assert _check(result, "originating_rule")["result"] == "failed"
    assert _check(result, "new_findings")["result"] == "failed"
    assert _check(result, "patch_guards")["result"] == "passed"


def test_engine_error_result_fails_both_checks() -> None:
    class Exploding:
        def search(self, _line: str) -> None:
            raise RuntimeError("boom")

    broken = Rule(
        id="T-SEC-AWS",
        cwe=None,
        category=RuleCategory.SECRETS,
        name="broken",
        severity="critical",
        patterns=(Exploding(),),  # type: ignore[arg-type]
        extensions=frozenset({"*"}),
        description="",
        remediation="",
        examples=(),
        counter_examples=(),
    )
    result = _run(_patch('API_KEY = os.environ["API_KEY"]'), rules=(broken,))
    assert _check(result, "originating_rule")["result"] == "failed"
    assert _check(result, "new_findings")["result"] == "failed"


def test_default_ruleset_aws_key_fix() -> None:
    result = _run(
        _patch('API_KEY = os.environ["API_KEY"]'),
        rule_id="SEC-AWS-KEY",
        rules=tuple(default_ruleset()),
    )
    assert _check(result, "originating_rule")["result"] == "passed"
    assert _check(result, "new_findings")["result"] == "passed"


def test_unknown_threshold_rejected() -> None:
    with pytest.raises(ValueError, match="threshold_severity"):
        _run(_patch("x = 1"), threshold="severe")
