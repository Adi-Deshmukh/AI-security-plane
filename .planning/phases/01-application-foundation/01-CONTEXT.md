# Phase 1: Application Foundation - Context

**Gathered:** 2026-12-08
**Status:** Ready for planning
**Mode:** `--auto`. Gray areas were resolved with the recommended option, except where the user had already decided (marked **[user]**).

<domain>
## Phase Boundary

This phase delivers a runnable, secured application skeleton in `platform/`:

- **Backend:** FastAPI with configuration, logging, error handling, a PostgreSQL database with Alembic migrations, a health endpoint, single-user authentication and encrypted settings. The settings cover the GitHub PAT, the AI provider with its key and model, and scanning preferences.
- **Frontend:** a Next.js shell with a login page, sidebar layout, dashboard shell, settings page, and placeholder pages for Repositories, Findings and Pipelines.
- **Verification:** the frontend and backend are proven to talk to each other through a same-origin proxy.

Out of scope for this phase:

- Scanning, remediation and workers.
- Any GitHub or AI API calls, including "test connection" buttons. Those come in Phase 2.

</domain>

<decisions>
## Implementation Decisions

### Workspace & environment
- **D-01 [user]:** The project stays in OneDrive for now.
  - The Python venv lives outside OneDrive: `UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.venvs\aiscp`, which needs documenting along with a helper script.
  - The real backend env file lives outside OneDrive: `%USERPROFILE%\.config\aiscp\backend.env`, loaded through the `AISCP_ENV_FILE` env var. The repo contains only `platform/backend/.env.example`.
- **D-02 [user]:** Docker Desktop is installed (engine 29.10, Compose v5.8). Its CLI is at `%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin` and may not be on PATH in older shells.
- **D-03:** Layout:
  - `platform/backend`: Python package `aiscp`, env prefix `AISCP_`.
  - `platform/frontend`: the Next.js app.
  - `platform/compose.yaml`: PostgreSQL.
  - `docs/`: new engineering docs and ADRs. The existing `docx/` folder stays untouched.
- **D-04:** PostgreSQL 18 (`postgres:18`).
  - Named volume, mounted at the path the Postgres 18 image expects. Check the image README.
  - Port bound to `127.0.0.1` only.
  - An init script creates the `aiscp` and `aiscp_test` databases.
  - DB credentials come from the env file, never hard-coded in a committed compose file (use variable substitution with no default passwords).
- **D-05:** Ports: backend `127.0.0.1:8000`, frontend `localhost:3000`, Postgres `127.0.0.1:5432`.

### Backend architecture
- **D-06:** A modular monolith. The modules are `core` (config, db, logging, errors, security primitives), `identity` (users, sessions, auth, CSRF), `settings` (credentials, AI provider config, scanning preferences), `audit` and `health`. Each module has the same layers: `router`, `service`, `repository`, `models`, `schemas`. Routes contain no business logic.
- **D-07:** Synchronous SQLAlchemy 2.1 with psycopg 3, and Alembic as the only way the schema changes.
  - Set a naming convention before the first migration.
  - Primary keys are UUIDs (Python 3.14 `uuid.uuid7()`).
  - Timestamps are `timestamptz`.
  - State and enum-like columns are TEXT with a CHECK constraint, never native enums.
- **D-08 [user]:** One hidden `organizations` row is seeded by migration or by the admin CLI.
  - A `memberships` row links the admin user with role `owner`.
  - Every tenant-owned table carries `organization_id NOT NULL`.
  - Services and repositories receive a `Scope(organization_id, user_id)` resolved through FastAPI `Depends`.
- **D-09:** Configuration uses pydantic-settings with `SecretStr`. Startup fails fast on missing or malformed settings, naming the setting and never printing its value.
- **D-10:** Errors are returned as RFC 9457 `application/problem+json` (type, title, status, detail, request_id).
  - A custom `RequestValidationError` handler never echoes the `input` and reports only field locations and messages.
  - Unhandled exceptions become a generic 500 and are logged with redaction.
- **D-11:** Logging uses structlog with JSON output and a request-ID middleware (the `X-Request-ID` response header).
  - Stdlib and uvicorn loggers go through the same pipeline.
  - A redaction processor masks sensitive keys (password, token, secret, api_key, authorization, cookie, csrf) and value patterns (`ghp_`, `github_pat_`, `sk-`, `sk-ant-`, `AIza`, bearer tokens).
- **D-12:** Health endpoints `GET /api/v1/health/live` and `GET /api/v1/health/ready` (DB reachable and Alembic at head). They are public and expose no configuration values.

### Authentication (single-user)
- **D-13:** The admin is created with `aiscp create-admin --email ...`, which prompts for the password and never takes it on argv.
  - The command refuses if a user already exists.
  - Passwords must be at least 12 characters and are checked against a small deny-list.
  - Users are never auto-created from env vars at startup.
