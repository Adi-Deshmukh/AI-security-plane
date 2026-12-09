# Requirements: AI Security Control Plane

**Defined:** 2026-12-08
**Core Value:** A security finding can go from detection to a validated, human-reviewed remediation pull request without the user ever trusting unverified AI output or exposing their credentials.

## v1 Requirements (MVP)

### Platform Foundation

- [x] **PLAT-01**: Operator can start PostgreSQL 18 for development and tests with one compose command; the database port is bound to 127.0.0.1 only and data lives in a named volume
- [x] **PLAT-02**: Backend refuses to start when required configuration (database URL, encryption key ring, session secret) is missing or malformed, with an error that names the setting but never prints its value
- [x] **PLAT-03**: Application-level secrets are read from environment variables / an env file that lives outside the repository; the repository only contains `.env.example`
- [x] **PLAT-04**: Database schema is created and evolved only through Alembic migrations (no `create_all`); `alembic check` passes in CI
- [x] **PLAT-05**: `GET /api/v1/health/live` reports process liveness and `GET /api/v1/health/ready` reports database connectivity and migration-at-head status without authentication and without leaking configuration
- [x] **PLAT-06**: Every API error is returned as a consistent JSON problem document (type, title, status, detail, request_id); unexpected errors return a generic 500 without stack traces or internal details; validation errors never echo submitted input
- [x] **PLAT-07**: Backend emits structured JSON logs with a request ID per request; a redaction processor removes secrets (tokens, keys, passwords, cookies, authorization headers, known key formats) from all log output including third-party loggers
- [x] **PLAT-08**: Quality gates (ruff, mypy --strict, pytest against real PostgreSQL, frontend lint/typecheck/tests) run locally with one command each and fail on any error (no `|| true`)

### Authentication (single-user)

- [x] **AUTH-01**: Operator can create the single admin account through a CLI command; the command refuses if a user already exists and rejects weak/default passwords
- [x] **AUTH-02**: Operator can log in with email and password; passwords are hashed with argon2id; login failure responses do not reveal whether the email exists
- [x] **AUTH-03**: Operator's session persists across browser refresh via a server-side session (HttpOnly, SameSite=Lax cookie; only a hash of the token stored) with idle and absolute expiry
- [x] **AUTH-04**: Operator can log out, which revokes the server-side session
- [x] **AUTH-05**: Every non-public API route rejects unauthenticated requests with 401 (deny by default, verified by a test that enumerates all routes)
- [x] **AUTH-06**: State-changing requests are rejected unless they pass an Origin allow-list check and carry a valid CSRF token
- [x] **AUTH-07**: Repeated failed logins trigger a temporary lockout
- [x] **AUTH-08**: All data is scoped to a seeded organization (hidden in the UI) so multi-tenancy can be added without schema rework

### Settings & Secrets

- [x] **SET-01**: Operator can save a GitHub personal access token; it is encrypted at rest (AES-256-GCM, versioned key ring, row-bound associated data)
- [x] **SET-02**: Operator can choose an AI provider, enter its API key, model name and (where applicable) base URL; the API key is encrypted at rest
- [x] **SET-03**: Operator can configure basic scanning preferences (minimum severity, enabled scanner categories, excluded path globs, max file size)
- [x] **SET-04**: Settings API never returns stored secret values — only metadata (configured yes/no, last updated); submitting an empty secret field leaves the stored secret unchanged; replacing and removing a secret are explicit actions
- [x] **SET-05**: Stored secrets never appear in API responses, logs, error messages or the browser DOM (verified by a canary-secret test)
- [x] **SET-06**: If a stored secret can no longer be decrypted (key lost/rotated), the settings page shows a "re-enter required" state instead of failing
- [x] **SET-07**: Credential create/replace/remove operations and logins are recorded in an append-only audit log

### Web Application Shell

- [x] **UI-01**: Operator sees a login page and, after login, an authenticated application layout with sidebar navigation (Dashboard, Repositories, Findings, Pipelines, Settings)
- [x] **UI-02**: Dashboard shell shows real system status (backend health, which settings are configured) and honest empty states — no fake metrics
- [x] **UI-03**: Settings page lets the operator manage GitHub token, AI provider/key/model and scanning preferences with write-only secret fields and clear configured/not-configured status
- [x] **UI-04**: Repositories, Findings and Pipelines pages exist as clearly labelled placeholders stating the feature is not yet implemented
- [x] **UI-05**: Frontend talks to the backend through a same-origin `/api` proxy; unauthenticated users are redirected to login, and the backend remains the authority for access control

### Repositories (GitHub)

