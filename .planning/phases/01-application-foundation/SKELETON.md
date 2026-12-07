# Walking Skeleton — AI Security Control Plane

**Phase:** 1
**Generated:** 2026-12-08
**Status:** Planned (not yet implemented; plans 01-01 … 01-10)

## Capability Proven End-to-End

The operator logs in through the Next.js UI at `http://localhost:3000`. They save a GitHub token, which travels through the same-origin `/api` proxy to FastAPI and is stored AES-GCM-encrypted in PostgreSQL. The UI then shows it only as "Configured" on the dashboard.

## Architectural Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Framework (backend) | FastAPI 0.165 on Python 3.14, modular monolith (`aiscp.core`, `identity`, `settings`, `audit`, `health`; router/service/repository/models/schemas per module) | CLAUDE.md §3 default; business logic stays out of routes (D-06) |
| Framework (frontend) | Next.js 16.5 App Router, React 19.3, TypeScript ~6.0.3, Tailwind 4, shadcn/ui on Base UI, TanStack Query, openapi-fetch + openapi-typescript | D-27; typed client generated from the backend OpenAPI export |
| Data layer | PostgreSQL 18 (compose, 127.0.0.1 only), sync SQLAlchemy 2.1 + psycopg 3, Alembic as the only schema path, UUIDv7 PKs, timestamptz, TEXT+CHECK enums | D-04, D-07; ADR 0004 |
| Tenancy | One seeded `organizations` row, `organization_id NOT NULL` on tenant tables, `Scope(organization_id, user_id)` injected by dependency | D-08; ADR 0005; multi-tenant later without schema rework |
| Auth | Single admin via `aiscp create-admin`; argon2id; server-side sessions (sha256 token hash), HttpOnly SameSite=Lax cookie; Origin allow-list + HMAC-derived X-CSRF-Token; DB-backed lockout; deny-by-default `protected_router` + route-enumeration test | D-13..D-18; ADR 0003 |
| Secrets | AES-256-GCM `SecretBox` with a versioned key ring from an env file outside the repo and OneDrive; AAD = org\|kind\|row id; write-only settings API; `undecryptable` state | D-19..D-24; ADR 0002 |
| Errors & logs | RFC 9457 problem+json with request_id; structlog JSON with a redaction processor; X-Request-ID middleware | D-10, D-11 |
| Frontend↔backend | Next `rewrites()` `/api/:path*` → `127.0.0.1:8000`; no CORS; `proxy.ts` checks only that the cookie is present, and the backend stays authoritative | D-28 |
| Deployment target | Local only: documented scripts `db-up`, `migrate`, `run-backend`, `run-frontend`, `e2e` (bash + PowerShell); venv at `%USERPROFILE%\.venvs\aiscp` | D-01, D-05 |
| Directory layout | `platform/backend` (src layout, package `aiscp`, `migrations/`, `tests/{unit,integration,api}`), `platform/frontend` (`src/app`, `src/components`, `src/lib/api`, `e2e/`), `platform/compose.yaml`, `platform/scripts/`, `docs/adr/` | D-03 |
| Quality gates | `backend-gates` (ruff, ruff format, mypy --strict, alembic check, pytest on real Postgres), `frontend-gates` (eslint, tsc, vitest), `e2e` (smoke through proxy + Playwright) | D-34, D-35 |

## Stack Touched in Phase 1

- [ ] Project scaffold (framework, build, lint, test runner): plans 01, 02, 08
- [ ] Routing, with at least one real route: `/api/v1/health/*` and `/api/v1/auth/*` (plan 05), `/api/v1/settings/*` (plan 07), `/login` and the `(app)` routes (plans 08, 09)
- [ ] Database, with at least one real read AND one real write: sessions, audit events and credentials (plans 03–07)
- [ ] UI, with at least one interactive element wired to the API: the login form (plan 08) and settings forms (plan 09)
- [ ] Deployment: a documented local full-stack run (`platform/scripts/e2e.sh`, `run-backend`, `run-frontend`; plan 10)

## Out of Scope (Deferred to Later Slices)

- GitHub/AI "test connection" buttons and every outbound GitHub or AI call (Phase 2)
- SSE live updates through the Next rewrite (Phase 2)
- Repositories, scanning, findings, pipelines, workers and Redis/Celery (Phases 2+)
- Full design direction (Hallmark / UI/UX Pro Max / Impeccable): Phase 3 findings dashboard
- Multi-user, invitations, roles beyond `owner`, password reset and email verification
- A `rotate-keys` CLI (manual rotation is documented in ADR 0002)
- Moving the workspace out of OneDrive (possible at any time; not scheduled)
- GitHub App (ADR 0001 records the PAT deviation for the MVP)

## Subsequent Slice Plan

- Phase 2: the operator connects GitHub repositories and sees pipelines created and tracked with persistent state and live updates.
- Phase 3+: scanning findings dashboard, AI analysis and remediation proposals, sandbox validation, and the PR/approval flow. Each one builds on this skeleton's modules, Scope, auth, secrets and gates without renegotiating them.
