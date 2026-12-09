---
phase: 04-ai-remediation
plan: 02
subsystem: backend/remediation
tags: [remediation, ai, prompt-injection, redaction, schema, pure-functions]
requires:
  - aiscp.ai.redact.mask_prompt_lines
  - aiscp.ai.prompt.sanitize_prompt_path
  - aiscp.remediation.codes.RemediationReasonCode.SCHEMA_INVALID (04-01)
provides:
  - aiscp.remediation.window (build_window, PromptWindow, WindowError)
  - aiscp.remediation.prompt (REMEDIATION_PROMPT_VERSION, REMEDIATION_SYSTEM_PROMPT, build_remediation_prompt)
  - aiscp.remediation.proposal (RemediationProposal, ProposalInvalid, parse_proposal)
affects:
  - 04-06 worker (composes window -> prompt -> LLM -> parse_proposal; maps WindowError codes to apply_mismatch / size_limit)
  - 04-09 fake test provider (parses the verbatim "Finding lines: {line}-{end_line}" line)
tech-stack:
  added: []
  patterns:
    - "Mask the whole file before slicing so PEM block state above the window is preserved"
    - "Unmasked window lines kept in a repr=False field for worker-internal use only"
    - "Per-call nonce markers; untrusted metadata JSON-quoted inside a marker block"
    - "Strict pydantic (strict=True, extra=forbid, frozen) for model output; all failures -> schema_invalid with no model text"
key-files:
  created:
    - platform/backend/src/aiscp/remediation/window.py
    - platform/backend/src/aiscp/remediation/prompt.py
    - platform/backend/src/aiscp/remediation/proposal.py
    - platform/backend/tests/unit/remediation/test_window.py
    - platform/backend/tests/unit/remediation/test_prompt.py
    - platform/backend/tests/unit/remediation/test_proposal.py
  modified: []
decisions:
  - "WindowError also covers finding_line < 1, end_line < line and an empty file (all finding_line_out_of_range)"
  - "Editable range is stated in the system prompt as '[start, end]' and in the user prompt as 'Editable range: start-end'; 'Finding lines: a-b' is the first user-prompt line"
  - "Secrets rotation instruction is appended to the system prompt only when category == 'secrets'"
  - "Field length limits are module constants in proposal.py (65536/8000/2000/1024); the stricter configurable remediation_max_replacement_bytes is enforced later by the patch guards, not the parser"
metrics:
  duration: ~20 min
  completed: 2026-12-09
  tasks: 2
  files: 6
---

# Phase 4 Plan 02: Remediation window, prompt and proposal parser Summary

Pure input/output side of AI remediation: a whole-file-masked context window of one file around the finding (real `splitlines()` numbering, sha256 of the original window), a nonce-delimited hardened remediation prompt that reuses `ai/prompt.sanitize_prompt_path`, and a strict `extra="forbid"` parser that maps any malformed model reply to `schema_invalid`.

## What was built

- **`window.py`**: `build_window(text, *, finding_line, finding_end_line, context_lines, max_span_lines, secret_rules) -> PromptWindow`. Calls `mask_prompt_lines` on the full text, then slices `[start-1:end]` with `start = max(1, line - ctx)` and `end = min(total, end_line + ctx)`. `masked_lines` lists absolute line numbers whose shown text differs (redacted, generically redacted or truncated). `original_lines` is `field(repr=False)`. Typed `WindowError(code)` is either `finding_line_out_of_range` or `finding_span_too_large`.
- **`prompt.py`**: `REMEDIATION_PROMPT_VERSION = "2026-12-09.r1"`, `REMEDIATION_SYSTEM_PROMPT`, and `build_remediation_prompt(...) -> (system, user)`. The finding metadata is a `json.dumps` object inside `UNTRUSTED_FINDING_{nonce}`. The path is passed through `sanitize_prompt_path` and JSON-quoted inside `UNTRUSTED_PATH_{nonce}`. Window lines appear as `"{n:>6}| {masked}"` with real file numbers inside `UNTRUSTED_FILE_{nonce}`, which is the last block. The system prompt states the editable range, bans `[REDACTED]`/`[TRUNCATED]` in the output, forbids diffs and lists the exact schema keys.
- **`proposal.py`**: `RemediationProposal` (`strict=True, extra="forbid", frozen=True`, bounded fields, `start_line <= end_line` validator), `ProposalInvalid(code=SCHEMA_INVALID)` as a slotted frozen dataclass with only `code`, and `parse_proposal(raw)`. The parser unwraps one fence and catches `ValueError`/`RecursionError` and `ValidationError`. There is no retry and nothing is logged.

## Verification

- `uv run pytest tests/unit/remediation -q`: 78 passed (19 window, 13 prompt, 25 proposal plus the 04-01 lifecycle tests).
- `uv run pytest tests/unit -q`: 1038 passed. The 1 warning is the existing Starlette `httpx` deprecation in fastapi.testclient.
- `uv run mypy src tests`: no issues in 189 files. `ruff check src tests` and `ruff format --check .` are clean.
- Acceptance greps: `mask_prompt_lines(text, ...)` is called on the full text in window.py; `repr=False` is on `original_lines`; `extra="forbid"` is in proposal.py; there is no `def sanitize_prompt_path` in remediation/prompt.py; `REMEDIATION_PROMPT_VERSION` is present.
- The integration/DB part of `backend-gates.sh` was not re-run, because this plan changes no DB, migration or route code.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Correctness] Extra range validation in build_window**
- **Found during:** Task 1
- **Issue:** The plan only specified `line > total` as out of range. A finding line of 0 or less, an `end_line` before `line`, an `end_line` past EOF and an empty file would have produced a wrong or empty window.
- **Fix:** All of these raise `WindowError("finding_line_out_of_range")`. Tests were added.
- **Commit:** 4d9e4a5

**2. [Rule 1 - Test hygiene] Test file fixes during GREEN**
- A literal U+2028 in a test string was replaced with an escape so ruff passes. The frozen-assignment test uses `# type: ignore[misc]` because mypy correctly flags the read-only property. Line endings were normalised to LF. These changes were folded into the feat commit 51ad573.

## TDD Gate Compliance

- Task 1: RED `0748bbf` test(04-02), then GREEN `4d9e4a5` feat(04-02).
- Task 2: RED `705f63d` test(04-02), then GREEN `51ad573` feat(04-02).
- No refactor commits were needed.

## Known Stubs

None. These are pure library functions. They are not wired into the worker yet; that is 04-06.

## Threat Flags

None. No new network, auth, file or schema surface. T-04-06 to T-04-10 are mitigated as planned and covered by tests: injection line and guessed closing marker, PEM above the window, inline AWS key, `original_lines` absent from repr, extra/approval keys rejected, deep nesting yields `schema_invalid`.

## Requirements

AI-01 and AI-02 are only partly delivered: input minimisation and the output schema are done, but they are not yet used end to end. They stay Pending for phase verification.

## Self-Check: PASSED

- All 6 created files exist.
- Commits 0748bbf, 4d9e4a5, 705f63d and 51ad573 are present in `git log`.
