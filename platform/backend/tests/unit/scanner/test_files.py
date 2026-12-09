"""Unit tests for scanner path validation, exclusions, blob decoding and rule selection."""

import re

import pytest

from aiscp.scanner.files import (
    DecodedText,
    InvalidRepoPath,
    Skipped,
    decode_blob,
    is_excluded,
    select_rules,
    validate_repo_path,
)
from aiscp.scanner.types import Rule, RuleCategory, SeverityName


@pytest.mark.parametrize(
    "good",
    ["src/app.py", "a/b/c.txt", "Dockerfile", ".github/workflows/ci.yml"],
)
def test_validate_repo_path_accepts_safe_paths(good: str) -> None:
    assert validate_repo_path(good) == good


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "/etc/passwd",
        "src/",
        "C:/x",
        "c:\\x",
        "a/../b",
        "../x",
        "a\\b",
        "a\x00b",
        "a\nb",
        "x" * 1025,
    ],
)
def test_validate_repo_path_rejects_unsafe_paths(bad: str) -> None:
    with pytest.raises(InvalidRepoPath):
        validate_repo_path(bad)


def test_is_excluded() -> None:
    assert is_excluded("node_modules/a/b.js", ["node_modules/**"]) is True
    assert is_excluded("src/a.min.js", ["*.min.js"]) is True
    assert is_excluded("src/a.js", ["*.min.js"]) is False
    assert is_excluded("src/a.js", []) is False


def test_decode_blob() -> None:
    assert decode_blob(b"x" * 20, max_bytes=10) == Skipped("too_large")
    assert decode_blob(b"abc\x00def", max_bytes=100) == Skipped("binary")
    assert decode_blob(b"\xff\xfe\xfd", max_bytes=100) == Skipped("not_utf8")
    assert decode_blob(b"\xef\xbb\xbfhello\n", max_bytes=100) == DecodedText("hello\n")


def test_select_rules() -> None:
    def mk(rid: str, sev: SeverityName, cat: RuleCategory) -> Rule:
        return Rule(
            id=rid,
            cwe=None,
            category=cat,
            name=rid,
            severity=sev,
            patterns=(re.compile("x"),),
            extensions=frozenset({".py"}),
            description="d",
            remediation="r",
            examples=("x",),
            counter_examples=("y",),
        )

    rules = [
        mk("L-CODE", "low", RuleCategory.INJECTION),
        mk("H-CODE", "high", RuleCategory.INJECTION),
        mk("C-SEC", "critical", RuleCategory.SECRETS),
    ]
    selected_code = select_rules(rules, min_severity="high", enabled_categories={"sast"})
    assert [r.id for r in selected_code] == ["H-CODE"]
    assert [
        r.id for r in select_rules(rules, min_severity="low", enabled_categories={"secrets"})
    ] == ["C-SEC"]
    assert select_rules(rules, min_severity="info", enabled_categories=set()) == ()
