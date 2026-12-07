# AI Security Control Plane

## What This Is

A centralized, AI-assisted application-security platform: the user connects multiple GitHub repositories, runs full and incremental security scans, reviews findings in one dashboard, asks AI to propose fixes, validates those fixes in disposable Docker containers, and opens remediation pull requests on GitHub. The MVP is a single-user application; the long-term product (per `docx/AI_Security_Control_Plane_System_Design_Blueprint.docx`) is a multi-tenant security control plane with deterministic orchestration and human-controlled merge.

## Core Value

A security finding can go from detection to a validated, human-reviewed remediation pull request without the user ever trusting unverified AI output or exposing their credentials.

## Requirements

### Validated

(None yet — ship to validate)

### Active

MVP scope as stated by the user (2026-12-08):

- [ ] Single-user application (one operator account) with backend-enforced authentication
- [ ] Multiple GitHub repositories can be registered and managed
- [ ] GitHub personal access token configuration (stored encrypted, never returned to the frontend)
- [ ] AI provider + API key + model configuration (stored encrypted, never returned to the frontend)
- [ ] Full (baseline) and incremental scanning
- [ ] Security findings dashboard
- [ ] AI-assisted remediation (patch proposals, treated as untrusted)
- [ ] Docker-based validation of proposed patches (PASSED / FAILED / NOT_APPLICABLE are distinct)
- [ ] GitHub pull-request creation for validated remediations

Current milestone focus: **application foundation** — FastAPI + PostgreSQL + Alembic backend, Next.js shell, single-user auth, settings/secrets management, error handling, logging, health endpoint. Scanning and remediation are explicitly NOT in the foundation work.

### Out of Scope (for the MVP)

- Multi-tenancy, organizations, RBAC roles — MVP is single-user; data model should not preclude adding `organization_id` later
- GitHub App installation flow — replaced by a personal access token for the MVP (user decision; see Key Decisions)
- GitLab, Bitbucket, Jenkins integrations — after GitHub path is stable
- Automatic merge — merge stays a manual action on GitHub; platform never merges in MVP
- Webhook-driven continuous scanning infrastructure beyond what incremental scanning needs — to be decided in scanning phase
- Kubernetes, Kafka, microservices, gVisor/Kata sandboxes — premature for MVP
- Billing, enterprise SSO, policy-as-code

## Context

- **Blueprint:** `docx/AI_Security_Control_Plane_System_Design_Blueprint.docx` (dated 2026-12-08) — target architecture, data model, API, state machine, security principles. Extracted and reviewed at project start.
- **Reference repos (read-only):** `reference/Pre-Prod-Orchestrator` (regex rule scanner ~126 rules, LLM provider abstraction for Gemini/Ollama/OpenAI-compatible, remediation agent, retry pipeline, Docker syntax-check sandbox, JSON schemas for finding/remediation, a Next.js 16 prototype frontend) and `reference/Pre-prod-tester` (git diff capture, static dashboard, GitHub Actions + Jenkinsfile). Both contain dis-craft cross-repo references that must not be carried over.
- **Known defects in reference code (verified):** `sandbox_validate.py:63` reports PASSED for an empty check list (`all([])`); path containment uses string `startswith`; CI lint is advisory (`ruff ... || true`). Do not port these behaviours.
- **Environment:** Windows 11, Python 3.14 + uv 0.13, Node 24 + npm 11. Docker Desktop being installed by the user (required for PostgreSQL via compose and for sandbox validation). Project lives in a OneDrive-synced folder — keep heavy dependency folders out of sync where possible.
- **Workflow:** GSD is source of truth for planning; Superpowers TDD where useful. Project `CLAUDE.md` holds engineering, security and Git rules.

## Constraints

- **Tech stack**: Backend FastAPI + Python + PostgreSQL + SQLAlchemy + Alembic; frontend Next.js + TypeScript + Tailwind — fixed by user.
- **Architecture**: Modular monolith; business logic separate from routes; workers as separate processes later — per CLAUDE.md and blueprint.
- **Location**: All new code in `platform/`; `reference/` is never modified.
- **Security**: Secrets encrypted at rest on the backend; stored keys/tokens never returned by any API response or written to logs; application-level secrets (DB URL, encryption key, admin credentials, session secret) come from environment variables.
- **Security**: Repository content and AI output are untrusted; untrusted code never runs in the API process.
- **Honesty**: Validation never reports success when nothing was validated; incomplete features are not documented as complete.
- **Git**: Feature branches only; no pushes without authorization; never commit secrets or `.env` files.

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| Single-user MVP (no orgs/RBAC yet) | User-defined MVP scope; reduces Phase-1 complexity | — Pending |
| GitHub personal access token instead of GitHub App for MVP | User-defined MVP scope. Deviation from CLAUDE.md/blueprint (GitHub App); must be recorded as an ADR. PAT is encrypted, scoped guidance given to user, never exposed to sandbox | — Pending |
| Modular monolith: FastAPI + PostgreSQL + SQLAlchemy + Alembic; Next.js + TS + Tailwind | CLAUDE.md + blueprint + user instruction | — Pending |
| Dedicated git repo for project folder (was nested in home-dir repo) | Prevent accidental commits of personal files | ✓ Good |
| PostgreSQL via Docker Desktop compose for local dev | Docker is required anyway for sandbox validation | — Pending |
| `reference/` stays read-only; reusable logic is ported into `platform/` with tests | CLAUDE.md forbids modifying reference repos; blueprint Phase 0 conflicts | — Pending (recommended, awaiting explicit confirmation) |
| Validation statuses: PASSED, FAILED, NOT_APPLICABLE (+ SKIPPED, INFRA_ERROR from blueprint) | Fail-closed, honest validation reporting | — Pending |
| AI provider keys are user-supplied (BYO key) | Single-user MVP config page requirement | — Pending |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd:complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-12-08 after initialization*
