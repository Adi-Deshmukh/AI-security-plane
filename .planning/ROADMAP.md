# Roadmap: AI Security Control Plane

## Overview

The MVP moves in dependency order from a secure foundation to the full detection-to-PR path. Phase 1 builds the foundation that every later phase relies on: configuration, logging, errors, health, single-user auth, encrypted settings and the Next.js shell. Retrofitting these trust boundaries later would be expensive. Phase 2 connects GitHub repositories and sets up the deterministic, Postgres-backed pipeline and worker core. Phase 3 adds full and incremental scanning and the findings dashboard. Phase 4 adds AI fix proposals guarded by deterministic patch checks and a static re-scan (the Docker sandbox is deferred to v2, operator decision 2026-12-09). Phase 6 adds opt-in GitHub Actions diff scanning. Phase 5 publishes validated, human-approved remediations as draft pull requests. Merging stays a manual action on GitHub.

## Phases

**Phase Numbering:**
- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

- [ ] **Phase 1: Application Foundation** - Backend skeleton, config, logging, errors, health, single-user auth, encrypted settings and the Next.js shell, with the frontend and backend wired together
- [ ] **Phase 2: GitHub Repositories & Pipeline Core** - Register GitHub repositories with the PAT and run long work in workers under a persistent, deterministic pipeline state machine with live logs
- [ ] **Phase 3: Scanning & Findings Dashboard** - Full and incremental scans with honest outcomes and stable fingerprints, plus a filterable findings dashboard with lifecycle
- [x] **Phase 4: AI Remediation** - Schema-checked AI fix proposals as untrusted patches, guarded deterministically, statically re-scanned and reviewed by the operator (Docker sandbox deferred to v2) (completed 2026-12-09)
- [ ] **Phase 5: Remediation Pull Requests** - An operator-approved remediation becomes an idempotent draft PR carrying the static re-scan evidence and a "not sandbox-validated" disclosure
- [ ] **Phase 6: CI Scan Automation** - After the initial scan, an opt-in GitHub Actions workflow scans every push/PR diff in the runner; the platform imports the results

## Phase Details

### Phase 1: Application Foundation
**Goal**: The operator can run the platform locally, log in securely, and manage GitHub, AI and scanning settings through a real web shell, with secrets that are never exposed
**Mode:** mvp
**Depends on**: Nothing (first phase)
**Requirements**: PLAT-01, PLAT-02, PLAT-03, PLAT-04, PLAT-05, PLAT-06, PLAT-07, PLAT-08, AUTH-01, AUTH-02, AUTH-03, AUTH-04, AUTH-05, AUTH-06, AUTH-07, AUTH-08, SET-01, SET-02, SET-03, SET-04, SET-05, SET-06, SET-07, UI-01, UI-02, UI-03, UI-04, UI-05
**Success Criteria** (what must be TRUE):
  1. The operator can start Postgres with one compose command and the backend with migrations applied. The backend refuses to start when a required setting is missing and names the setting without printing its value. `/api/v1/health/live` and `/api/v1/health/ready` report real liveness, database status and migration-at-head status.
  2. After creating the admin account through the CLI, the operator can log in through the web UI and stay logged in across a browser refresh. They can log out, which revokes the session. Repeated failed logins trigger a lockout. Every non-public API route returns 401 without a session, and every write request without a valid Origin and CSRF token is rejected. A test that enumerates all routes verifies this.
  3. On the Settings page, the operator can save, replace and remove a GitHub PAT and an AI provider key, and set the model, base URL and scanning preferences. Afterwards the page shows only configured or not-configured status and timestamps. A secret that can no longer be decrypted shows a "re-enter required" state, and every credential change and login appears in the audit log.
  4. A canary secret stored through Settings never shows up in any API response, error body, log line or the browser DOM. API errors come back as consistent problem documents with a request ID and no stack traces or echoed input.
  5. The authenticated shell shows sidebar navigation (Dashboard, Repositories, Findings, Pipelines, Settings). The dashboard shows real backend health and settings status, and the unbuilt pages are clearly labelled placeholders. The frontend talks to the backend only through the same-origin `/api` proxy. ruff, mypy --strict, pytest on real Postgres, `alembic check` and the frontend lint, typecheck and tests each run with one command and fail on any error.
**Plans**: 10 plans in 7 waves
Plans:
- [x] 01-01-PLAN.md — Compose Postgres 18, backend scaffold, fail-fast config, gate script (W1)
- [x] 01-02-PLAN.md — Structured logging + redaction, problem+json errors, request ID, create_app (W2)
- [x] 01-03-PLAN.md — Full Phase 1 schema, Alembic migration, seeded org, append-only audit (W2)
- [x] 01-04-PLAN.md — Identity services: argon2id, lockout, sessions, CSRF tokens, create-admin CLI (W3)
- [x] 01-06-PLAN.md — SecretBox AES-GCM + write-only settings services (W3)
- [x] 01-05-PLAN.md — Auth/health HTTP API, Origin + CSRF, deny-by-default route test (W4)
- [x] 01-07-PLAN.md — Settings API + canary-secret test (W5)
- [x] 01-08-PLAN.md — Next.js shell: login, sidebar, health dashboard, placeholders, frontend gates (W5)
- [x] 01-09-PLAN.md — Settings page + dashboard configuration card (W6)
- [x] 01-10-PLAN.md — Full-stack e2e (proxy smoke + Playwright DOM canary), ADRs 0001-0005, operator walkthrough (W7)
**UI hint**: yes

