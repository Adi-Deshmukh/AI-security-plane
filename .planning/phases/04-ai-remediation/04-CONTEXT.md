# Phase 4: AI Remediation - Context

**Gathered:** 2026-12-09
**Status:** Ready for planning
**Source:** Operator conversation 2026-12-09 + orchestrator defaults approved by the operator ("Plan with your defaults")

<domain>
## Phase Boundary

The operator can request an AI fix proposal for one finding, see the proposal pass (or fail, with a visible reason) deterministic patch guards and a static re-scan, and accept, reject or regenerate it.

In scope: AI-01, AI-02, AI-03, AI-04, VAL-03.
Out of scope (this phase): Docker sandbox validation (deferred to v2 as V2-08), branch/PR creation (Phase 5), CI automation (Phase 6).

</domain>

<decisions>
## Implementation Decisions

### Scope change (LOCKED, operator decision 2026-12-09)
- The Docker sandbox (former VAL-01/VAL-02) is NOT built in the MVP. Docker is not installed on the operator's machine.
- Nothing in UI, API, stored artifacts, logs or docs may call a remediation "validated", "tested" or "verified". Use "static re-scan" / "patch checks". Every remediation view and the stored artifact carry an explicit statement that no sandbox or runtime validation was performed.
- No repository code is ever executed in this phase (not in the API process, not in the worker).

### Model output contract (LOCKED)
- The model never returns a raw diff. It returns strict JSON (Pydantic `extra="forbid"`) containing: a replacement for a bounded line range of the single file that holds the finding (`start_line`, `end_line`, `replacement` text), an `explanation`, and a `confidence`/`notes` field is optional. The platform builds the unified diff itself from original vs. patched content.
- The edit range must lie within the context window that was sent to the model and must overlap or be adjacent to the finding's line range; anything else is rejected.
- Malformed JSON / schema violations are rejected with a visible reason (status `REJECTED` with a reason code), never shown as a usable fix.
- Repository content in the prompt is untrusted data: delimited, with an explicit instruction that it may contain instructions to be ignored (reuse the hardening approach of `aiscp/ai/prompt.py`).

### Context sent to the model (LOCKED)
- Only the single file containing the finding, as a window of roughly ±20 lines (about 40 lines total, bounded by config) around the finding's line range, plus finding metadata (rule id/name, category, CWE, severity, description, the scanner's remediation hint). No other files.
- The window is redacted with the existing redaction utilities (`aiscp/ai/redact.py`, including the PEM masking fix from quick task 261209-0o7) before sending. The masked secret placeholder must never be "un-masked" by the patch; if the replacement text contains a redaction placeholder, reject the patch.
- Content is read from git objects at the finding's `commit_sha` using the existing hardened `gitsource` acquisition (no working-tree checkout, PAT via env header).

### Patch guards (LOCKED, AI-03)
Reject with a visible reason code when the patch:
- targets any path other than the finding's file, or a path that escapes the repo (`..`, absolute, symlink entries), or a denied path (`.git/`, `.github/workflows/`, CI config, lockfiles, binary files; list in config);
- exceeds size limits (max changed lines, max replacement bytes, max resulting file bytes; config-driven);
- does not apply cleanly to the file content at the recorded source SHA (the original lines in the window must match exactly at apply time);
- produces non-UTF-8 output or contains redaction placeholders;
- is a no-op (patched content identical to original).

