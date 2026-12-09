# 0008. AI remediation pipeline: deterministic guards, static re-scan, no sandbox

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Phase 4 adds AI-assisted fixes for findings. The operator can request a fix for an open finding,
review a proposed single-file patch, and accept, dismiss or regenerate it. The constraints from
`CLAUDE.md` govern the design:

- Repository content and model output are untrusted input.
- The deterministic orchestrator owns state transitions; the model only ever proposes.
- Untrusted code never runs in the API or worker process.
- A validation step must never report success when nothing meaningful ran.
- The provider key is decrypted only inside the backend service that calls the provider.

The original blueprint envisioned sandbox execution of proposed changes. Docker sandbox
validation for remediations is deferred: it is **Planned (V2-08)**, not implemented in Phase 4.

## Decision

1. **A parallel remediation queue, not a generalized job queue (Implemented).**
   `aiscp.worker.remediation_queue.RemediationQueue` is a separate class over the
   `remediations` table with the same PostgreSQL `FOR UPDATE SKIP LOCKED` semantics as ADR 0006
   (claim, lease, heartbeat, recovery, fenced release). `worker/queue.py` (`JobQueue`) is
   unchanged, so the scan path keeps its exact behaviour while the new job table gets its own
   lease settings. One worker process runs both job kinds through
   `aiscp.worker.main.run_loop`, which evaluates every worker's `run_once()` each cycle and waits
   only when neither found work, so neither scans nor remediations starve the other. `--once`
   runs one cycle of both.

2. **Strict model output contract; the platform builds the diff (Implemented).**
   The model reply must be one JSON object parsed by `aiscp.remediation.proposal.parse_proposal`
   with strict types and `extra="forbid"`: `file_path`, inclusive `start_line`/`end_line`
   (ordered, `start_line >= 1`), `replacement` (bounded text, never a diff), `explanation`, and
   optional `confidence`/`notes`. There is no status or approval field, and extra keys are
   rejected, so the model cannot smuggle an approval into the pipeline. Malformed replies map to
   `schema_invalid` with no retry: the operator can regenerate. The unified diff and its
   `sha256` digest are built by the platform (`aiscp.remediation.diff`) from the original blob
   and the guarded replacement text — never taken from the model.

3. **Context policy: one file, a bounded redacted window (Implemented).**
   Only the finding's own file is read, from git objects at the finding's commit (no working
   tree). `aiscp.remediation.window.build_window` masks the **whole** file with the secret rules
   before slicing a window of `remediation_context_lines` (default **20**) around the finding
   lines, so a multi-line secret block starting above the window is still masked. The prompt
   (`aiscp.remediation.prompt`, version `2026-12-09.r1`) carries numbers, rule metadata and file
   text inside per-call nonce-delimited untrusted blocks; the model is told to treat them as data
   and ignore instructions inside them. No other file is ever shown.

