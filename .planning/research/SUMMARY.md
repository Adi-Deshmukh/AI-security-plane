# Project Research Summary

**Project:** AI Security Control Plane
**Domain:** AI-assisted application-security control plane (scanning, AI autofix, sandboxed validation, PR creation). Single-user MVP built as a modular monolith designed to grow into a multi-tenant product.
**Researched:** 2026-12-08
**Confidence:** MEDIUM-HIGH. Versions and wheels were checked live against PyPI, npm and Docker Hub (HIGH). Architecture and pitfalls (MEDIUM-HIGH) were checked against the blueprint and reference code. Feature and UX patterns are MEDIUM.

Detail lives in `STACK.md`, `FEATURES.md`, `ARCHITECTURE.md` and `PITFALLS.md`. The research synthesizer drafted this summary, and the orchestrator condensed it and recorded the user's decisions.

## Executive Summary

The products in this space follow the same pattern: **AI proposes, humans dispose.** That holds for GitHub Code Scanning with Copilot Autofix, Semgrep's AppSec Platform, Pixee and Corgea:

1. A deterministic scanner produces findings with stable fingerprints.
2. The AI proposes one fix per finding, with an explanation.
3. The fix is checked independently: the patch applies cleanly, its paths are allowed, the rule is re-scanned, and build and tests run where possible.
4. A human reviews it and merges on GitHub.

The differentiator worth building is **honest validation evidence**: show which checks actually ran, and show NOT_APPLICABLE plainly.

The main risks are **trust-boundary failures**, not missing features:

- stored secrets leaking through side channels (422 echoes, exception strings, URLs, subprocess environments, a `.env` synced by OneDrive)
- validation reporting PASSED when nothing ran (a verified bug in the reference code: `all([])`)
- AI patches escaping the repository
- prompt injection
- untrusted repository content handled inside the API process
- Windows and OneDrive environment problems

Most of the mitigations belong in the foundation, because they are expensive to retrofit later:

- a redaction processor and a canary-secret test
- deny-by-default authentication
- an encryption key ring with a key ID per row
- TEXT columns with CHECK constraints for state values
- scoped repository functions

## Recommended Stack (foundation)

- **Python 3.14 + uv 0.13.** Every compiled dependency has a cp314 `win_amd64` wheel, so no downgrade is needed. Pin `>=3.14,<3.15`.
- **FastAPI 0.165.x** (pin the minor version, since minors contain breaking changes), Pydantic 2.14, pydantic-settings 2.16 with `SecretStr`, and fail-fast configuration.
- **Synchronous SQLAlchemy 2.1 + psycopg 3 + Alembic 1.20.** Set a naming convention before the first migration. Routes are plain `def` functions. Use async only later, for SSE.
- **PostgreSQL 18** in Docker Compose: a named volume at `/var/lib/postgresql`, the port bound to `127.0.0.1` only, and a separate `aiscp_test` database.
- **argon2-cffi** (argon2id) for passwords. **cryptography AESGCM** with a key ring and AAD for stored secrets. Session tokens use stdlib `secrets` and `hmac`. Do **not** use passlib or python-jose.
- **structlog** with a redaction processor that also covers stdlib and uvicorn logs.
- **httpx** with explicit timeouts for outbound calls.
- **Quality gates:** pytest on real Postgres, ruff (including the `S` and `PLW1514` rules), mypy --strict, `alembic check` and pip-audit, all blocking.
- **Frontend:**
  - Next.js 16.5, React 19.3, Tailwind 4.3.
  - **TypeScript pinned to ~6.0.3**, because typescript-eslint requires a version below 6.1.
  - shadcn/ui on Base UI, TanStack Query, and openapi-typescript with openapi-fetch.
  - Vitest and Testing Library, plus Playwright.
  - `proxy.ts` (formerly middleware) only does optimistic redirects. FastAPI stays authoritative for authentication (see CVE-2025-29927).
- **Origin model:** Next.js `rewrites()` forwards `/api/*` to FastAPI, so there is no CORS. Write requests get an Origin allow-list check and an `X-CSRF-Token` synchronizer token.

## Expected Features (MVP table stakes)

**Credentials and settings**
- Credential fields are write-only: an empty submission means "unchanged", Replace and Remove are explicit actions, and responses return metadata only.
- Test-connection checks for the PAT and the AI provider (can come later, alongside the GitHub phase).
- AI provider configuration: provider, model as free text, and a base URL restricted by a scheme allow-list.

**Repositories and scanning**
- Repository onboarding keyed by the numeric provider ID, with a permission check.
- Per-repository preferences, plus a snapshot of the settings each scan used.
- Full and incremental scans. Incremental means diffing `last_scanned_sha` against HEAD, run manually or by polling. There are no webhooks in the MVP, because there is no public URL.
- Honest scan outcomes: `COMPLETED`, `COMPLETED_WITH_ERRORS`, `FAILED`, `CANCELLED`.

