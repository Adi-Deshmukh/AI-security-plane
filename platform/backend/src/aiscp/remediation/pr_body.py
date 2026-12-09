"""Pull-request title and body for a published remediation (quick 261209-u41).

The model's explanation is untrusted text: it is length-capped, stripped of control
characters, has ``@`` mentions and HTML neutralised, and is quoted. Static checks are rendered
from the stored versioned JSON. The body always states that no sandbox or runtime validation
happened.
"""

from __future__ import annotations

from typing import Final

from aiscp.findings.models import Finding
from aiscp.remediation.codes import VALIDATION_NOTICE
from aiscp.remediation.models import Remediation
from aiscp.remediation.schemas import parse_checks

_MAX_EXPLANATION: Final = 4000
_MAX_TITLE: Final = 120
_CHECK_LABELS: Final = {
    "patch_guards": "Deterministic patch guards",
    "originating_rule": "Originating rule re-run on patched file",
    "new_findings": "No new findings at or above threshold",
}


def _clean(text: str, limit: int) -> str:
    kept = "".join(ch for ch in text if ch.isprintable() or ch == "\n")
    # Zero-width joiner after "@" stops GitHub user/team mentions; "<" stops raw HTML.
    kept = kept.replace("@", "@​").replace("<", "&lt;")
    if len(kept) > limit:
        kept = kept[: limit - 1].rstrip() + "…"
    return kept


def _acceptance(remediation: Remediation) -> str:
    # The worker's auto-accept records no human decider (quick 261209-x2e). The FK is also
    # SET NULL when a user is deleted, so the wording claims only what is recorded.
    if remediation.decided_by is None:
        return "accepted by platform policy; no operator review is recorded"
    return "reviewed and accepted by an operator"


def build_title(finding: Finding) -> str:
    title = f"fix(security): {finding.rule_id} in {finding.file_path}"
    return _clean(title, _MAX_TITLE).replace("\n", " ")


def build_pr_body(remediation: Remediation, finding: Finding) -> str:
    end = remediation.edit_end_line or remediation.edit_start_line
    lines = [
        "## Security remediation",
        "",
        f"- **Finding:** `{_clean(finding.rule_id, 80)}` ({finding.severity}) "
        f"{_clean(finding.rule_name, 200)}",
        f"- **Location:** `{_clean(finding.file_path, 300)}` line {finding.line}",
        f"- **Edited lines:** {remediation.edit_start_line}-{end}",
        f"- **Scanned commit:** `{remediation.commit_sha}`",
        f"- **Reviewed diff sha256:** `{remediation.diff_sha256}`",
        "",
        f"### Explanation (AI-generated, {_acceptance(remediation)})",
        "",
    ]
    explanation = _clean(
        remediation.explanation or "No explanation was provided.", _MAX_EXPLANATION
    )
    lines.extend(f"> {line}" if line else ">" for line in explanation.split("\n"))
    lines += ["", "### Static checks", ""]
    parsed = parse_checks(remediation.checks)
    for check in parsed.checks if parsed is not None else []:
        result = check.result.upper()
        if check.name == "originating_rule" and check.result == "not_applicable":
            # AI-detected finding: no deterministic rule exists to confirm the issue is gone.
            result = "NOT VERIFIED (no deterministic rule exists for this AI-detected finding)"
        lines.append(f"- {_CHECK_LABELS.get(check.name, check.name)}: **{result}**")
    lines += [
        "",
        f"> **Not sandbox-validated.** {VALIDATION_NOTICE} The checks above are static only.",
        "",
        "Opened by AI Security Control Plane. It merges only when an operator presses Merge.",
    ]
    return "\n".join(lines)
