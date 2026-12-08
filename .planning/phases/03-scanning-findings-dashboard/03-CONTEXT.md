# Phase 3: Scanning & Findings Dashboard — Context

**Gathered:** 2026-12-08 from the operator's "Implement the Security Scanning Engine" request plus follow-up decisions.
**Requirements:** SCAN-01..04, FIND-01..03, plus the minimal worker subset of PIPE-01..03 (Phase 2 pipeline plans were not built).
**Prerequisite:** quick task 261208-n6d (Phase 1 review criticals: commit-before-response, dead-cookie redirect loop, AI key/base_url binding) must be complete before execution starts.

## Operator request (verbatim scope)

Implement: secure repository acquisition; full repository scanning; incremental scanning using before/after commit SHAs; changed-file identification; scanner execution; finding normalization; finding persistence in PostgreSQL; scan history; scan status tracking; scan report generation.

Findings include: rule ID, severity, file path, line number, description, evidence, remediation suggestion, commit SHA, scan timestamp, finding status.

Pipeline: Repository → Acquire Code → Full or Incremental Scan → Normalize Findings → Store Results → Update Dashboard.
Use a simple background worker; display Pending / Running / Completed / Failed. Avoid a complex distributed orchestration system. Do not claim semantic SAST if the engine is regex rules. Test full scans, incremental scans, scanner failures and finding persistence.

Reuse (refactor only where needed): `reference/Pre-Prod-Orchestrator/scanner/` (rule engine, rules, findings, diff parser, report builder) and the diff capture in `reference/Pre-prod-tester/scripts/capture-diff.py`. `reference/` is read-only — copy and refactor into `platform/backend`, never edit it.

## Locked decisions

**D-01 Worker (operator-approved):** PostgreSQL job queue, no Celery/Redis. Scans are claimed with `SELECT ... FOR UPDATE SKIP LOCKED` by a separate `aiscp worker` process (new CLI subcommand + `platform/scripts/run-worker.{sh,ps1}`). Lease/heartbeat column; a job whose lease expired (worker crash) is recovered on the next poll (re-queued while attempts < max, else failed with reason "worker lost"). Per-scan wall-clock timeout. Graceful shutdown on SIGINT/SIGTERM (finish or release the current job). Write ADR `docs/adr/0006-postgres-job-queue.md` (deviation from the Celery default in CLAUDE.md; rationale: single-user MVP, Postgres is the source of truth, Celery has no Windows worker support). Never run scans in the API process.