**Findings**
- Fingerprints are built from scanner, rule, path, normalised snippet and occurrence index, never the line number. Secrets are fingerprinted from a hash.
- Lifecycle: Open, Fixed, Ignored (with a reason), Reopened, Removed.
- A findings table with server-side filters kept in the URL.

**AI remediation**
- A per-finding AI fix with explanation and diff.
- Structural checks on each patch: `git apply --check`, path containment, a deny-list and a size cap.
- Docker validation reports PASSED, FAILED, NOT_APPLICABLE, SKIPPED or INFRA_ERROR for each check, including a re-scan with the same rule.
- Accept, reject or regenerate. Accepting creates a draft PR whose body carries the evidence.
- An audit log.

**Anti-features (never build):** auto-merge, AI auto-suppression, AI judging its own validation, agent swarms, "fix all" mega-PRs, sandboxes with network access, a "reveal stored token" option, a chatbot.

## Architecture Approach

- **Modular monolith.** Each module has the same shape: `router`, `service`, `repository`, `models`, `schemas`.
- **Pure `engines/`** for the scanner, diff parser, fingerprinting and patch verifier. They have no database, settings or network access.
- **Thin worker entrypoints.**
- **PostgreSQL holds job state.** The queue carries only `job_id`. Jobs use leases with a reaper, and a unique idempotency key.
- **Two pipeline kinds:**
  - a scan pipeline, triggered by the system
  - a remediation pipeline, triggered by the user, where `AWAITING_REVIEW → PUBLISHING` requires `actor_type='user'`
- **Secrets travel one way.** They go from the browser into encrypted storage and are decrypted inside the worker only at the moment of use.
- **The validation worker never gets the encryption key, the PAT or the AI key.**

## Critical Pitfalls

1. **Secret side channels.** Use separate input and output schemas, a validation-error handler that strips `input`, credentials in headers only (never in URLs), an explicit minimal `env=` for subprocesses, a redactor, and a canary-token test.
2. **Encryption key lifecycle.** Use a dedicated key ring with a `key_id`, fail fast at startup when keys are missing, show an "undecryptable, re-enter" state instead of a 500, keep the real `.env` outside OneDrive, and record key handling in an ADR.
3. **False PASSED.** The aggregation precedence is INFRA_ERROR > FAILED > PASSED > NOT_APPLICABLE, and PASSED needs at least one meaningful check to have run.
4. **Sandbox and patch escape.** Harden `docker run`, kill timed-out containers by name, use a diff-header allow-list, and check paths with `Path.resolve().is_relative_to()`.
5. **Untrusted content in the API and prompt injection.** Never scan in `BackgroundTasks`, harden git clones, and treat AI output as advisory data only.
6. **Windows and OneDrive.** Add `.gitattributes` with `eol=lf`, set `PYTHONUTF8=1`, use named volumes, and keep the venv and secrets outside the synced folder.
7. **Auth enforced only in Next.js.** Use a deny-by-default FastAPI dependency and a test that enumerates every route and expects 401.
8. **Fine-grained PAT limits.** No collaborator repos, no Checks API, a 30-day default expiry, and a 404 that means "not visible" rather than "missing".

## Decisions Resolved by the User (2026-12-08)

| Open item | Resolution |
|---|---|
| Project location (OneDrive) | **Stay for now.** The venv lives outside OneDrive via `UV_PROJECT_ENVIRONMENT` (`~/.venvs/aiscp`), and the real `.env` lives outside OneDrive too. The project can be moved later; the venv is then recreated with `uv sync`. |
| Seed `organization_id` now | **Yes.** One hidden seeded organization plus an owner membership, and `organization_id` on every tenant-owned table. |
| Component library | **shadcn/ui** (Base UI primitives, Tailwind 4). |
| Directory and naming | `platform/backend` (Python package `aiscp`, env prefix `AISCP_`) and `platform/frontend` (orchestrator decision, matching the user's wording). |
| Celery + Redis vs a Postgres `SKIP LOCKED` queue | **Deferred** to the worker phase. It needs an ADR, and approval if it deviates from Celery. |
| Test database | Docker Compose Postgres (`aiscp_test`), not testcontainers. |
| PAT display | Metadata only: configured flag, updated timestamp and verified login. No characters of the token are shown. |
| Health endpoints | `/api/v1/health/live` and `/api/v1/health/ready`. |

## Gaps to Verify During Implementation

- Whether FastAPI's 422 `input` echoes `SecretStr` values. Write a test before relying on the custom handler.
- SSE buffering through Next.js rewrites. A smoke test is planned for the SSE phase. Fallbacks are `compress: false` or a same-origin reverse proxy.
- Whether `__Host-` cookies work on `http://localhost`. Make the cookie name configurable.
- The Postgres 18 image volume path. Confirm it in the image README.
- Celery and billiard support for Python 3.14, at the worker phase.
- The Docker CLI timeout leaving containers running, at the sandbox phase.

---
*Research completed: 2026-12-08*