### Phase 2: GitHub Repositories & Pipeline Core
**Goal**: The operator can connect several GitHub repositories, and long-running work runs in workers under a persistent, deterministic pipeline the operator can watch live
**Mode:** mvp
**Depends on**: Phase 1
**Requirements**: REPO-01, REPO-02, REPO-03, REPO-04, PIPE-01, PIPE-02, PIPE-03, PIPE-04
**Success Criteria** (what must be TRUE):
  1. The operator can verify the stored GitHub token and see the authenticated login, token type and expiry. An invalid or expired token produces a clear, non-leaking error.
  2. The operator can browse accessible GitHub repositories, register several as projects (keyed by provider repository ID), see per project whether the token allows read (scan) and write (PR), and remove a project.
  3. A triggered pipeline job runs in a separate worker process, never in the API process. Its stages, state transitions, timestamps, retry counts, timeouts and failure reasons persist across a worker or API restart.
  4. Triggering the same project, commit and pipeline type twice (including concurrently) produces one unit of work, not two.
  5. The operator can open the Pipelines page and watch stage progress and redacted logs update live, without refreshing.
**Plans**: 2 repository-management plans complete (`02-01`, `02-02`); pipeline plans (`PIPE-01..04`) pending
**UI hint**: yes

### Phase 3: Scanning & Findings Dashboard
**Goal**: The operator can scan registered repositories fully or incrementally and triage trustworthy, deduplicated findings in one dashboard
**Mode:** mvp
**Depends on**: Phase 2
**Requirements**: SCAN-01, SCAN-02, SCAN-03, SCAN-04, FIND-01, FIND-02, FIND-03
**Success Criteria** (what must be TRUE):
  1. The operator can run a full scan of a project's default branch pinned to an exact commit SHA. They can then run an incremental scan that covers only the commits since the last scanned SHA, and it falls back to a full scan when history has diverged.
  2. Each scan ends as Completed, Completed-with-errors, Failed or Cancelled. A crashed or timed-out scanner is never shown as "0 findings".
  3. Re-scanning after unrelated lines shift does not duplicate or reopen existing findings, because fingerprints are stable. Detected secret values never appear in stored findings or the UI.
  4. The operator can filter findings across projects by project, severity, status, scanner and new-in-scan, with the filters kept in the URL. They can open a finding to see its location, rule, redacted evidence and history.
  5. The operator can move findings through Open, Fixed, Ignored (reason required), Reopened and Removed, and only a human action can set Ignored.
**Plans**: 11 plans in 5 waves (`03-01`..`03-10` complete, `03-11` automated gates complete; awaiting Task 3 real-GitHub operator verification)
Plans:
- [x] 03-01-PLAN.md — Settings (worker limits, guarded clone-source override) + scans/findings models + migration (`0004_scans_findings`) (W1)
- [x] 03-02-PLAN.md — Pure regex pattern-rule engine, file selection, normalization/fingerprints/secret masking (W1)
- [x] 03-03-PLAN.md — Secure git acquisition: hardened runner, PAT via env header, pinned fetch, changed files, no working tree (W1)
- [x] 03-04-PLAN.md — Port + review reference rule set with examples; ReDoS latency harness (W2)
- [x] 03-05-PLAN.md — Scan trigger/dedupe service, scan lifecycle, finding reconciler (W2)
- [x] 03-06-PLAN.md — DB-free scan pipeline: full/incremental/fallback, limits, clone-source selection (W3)
- [x] 03-07-PLAN.md — Scans/findings/report API, ignore/unignore, canary + tenant tests, OpenAPI regen + table component (W3)
- [x] 03-08-PLAN.md — Postgres job-queue worker: SKIP LOCKED, leases, recovery, timeout, fencing, `aiscp worker`, run scripts (W4)
- [x] 03-09-PLAN.md — Frontend: Run scan, status polling, scan history (W4)
- [x] 03-10-PLAN.md — Frontend: Findings page with URL filters, detail + ignore, dashboard card, honest labels (W4)
- [ ] 03-11-PLAN.md — E2E with fixture repo + worker, Playwright flow, ADR 0006, README; operator check on real GitHub (W5, automated Tasks 1-2 passed; awaiting Task 3 operator verify)
**UI hint**: yes

