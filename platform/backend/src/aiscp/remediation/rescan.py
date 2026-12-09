"""Static re-scan of a guarded remediation patch (plan 04-03, VAL-03).

In-process, pure text matching only: the deterministic regex rules are run against the original
and the patched file text. Repository code is never executed, imported or interpreted. This is
NOT sandbox or runtime validation, and the stored result says so (``static_only`` and
``VALIDATION_NOTICE``).

Checks, in order (checks JSON schema v1):

1. ``patch_guards``: always ``passed``. This function is only called after
   :func:`aiscp.remediation.guards.apply_and_guard` accepted the proposal.
2. ``originating_rule``: the rule that produced the finding is re-run on the full patched file.
   ``not_applicable`` for AI-scanner findings, rule ids missing from the ruleset, or a rule that
   does not cover the file's type (no meaningful check is possible). ``failed`` if it still
   matches within ``near_lines`` of the edited range, or if the engine errors or is aborted
   (deadline / shutdown). Otherwise ``passed``.
3. ``new_findings``: all rules are run on original and patched text; matches are compared as a
   multiset of ``(rule_id, stripped line text)`` so pre-existing matches that merely moved are not
   new. Every new match is listed. The check is ``failed`` when any new match has severity at or
   above ``threshold_severity``, or when either scan errors or is aborted.

Threshold: ``threshold_severity`` comes from ``Settings.remediation_new_finding_fail_severity``
(default ``"low"``). This is deliberately stricter than "the finding's own severity": a fix that
introduces any low-or-higher issue fails, and only ``info`` matches are informational.

An engine error or abort is always ``failed``, never ``passed``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from aiscp.ai.types import LLM_SCANNER_NAME
from aiscp.remediation.codes import (
    CHECKS_SCHEMA_VERSION,
    VALIDATION_NOTICE,
    CheckName,
    CheckResult,
)
from aiscp.scanner.engine import PatternRuleEngine
from aiscp.scanner.types import SEVERITY_ORDER, Deadline, RawMatch, Rule, ScanAborted


def _scan(
    engine: PatternRuleEngine, path: str, text: str, deadline: Deadline
) -> tuple[RawMatch, ...] | None:
    """Matches, or ``None`` when the engine errored or the deadline/stop signal fired."""
    try:
        result = engine.scan_text(path, text, deadline=deadline)
    except ScanAborted:
        return None
    if result.error is not None:
        return None
    return result.matches


def _originating_rule_check(
    *,
    finding_rule_id: str,
    finding_scanner: str,
    file_path: str,
    patched_text: str,
    edit_start: int,
    new_end_line: int,
    near_lines: int,
    rules: Sequence[Rule],
    deadline: Deadline,
) -> dict[str, Any]:
    not_applicable: dict[str, Any] = {
        "name": CheckName.ORIGINATING_RULE.value,
        "result": CheckResult.NOT_APPLICABLE.value,
        "rule_id": None,
        "line": None,
    }
    if finding_scanner == LLM_SCANNER_NAME:
        return not_applicable
    rule = next((r for r in rules if r.id == finding_rule_id), None)
    if rule is None:
        return not_applicable
    engine = PatternRuleEngine([rule])
    if all(r.id != rule.id for r in engine.rules_for(file_path)):
        return not_applicable

    check: dict[str, Any] = {"name": CheckName.ORIGINATING_RULE.value, "rule_id": rule.id}
    matches = _scan(engine, file_path, patched_text, deadline)
    if matches is None:
        return {**check, "result": CheckResult.FAILED.value, "line": None}
    low = edit_start - near_lines
    high = max(new_end_line, edit_start) + near_lines
    near = [m.line for m in matches if low <= m.line <= high]
    if near:
        return {**check, "result": CheckResult.FAILED.value, "line": min(near)}
    return {**check, "result": CheckResult.PASSED.value, "line": edit_start}


def _new_findings_check(
    *,
    file_path: str,
    original_text: str,
    patched_text: str,
    threshold_severity: str,
    rules: Sequence[Rule],
    deadline: Deadline,
) -> dict[str, Any]:
    check: dict[str, Any] = {"name": CheckName.NEW_FINDINGS.value}
    engine = PatternRuleEngine(rules)
    before = _scan(engine, file_path, original_text, deadline)
    after = _scan(engine, file_path, patched_text, deadline)
    if before is None or after is None:
        return {**check, "result": CheckResult.FAILED.value, "new_findings": []}

    remaining = Counter((m.rule.id, m.line_text.strip()) for m in before)
    new: list[RawMatch] = []
    for match in after:
        key = (match.rule.id, match.line_text.strip())
        if remaining[key] > 0:
            remaining[key] -= 1
        else:
            new.append(match)

    threshold = SEVERITY_ORDER.index(threshold_severity)
    failed = any(SEVERITY_ORDER.index(m.rule.severity) >= threshold for m in new)
    return {
        **check,
        "result": (CheckResult.FAILED if failed else CheckResult.PASSED).value,
        "new_findings": [
            {"rule_id": m.rule.id, "severity": m.rule.severity, "line": m.line} for m in new
        ],
    }


def static_rescan(
    *,
    finding_rule_id: str,
    finding_scanner: str,
    finding_severity: str,
    file_path: str,
    original_text: str,
    patched_text: str,
    edit_start: int,
    new_end_line: int,
    near_lines: int,
    threshold_severity: str,
    rules: Sequence[Rule],
    deadline: Deadline,
) -> dict[str, Any]:
    """Run the static checks and return the versioned checks JSON (see module docstring).

    ``finding_severity`` is accepted for the record but does not lower the threshold.
    """
    if threshold_severity not in SEVERITY_ORDER:
        raise ValueError("threshold_severity must be one of SEVERITY_ORDER")
    if finding_severity not in SEVERITY_ORDER:
        raise ValueError("finding_severity must be one of SEVERITY_ORDER")
    return {
        "schema_version": CHECKS_SCHEMA_VERSION,
        "static_only": True,
        "notice": VALIDATION_NOTICE,
        "threshold_severity": threshold_severity,
        "checks": [
            {"name": CheckName.PATCH_GUARDS.value, "result": CheckResult.PASSED.value},
            _originating_rule_check(
                finding_rule_id=finding_rule_id,
                finding_scanner=finding_scanner,
                file_path=file_path,
                patched_text=patched_text,
                edit_start=edit_start,
                new_end_line=new_end_line,
                near_lines=near_lines,
                rules=rules,
                deadline=deadline,
            ),
            _new_findings_check(
                file_path=file_path,
                original_text=original_text,
                patched_text=patched_text,
                threshold_severity=threshold_severity,
                rules=rules,
                deadline=deadline,
            ),
        ],
    }
