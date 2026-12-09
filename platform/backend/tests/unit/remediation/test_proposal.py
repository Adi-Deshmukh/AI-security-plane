"""Strict parser for the model's remediation reply (plan 04-02, AI-02)."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from aiscp.remediation.codes import RemediationReasonCode
from aiscp.remediation.proposal import ProposalInvalid, RemediationProposal, parse_proposal

VALID: dict[str, Any] = {
    "file_path": "src/app.py",
    "start_line": 50,
    "end_line": 51,
    "replacement": "cur.execute('SELECT * FROM t WHERE id = %s', (uid,))\n",
    "explanation": "Use a parameterized query.",
    "confidence": "high",
    "notes": "Callers unchanged.",
}


def _with(**changes: Any) -> str:
    data = dict(VALID)
    data.update(changes)
    return json.dumps(data)


def test_valid_json_parses() -> None:
    result = parse_proposal(json.dumps(VALID))
    assert isinstance(result, RemediationProposal)
    assert result.start_line == 50
    assert result.end_line == 51
    assert result.confidence == "high"


def test_optional_fields_may_be_omitted() -> None:
    data = {k: v for k, v in VALID.items() if k not in {"confidence", "notes"}}
    result = parse_proposal(json.dumps(data))
    assert isinstance(result, RemediationProposal)
    assert result.confidence is None
    assert result.notes is None


def test_empty_replacement_allowed_for_deletion() -> None:
    assert isinstance(parse_proposal(_with(replacement="")), RemediationProposal)


def test_markdown_fenced_json_accepted() -> None:
    raw = "```json\n" + json.dumps(VALID) + "\n```"
    assert isinstance(parse_proposal(raw), RemediationProposal)
    raw_plain = "  ```\n" + json.dumps(VALID) + "\n```  "
    assert isinstance(parse_proposal(raw_plain), RemediationProposal)


def test_proposal_is_frozen() -> None:
    result = parse_proposal(json.dumps(VALID))
    assert isinstance(result, RemediationProposal)
    with pytest.raises(ValueError, match="frozen"):
        result.start_line = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(_with(approved=True), id="extra-key"),
        pytest.param(_with(status="accepted"), id="smuggled-status"),
        pytest.param(_with(start_line="5"), id="string-int"),
        pytest.param(_with(start_line=5.0), id="float-int"),
        pytest.param(_with(start_line=True), id="bool-int"),
        pytest.param(_with(start_line=52, end_line=51), id="start-after-end"),
        pytest.param(_with(start_line=0, end_line=1), id="start-zero"),
        pytest.param(_with(explanation=""), id="empty-explanation"),
        pytest.param(_with(replacement="x" * 65537), id="replacement-too-long"),
        pytest.param(_with(explanation="x" * 8001), id="explanation-too-long"),
        pytest.param(_with(notes="x" * 2001), id="notes-too-long"),
        pytest.param(_with(file_path=""), id="empty-path"),
        pytest.param(_with(confidence="certain"), id="bad-confidence"),
        pytest.param(_with(replacement=None), id="null-replacement"),
        pytest.param(json.dumps([VALID]), id="top-level-array"),
        pytest.param("I fixed it: change line 50.", id="not-json"),
        pytest.param("", id="empty"),
        pytest.param("[" * 100_000 + "]" * 100_000, id="deeply-nested"),
        pytest.param('{"file_path": "a", ', id="truncated"),
        pytest.param(
            json.dumps({k: v for k, v in VALID.items() if k != "replacement"}),
            id="missing-replacement",
        ),
    ],
)
def test_invalid_replies_are_schema_invalid(raw: str) -> None:
    result = parse_proposal(raw)
    assert isinstance(result, ProposalInvalid)
    assert result.code == RemediationReasonCode.SCHEMA_INVALID


def test_deeply_nested_object_is_schema_invalid() -> None:
    raw = '{"a":' * 100_000 + "1" + "}" * 100_000
    result = parse_proposal(raw)
    assert isinstance(result, ProposalInvalid)


def test_invalid_result_carries_no_model_text() -> None:
    marker = "MODEL-TEXT-CANARY-123"
    result = parse_proposal(_with(confidence=marker))
    assert isinstance(result, ProposalInvalid)
    assert marker not in repr(result)
    assert marker not in str(result)
    assert [f.name for f in dataclasses.fields(result)] == ["code"]