### Phase 4: AI Remediation
**Goal**: The operator can get an AI-proposed fix for a finding, see it pass deterministic patch guards and a static re-scan, and accept, reject or regenerate it
**Mode:** mvp
**Depends on**: Phase 3
**Requirements**: AI-01, AI-02, AI-03, AI-04, VAL-03
**Scope note**: VAL-01/VAL-02 Docker sandbox deferred to v2 as V2-08 (operator decision 2026-12-09)
**Success Criteria** (what must be TRUE):
  1. The operator can request an AI fix for a finding and receive a diff with an explanation. Only minimal, redacted repository content is sent to the model, and the resulting patch artifact records its source SHA, model, prompt version and digest.
  2. Malformed model output, and any patch that escapes the repository, touches denied paths, exceeds size limits or fails to apply cleanly, is rejected with a visible reason rather than shown as a usable fix.
  3. The operator can review the diff and explanation and accept, reject or regenerate the proposal.
  4. The originating deterministic rule is re-run on the patched file content, with no repository code executed, and the result is shown as PASSED, FAILED or NOT_APPLICABLE. LLM-originated findings get NOT_APPLICABLE for the deterministic re-run, and any LLM re-check is labelled advisory only.
  5. The UI and the stored artifact state explicitly that no sandbox or runtime validation was performed. Nothing is labelled "validated" or "tested".
**Plans**: 10 plans in 6 waves
Plans:
- [x] 04-01-PLAN.md — Remediation contract: enums (lowercase), `remediations` table + migration 0007 (audit CHECK widened), lifecycle, `remediation_*` settings (W1)
- [x] 04-02-PLAN.md — Pure input side: redacted context window, hardened prompt, strict proposal parser (W2)
- [x] 04-03-PLAN.md — Pure output side: deterministic patch guards, platform-built diff + sha256, static re-scan (W2)
- [x] 04-04-PLAN.md — API slice: request/regenerate (cap), list/get, accept/dismiss; tenant-scoped, CSRF, audited (W2)
- [x] 04-05-PLAN.md — Worker infrastructure: parallel RemediationQueue (SKIP LOCKED/lease/fencing) + single-blob git reader (W2)
- [x] 04-06-PLAN.md — RemediationWorker pipeline + alternating `aiscp worker` loop; backend happy-path slice test (W3)
- [x] 04-07-PLAN.md — Frontend data layer + leaf components: hooks/polling, reason copy, status badge, unified diff, checks list, notice (W3)
- [x] 04-08-PLAN.md — AI Fix Proposal card on finding detail: states, actions, dialogs, history (W4)
- [x] 04-09-PLAN.md — Guarded test-only fake remediation LLM + Playwright propose/review/accept journey (W5)
- [x] 04-10-PLAN.md — ADR 0008 + operator visual sign-off (W6, checkpoint)
**UI hint**: yes

### Phase 5: Remediation Pull Requests
**Goal**: An accepted, statically re-scanned remediation reaches GitHub as a reviewable draft PR only after the operator approves it explicitly, and the platform never merges
**Mode:** mvp
**Depends on**: Phase 4
**Requirements**: PR-01, PR-02, PR-03
**Success Criteria** (what must be TRUE):
  1. The operator must explicitly approve before a PR is opened. Only accepted remediations whose static re-scan did not FAIL can be published.
  2. On approval, the platform creates a remediation branch from a fresh base and opens a draft PR whose body contains the static re-scan evidence and a clear "not sandbox-validated" disclosure. It never force-pushes, and retrying a failed or interrupted publish never creates a duplicate branch or PR.
  3. The operator can see the PR link and its current status in the dashboard. Merging is possible only on GitHub, by a human.
**Plans**: TBD
**UI hint**: yes

### Phase 6: CI Scan Automation
**Goal**: After a repository's initial full scan, the operator can turn on automation that scans every push and pull-request diff in GitHub Actions, and see those results in the dashboard
**Mode:** mvp
**Depends on**: Phase 3
**Scope note**: Built after Phase 5 by operator choice (2026-12-09)
**Requirements**: CI-01, CI-02, CI-03, CI-04
**Success Criteria** (what must be TRUE):
  1. An "Automate" action appears only after a completed full scan. It opens a PR, never a direct push, that adds the workflow and a vendored deterministic diff scanner. The workflow uses `pull_request` (never `pull_request_target`), least-privilege permissions, SHA-pinned actions and no secrets.
  2. On push and PR the runner scans only the diff with the deterministic rules, posts or updates a single PR comment, and uploads a JSON result artifact. Secret values are masked in every output.
  3. The platform polls the Actions API and imports each completed run's artifact as an incremental scan for that head SHA. Imports are idempotent per run ID, and the artifact is treated as untrusted (schema-validated, size-capped).
  4. The operator sees the automation state (setup PR open / active / disabled) and CI scan results, and can disable automation.
**Plans**: TBD
**UI hint**: yes

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Application Foundation | 10/10 | Complete | 2026-12-08 |
| 2. GitHub Repositories & Pipeline Core | 2/TBD | In progress (Repositories complete; Pipelines pending) | - |
| 3. Scanning & Findings Dashboard | 10/11 | Verifying (`03-11` Task 3 operator real-GitHub check pending) | - |
| 4. AI Remediation | 10/10 | Complete   | 2026-12-09 |
| 5. Remediation Pull Requests | 0/TBD | Not started | - |
| 6. CI Scan Automation | 0/TBD | Not started | - |
