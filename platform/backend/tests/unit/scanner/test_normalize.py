"""Unit tests for finding normalization, fingerprint stability and secret masking."""

import re
import uuid

from aiscp.scanner.engine import SCANNER_NAME, PatternRuleEngine
from aiscp.scanner.normalize import (
    EVIDENCE_MAX_CHARS,
    compute_fingerprint,
    mask_secrets,
    normalize_file_matches,
)
from aiscp.scanner.types import Deadline, FileError, FileScanResult, Rule, RuleCategory

REPO_ID = uuid.UUID("01970000-0000-7000-8000-000000000777")


def _deadline() -> Deadline:
    return Deadline(monotonic_deadline=1e12, should_stop=lambda: False)


def _aws_secret_rule() -> Rule:
    return Rule(
        id="SEC-AWS-01",
        cwe="CWE-798",
        category=RuleCategory.SECRETS,
        name="Hardcoded AWS access key",
        severity="critical",
        patterns=(re.compile(r"(?P<secret>AKIA[0-9A-Z]{16})"),),
        extensions=frozenset({"*"}),
        description="Pattern may indicate an AWS access key.",
        remediation="Move credentials to a secret manager.",
        examples=('aws_key = "AKIACANARYTEST000001"',),
        counter_examples=('aws_key = os.environ["AWS_KEY"]',),
    )


def _eval_rule() -> Rule:
    return Rule(
        id="INJ-EVAL-01",
        cwe="CWE-94",
        category=RuleCategory.INJECTION,
        name="Dynamic eval",
        severity="high",
        patterns=(re.compile(r"\beval\("),),
        extensions=frozenset({".py"}),
        description="Pattern may indicate dynamic code evaluation.",
        remediation="Avoid eval.",
        examples=("eval(user_input)",),
        counter_examples=("ast.literal_eval(user_input)",),
    )


def test_fingerprint_survives_line_shifts_and_whitespace_changes() -> None:
    rule = _eval_rule()
    engine = PatternRuleEngine([rule])

    res1 = engine.scan_text("app.py", "eval(x)\n", deadline=_deadline())
    res2 = engine.scan_text("app.py", "# a\n" * 5 + "  eval(x)\n", deadline=_deadline())
    res3 = engine.scan_text("app.py", "eval(y)\n", deadline=_deadline())

    f1 = normalize_file_matches(REPO_ID, res1, secret_rules=[])
    f2 = normalize_file_matches(REPO_ID, res2, secret_rules=[])
    f3 = normalize_file_matches(REPO_ID, res3, secret_rules=[])

    assert f1[0].line == 1
    assert f2[0].line == 6
    assert f1[0].fingerprint == f2[0].fingerprint
    assert f1[0].fingerprint != f3[0].fingerprint


def test_duplicate_lines_other_files_and_other_repos_have_distinct_fingerprints() -> None:
    rule = _eval_rule()
    engine = PatternRuleEngine([rule])
    res = engine.scan_text("app.py", "eval(x)\neval(x)\n", deadline=_deadline())
    findings = normalize_file_matches(REPO_ID, res, secret_rules=[])
    assert len(findings) == 2
    assert findings[0].fingerprint != findings[1].fingerprint

    other_file = normalize_file_matches(
        REPO_ID,
        engine.scan_text("other.py", "eval(x)\n", deadline=_deadline()),
        secret_rules=[],
    )
    other_repo = normalize_file_matches(
        uuid.uuid4(),
        engine.scan_text("app.py", "eval(x)\n", deadline=_deadline()),
        secret_rules=[],
    )
    assert findings[0].fingerprint != other_file[0].fingerprint
    assert findings[0].fingerprint != other_repo[0].fingerprint


def test_secret_canary_masked_in_evidence_and_fingerprint() -> None:
    secret_rule = _aws_secret_rule()
    eval_rule = _eval_rule()
    canary = "AKIACANARYTEST000001"
    line = f'eval("{canary}")'
    engine = PatternRuleEngine([secret_rule, eval_rule])
    res = engine.scan_text("cfg.py", line, deadline=_deadline())
    findings = normalize_file_matches(REPO_ID, res, secret_rules=[secret_rule])
    assert len(findings) == 2
    for item in findings:
        assert "[REDACTED]" in item.evidence
        assert canary not in item.evidence
        assert "CANARYTEST" not in item.evidence
        assert item.scanner == SCANNER_NAME

    # Fingerprint matches direct recomputation over masked line (no secret material hashed)
    sec_finding = next(item for item in findings if item.rule_id == secret_rule.id)
    expected_fp = compute_fingerprint(REPO_ID, secret_rule.id, "cfg.py", 'eval("[REDACTED]")', 0)
    assert sec_finding.fingerprint == expected_fp


def test_evidence_truncation_and_error_result_handling() -> None:
    assert mask_secrets("", []) == ""
    rule = _eval_rule()
    engine = PatternRuleEngine([rule])
    long_line = "eval(" + "a" * (EVIDENCE_MAX_CHARS + 50) + ")"
    findings = normalize_file_matches(
        REPO_ID, engine.scan_text("a.py", long_line, deadline=_deadline()), secret_rules=[]
    )
    assert len(findings[0].evidence) <= EVIDENCE_MAX_CHARS
    assert findings[0].evidence.endswith("…")

    errored = FileScanResult(
        path="a.py",
        matches=(),
        error=FileError(path="a.py", code="engine_error", message="failed"),
    )
    assert normalize_file_matches(REPO_ID, errored, secret_rules=[]) == []
