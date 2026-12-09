"""Strict parser for the model's remediation reply (plan 04-02, AI-02).

The reply is untrusted. Anything that is not exactly the documented JSON object (extra keys,
wrong types, out-of-order range, empty explanation, oversized fields, non-JSON, pathological
nesting) maps to ``schema_invalid``. The result never carries model text or validation messages,
so nothing the model wrote can leak into logs through this path. There is no retry on malformed
output: the operator can regenerate, which keeps cost bounded.

The schema has no status or approval field, and extra keys are rejected, so the model cannot
smuggle an ``"approved": true`` into the pipeline.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from aiscp.remediation.codes import RemediationReasonCode

MAX_REPLACEMENT_CHARS: Final = 65536
MAX_EXPLANATION_CHARS: Final = 8000
MAX_NOTES_CHARS: Final = 2000
MAX_PATH_CHARS: Final = 1024

# Same fence handling as aiscp.ai.analyzer: one optional ```json fence around the whole reply.
_FENCE_RE: Final = re.compile(r"^```(?:json)?[ \t]*\n(.*?)\n?```$", re.DOTALL)


class RemediationProposal(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    file_path: str = Field(min_length=1, max_length=MAX_PATH_CHARS)
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    replacement: str = Field(max_length=MAX_REPLACEMENT_CHARS)
    explanation: str = Field(min_length=1, max_length=MAX_EXPLANATION_CHARS)
    confidence: Literal["low", "medium", "high"] | None = None
    notes: str | None = Field(default=None, max_length=MAX_NOTES_CHARS)

    @model_validator(mode="after")
    def _ordered_range(self) -> Self:
        if self.start_line > self.end_line:
            raise ValueError("start_line must not exceed end_line")
        return self


@dataclass(frozen=True, slots=True)
class ProposalInvalid:
    code: RemediationReasonCode = RemediationReasonCode.SCHEMA_INVALID


def parse_proposal(raw: str) -> RemediationProposal | ProposalInvalid:
    """Parse the model reply into a ``RemediationProposal`` or ``ProposalInvalid``."""
    body = raw.strip()
    fenced = _FENCE_RE.match(body)
    if fenced is not None:
        body = fenced.group(1)
    try:
        data = json.loads(body)
    except ValueError, RecursionError:
        return ProposalInvalid()
    if not isinstance(data, dict):
        return ProposalInvalid()
    try:
        return RemediationProposal.model_validate(data)
    except ValidationError:
        return ProposalInvalid()