- [x] **REPO-01**: Operator can verify the GitHub token and see the authenticated login, token type and expiry
- [x] **REPO-02**: Operator can list accessible GitHub repositories and register several as projects (identified by provider repository ID)
- [x] **REPO-03**: Operator can see, per project, whether the token permits scanning (read) and PR creation (write)
- [x] **REPO-04**: Operator can remove a project

### Pipeline & Workers

- [x] **PIPE-01**: Long-running work (fetch, scan, AI, validation, publishing) runs in worker processes, never in the API process
- [x] **PIPE-02**: Every pipeline has persistent state, defined transitions, timestamps, failure reasons, retry counts and timeouts
- [x] **PIPE-03**: Duplicate triggers for the same project/commit/pipeline type do not create duplicate work
- [ ] **PIPE-04**: Operator can view pipeline stages and logs (redacted), with live updates

### Scanning

- [x] **SCAN-01**: Operator can run a full (baseline) scan of a project's default branch pinned to an exact commit SHA
- [x] **SCAN-02**: Operator can run an incremental scan covering commits since the last scanned SHA (falls back to full scan when history diverged)
- [x] **SCAN-03**: Scan outcomes distinguish completed, completed-with-errors, failed and cancelled; a crashed scanner is never shown as "0 findings"
- [x] **SCAN-04**: Findings are normalized with stable fingerprints that survive line shifts; secret values are never stored in findings

### Findings Dashboard

- [x] **FIND-01**: Operator can browse findings across projects with filters (project, severity, status, scanner, new-in-scan)
- [x] **FIND-02**: Operator can open a finding to see location, rule, evidence (redacted) and history
- [x] **FIND-03**: Finding lifecycle: Open, Fixed, Ignored (reason required), Reopened, Removed; only humans change Ignored status

### AI Remediation

- [x] **AI-01**: Operator can request an AI fix proposal for a finding; repository content sent to the model is minimal and redacted
- [x] **AI-02**: Model output is validated against a strict schema and converted to a patch artifact with provenance (source SHA, model, prompt version, digest)
- [x] **AI-03**: Patches that escape the repository, touch denied paths, exceed size limits or don't apply cleanly are rejected
- [x] **AI-04**: Operator can review the diff and explanation and accept, reject or regenerate

### Patch Checks

> 2026-12-09 operator decision: the Docker sandbox (former VAL-01, VAL-02) is deferred to v2 as V2-08. MVP remediations are statically re-scanned only and are never described as "validated" or "tested".

- [x] **VAL-03**: The originating deterministic rule is re-run on the patched file content (no repository code executed); result is PASSED, FAILED or NOT_APPLICABLE (LLM-originated findings: NOT_APPLICABLE; any LLM re-check is advisory only)

### Pull Requests

- [ ] **PR-01**: Operator explicitly approves opening a PR for an accepted remediation whose static re-scan did not FAIL
- [ ] **PR-02**: Platform creates a remediation branch from a fresh base and opens a draft PR containing the static re-scan evidence and a "not sandbox-validated" disclosure; never force-pushes; retries never create duplicate PRs
- [ ] **PR-03**: Operator can see the PR link and status; merging remains a manual action on GitHub

### CI Scan Automation

- [ ] **CI-01**: After a completed full scan, the operator can enable automation; the platform opens a PR (never a direct push) adding a GitHub Actions workflow and a vendored deterministic diff scanner. The workflow uses `pull_request` (never `pull_request_target`), least-privilege permissions, SHA-pinned actions and no secrets
- [ ] **CI-02**: On push and PR the runner scans only the diff with the deterministic rules, posts or updates one PR comment and uploads a JSON result artifact; secret values are masked in every output
- [ ] **CI-03**: The platform polls the Actions API and imports each completed run's artifact as an incremental scan for that head SHA; imports are idempotent per run ID; the artifact is untrusted (schema-validated, size-capped)
- [ ] **CI-04**: The operator sees the automation state (setup PR open / active / disabled) and CI scan results, and can disable automation

## v2 Requirements

- **V2-01**: GitHub App installation flow with webhooks (replaces PAT)
- **V2-02**: Organizations, invitations, RBAC roles, tenant UI
- **V2-03**: GitLab, Bitbucket and Jenkins integrations
- **V2-04**: Dependency (SCA), IaC and container scanning breadth
- **V2-05**: Controlled merge from the dashboard with fresh-SHA revalidation
- **V2-06**: AI false-positive advisory (never auto-suppresses)
- **V2-07**: Token/cost accounting per remediation attempt
- **V2-08**: Docker sandbox validation of patches (no network, non-root, resource/time limits, no credentials; checks report PASSED/FAILED/NOT_APPLICABLE/SKIPPED/INFRA_ERROR; overall PASSED requires a meaningful check) — former VAL-01/VAL-02, deferred 2026-12-09

## Out of Scope