**D-02 Scan status:** persisted states `pending`, `running`, `completed`, `failed` (the four the operator asked to display). Additionally store `error_count` / per-file error summary so a completed scan that skipped unreadable files shows "Completed — N files skipped" (covers SCAN-03's completed-with-errors without a fifth state). Cancellation is out of scope (record as deferred). A failed or crashed scan is never shown as "0 findings": its findings count is null and the UI shows the failure reason. Every transition has a timestamp; failure reasons are redacted, non-leaking text.

**D-03 Trigger dedupe:** at most one active (pending or running) scan per repository, enforced with a partial unique index; a second trigger returns the existing active scan (409 or 200 with the existing scan — document which).

**D-04 Secure acquisition (worker only):**
- Clone URL must pass Phase 2 `validate_github_clone_url`; repository must have `can_read`.
- `git` runs via `subprocess` with an argv list (no shell), `GIT_TERMINAL_PROMPT=0`, `GIT_ASKPASS` unset, `GIT_LFS_SKIP_SMUDGE=1`, `core.hooksPath` pointed at an empty dir, `protocol.allow=never` + `protocol.https.allow=always`, no submodules, no `--recurse`.
- The PAT is provided only via an HTTP `Authorization` extra header passed through `GIT_CONFIG_COUNT/GIT_CONFIG_KEY_n/GIT_CONFIG_VALUE_n` environment variables — never in argv, the URL, `.git/config`, logs or error text. Captured git stderr is redacted before storing/logging.
- Work dir from `tempfile.mkdtemp()` outside OneDrive; always removed in `finally`. Fetch only what is needed (`--filter=blob:none` partial clone or `fetch --depth` of the target SHAs); check out the exact commit SHA (full scans pin the default-branch head SHA resolved at start).
- Limits: clone/fetch timeout, max repository size, max files, max file size (from scanning preferences, Phase 1 D-23), skip binaries and symlinks (never follow symlinks outside the work tree). Repository code is only read as text — never executed, imported or built.

**D-05 Incremental scans:** inputs are `before_sha` (default: the repository's last completed scan SHA) and `after_sha` (default: current default-branch head). Changed files from `git diff --name-status -z --no-renames before after` (or with rename detection, documented). Added/modified files are scanned in full (not just added lines — so fingerprints match full scans); deleted files' open findings become `removed`. If `before_sha` is missing, unknown, or not an ancestor of `after_sha`, fall back to a full scan and record `fallback_reason`. Fix the reference `diff_parser` bugs on the way (`lstrip("b/")` strips characters, not a prefix; `CalledProcessError` swallowed into "no changes").

**D-06 Scanner engine (honest naming):** port the reference regex rule engine + rule set into `aiscp/scanning/` with types/tests. It is a **pattern-matching (regex) rule engine**, documented as such in code, API (`scanner: "aiscp-pattern-rules"`, `engine_version`, `ruleset_hash`), UI and docs — never "SAST" or "semantic analysis". Rules carry id, CWE, category, name, severity, file-extension scope, description, remediation. Review and fix rules that obviously misfire; drop LLM-related code from the reference (AI is Phase 4). A rule/engine exception on one file is recorded as a per-file error and does not erase other results; an engine-level crash fails the scan.

**D-07 Findings and normalization:** fields: rule_id, severity, file_path, line, end_line, title/description, evidence (redacted snippet), remediation, commit_sha (of the scan that observed it), first_seen_scan/at, last_seen_scan/at, status, fingerprint, scanner, organization_id, repository_id. Fingerprint = sha256 over (repository, rule_id, file_path, normalized matched line content) — stable across line shifts; occurrence index disambiguates identical lines in one file. Secret-category rules store masked evidence only (never the raw value), checked by a canary test. All evidence goes through `redact_text` too.

**D-08 Finding lifecycle (minimal FIND-03):** `open`, `fixed` (no longer seen in a later full scan or in a changed file of an incremental scan), `reopened` (seen again after fixed), `removed` (file deleted), `ignored` (human only, reason required, via API). The worker never sets or clears `ignored`. Each transition writes a finding history row.

**D-09 Persistence and history:** new Alembic migration 0003 (scans, findings, finding history, scan file errors) with naming-convention constraint names via `op.f()`, CHECK constraints for status/severity enums, `organization_id` on every table, indexes for the dashboard filters. Repository `last_scan_status/last_scanned_at/last_scanned_sha` updated on completion (Phase 2 columns). Scan history = list of scans per repository with counts by severity, new/fixed counts, duration, trigger type (full/incremental), SHAs.

**D-10 Report generation:** generated on demand from PostgreSQL (no object storage yet): `GET /api/v1/scans/{id}/report` returns a JSON report (scan metadata, engine/ruleset, summary counts, findings with redacted evidence); optional Markdown via `?format=markdown`. No secrets in reports (canary test).

**D-11 API:** protected routes only (`protected_router`, tenant-scoped): trigger scan (`POST /api/v1/repositories/{id}/scans` with `mode: full|incremental`, optional `before_sha`/`after_sha` validated as 40-hex), list scans per repository, get scan, get report, list findings (filters: repository, severity, status, rule, new-in-scan; paginated), get finding with history, set/unset ignored with reason. Services never commit; routes commit (after the commit-before-response fix). Audit events for scan triggered/completed/failed and finding ignored/unignored (extend the audit action CHECK in migration 0003).

**D-12 Live dashboard:** polling, not SSE (SSE/PIPE-04 deferred): TanStack Query `refetchInterval` while a scan is pending/running, stopping when terminal. Enable the existing disabled "Run scan" buttons (repositories list + detail), show scan status badges (Pending/Running/Completed/Failed), scan history on the repository detail page, a Findings page replacing the placeholder with filters kept in the URL and a finding detail view, and dashboard counts. Follow the Phase 1 UI-SPEC design system and the 02-02 patterns; no fake functionality; no new npm packages without operator approval.

## Testing required (operator)

Full scan, incremental scan (including fallback), scanner failures (engine crash, git failure, timeout, worker crash/lease recovery), finding persistence (dedupe, fingerprint stability across line shifts, lifecycle transitions), plus: secret canary in findings/reports/logs/errors, tenant isolation, PAT never in argv/env leaks to logs/.git/config, concurrent trigger dedupe, path traversal/symlink handling. Use local throwaway git repositories created in tests (`git init` in tmp) instead of GitHub for acquisition tests; mock only the GitHub API/clone source boundary.

## Deferred

SSE live logs (PIPE-04), cancellation, generic multi-stage pipeline engine, webhooks/push-triggered scans, third-party scanners (Semgrep/Gitleaks/OSV), object storage for reports, AI analysis (Phase 4).
