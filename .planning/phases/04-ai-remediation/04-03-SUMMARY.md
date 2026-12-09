---
phase: 04-ai-remediation
plan: 03
subsystem: remediation
tags: [ai-remediation, patch-guards, diff, static-rescan, security]
requires:
  - 04-01 (codes.py reason codes / check enums, remediation_* settings)
  - 04-02 (PromptWindow, RemediationProposal; consumed structurally via Protocols)
provides:
  - aiscp.remediation.guards (check_target_path, decode_original, apply_and_guard, GuardLimits, GuardOk, GuardRejected, DecodedOriginal, WindowLike, ProposalLike)
  - aiscp.remediation.diff (build_unified_diff, diff_sha256, DiffTooLarge, DiffEmpty)
  - aiscp.remediation.rescan (static_rescan -> checks JSON v1)
  - tests/unit/remediation/golden/simple.diff (shared with the 04-07 frontend diff parser)
affects:
  - 04-04+ worker / API (calls these pure functions; maps DiffTooLarge -> size_limit, DiffEmpty -> no_op)
tech-stack:
  added: []
  patterns: [pure functions with typing.Protocol structural inputs, first-failure-wins guard ordering, multiset diff of rule matches]
key-files:
  created:
    - platform/backend/src/aiscp/remediation/guards.py
    - platform/backend/src/aiscp/remediation/diff.py
    - platform/backend/src/aiscp/remediation/rescan.py
    - platform/backend/tests/unit/remediation/test_guards.py
    - platform/backend/tests/unit/remediation/test_diff.py
    - platform/backend/tests/unit/remediation/test_rescan.py
    - platform/backend/tests/unit/remediation/golden/simple.diff
  modified: []
decisions:
  - "Static re-scan threshold is Settings.remediation_new_finding_fail_severity (default low): any new low+ match fails new_findings; info matches are listed but informational"
  - "Engine error, file time budget, deadline expiry and shutdown (ScanAborted) all yield failed for originating_rule and new_findings, never passed"
  - "originating_rule is not_applicable when the rule does not cover the file type (no meaningful check possible), in addition to LLM findings and unknown rule ids"
  - "Diff display normalises all line terminators to LF; an ending-only change renders empty and raises DiffEmpty (caller maps to no_op)"
metrics:
  duration: ~35m
  completed: 2026-12-09
  tasks: 2
  files: 7
---

# Phase 4 Plan 03: Patch Guards, Platform Diff and Static Re-scan Summary

Pure, deterministic output side of AI remediation: patch guards classify every unsafe proposal with one specific reason code and splice accepted ones while keeping line endings and the BOM; the platform (not the model) builds a git-style unified diff with a sha256; an in-process regex-only re-scan reports honest passed/failed/not_applicable results in the versioned checks JSON.

## What was built

**guards.py (AI-03)**
- `check_target_path`: `validate_repo_path` failure, symlink (120000), submodule (160000) or non-blob -> `path_escape`; `remediation_denied_paths` glob match -> `path_denied`. Intended as a pre-flight check before any model call.
- `decode_original`: wraps `decode_blob`; too_large/binary/not_utf8 -> `size_limit`/`binary_file`/`non_utf8`; records the BOM that `decode_blob` strips.
- `apply_and_guard`: ordered guards (documented in the module docstring): path_mismatch, window range, finding adjacency, redacted_range, redaction_placeholder, non_utf8, size_limit (replacement **bytes** against `max_replacement_bytes` and changed-line count), apply_mismatch (end past EOF or window digest mismatch), size_limit on patched bytes (BOM included), no_op. The parser's 65536-char cap from 04-02 is only an outer bound; the stricter byte limit is enforced here.
- Splice: inserted lines use line `start`'s terminator (or the file's first newline style if `start` is the unterminated last line); the last inserted line takes line `end`'s terminator, so an unterminated final line stays unterminated.
- `WindowLike` / `ProposalLike` Protocols; a test confirms the real `PromptWindow` and `RemediationProposal` satisfy them (and that a masked hardcoded-secret finding line itself may be replaced).

**diff.py (AI-02)**
- `build_unified_diff(path, original, patched, *, max_bytes)`: `difflib.unified_diff` with `a/`/`b/` headers and 3 context lines, terminators normalised to LF, `\ No newline at end of file` after unterminated final lines, `DiffTooLarge` over `max_bytes`, `DiffEmpty` when the display is identical.
- `diff_sha256`: lowercase hex sha256 of the UTF-8 diff.
- Golden fixture `golden/simple.diff` is compared byte-for-byte (read in binary). It intentionally has no blank context lines (blank context lines are a single space, which editors that strip trailing whitespace would destroy). The repo's `.gitattributes` (`* text=auto eol=lf`) keeps it LF on checkout, and the test asserts no `\r`.