- **D-14:** Passwords use argon2-cffi `PasswordHasher` (argon2id) with rehash on login. Unknown emails still run a dummy verify, so timing doesn't reveal whether an account exists.
- **D-15:** Sessions are stored server-side.
  - The cookie holds a 32-byte random token. Only its SHA-256 hash is stored.
  - The cookie is HttpOnly, SameSite=Lax, Path=/, and Secure when configured. The cookie name is configurable (default `aiscp_session`, not `__Host-` on localhost).
  - Idle expiry is 12 hours and absolute expiry 7 days.
  - A new token is issued on every login, and logout deletes the session row.
- **D-16:** CSRF protection:
  - Every unsafe method (POST, PUT, PATCH, DELETE) requires an Origin or Referer in the configured allow-list (`AISCP_ALLOWED_ORIGINS`, default `http://localhost:3000`).
  - Those requests also need an `X-CSRF-Token` header matching the per-session token, compared with `hmac.compare_digest`.
  - Login is exempt from the token check but not from the Origin check.
  - The token reaches the frontend through `GET /api/v1/auth/me` / `GET /api/v1/auth/csrf`.
- **D-17:** Lockout: 5 failed attempts per account within 15 minutes locks the account for 15 minutes. The counter lives in the DB. Responses stay generic, apart from a 429 with `Retry-After` while locked.
- **D-18:** Deny by default. Routers are mounted with the auth dependency, and only the health and login routes are public. A test walks `app.routes` and asserts 401 for every non-public route.

### Settings & secrets
- **D-19:** Secrets are encrypted with AES-256-GCM (`cryptography` AESGCM).
  - The key ring is set in `AISCP_ENCRYPTION_KEYS`, in the form `kid:base64(32 bytes)[,kid:...]`, with `AISCP_ACTIVE_KEY_ID` naming the active key.
  - Each row stores `key_id`, `nonce` and `ciphertext`.
  - The associated data is `organization_id|credential_kind|row id`.
  - The encryption key ring is separate from the session secret.
- **D-20:** A `credentials` table holds one row per kind (`github_pat`, `ai_api_key`). The non-secret configuration lives in `ai_provider_configs` (provider, model, base_url) and `scanning_preferences`.
- **D-21:** The API is write-only:
  - `PUT /api/v1/settings/credentials/{kind}` sets or replaces a secret.
  - `DELETE` removes it.
  - `GET` returns metadata only: `configured`, `status` (`ok` | `undecryptable`), `updated_at`. **No characters of the secret are ever returned.**
  - Request and response schemas are separate classes.
- **D-22:** AI providers are `openai`, `anthropic`, `gemini` and `openai_compatible` (covering Ollama and others).
  - The model name is free text.
  - `base_url` is required only for `openai_compatible`. It must be https, or http limited to localhost or 127.0.0.1.
  - Nothing is validated against the provider in this phase.
- **D-23:** Scanning preferences:
  - minimum severity (`info|low|medium|high|critical`, default `low`)
  - enabled scanner categories (`sast`, `secrets`, `dependencies`; all on by default)
  - excluded path globs (list, max 50)
  - max file size in KB (default 1024, range 1–10240)
  - These are stored per organization.
- **D-24:** When a secret can't be decrypted (unknown `key_id` or a failed tag), the API reports `status: undecryptable` and the UI shows "re-enter required". It must never return a 500.
- **D-25:** Audit events are append-only in `audit_events`, recording actor, action, target and a metadata JSON that never contains secrets. They cover: login success and failure, lockout, logout, credential set, replace and remove, AI config update, and scanning preferences update.
- **D-26:** A canary test stores a known fake secret and then checks that it appears in no API response body or header, no captured log output, and no plaintext DB text column. The DOM check happens in E2E.

### Frontend
- **D-27:** Next.js 16.5 App Router, React 19.3, TypeScript pinned at ~6.0.3, Tailwind 4, **shadcn/ui on Base UI [user]**, TanStack Query, and an openapi-typescript + openapi-fetch client.
- **D-28:** `next.config` `rewrites()` maps `/api/:path*` to `AISCP_BACKEND_URL` (default `http://127.0.0.1:8000`). There is no CORS. `proxy.ts` only redirects to `/login` when the session cookie is missing; the backend stays the authority.
- **D-29:** Routes are `/login` and an `(app)` group with a sidebar: `/` (Dashboard), `/repositories`, `/findings`, `/pipelines`, `/settings`.
- **D-30:** The dashboard shows real data only: backend health (live and ready), configured or not-configured status for GitHub, AI and scanning, and an honest "No repositories yet — available in Phase 2" empty state. There are no fake charts or numbers.
- **D-31:** Placeholder pages say clearly that the feature is not yet implemented and which phase delivers it.
- **D-32:** Secret inputs are `type=password`, blank on load and never pre-filled. Submitting a blank value means "unchanged". Replace and Remove (with confirm) are explicit actions.
- **D-33:** Visual direction for this phase is a restrained enterprise look:
  - shadcn neutral theme with light/dark support via CSS variables, dense layout, accessible contrast.
  - No gradients, no glassmorphism, no decorative animation.
  - The full design-direction work (Hallmark, UI/UX Pro Max, Impeccable) is deferred to the Phase 3 findings dashboard.