| Feature | Reason |
|---------|--------|
| Auto-merge | Merge must be a human action (CLAUDE.md, blueprint) |
| AI auto-suppression of findings / AI-approved validation | AI cannot authorize its own changes |
| Agent swarms | Deterministic orchestration; two AI roles only |
| "Fix all" mega-PRs | Unreviewable; one remediation unit per PR |
| Revealing stored tokens in UI | Secrets are write-only |
| Sandbox network access by default | Isolation requirement |
| Kubernetes, Kafka, microservices | Premature for MVP |
| Chatbot UI | Not a core workflow |

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| PLAT-01 | Phase 1 | Complete |
| PLAT-02 | Phase 1 | Complete |
| PLAT-03 | Phase 1 | Complete |
| PLAT-04 | Phase 1 | Complete |
| PLAT-05 | Phase 1 | Complete |
| PLAT-06 | Phase 1 | Complete |
| PLAT-07 | Phase 1 | Complete |
| PLAT-08 | Phase 1 | Complete |
| AUTH-01 | Phase 1 | Complete |
| AUTH-02 | Phase 1 | Complete |
| AUTH-03 | Phase 1 | Complete |
| AUTH-04 | Phase 1 | Complete |
| AUTH-05 | Phase 1 | Complete |
| AUTH-06 | Phase 1 | Complete |
| AUTH-07 | Phase 1 | Complete |
| AUTH-08 | Phase 1 | Complete |
| SET-01 | Phase 1 | Complete |
| SET-02 | Phase 1 | Complete |
| SET-03 | Phase 1 | Complete |
| SET-04 | Phase 1 | Complete |
| SET-05 | Phase 1 | Complete (API/errors/logs/DB canary 01-07; browser DOM, web storage and all response bodies canary via Playwright 01-10) |
| SET-06 | Phase 1 | Complete |
| SET-07 | Phase 1 | Complete |
| UI-01 | Phase 1 | Complete (Playwright E2E 01-10; operator walkthrough approved 2026-12-08) |
| UI-02 | Phase 1 | Complete |
| UI-03 | Phase 1 | Complete |
| UI-04 | Phase 1 | Complete (placeholder pages 01-08) |
| UI-05 | Phase 1 | Complete (proxy smoke + Playwright 01-10; operator walkthrough approved 2026-12-08) |
| REPO-01 | Phase 2 | Complete |
| REPO-02 | Phase 2 | Complete |
| REPO-03 | Phase 2 | Complete |
| REPO-04 | Phase 2 | Complete |
| PIPE-01 | Phase 2 | Implemented for scans (Phase 3 PostgreSQL worker, ADR 0006) |
| PIPE-02 | Phase 2 | Implemented for scans (03-01, 03-05, 03-08) |
| PIPE-03 | Phase 2 | Implemented for scans (03-01 partial unique index, 03-05) |
| PIPE-04 | Phase 2 | Pending |
| SCAN-01 | Phase 3 | Implemented (03-01..03-11; awaiting Task 3 operator check) |
| SCAN-02 | Phase 3 | Implemented (03-03, 03-06, 03-09, 03-11) |
| SCAN-03 | Phase 3 | Implemented (incl. cancellation 03-05, 03-07, 03-08, 03-09, 03-11) |
| SCAN-04 | Phase 3 | Implemented (03-02, 03-04, 03-05, 03-07, 03-10, 03-11) |
| FIND-01 | Phase 3 | Implemented (03-07, 03-10, 03-11) |
| FIND-02 | Phase 3 | Implemented (03-07, 03-10, 03-11) |
| FIND-03 | Phase 3 | Implemented (03-05, 03-07, 03-10, 03-11) |
| AI-01 | Phase 4 | Complete |
| AI-02 | Phase 4 | Complete |
| AI-03 | Phase 4 | Complete |
| AI-04 | Phase 4 | Complete |
| VAL-01 | v2 (V2-08) | Deferred 2026-12-09 |
| VAL-02 | v2 (V2-08) | Deferred 2026-12-09 |
| VAL-03 | Phase 4 | Complete |
| PR-01 | Phase 5 | Pending |
| PR-02 | Phase 5 | Pending |
| PR-03 | Phase 5 | Pending |
| CI-01 | Phase 6 | Pending |
| CI-02 | Phase 6 | Pending |
| CI-03 | Phase 6 | Pending |
| CI-04 | Phase 6 | Pending |

**Coverage:**
- v1 requirements: 55 total (53 original − 2 deferred to v2 + 4 CI)
- Mapped to phases: 55
- Unmapped: 0

---
*Requirements defined: 2026-12-08*
*Last updated: 2026-12-09 — Docker sandbox deferred (V2-08), Phase 6 CI-01..04 added*
