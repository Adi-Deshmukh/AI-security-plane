"""Finding normalization, stable line-shift-proof fingerprinting and secret masking."""

import hashlib
import re
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from aiscp.core.redaction import REDACTED, redact_text
from aiscp.scanner.engine import MAX_LINE_CHARS, SCANNER_NAME
from aiscp.scanner.types import FileScanResult, Rule, SeverityName

EVIDENCE_MAX_CHARS: Final = 300
_WHITESPACE_RUN_RE: Final = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class NormalizedFinding:
    fingerprint: str
    rule_id: str
    rule_name: str
    category: str
    cwe: str | None
    severity: SeverityName
    scanner: str
    file_path: str
    line: int
    end_line: int
    description: str
    evidence: str
    remediation: str
    # sha256 of the normalized, secret-masked evidence line. Set for aiscp-llm findings only; it
    # decides their FIXED transition (quick task 261209-0o7, ADR 0007).
    evidence_key: str | None = None


def compute_fingerprint(
    repository_id: uuid.UUID,
    rule_id: str,
    file_path: str,
    normalized_line: str,
    occurrence: int,
) -> str:
    """Compute a stable SHA-256 fingerprint independent of line numbers."""
    payload = (
        f"v1\x00{repository_id}\x00{rule_id}\x00{file_path}\x00{normalized_line}\x00{occurrence}"
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not spans:
        return []
    ordered = sorted(spans)
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def mask_secrets(text: str, secret_rules: Sequence[Rule]) -> str:
    """Replace every secret-rule match span (preferring named group ``secret``) with [REDACTED]."""
    if not text or not secret_rules:
        return text
    bounded = text[:MAX_LINE_CHARS]
    suffix = text[MAX_LINE_CHARS:]
    spans: list[tuple[int, int]] = []
    for rule in secret_rules:
        for pattern in rule.patterns:
            has_secret_group = "secret" in pattern.groupindex
            for match in pattern.finditer(bounded):
                span = match.span("secret") if has_secret_group else match.span()
                if span[0] >= 0 and span[1] > span[0]:
                    spans.append(span)
    if not spans:
        return text
    parts: list[str] = []
    cursor = 0
    for start, end in _merge_spans(spans):
        parts.append(bounded[cursor:start])
        parts.append(REDACTED)
        cursor = end
    parts.append(bounded[cursor:])
    return "".join(parts) + suffix


def bound_evidence(text: str) -> str:
    cleaned = text.strip()
    if len(cleaned) <= EVIDENCE_MAX_CHARS:
        return cleaned
    return cleaned[: EVIDENCE_MAX_CHARS - 1].rstrip() + "…"


def normalize_evidence_line(line_text: str, secret_rules: Sequence[Rule]) -> str:
    """Secret-masked, credential-redacted, whitespace-collapsed form of one source line.

    This is the exact text used in fingerprints, so changing it changes every fingerprint.
    """
    masked_line = redact_text(mask_secrets(line_text, secret_rules))
    return _WHITESPACE_RUN_RE.sub(" ", masked_line).strip()


def evidence_line_key(line_text: str, secret_rules: Sequence[Rule]) -> str:
    """sha256 hex of ``normalize_evidence_line``; identifies a line independent of its number."""
    return hashlib.sha256(normalize_evidence_line(line_text, secret_rules).encode()).hexdigest()


def normalize_file_matches(
    repository_id: uuid.UUID,
    result: FileScanResult,
    *,
    secret_rules: Sequence[Rule],
) -> list[NormalizedFinding]:
    """Convert raw pattern matches into normalized, secret-free findings."""
    if result.error is not None or not result.matches:
        return []

    occurrences: Counter[tuple[str, str]] = Counter()
    findings: list[NormalizedFinding] = []
    for match in result.matches:
        masked_line = redact_text(mask_secrets(match.line_text, secret_rules))
        normalized_line = normalize_evidence_line(match.line_text, secret_rules)
        key = (match.rule.id, normalized_line)
        occ_idx = occurrences[key]
        occurrences[key] += 1

        fingerprint = compute_fingerprint(
            repository_id,
            match.rule.id,
            result.path,
            normalized_line,
            occ_idx,
        )
        evidence = bound_evidence(masked_line)
        findings.append(
            NormalizedFinding(
                fingerprint=fingerprint,
                rule_id=match.rule.id,
                rule_name=match.rule.name,
                category=match.rule.category.value,
                cwe=match.rule.cwe,
                severity=match.rule.severity,
                scanner=SCANNER_NAME,
                file_path=result.path,
                line=match.line,
                end_line=match.line,
                description=match.rule.description,
                evidence=evidence,
                remediation=match.rule.remediation,
            )
        )
    return findings