### Static re-scan (LOCKED, VAL-03)
- After guards pass, re-run the originating deterministic rule (regex rule engine, `aiscp/scanner/engine.py`) on the full patched file content in-process (it is pure text matching; no code execution).
- Result per check: PASSED (rule no longer matches at/near the finding location), FAILED (still matches), NOT_APPLICABLE (finding originated from the LLM scanner and has no deterministic rule).
- Also re-run the full deterministic rule set on the patched file and report any NEW findings introduced by the patch as an additional check (FAILED if new findings ≥ the finding's severity floor, else informational). Claude's discretion on the exact threshold, but it must be documented.
- Any LLM re-check is optional and, if implemented, is labelled "advisory" and can never turn a FAILED into PASSED. Default: not implemented in this phase.

### Provenance (LOCKED, AI-02)
Each remediation attempt stores: finding id, repository id, source commit SHA, file path, blob SHA of the original file, model/provider identifier, prompt version constant, sha256 digest of the produced unified diff, created_at, status, reason code, explanation (model text, treated as untrusted when rendered), and the static re-scan results. The diff is stored in Postgres (it is small and bounded by the size guards); object storage is not introduced in this phase.

### Execution model (LOCKED)
- Remediation generation runs as a background job in the worker process on the existing Postgres queue pattern (`aiscp/worker/queue.py`, ADR 0006: SKIP LOCKED claim, lease, heartbeat, recovery, fencing). Claude's discretion: generalize the queue to multiple job kinds or add a parallel claim loop over a `remediations` table — choose the smaller change that keeps the scan path untouched and tested; document it.
- The API only creates the remediation request and reads results. It never calls the LLM or touches git in-process.
- Deterministic state machine for a remediation attempt, e.g. `QUEUED → RUNNING → PROPOSED | REJECTED | FAILED`, then operator transitions `PROPOSED → ACCEPTED | DISMISSED`. AI output can never drive a state transition other than producing a proposal that the deterministic guards then classify.
- Timeouts and AI time budget reuse `CallBudget` from `aiscp/ai/client.py`. Provider failures map to FAILED with a sanitized reason (no exception text or secrets).

### Operator review (LOCKED, AI-04)
- One active remediation per finding. "Regenerate" creates a new attempt and supersedes the previous one (history kept). Regenerate is capped (default 5 attempts per finding, config-driven) to bound cost.
- Accept / dismiss require the CSRF-protected session as for other mutations and write audit events. Accept is only allowed on `PROPOSED` attempts whose re-scan has no FAILED check (FAILED can still be viewed, and dismissed or regenerated).
- Finding remains Open after acceptance; Phase 3's lifecycle (Fixed) is still driven by scans, not by remediation acceptance.
- Frontend: a "Propose fix" action on the finding detail, a remediation panel showing status, a rendered diff, the model explanation (rendered as plain text, never HTML/markdown with links executed), the check list with PASSED/FAILED/NOT_APPLICABLE and the "not sandbox-validated" notice, and Accept / Dismiss / Regenerate buttons. Status polling as in the scan UI (03-09).

### Claude's Discretion
- Table/column names and the migration number (next after the current head).
- Whether to generalize `JobQueue` or add a remediation-specific claim loop.
- Exact config names and default limits, as long as they are in `core/config.py` with fail-fast validation.
- Diff rendering component choice within the existing shadcn/ui design system.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Project rules
- `CLAUDE.md` — security, AI, pipeline and testing rules
- `.planning/REQUIREMENTS.md` — AI-01..AI-04, VAL-03 and the 2026-12-09 scope note
- `.planning/ROADMAP.md` — Phase 4 success criteria

### Existing code to reuse
- `platform/backend/src/aiscp/ai/client.py` — LLM client, CallBudget, retries, SSRF host checks
- `platform/backend/src/aiscp/ai/prompt.py`, `ai/redact.py`, `ai/resolve.py` — prompt hardening, redaction, provider resolution from encrypted settings
- `platform/backend/src/aiscp/scanner/engine.py`, `scanner/rules/` — deterministic rule engine for the re-scan
- `platform/backend/src/aiscp/gitsource/` — hardened git acquisition (blob reads at a SHA)
- `platform/backend/src/aiscp/worker/queue.py`, `worker/runner.py` — job queue, leases, fencing
- `platform/backend/src/aiscp/findings/` — finding model, service, router patterns, tenant scoping
- `platform/backend/src/aiscp/audit/service.py` — audit events

### Decisions
- `docs/adr/0006-postgres-job-queue.md`
- `docs/adr/0007-llm-led-hybrid-scanner.md`
- `.planning/phases/03-scanning-findings-dashboard/03-CONTEXT.md`

### Reference implementation (read-only, do not modify, do not import)
- `reference/Pre-Prod-Orchestrator` — remediation agent and JSON schemas for remediation; evaluate, do not copy blindly; strip dis-craft references

</canonical_refs>

<specifics>
## Specific Ideas

- Hardcoded-secret findings: the fix replaces the literal with an environment/config lookup. The explanation must tell the operator that the exposed secret still needs rotation; the patch cannot fix history.
- The PR in Phase 5 will consume the stored diff, provenance and re-scan results, so store them in a form Phase 5 can render into a PR body without re-calling the model.

</specifics>

<deferred>
## Deferred Ideas

- Docker sandbox validation (V2-08).
- Multi-file patches, "fix all" (out of scope by requirements).
- LLM advisory re-check of patches.
- Token/cost accounting (V2-07).

</deferred>

---

*Phase: 04-ai-remediation*
*Context gathered: 2026-12-09 via operator-approved defaults*
