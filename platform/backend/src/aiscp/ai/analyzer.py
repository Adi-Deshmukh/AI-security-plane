"""Grounded LLM analysis of a single source file (quick task 261209-0o7, ADR 0007).

Model output is untrusted. Every reported item is validated individually with a strict schema and
then grounded deterministically against the file (review WR-06):

* the cited lines must exist and the whitespace-normalized evidence quote must appear in the
  cited lines (a +-1 line window is tolerated only for multi-line evidence that spills over);
* the evidence must carry at least ``MIN_EVIDENCE_CHARS`` non-space characters that are not
  redaction markers, and markers must not make up most of it;
* the primary line (the line that anchors the fingerprint and the FIXED check) must lie inside
  the cited range.

Anything else is discarded and counted, never coerced.

Hint verdicts (review CR-03): a "rejected" verdict never removes the regex finding. It is
returned as a bounded, secret-masked reason that the worker appends to the regex finding's
description. A "confirmed" verdict produces an ``aiscp-llm`` finding whose severity is never
lower than the regex rule's severity.
"""

from __future__ import annotations

import dataclasses
import json
import re
import secrets
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aiscp.ai.client import CallBudget, LLMClient, LLMMalformedResponseError
from aiscp.ai.prompt import ALLOWED_CATEGORIES, SYSTEM_PROMPT, build_user_prompt
from aiscp.ai.redact import (
    TRUNCATED_MARKER,
    clean_model_text,
    mask_prompt_lines,
    redacted_fragments,
)
from aiscp.ai.types import LLM_SCANNER_NAME
from aiscp.core.redaction import REDACTED
from aiscp.scanner.normalize import (
    NormalizedFinding,
    bound_evidence,
    compute_fingerprint,
    evidence_line_key,
    normalize_evidence_line,
)
from aiscp.scanner.types import SEVERITY_ORDER, RawMatch, Rule, SeverityName

MAX_FINDINGS_PER_FILE: Final = 50
MAX_LINE_SPAN: Final = 200
GROUNDING_WINDOW: Final = 1
MIN_EVIDENCE_CHARS: Final = 12
REJECT_REASON_MAX: Final = 300
_TITLE_MAX: Final = 200
_TEXT_MAX: Final = 2000

_WS_RE: Final = re.compile(r"\s+")
_CWE_RE: Final = re.compile(r"CWE-[0-9]{1,5}")
_FENCE_RE: Final = re.compile(r"^```(?:json)?[ \t]*\n(.*?)\n?```$", re.DOTALL)
_SEVERITIES: Final = frozenset(get_args(SeverityName))
_CATEGORIES: Final = frozenset(ALLOWED_CATEGORIES)
_MARKERS: Final = (REDACTED, TRUNCATED_MARKER.strip())