### Quality gates & docs
- **D-34:** Backend: `ruff check` and `ruff format --check`, `mypy --strict` (pydantic plugin), and `pytest` against real Postgres (`aiscp_test`, transaction rollback per test). Frontend: `eslint`, `tsc --noEmit` and `vitest run`. There are one-command scripts for each. No `|| true`.
- **D-35:** Playwright E2E covers login, then settings save, then a check that the secret is absent from the DOM, then logout. It runs against the live stack and may be a separate command.
- **D-36:** ADRs go in `docs/adr/`:
  - 0001 PAT instead of GitHub App for the MVP (a deviation the user approved)
  - 0002 secret encryption and key management (generation, backup, rotation, loss)
  - 0003 session auth and CSRF model
  - 0004 sync SQLAlchemy with psycopg 3
  - 0005 seeded organization for single-user tenancy
- **D-37:** Commits are atomic per plan on branch `feat/mvp-foundation`, with no push. `.env` files are never committed. A gitleaks pre-commit hook is optional and is the planner's call.

### Claude's Discretion
- File and folder naming inside the modules, test layout, and helper script language (provide both PowerShell and bash where cheap).
- Whether to add a `rotate-keys` CLI now (nice to have) or document manual rotation in ADR 0002.
- The exact shadcn components installed (button, input, card, label, form, sidebar, badge, alert, dialog, sonner are expected).
- Whether to add a gitleaks or pre-commit hook in this phase.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Project rules & scope
- `CLAUDE.md`: engineering, security, testing, Git and documentation rules. GSD has appended stack and research summary sections.
- `.planning/PROJECT.md`: scope, constraints, key decisions.
- `.planning/REQUIREMENTS.md`: PLAT-01..08, AUTH-01..08, SET-01..07, UI-01..05.
- `.planning/ROADMAP.md` §Phase 1: success criteria.

### Research
- `.planning/research/SUMMARY.md`: resolved decisions table and gaps to verify.
- `.planning/research/STACK.md`: pinned versions, auth, CSRF, encryption and logging patterns, Windows notes.
- `.planning/research/ARCHITECTURE.md`: module layout, Scope, foundation tables, proxy model.
- `.planning/research/PITFALLS.md`: secret side channels, key lifecycle, auth-in-frontend, Windows/OneDrive.

### Blueprint
- `docx/AI_Security_Control_Plane_System_Design_Blueprint.docx`: target architecture. An extracted text copy was used during research. Sections 4.1, 7, 8 and 9 apply to this phase.

### Reference code
Read only, never modify. Nothing from it is ported in this phase.
- `reference/Pre-Prod-Orchestrator/contracts/*.schema.json`: finding/remediation shapes for later phases.
- `reference/Pre-Prod-Orchestrator/frontend/`: an older Next.js prototype, for UI reference only. It contains dis-craft references, so do not copy its config.

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- None in `platform/`, which is empty (greenfield). Nothing in the reference repos applies to the foundation, since auth, settings and secrets don't exist there.

### Established Patterns
- The repo-level `.gitignore` already ignores `.env`, `.env.*` (except `.env.example`), `.venv`, `node_modules`, `.next`, `__pycache__`, `/reference/`.
- `.gitattributes` enforces LF endings.

### Integration Points
- The `platform/frontend` → `/api` rewrite → `platform/backend` FastAPI is the only integration point in this phase.

</code_context>

<specifics>
## Specific Ideas

- The user explicitly wants the backend and frontend run and verified to communicate. The final plan must start Postgres, apply migrations, create the admin, run both servers, and show a login plus a settings round-trip through the proxy (Playwright or a scripted HTTP check through `localhost:3000/api`).
- "Never expose stored API keys through frontend API responses or logs" comes from the user. It is covered by D-21, D-26 and the canary tests.

</specifics>

<deferred>
## Deferred Ideas

- The test-connection buttons for the GitHub PAT and AI provider move to Phase 2, where the outbound GitHub and AI clients are built.
- SSE heartbeat through the Next.js rewrite moves to Phase 2 (pipeline live updates).
- Full design-direction work moves to Phase 3 (findings dashboard).
- Moving the project out of OneDrive is possible at any time with `uv sync` and `npm ci`. It is not scheduled.

</deferred>

---

*Phase: 01-application-foundation*
*Context gathered: 2026-12-08*
