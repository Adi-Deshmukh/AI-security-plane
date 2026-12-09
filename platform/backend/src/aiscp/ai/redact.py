"""Secret removal for everything that crosses the LLM boundary (review CR-01, ADR 0007).

Two directions:

* Outbound (``mask_prompt_lines``): the numbered file view sent to the provider. A whole line is
  replaced with ``[REDACTED]`` when any secret rule matches it, and every line of a PEM/PGP
  private-key block (``BEGIN ... PRIVATE KEY`` through the matching ``END`` line, or to the end of
  the file when unterminated) is replaced too. Per-span masking is not enough: the
  ``SEC-PRIVATE-KEY`` rule only matches the header, so the base64 body lines would otherwise be
  sent verbatim. The line count never changes, so grounding against line numbers still works.
* Inbound (``clean_model_text``): model-written text (title, description, remediation, hint
  reasons) stored in findings. The same masking is applied, so a line of model text that matches a
  secret rule or sits inside a private-key block is replaced before storage.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Final

from aiscp.core.redaction import REDACTED, redact_text
from aiscp.scanner.engine import MAX_LINE_CHARS
from aiscp.scanner.normalize import mask_secrets
from aiscp.scanner.types import Rule

TRUNCATED_MARKER: Final = " [TRUNCATED]"
_MIN_FRAGMENT_CHARS: Final = 8

# Covers PRIVATE KEY, RSA/DSA/EC/OPENSSH/ENCRYPTED PRIVATE KEY and PGP PRIVATE KEY BLOCK.
_PEM_BEGIN: Final = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY[A-Z0-9 ]{0,20}-----")
_PEM_END: Final = re.compile(r"-----END [A-Z0-9 ]{0,40}PRIVATE KEY[A-Z0-9 ]{0,20}-----")


def _masked_lines(text: str, secret_rules: Sequence[Rule]) -> list[str | None]:
    """Per line: ``None`` when the whole line must be redacted, else the line itself."""
    out: list[str | None] = []
    in_block = False
    for line in text.splitlines():
        if in_block:
            out.append(None)
            if _PEM_END.search(line) is not None:
                in_block = False
            continue
        begin = _PEM_BEGIN.search(line)
        if begin is not None:
            out.append(None)
            if _PEM_END.search(line, begin.end()) is None:
                in_block = True
            continue
        head = line[:MAX_LINE_CHARS]
        if mask_secrets(head, secret_rules) != head:
            out.append(None)
            continue
        out.append(line)
    return out


def mask_prompt_lines(text: str, secret_rules: Sequence[Rule]) -> tuple[str, ...]:
    """Masked view of every line, numbered like the regex engine (``str.splitlines``).

    Only the first ``MAX_LINE_CHARS`` characters of a line are kept, so a longer line is cut to
    that prefix plus a marker. The suffix (never secret-scanned) is never sent.
    """
    result: list[str] = []
    for line in _masked_lines(text, secret_rules):
        if line is None:
            result.append(REDACTED)
            continue
        masked = redact_text(line[:MAX_LINE_CHARS])
        result.append(masked + TRUNCATED_MARKER if len(line) > MAX_LINE_CHARS else masked)
    return tuple(result)


def redacted_fragments(text: str, secret_rules: Sequence[Rule]) -> frozenset[str]:
    """Stripped text of every file line that ``mask_prompt_lines`` redacts whole.

    The model never sees these lines; scrubbing them from model text anyway is defence in depth.
    Very short fragments are ignored so ordinary words are not masked.
    """
    raw = text.splitlines()
    return frozenset(
        raw[i].strip()[:MAX_LINE_CHARS]
        for i, line in enumerate(_masked_lines(text, secret_rules))
        if line is None and len(raw[i].strip()) >= _MIN_FRAGMENT_CHARS
    )


def clean_model_text(
    text: str,
    secret_rules: Sequence[Rule],
    limit: int,
    fragments: frozenset[str] = frozenset(),
) -> str:
    """Secret-free, bounded copy of model-written text, safe to store in a finding."""
    for fragment in sorted(fragments, key=len, reverse=True):
        text = text.replace(fragment, REDACTED)
    lines = mask_prompt_lines(text, secret_rules)
    return "\n".join(lines).strip()[:limit]