class _ReportedFinding(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    title: str = Field(min_length=1, max_length=_TITLE_MAX)
    category: str = Field(max_length=64)
    cwe: str | None = Field(default=None, max_length=16)
    severity: str = Field(max_length=16)
    start_line: int
    end_line: int
    evidence: str = Field(max_length=1000)
    description: str = Field(default="", max_length=_TEXT_MAX)
    remediation: str = Field(default="", max_length=_TEXT_MAX)


class _HintVerdict(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")
    hint_id: str = Field(max_length=16)
    verdict: Literal["confirmed", "rejected"]
    reason: str | None = Field(default=None, max_length=_TEXT_MAX)


@dataclass(frozen=True, slots=True)
class FileAnalysis:
    findings: tuple[NormalizedFinding, ...]
    confirmed_hint_ids: frozenset[str]
    rejected_hint_ids: frozenset[str]
    unanswered_hint_ids: frozenset[str]
    findings_reported: int
    findings_rejected: int
    # hint id -> fingerprint of the aiscp-llm finding created from that confirmed hint. Absent
    # when the hint finding was deduplicated into a model-reported finding.
    hint_finding_fps: Mapping[str, str] = field(default_factory=dict)
    # hint id -> masked, bounded model reason for a "rejected" verdict (may be empty).
    rejected_hint_reasons: Mapping[str, str] = field(default_factory=dict)


class _Malformed(Exception):
    pass


def build_prompt_lines(text: str, secret_rules: Sequence[Rule]) -> tuple[str, ...]:
    """Masked, numbered-line view sent to the provider (see ``aiscp.ai.redact``)."""
    return mask_prompt_lines(text, secret_rules)


def _norm(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def _non_space(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def _evidence_is_substantial(evidence: str) -> bool:
    """At least ``MIN_EVIDENCE_CHARS`` real characters, and not mostly redaction markers."""
    stripped = evidence
    for marker in _MARKERS:
        stripped = stripped.replace(marker, "")
    real = _non_space(stripped)
    return real >= MIN_EVIDENCE_CHARS and real * 2 >= _non_space(evidence)


def _parse_top(raw: str) -> tuple[list[Any], list[Any]]:
    body = raw.strip()
    fenced = _FENCE_RE.match(body)
    if fenced is not None:
        body = fenced.group(1)
    try:
        data = json.loads(body)
    except ValueError, RecursionError:
        raise _Malformed from None
    if not isinstance(data, dict):
        raise _Malformed
    findings = data.get("findings")
    verdicts = data.get("hint_verdicts", [])
    if not isinstance(findings, list) or not isinstance(verdicts, list):
        raise _Malformed
    return findings, verdicts


class FileAnalyzer:
    """Sends one file to the LLM and returns only grounded, validated findings."""

    def __init__(
        self,
        client: LLMClient,
        *,
        secret_rules: Sequence[Rule],
        min_severity: SeverityName,
    ) -> None:
        self._client = client
        self._secret_rules = tuple(secret_rules)
        self._min_rank = SEVERITY_ORDER.index(min_severity)

    def _clean(self, text: str, limit: int, fragments: frozenset[str]) -> str:
        return clean_model_text(text, self._secret_rules, limit, fragments)

    def _request(self, user: str, budget: CallBudget) -> tuple[list[Any], list[Any]]:
        # Both attempts share ``budget``: the malformed retry cannot extend the time limit.
        for attempt in range(2):
            raw = self._client.complete_json(system=SYSTEM_PROMPT, user=user, budget=budget)
            try:
                return _parse_top(raw)
            except _Malformed:
                if attempt == 1:
                    raise LLMMalformedResponseError() from None
        raise LLMMalformedResponseError()  # pragma: no cover - loop always returns or raises

    def analyze(
        self,
        repository_id: uuid.UUID,
        path: str,
        text: str,
        hints: Sequence[tuple[str, RawMatch]],
        *,
        budget: CallBudget,
    ) -> FileAnalysis:
        """Analyze ``text``. Raises ``LLMError`` subclasses; auth errors are not retried here."""
        raw_lines = text.splitlines()
        prompt_lines = build_prompt_lines(text, self._secret_rules)
        fragments = redacted_fragments(text, self._secret_rules)
        user = build_user_prompt(path, prompt_lines, hints, secrets.token_hex(8))
        items, verdict_items = self._request(user, budget)

        reported = len(items)
        rejected = max(0, reported - MAX_FINDINGS_PER_FILE)
        findings: dict[str, NormalizedFinding] = {}
        sites: dict[tuple[str, int], str] = {}
        occurrences: Counter[tuple[str, str]] = Counter()

        def add(
            *,
            rule_id: str,
            line_no: int,
            end_line: int,
            title: str,
            category: str,
            cwe: str | None,
            severity: SeverityName,
            description: str,
            remediation: str,
        ) -> str | None:
            if SEVERITY_ORDER.index(severity) < self._min_rank:
                return None
            existing_fp = sites.get((rule_id, line_no))
            if existing_fp is not None:
                # Same site already reported: keep one finding, never with a lower severity.
                current = findings[existing_fp]
                if SEVERITY_ORDER.index(severity) > SEVERITY_ORDER.index(current.severity):
                    findings[existing_fp] = dataclasses.replace(current, severity=severity)
                return None
            raw_line = raw_lines[line_no - 1]
            normalized = normalize_evidence_line(raw_line, self._secret_rules)
            occ = occurrences[(rule_id, normalized)]
            occurrences[(rule_id, normalized)] += 1
            fingerprint = compute_fingerprint(repository_id, rule_id, path, normalized, occ)
            if fingerprint in findings:
                return None
            sites[(rule_id, line_no)] = fingerprint
            findings[fingerprint] = NormalizedFinding(
                fingerprint=fingerprint,
                rule_id=rule_id,
                rule_name=title,
                category=category,
                cwe=cwe,
                severity=severity,
                scanner=LLM_SCANNER_NAME,
                file_path=path,
                line=line_no,
                end_line=max(end_line, line_no),
                description=description,
                # The masked prompt view: a line inside a private-key block or with a secret
                # match is stored as [REDACTED], exactly as the provider saw it (CR-01).
                evidence=bound_evidence(prompt_lines[line_no - 1]),
                remediation=remediation,
                evidence_key=evidence_line_key(raw_line, self._secret_rules),
            )
            return fingerprint

        for item in items[:MAX_FINDINGS_PER_FILE]:
            grounded = self._ground(item, prompt_lines)
            if grounded is None:
                rejected += 1
                continue
            parsed, primary = grounded
            add(
                rule_id=f"llm:{parsed.cwe or parsed.category}",
                line_no=primary,
                end_line=parsed.end_line,
                title=self._clean(parsed.title, _TITLE_MAX, fragments) or "LLM-reported issue",
                category=parsed.category,
                cwe=parsed.cwe,
                severity=cast(SeverityName, parsed.severity),  # validated in _ground
                description=self._clean(parsed.description, _TEXT_MAX, fragments),
                remediation=self._clean(parsed.remediation, _TEXT_MAX, fragments),
            )

        known_ids = {hint_id: match for hint_id, match in hints}
        verdicts: dict[str, _HintVerdict] = {}
        for raw_verdict in verdict_items:
            try:
                verdict = _HintVerdict.model_validate(raw_verdict)
            except ValidationError:
                continue
            if verdict.hint_id in known_ids and verdict.hint_id not in verdicts:
                verdicts[verdict.hint_id] = verdict

        hint_finding_fps: dict[str, str] = {}
        rejected_reasons: dict[str, str] = {}
        for hint_id, match in hints:
            answer = verdicts.get(hint_id)
            if answer is None:
                continue
            if answer.verdict == "rejected":
                rejected_reasons[hint_id] = " ".join(
                    self._clean(answer.reason or "", REJECT_REASON_MAX, fragments).split()
                )
                continue
            rule = match.rule
            fp = add(
                rule_id=f"llm:{rule.cwe or rule.category.value}",
                line_no=match.line,
                end_line=match.line,
                title=rule.name,
                category=rule.category.value,
                cwe=rule.cwe,
                severity=rule.severity,
                description=rule.description,
                remediation=rule.remediation,
            )
            if fp is not None:
                hint_finding_fps[hint_id] = fp

        confirmed = frozenset(h for h, v in verdicts.items() if v.verdict == "confirmed")
        rejected_hints = frozenset(h for h, v in verdicts.items() if v.verdict == "rejected")
        return FileAnalysis(
            findings=tuple(findings.values()),
            confirmed_hint_ids=confirmed,
            rejected_hint_ids=rejected_hints,
            unanswered_hint_ids=frozenset(known_ids) - confirmed - rejected_hints,
            findings_reported=reported,
            findings_rejected=rejected,
            hint_finding_fps=hint_finding_fps,
            rejected_hint_reasons=rejected_reasons,
        )

    def _ground(
        self, item: object, prompt_lines: Sequence[str]
    ) -> tuple[_ReportedFinding, int] | None:
        try:
            parsed = _ReportedFinding.model_validate(item)
        except ValidationError:
            return None
        n = len(prompt_lines)
        start, end = parsed.start_line, parsed.end_line
        if not (1 <= start <= end <= n) or end - start > MAX_LINE_SPAN:
            return None
        if parsed.severity not in _SEVERITIES or parsed.category not in _CATEGORIES:
            return None
        if parsed.cwe is not None and _CWE_RE.fullmatch(parsed.cwe) is None:
            return None
        evidence = _norm(parsed.evidence)
        if not _evidence_is_substantial(evidence):
            return None
        cited = _norm(" ".join(prompt_lines[start - 1 : end]))
        if evidence not in cited:
            lo, hi = max(1, start - GROUNDING_WINDOW), min(n, end + GROUNDING_WINDOW)
            if evidence not in _norm(" ".join(prompt_lines[lo - 1 : hi])):
                return None
        first_ev_line = next(
            (_norm(part) for part in parsed.evidence.splitlines() if _norm(part)), evidence
        )
        for line_no in range(start, end + 1):
            if first_ev_line in _norm(prompt_lines[line_no - 1]):
                return parsed, line_no
        # The evidence starts outside the cited range: the model did not cite its own quote.
        return None