**rescan.py (VAL-03)**
- `static_rescan(...)` returns `{"schema_version": 1, "static_only": true, "notice": VALIDATION_NOTICE, "threshold_severity", "checks": [patch_guards, originating_rule, new_findings]}` per the 04-01 shape.
- originating_rule: re-runs only that rule on the full patched file; any match within `[edit_start - near, max(new_end_line, edit_start) + near]` -> failed (line = first match); else passed (line = edit_start).
- new_findings: multiset difference of `(rule_id, stripped line text)` patched minus original; all new matches listed `{rule_id, severity, line}`; failed when any reaches `threshold_severity`.
- Invalid `threshold_severity` / `finding_severity` raises `ValueError` (fail fast instead of silently comparing).

## Verification

| Command | Result |
|---------|--------|
| `uv run pytest tests/unit/remediation -q` | 158 passed |
| `uv run mypy src/aiscp/remediation tests/unit/remediation` | no issues (18 files) |
| `uv run ruff check src/aiscp/remediation tests/unit/remediation` | all checks passed |
| `grep "open(\|subprocess\|logging\|_log\." guards.py` | no matches |
| `grep "subprocess\|exec(\|eval(\|import_module\|advisory" rescan.py` | no matches |
| `bash platform/scripts/backend-gates.sh` | exit 0, 1446 passed |

Every rejected reason code except `schema_invalid` is produced by at least one test in test_guards.py (asserted by `test_every_rejected_code_except_schema_invalid_is_covered`). Engine error (exploding pattern), expired deadline and stop signal each yield `failed` for both re-scan checks.

## TDD Gate Compliance

- Task 1: RED `59d0c21` (test) -> GREEN `6803900` (feat)
- Task 2: RED `5327532` (test) -> GREEN `261c77f` (feat)
No refactor commits were needed.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Correctness] `DiffEmpty` for display-identical diffs**
- **Found during:** Task 2
- **Issue:** Because the display normalises line terminators, a patch that only changes line endings would yield an empty diff string that could be stored and shown as a "proposal".
- **Fix:** `build_unified_diff` raises `DiffEmpty`; the caller should map it to `no_op`.
- **Files:** diff.py, test_diff.py. **Commit:** 261c77f

**2. [Rule 2 - Honesty] `originating_rule` not_applicable when the rule does not cover the file's extension**
- **Issue:** A rule that does not apply to the path would return no matches and be reported `passed` with no meaningful check performed.
- **Fix:** reported as `not_applicable`. **Commit:** 261c77f

**3. [Rule 1 - Bug] Deadline expiry raises `ScanAborted` rather than returning an error result**
- **Issue:** `Deadline.check()` raises `ScanAborted`; it is not a `FileScanResult.error`.
- **Fix:** `rescan._scan` catches `ScanAborted` and maps it (like `result.error`) to `failed`. **Commit:** 261c77f

**4. Golden fixture content** uses no blank context lines (see above) after the first draft lost the single-space blank-context lines when written. Not a behavior change.

Also: `apply_and_guard` defensively treats `start > end` as `range_outside_window` (the 04-02 parser already rejects it as schema_invalid).

## Notes for later plans

- Worker must call `check_target_path` before the model call, build `GuardLimits` from `remediation_max_changed_lines`, `remediation_max_replacement_bytes`, `remediation_max_file_bytes`, map `DiffTooLarge` -> `size_limit` with `remediation_max_diff_bytes`, map `DiffEmpty` -> `no_op`, and create the re-scan `Deadline` (e.g. now + 10 s, `should_stop` tied to the stop event).
- If the worker wants shutdown to requeue instead of storing a failed check, it must check its stop event itself after `static_rescan` returns; `static_rescan` reports an abort as `failed`.
- Pure deletion at the unterminated last line leaves the previous line's terminator, so the file then ends with a newline (visible in the diff).

## Known Stubs

None.

## Self-Check: PASSED

- FOUND: guards.py, diff.py, rescan.py, test_guards.py, test_diff.py, test_rescan.py, golden/simple.diff
- FOUND commits: 59d0c21, 6803900, 5327532, 261c77f