4. **Deterministic patch guards, evaluated before and after the model (Implemented).**
   Pre-flight (before any model call, so a denied file costs nothing): `check_target_path`
   rejects unsafe paths, symlinks, submodules and non-blob entries (`path_escape`) and files
   matching `remediation_denied_paths` (`path_denied`). After parsing, `apply_and_guard`
   evaluates in order: `path_mismatch`, `range_outside_window` (outside the shown window, or not
   overlapping/touching the finding lines), `redacted_range` (the edit covers a masked line that
   is not one of the finding's own lines — the model never saw that content), 
   `redaction_placeholder`, `non_utf8`, `size_limit` (replacement bytes or changed-line count),
   `apply_mismatch` (edit past end of file or window digest mismatch), `size_limit` again for the
   patched file size, and finally `no_op`. Size bounds come from settings:
   `remediation_max_changed_lines` (60), `remediation_max_replacement_bytes` (8192),
   `remediation_max_file_bytes` (1000000), `remediation_max_diff_bytes` (65536);
   `remediation_max_finding_span_lines` (40) bounds the finding span that can be windowed.
   Every rejection stores a fixed reason code and no diff or explanation.

5. **Static re-scan only; honest failure semantics (Implemented).**
   After the guards accept, `aiscp.remediation.rescan.static_rescan` re-runs the deterministic
   regex rules in-process against the patched text (no import, no execution). The stored `checks`
   JSON (schema_version 1) always says `static_only: true` with the notice below, and records
   three checks: `patch_guards` (passed, because this function runs only after the guards
   accepted), `originating_rule` (the finding's rule re-run on the full patched file;
   `not_applicable` for AI-scanner findings or rules that do not cover the file type), and
   `new_findings` (multiset comparison of original vs patched matches). A new match fails the
   `new_findings` check when its severity is at or above
   `remediation_new_finding_fail_severity` (default **`low`** — stricter than the finding's own
   severity, so a fix introducing any low-or-higher issue fails; only `info` matches stay
   informational). An engine error or an aborted/deadline-cut scan is always `failed`, never
   `passed`. `remediation_rescan_near_lines` (default 3) bounds how close to the edit a
   still-matching originating rule counts as a failure.

6. **Explicitly: No sandbox or runtime validation was performed (Implemented statement;
   sandbox Planned).**
   Every view of a remediation shows that sentence — in full form next to a patch
   ("No sandbox or runtime validation was performed. This patch passed deterministic patch guards
   and a static re-scan of the changed file; it has not been run, built or exercised. Review the
   diff before accepting.") and as the one-line short form on rejected, failed and dismissed
   views. Docker sandbox validation of proposed changes is **Planned (V2-08)** and must not be
   described as present until that work lands.

7. **State machine: lowercase storage, operator-owned decisions (Implemented).**
   Statuses and reason codes are lowercase snake_case in the database and API (`queued`,
   `running`, `proposed`, `rejected`, `failed`, `accepted`, `dismissed`, `superseded`).
   `RemediationLifecycle` separates worker transitions (`start`, `requeue`, `propose`, `reject`,
   `fail`) from operator transitions (`accept`, `dismiss`, `supersede`), so model output can
   reach only proposed/rejected/failed. `superseded` is reachable only from `proposed`, when the
   operator regenerates a reviewable proposal. Accepting records an operator decision on the
   attempt; it never changes the finding's status, which stays open until a later scan re-runs.
   The API derives `accept_allowed` server-side from the stored checks JSON (a `failed` check
   blocks acceptance) and re-checks under row locks, so the client cannot self-approve.

8. **One budgeted model call per attempt; fixed-code error mapping (Implemented).**
   Each attempt makes at most one provider call inside a `CallBudget` sized by
   `remediation_ai_request_timeout_seconds` (120) within `remediation_timeout_seconds` (300,
   minus a 30 s reserve), with lease `remediation_lease_seconds` (60) and hard deadline
   `remediation_timeout_seconds + 30`. `remediation_max_job_attempts` (2) bounds lease-loss
   retries per attempt row (`worker_lost` on exhaustion) and
   `remediation_max_attempts_per_finding` (5) bounds operator-requested attempts. Provider
   failures map to fixed codes — transient/budget to `provider_timeout`, auth/request errors
   (including client construction) to `provider_error`, malformed provider responses to
   `schema_invalid`, unconfigured AI to `ai_not_configured`, unreadable source to
   `source_unavailable`, unexpected errors to `internal_error` — with only the exception class
   name logged, never its text. Shutdown during a call releases the attempt back to `queued`
   without consuming an attempt. The terminal write is fenced on the lease
   (`status`, `lease_owner`, `attempts` must still match).

9. **Test-only fake provider (Implemented, test infrastructure).**
   `aiscp.devtools.fake_remediation_llm` provides a deterministic fake client for browser E2E.
   It is enabled only by `remediation_test_fake_llm`, which shares the ADR 0006 guard: startup
   fails unless the environment is not production and the database name ends in `_test` or
   `_e2e`. Attempts it produces are labelled `test-fake` / `fake-remediation-1`, never the
   configured provider, and the fake never reads the provider key.

10. **Automatic generation after scans (Implemented, quick task 261209-aut).** When a scan
    completes, the same finalize transaction queues a proposal attempt for each finding that is
    new or reopened in that scan — no operator request needed. The queueing is always on but
    bounded: at most `remediation_auto_max_per_scan` (default 25) per scan, highest severities
    first, and only when an AI provider and key are configured and the repository token can
    read the repo. It skips denied paths, findings with an active attempt, findings whose
    current attempt awaits operator review or was accepted, and findings at the per-finding
    attempt cap. Auto-queued attempts record `requested_by = null` and an audit metadata
    `trigger: scan_auto`. The manual request endpoint remains in use for Regenerate; the
    dashboard no longer offers a manual "Propose fix" action.

## Alternatives considered

- **Generalizing `JobQueue` over both tables:** Rejected. The two job kinds have different
  lifecycles, settings and terminal writes; a parallel class keeps the proven scan path byte-for-
  byte untouched at the cost of some duplicated claim logic.
- **Letting the model emit a unified diff:** Rejected. A model-supplied diff cannot be checked
  against line guards as reliably as a bounded line-range replacement, and its digest would
  attest to text the platform never constructed.
- **Sandbox validation in Phase 4:** Deferred to V2-08 (see §6). The static re-scan gives useful
  evidence (originating rule gone, no new findings) without executing untrusted code; it must
  never be presented as execution.

## Consequences

- **Positive:** Every proposal carries full provenance (source commit, file, blob SHA, provider,
  model, prompt version, window/edit ranges, diff + sha256, explanation, checks JSON) and an
  honest static-only disclose. A rejected or failed attempt stores no diff or explanation, so
  there is nothing for a downstream step to mistake for an approved patch.
- **Negative:** One model call and no retry on malformed output means regeneration is manual.
  The window policy means a fix needing context beyond ±20 lines or a multi-file change cannot
  be proposed.
- **Phase 5 consumption contract (Implemented inputs for Phase 5):** pull-request creation will
  consume `diff`, `diff_sha256`, the `checks` JSON at schema_version 1 (`static_only`, notice,
  `threshold_severity`, per-check results), and the provenance columns listed above. Only
  `accepted` attempts whose checks contain no `failed` result are eligible inputs; Phase 5 must
  keep the no-sandbox disclosure on anything it publishes from Phase 4 data until V2-08 lands.

## Status of implementation

- **Implemented:** remediation queue and worker (04-05, 04-06), guards/diff/re-scan modules
  (04-02..04-04), API request/review endpoints, dashboard card (04-07, 04-08), guarded fake
  provider and Playwright journey (04-09). Covered by unit, integration, API, component and
  browser tests; the full operator journey runs against the fake provider, so behaviour against
  a live provider is unverified until an operator runs a real proposal.
- **Planned (V2-08):** Docker sandbox validation of proposed patches.
- **Deferred:** multi-file fixes, retry-on-malformed-output, advisory LLM re-checks.

## Testing

- Backend gates (`backend-gates.sh`), frontend gates (`frontend-gates.sh`) and the full-stack
  browser run (`e2e.sh`/`e2e.ps1`, including `e2e/remediation.spec.ts`) cover this pipeline.
  The E2E worker runs with `AISCP_REMEDIATION_TEST_FAKE_LLM=true` against the `_e2e` database
  only.
