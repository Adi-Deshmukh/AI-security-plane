# Stack Research

**Domain:** AI-assisted application-security control plane (single-user MVP, modular monolith)
**Researched:** 2026-12-08
**Confidence:** HIGH for versions and wheel availability (checked live against PyPI JSON API, npm registry and Docker Hub on 2026-12-08). MEDIUM for pattern choices (sourced from official docs, combined with judgement).

> Scope: the user has already fixed the stack: FastAPI + Python + PostgreSQL + SQLAlchemy + Alembic, and Next.js + TypeScript + Tailwind. Celery/Redis and Docker sandboxing come later. This document picks exact versions, supporting libraries and patterns *within* that stack. It does not reopen the choice.

---

## TL;DR Decisions

| Question | Decision | Confidence |
|----------|----------|------------|
| Python version | **Stay on Python 3.14** (local 3.14.7, Docker `python:3.14-slim`). Every compiled dependency we need publishes a Windows wheel for cp314 or a compatible abi3 wheel. No downgrade needed. Do **not** use 3.15 yet (3.15.2 exists, but it's too new) or the free-threaded `cp314t` build. | HIGH |
| DB access style | **Synchronous SQLAlchemy 2.1 ORM + psycopg 3** (`postgresql+psycopg://`). Routes that touch the DB are plain `def`. Async is used only where it is needed (SSE streams). | MEDIUM-HIGH (judgement, explained below) |
| Driver | **psycopg 3 (`psycopg[binary]`)**, not asyncpg. It is SQLAlchemy 2.1's default PG driver, one driver serves both sync and async, and it also suits Alembic and Celery. | HIGH |
| Auth | **Server-side session table + opaque random token in an HttpOnly cookie**. No JWT. | HIGH |
| Password hashing | **argon2-cffi `PasswordHasher` (argon2id)** used directly, with `check_needs_rehash`. | HIGH |
| CSRF | **Same-origin via Next.js rewrites** + `SameSite=Lax` + Origin allow-list check + per-session synchronizer token in an `X-CSRF-Token` header. | HIGH |
| Secret encryption | **AES-256-GCM (`cryptography` AESGCM) with a versioned key ring from env and AAD bound to the secret's purpose and row**. Fernet/MultiFernet is the acceptable simpler fallback. | HIGH (library), MEDIUM (choice) |
| Logging | **structlog** with JSON rendering, stdlib/uvicorn logs routed through it, and a redaction processor. | HIGH |
| Tests (backend) | pytest 9 + FastAPI `TestClient`, run against **real PostgreSQL from docker compose** (a dedicated `_test` database, transaction-per-test). Testcontainers is not used. | MEDIUM-HIGH |
| Lint/type (backend) | ruff (lint + format) + **mypy --strict** (with the pydantic plugin) as the gating type checker. | HIGH |
| Frontend | Next.js **16.5** App Router, React 19.3, Tailwind **4.3**, **TypeScript 6.0.x (NOT 7.x)**, shadcn/ui (Base UI primitives), TanStack Query, openapi-typescript + openapi-fetch. | HIGH (versions), MEDIUM (UI library) |
| FE ↔ BE | **Next.js `rewrites()` proxy `/api/:path*` → FastAPI.** One browser origin, no CORS. | HIGH |
| FE tests | Vitest 5 + Testing Library + jsdom for components. Playwright 1.65 for E2E (async Server Components and auth flows). | HIGH |
| Local infra | Docker Desktop (WSL2 backend) + `compose.yaml` with `postgres:18` on a **named volume**. | HIGH |

---

## Recommended Stack

### Core Technologies (backend)

| Technology | Version (2026-12-08) | Pin as | Purpose | Why Recommended |
|------------|---------------------|--------|---------|-----------------|
| Python | 3.14.7 local, 3.14.10 in Docker | `requires-python = ">=3.14,<3.15"`, `.python-version` = `3.14` | Runtime | All required wheels exist for cp314 on win_amd64 (verified below). Using the same minor version locally and in Docker avoids "works on my machine" drift. |
| uv | 0.13.13 | n/a | Env + dependency manager, lockfile | Already installed. `uv.lock` gives reproducible, hash-pinned installs. `uv run` removes the need to manually activate the venv. |
| FastAPI | 0.165.2 | `fastapi>=0.165.2,<0.166` | HTTP API | Fixed by user. **FastAPI ships breaking changes in minor releases** (0.137, 0.143–0.162 all carry "Breaking Changes" sections). Pin the minor and upgrade deliberately. Built-in SSE support (`fastapi.sse.EventSourceResponse`, since 0.135) covers live pipeline updates, so `sse-starlette` is not needed. |
| Starlette | 1.10.0 | transitive (via FastAPI) | ASGI toolkit | Starlette is now 1.x. Do not pin it separately; let FastAPI constrain it. |
| Uvicorn | 0.56.0 | `uvicorn[standard]>=0.56,<0.57` | ASGI server | `[standard]` pulls httptools and watchfiles (both have Windows wheels). uvloop is skipped automatically on Windows by an environment marker. |
| Pydantic | 2.14.4 (pydantic-core 2.50.5) | `pydantic>=2.14,<3` | Request/response schemas, domain DTOs | Pydantic v2 only. pydantic-core publishes `cp314-win_amd64` wheels. |
| pydantic-settings | 2.16.4 | `pydantic-settings>=2.16,<3` | Typed config from env / `.env` | Standard companion to FastAPI. Use `SecretStr` for every secret so `repr()` and logs show `**********`. |
| SQLAlchemy | 2.1.10 | `sqlalchemy>=2.1.10,<2.2` | ORM / Core | 2.1 is GA and stable (2.0.x is still patched in parallel). In 2.1, **psycopg 3 is the default PostgreSQL driver**, greenlet is optional (only in the `[asyncio]` extra), minimum Python is 3.11, and the Python 3.14 t-string support is new. |
| psycopg | 3.3.9 | `psycopg[binary]>=3.3.9,<3.4` | PostgreSQL driver | `psycopg-binary` ships a `cp314-win_amd64` wheel, so no libpq install is needed on Windows. The same driver supports sync and async (`AsyncConnection`), plus `LISTEN/NOTIFY` for future SSE fan-out. |
| Alembic | 1.20.1 | `alembic>=1.20,<1.21` | Schema migrations | Fixed by user. Runs synchronously with the same psycopg URL. |
| PostgreSQL | 18.7 (image `postgres:18`) | `postgres:18` (or `postgres:18.7` for strict reproducibility) | Primary datastore | 19.0 was just released (x.0). 18 has a year of patch releases behind it. Moving to 19 later is a routine major upgrade. |

### Security Libraries (backend)

| Library | Version | Pin as | Purpose | Notes |
|---------|---------|--------|---------|-------|
| argon2-cffi | 25.1.0 (bindings 26.2.0) | `argon2-cffi>=25.1,<26` | argon2id password hashing | Bindings ship `cp310-abi3-win_amd64` wheels, which work on 3.14. `PasswordHasher()` defaults to argon2id with the RFC 9106 "low memory" profile. Use `verify()` + `check_needs_rehash()`. |
| cryptography | 51.0.1 | `cryptography>=51,<52` | AES-GCM secret encryption, `secrets`-grade primitives | `cp311-abi3-win_amd64` wheel works on 3.14. |
| (stdlib) `secrets`, `hashlib`, `hmac` | — | — | Session tokens, token hashing, constant-time compare | No dependency needed. Session token = `secrets.token_urlsafe(32)`. The DB stores only `sha256(token)`. |

FastAPI's own security tutorial now recommends `pwdlib[argon2]` (0.4.2), a thin wrapper over argon2-cffi. Either choice is fine. **Use argon2-cffi directly**: it is one fewer dependency, we need exactly one algorithm, and its `check_needs_rehash` API is explicit. **Never use passlib.** It is effectively unmaintained, breaks with modern bcrypt, and relied on the `crypt` module that was removed in Python 3.13.

### Supporting Libraries (backend)

| Library | Version | Pin as | Purpose | When to Use |
|---------|---------|--------|---------|-------------|
| structlog | 26.1.0 | `structlog>=26.1,<27` | Structured JSON logging | From Phase 1. Configure once in `core/logging.py`. |
| httpx | 0.29.0 | `httpx>=0.29,<0.30` | Outbound HTTP (GitHub API, AI providers). Also required by `TestClient` | Phase 1 (tests). Later phases use it for the GitHub and LLM clients. Always set explicit timeouts. |
| email-validator | 2.4.0 | `email-validator>=2.4,<3` | `EmailStr` for the admin account | Phase 1 auth. |
| python-multipart | 0.0.34 | only if form posts are used | Form parsing | **Skip in Phase 1.** Use JSON login bodies. Add it only if a form endpoint is ever needed. |
| orjson | 3.13.0 | optional | Faster JSON | Not needed for the MVP. Has cp314 Windows wheels if profiling ever justifies it. |
| celery | 5.7.0 | later phase | Background workers | **Not Phase 1.** Celery does not officially support Windows as a worker host. Run workers in Docker (Linux) or with `--pool=solo` for local debugging. Confirm 3.14 support of `billiard`/`kombu` when that phase starts. |
| redis (redis-py) | 8.2.0 + image `redis:8.8` | later phase | Celery broker | **Not Phase 1.** PostgreSQL remains the source of truth for pipeline state (per CLAUDE.md). |

### Development Tools (backend)

| Tool | Version | Purpose | Notes |
|------|---------|---------|-------|
| pytest | 9.2.0 | Test runner | `--strict-markers`, `-ra`, `xfail_strict = true`. Never `|| true` in CI. |
| pytest-cov | 7.1.0 | Coverage | Gate on coverage of `services/` and `core/security` rather than one global number. |
| pytest-asyncio | 1.5.0 | Async tests | Only needed once async code exists (SSE). `anyio`'s pytest plugin is already installed transitively and is an alternative. Pick one and stay with it. |
| pytest-xdist | 3.8.0 | Parallel tests | Optional. Needs a DB-per-worker scheme. Defer. |
| time-machine | 3.6.0 | Clock control | Session expiry and lockout tests. Has cp314 Windows wheels. Preferred over freezegun (faster, maintained). |
| ruff | 0.17.6 | Lint + format | Replaces black, isort and flake8. Enable at least `E,F,W,I,B,UP,S,ASYNC,RUF,PT,SIM,TID`. The `S` (bandit) rules flag `subprocess`, `pickle` and hard-coded secrets. |
| mypy | 2.4.1 | Gating type checker | `strict = true` + `plugins = ["pydantic.mypy"]`. SQLAlchemy 2.x `Mapped[]` types need no plugin. Do not install the legacy `sqlalchemy2-stubs`. |
| ty (Astral) | 1.2.0 | Optional fast checker | Now 1.x. Useful as an editor-speed checker, but its pydantic-plugin-equivalent behaviour is unverified (LOW). Do not make it the gate yet. |
| pip-audit | 2.10.1 | Dependency CVE scan | Add to CI. As a security product, we should eat our own dog food. |

### Core Technologies (frontend)

| Technology | Version (2026-12-08) | Pin as | Purpose | Why Recommended |
|------------|---------------------|--------|---------|-----------------|
| Node.js | 24.21.0 (local) | `"engines": {"node": ">=24.15 <25"}` + `.nvmrc` | Runtime | Satisfies Next 16 (>=20.9), Vitest 5 (^24), jsdom 31 (^24.15) and ESLint 10. |
| Next.js | 16.5.1 | `next@16.5.x` | App Router frontend | Current stable. Turbopack is the default bundler. In Next 16, `middleware.ts` became **`proxy.ts`**. Use it only for an optimistic "has session cookie → else redirect to /login" check. The backend stays authoritative. |
| React / React DOM | 19.3.1 | `19.3.x` | UI | Required by Next 16. |
| TypeScript | **6.0.3** | `typescript@~6.0.3` | Types | **Do not take `typescript@latest` (7.0.2).** `typescript-eslint` 8.75 (pulled in by `eslint-config-next` 16.5.1) declares `peerDependency typescript >=4.8.4 <6.1.0`. TS 7 also has no JS compiler API until 7.1, and Next requires an `experimental.useTypeScriptCli` opt-in for it. Revisit when typescript-eslint supports 7.x. |
| Tailwind CSS | 4.3.5 (+ `@tailwindcss/postcss` 4.3.5) | `4.3.x` | Styling | CSS-first config (`@import "tailwindcss"; @theme {...}`). No `tailwind.config.js` is needed. `create-next-app` sets this up. |
| shadcn/ui (CLI) | `shadcn@4.24.1` | CLI, not a runtime dep | Component source generator | See "Component library decision" below. |
| Base UI | `@base-ui/react@1.9.0` | via shadcn | Accessible headless primitives | Since July 2026 this is shadcn's default for new projects. Radix (`radix-ui@1.8.3`) is still fully supported. |

### Supporting Libraries (frontend)

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| @tanstack/react-query | 5.108.6 | Server-state cache, mutations, retries | All client-side calls to the API (settings, repos, findings). |
| openapi-typescript | 7.13.0 (dev) | Generate TS types from FastAPI's `/openapi.json` | Phase 1. Script: `openapi-typescript http://localhost:8000/openapi.json -o src/lib/api/schema.d.ts`. Commit the output so drift shows up in review. |
| openapi-fetch | 0.17.0 | Typed fetch client over the generated types | Phase 1. ~6 kB and adds no runtime schema duplication. Use `credentials: "include"` and inject the CSRF header in middleware. |
| zod | 4.6.7 | Client-side form validation | Forms only. The backend Pydantic schemas stay authoritative. |
| react-hook-form + @hookform/resolvers | 7.93.0 / 7.0.12 | Forms | Login, settings pages. |
| @tanstack/react-table | 9.3.1 | Headless tables | Findings / repositories tables (later phases). v9 is a new major: follow the v9 docs, not older v8 tutorials. |
| lucide-react | 1.88.0 | Icons | shadcn's default icon set. Keep to one icon library. |
| sonner | 2.0.8 | Toasts | Via the shadcn `sonner` component. |
| next-themes | 0.4.6 | Dark/light theme | Only if theme switching is in scope. The last release was 2025-03 (stable but slow-moving). |

### Development Tools (frontend)

| Tool | Version | Purpose | Notes |
|------|---------|---------|-------|
| ESLint + eslint-config-next | 10.16.0 / 16.5.1 | Lint | Flat config. Brings typescript-eslint (hence the TS 6 pin). |
| Vitest | 5.1.2 | Unit/component tests | With `@vitejs/plugin-react` 6.3.1 and `vite-tsconfig-paths`. |
| @testing-library/react / user-event / jest-dom | 16.3.3 / 14.6.14 / 8.0.0 | Component testing | jest-dom 8 requires Node >=22. |
| jsdom | 31.0.1 | DOM environment | Requires Node ^24.15 (satisfied). |
| @playwright/test | 1.65.2 | E2E | Covers login/logout, CSRF rejection, settings round-trip and secrets-never-rendered checks. Next docs state that **async Server Components cannot be unit tested with Vitest**, so use E2E for those. |
| msw | 3.0.9 | API mocking in component tests | Optional. Prefer it over hand-mocking `fetch`. |
| Prettier (or Biome 2.6) | — | Formatting | Pick one. Recommended: **Prettier + `prettier-plugin-tailwindcss`**, because ESLint is already required by `eslint-config-next` and Biome would duplicate it. |

---

## Key Design Decisions (with rationale)

### 1. Python 3.14 — no downgrade needed

Verified on PyPI (2026-12-08). Every package with compiled code publishes a wheel installable on CPython 3.14 / win_amd64:

| Package | Wheel that serves cp314 win_amd64 |
|---------|-----------------------------------|
| pydantic-core 2.50.5 | `cp314-cp314-win_amd64` |
| SQLAlchemy 2.1.10 | `cp314-cp314-win_amd64` (pure fallback also exists) |
| psycopg-binary 3.3.9 | `cp314-cp314-win_amd64` |
| cryptography 51.0.1 | `cp311-abi3-win_amd64` (stable ABI) |
| argon2-cffi-bindings 26.2.0 | `cp310-abi3-win_amd64` (stable ABI) |
| watchfiles 1.3.0 / httptools 0.9.0 | abi3 / cp314 wheels |
| time-machine 3.6.0, orjson 3.13.0, greenlet 3.5.6 | cp314 wheels |
| asyncpg 0.32.0 | cp314 wheels (not used, but no blocker either) |
| ruff, ty, pyrefly | platform wheels (`py3-none-win_amd64`) |

Everything else (FastAPI, Starlette, Pydantic, Alembic, structlog, httpx, pytest, celery, redis) is pure Python. **Recommendation:** pin `3.14` via `.python-version` and `requires-python`. uv already has 3.13.18 installed as a fallback if a later dependency (most likely in the Celery/billiard area) lacks cp314 support, but nothing in Phase 1 needs it. Avoid the free-threaded `cp314t` interpreter.

### 2. Sync SQLAlchemy + psycopg 3 (not async + asyncpg)

**The problem:** FastAPI is async-capable, which pushes people toward `AsyncSession` + asyncpg by default. But this codebase will share its service layer between the API process and Celery workers (which are sync). In addition, async SQLAlchemy has real ergonomic hazards: `MissingGreenlet` on lazy loads, the need for `expire_on_commit=False`, and `selectinload` everywhere.

**Options:**
- (a) Async ORM + asyncpg. Workers would then need a second, sync driver (asyncpg is async-only), giving two engines, two URLs and two mental models.
- (b) Async ORM + psycopg 3 async. One driver, but services are still async and awkward to call from Celery.
- (c) **Sync ORM + psycopg 3, with plain-`def` FastAPI routes.** FastAPI runs those routes in the AnyIO threadpool (40 threads by default).

**Recommendation: (c).**
- A single-user MVP will never come near threadpool limits.
- Service functions can be called identically from routes, CLI commands, Alembic data migrations and Celery tasks.
- Lazy-load errors and greenlet issues disappear. greenlet is not even installed in SQLAlchemy 2.1 unless you ask for `[asyncio]`.
- psycopg 3 is SQLAlchemy 2.1's default PG dialect.

**Escape hatch:** because psycopg 3 supports async too, a later SSE endpoint can use `async def` + `psycopg.AsyncConnection` (for `LISTEN/NOTIFY`), or `create_async_engine("postgresql+psycopg://...")` for just that path, with no driver change.

**Rule:** never call blocking DB code from an `async def` route. Lint for it (ruff `ASYNC` rules) and review for it.

Engine settings: `pool_pre_ping=True`, `pool_size=5`, `max_overflow=5`, an explicit `connect_args={"connect_timeout": 5}`, and a session-level `statement_timeout` via an event or `options="-c statement_timeout=15000"`.

### 3. Alembic setup

- Use `alembic init` and drive it from `pyproject.toml`. Have `env.py` import `Base.metadata` and read the URL from the **same** `Settings` object, never from `alembic.ini`, so credentials are not duplicated into a checked-in file.
- Set a `MetaData(naming_convention={...})` (ix/uq/ck/fk/pk) **before the first migration**. Without it, autogenerate produces unnamed constraints that cannot be dropped reliably later.
- `compare_type=True`, `compare_server_default=True`. Every autogenerated migration gets human review, since autogenerate misses enum value changes and some server defaults. (`alembic-postgresql-enum` 1.11.1 exists if native PG enums are used. Simpler option: store status values as `TEXT` + `CHECK` constraint or a lookup table, which also keeps pipeline-state enums easy to extend.)
- Use UUID primary keys (`sqlalchemy.Uuid`, `uuid.uuid4()` generated app-side, or `uuid7` via the Python 3.14 stdlib `uuid.uuid7()` for index locality). Use `TIMESTAMPTZ` everywhere. Add `organization_id` later via migration. Do not add it as a dead column now, but keep all queries going through a repository/service layer so a tenant filter can be added in one place.
- Add a CI check that `alembic upgrade head` followed by `alembic check` reports no pending changes against a fresh DB.

### 4. FastAPI modular-monolith layout

```
platform/
  backend/
    pyproject.toml  uv.lock  .python-version  alembic.ini(or pyproject section)
    src/aiscp/
      main.py                 # create_app(): lifespan, middleware, routers, exception handlers
      core/
        config.py             # Settings(BaseSettings); get_settings() lru_cached
        logging.py            # structlog config + redaction processor
        db.py                 # engine, SessionLocal, get_session dependency
        security/
          passwords.py        # argon2 hasher wrapper
          sessions.py         # create/validate/revoke session, token hashing
          csrf.py             # origin check + token check dependency
          crypto.py           # SecretBox (AES-GCM key ring)
        errors.py             # AppError hierarchy -> problem+json handler
      modules/
        auth/      {router.py, schemas.py, service.py, models.py}
        settings/  {router.py, schemas.py, service.py, models.py}   # GitHub PAT, AI provider config
        health/    {router.py}
        (later) repositories/, scans/, findings/, remediation/, pipelines/
      cli.py                  # `aiscp create-admin`, `aiscp rotate-keys`
    migrations/  (alembic)
    tests/ {unit/, integration/, api/}
  web/                        # Next.js app
  compose.yaml
```

Rules:
- Routers stay thin (parse, authorize, call service, map result). Services hold the logic and take a `Session` plus typed args. Models are SQLAlchemy only.
- Use `Annotated[...]` dependencies, e.g. `CurrentUser = Annotated[User, Depends(require_user)]`. Do auth through router-level `dependencies=[Depends(require_user)]` so a new endpoint cannot accidentally ship unauthenticated. Add a test that walks `app.routes` and asserts every non-public route requires auth. Note that FastAPI 0.137 changed `router.routes` into a tree, so use `app.routes` / the OpenAPI schema in that test.
- Use `create_app(settings)`, a factory, so tests build the app with test settings. Use `lifespan` and never `@app.on_event`.
- Return errors in one shape (RFC 9457 `application/problem+json`). Never echo exception text or secrets to clients.
- Use `response_model` on every route. Secret fields never appear in any response schema. Settings responses expose `has_github_token: bool`, `github_token_last4` (optional), and `updated_at` only.
- Health: `/health/live` (process up, no DB) and `/health/ready` (`SELECT 1` with timeout, migrations at head).

### 5. Configuration (pydantic-settings)

- `Settings(BaseSettings)` with `model_config = SettingsConfigDict(env_prefix="AISCP_", env_file=".env", extra="forbid")`.
- Every secret field is a `SecretStr`: `database_url`, `encryption_keys`, `session_secret` (if any), and admin bootstrap password.
- Validate at startup and **fail fast**: an encryption key ring that is missing or malformed, or a non-`_test` DB name when `env=test`, is a startup crash, not a warning.
- `.env` is git-ignored. Commit `.env.example` with placeholder values only.
- `get_settings()` with `@lru_cache`, injected via `Depends`, overridable in tests.

### 6. Authentication: server-side sessions (not JWT)

**Recommendation:** an opaque session token in an HttpOnly cookie, backed by a `user_sessions` table.

| Column | Notes |
|--------|-------|
| `id` UUID | |
| `token_hash` BYTEA unique | `sha256(token)`. The raw token is never stored. |
| `user_id` FK | |
| `csrf_token_hash` | See CSRF |
| `created_at`, `last_seen_at`, `expires_at` (absolute, e.g. 7 d), idle timeout (e.g. 12 h) | |
| `revoked_at`, `ip`, `user_agent` | For audit + "log out everywhere" |

Why not JWT:
- Revocation (logout, password change, suspected compromise) requires a server-side denylist anyway.
- There is only one backend, so stateless verification has no benefit.
- JWTs in `localStorage` are XSS-exfiltratable.
- JWT libraries add algorithm-confusion footguns.

A DB lookup per request is trivial at this scale.

Cookie: `HttpOnly; Secure; SameSite=Lax; Path=/`, named `__Host-aiscp_session` in production. On `http://localhost` dev, browsers treat localhost as a secure context, so `Secure` works (MEDIUM confidence for the `__Host-` prefix on localhost across all browsers). Make the cookie name configurable so dev can drop the prefix if needed.

Login hardening:
- Use a constant-time path for unknown users (always run an argon2 verify against a dummy hash).
- Apply a failed-attempt counter + temporary lockout stored in the DB.
- Rotate the session token on login, invalidating any pre-existing session cookie.
- Write audit events for login success/failure/logout.
- No in-memory rate limiter. It breaks with multiple workers, and the DB approach suffices.

Admin bootstrap: a `aiscp create-admin` CLI reads `AISCP_ADMIN_EMAIL`/`AISCP_ADMIN_PASSWORD` once and refuses if a user already exists. The API never creates users on startup from env (that pattern silently resets passwords).

### 7. CSRF with a separate Next.js origin

The Next.js `rewrites()` proxy makes the browser see **one origin** (`localhost:3000` in dev, the app domain in prod). FastAPI is reached server-to-server. Consequences:
- There is no CORS middleware at all. Do not add `CORSMiddleware`, because a permissive CORS configuration with `allow_credentials=True` is a classic hole.
- With `SameSite=Lax`, cross-site POSTs carry no cookies, which already blocks most CSRF. Add defence in depth anyway (cheap, and required if the deployment topology changes):
  1. **Origin check** on every unsafe method (POST/PUT/PATCH/DELETE). Require `Origin` (or, when it is missing, `Sec-Fetch-Site: same-origin`) to match the configured `AISCP_FRONTEND_ORIGIN` allow-list. **Compare against config, not the `Host` header.** Behind the Next proxy, `Host` is the backend's own host.
  2. **Synchronizer token:** generate it at login, store its hash on the session row, and return it in a non-HttpOnly `aiscp_csrf` cookie (or in `GET /auth/session`). The frontend sends it as `X-CSRF-Token`. The backend compares with `hmac.compare_digest`.
- Implement this as a FastAPI dependency on mutating routers (~40 lines, fully unit-testable) rather than adding `fastapi-csrf-protect` / `starlette-csrf`. Those add config surface without adding protection here.

### 8. Encryption at rest for user secrets (GitHub PAT, AI API keys)

**Options:**
- **Fernet / MultiFernet** (`cryptography.fernet`). AES-128-CBC + HMAC-SHA256 with an authenticated timestamp. `MultiFernet.rotate()` re-encrypts under the newest key. Very hard to misuse.
- **AESGCM** (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`). AES-256-GCM with **associated data (AAD)**. Requires a unique 96-bit nonce per encryption. Random nonces are safe far beyond this app's volume.

**Recommendation: AES-256-GCM in a small `SecretBox` wrapper.**
- AAD lets us cryptographically bind each ciphertext to its context (`b"aiscp:v1:" + purpose + b":" + row_id`, e.g. `purpose="github_pat"`). A ciphertext copied into another row or column (SQL injection, buggy migration, restored backup mix-up) then fails to decrypt instead of silently yielding the wrong credential. Fernet has no AAD.
- Stored format (one `BYTEA` column, or `TEXT` base64): `version_byte || key_id (1 byte) || nonce (12) || ciphertext+tag`.
- Key ring from env: `AISCP_ENCRYPTION_KEYS="2:<base64-32-bytes>,1:<base64-32-bytes>"` and `AISCP_ENCRYPTION_ACTIVE_KEY_ID=2`. Encrypt with the active key, decrypt with whichever key_id the blob names.
- Rotation: add the new key → set it active → run `aiscp rotate-keys`, which re-encrypts all rows in a transaction and writes an audit event → remove the old key after verification.
- Generate keys with `python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"`. Document this in `.env.example`.
- Decrypted secrets exist only inside the service that uses them (the GitHub client and the AI client). Wrap them in `SecretStr`, never return them from any API, never pass them into sandbox containers, and never log them.
- Store a non-secret `last4` and a `fingerprint` (HMAC of the secret with a separate key) if the UI needs "token ending in …abcd" or change detection.

**Fallback:** if the planner wants the absolute minimum code, MultiFernet is acceptable and still supports rotation. Accept that it has no context binding.

Do **not** use pgcrypto (keys would travel in SQL and appear in `pg_stat_statements` and logs) or app-level "encryption" with the session secret.

### 9. Structured logging with redaction (structlog)

- Configure structlog with `merge_contextvars`, `add_log_level`, `TimeStamper(fmt="iso", utc=True)`, **a redaction processor**, `format_exc_info`, and then `JSONRenderer()` (prod) or `ConsoleRenderer()` (dev).
- Route stdlib logging (uvicorn, sqlalchemy, httpx) through `structlog.stdlib.ProcessorFormatter`, so third-party logs are also JSON **and also redacted**.
- Redaction processor:
  1. Drop or mask values whose key matches `(?i)(pass(word)?|secret|token|api[_-]?key|authorization|cookie|set-cookie|session|csrf|private[_-]?key)`. Recurse into dicts and lists.
  2. Run regex scrubbing on string values for known token shapes: GitHub `gh[pousr]_[A-Za-z0-9]{36,}` and `github_pat_[A-Za-z0-9_]{80,}`, `sk-[A-Za-z0-9_-]{20,}` (OpenAI-style), `AIza[0-9A-Za-z_-]{35}` (Google), and `Bearer\s+\S+`.
  3. Unwrap `SecretStr` to `"**********"`.
- Write a request-ID middleware that binds `request_id` (and later `pipeline_id`) via `structlog.contextvars`.
- Do not log request or response bodies by default. Never log `httpx` request headers.
- **Test:** a unit test feeds a known fake PAT and API key through every log path (app log, uvicorn access log, exception with secret in message) and asserts that the token text does not appear in captured output.

### 10. Backend testing

- `TestClient(create_app(test_settings))`, which uses httpx under the hood. Sync tests suit the sync design.
- **Real PostgreSQL, not SQLite.** SQLite would hide UUID, `TIMESTAMPTZ`, JSONB, constraint and locking behaviour.
- **Use the compose Postgres with a dedicated `aiscp_test` database** (created by an init script in `compose.yaml`). Do not use testcontainers. Rationale: testcontainers on Windows requires Docker socket access plus the Ryuk reaper container, and it starts slowly per session. Compose Postgres is already running for dev, and CI can use the identical setup via GitHub Actions `services: postgres:18`. Safety guard: a session fixture refuses to run unless the DB name ends with `_test`.
- Session fixture: `alembic upgrade head` once per session (this also tests the migrations). Per test: open a connection, begin an outer transaction, and bind a `Session(join_transaction_mode="create_savepoint")`, then roll back at teardown. This gives isolated, fast tests even when code under test calls `commit()`.
- Required negative tests for Phase 1:
  - unauthenticated access to every protected route → 401
  - CSRF missing, wrong, or wrong-Origin → 403
  - expired or revoked session
  - lockout
  - secret never present in any JSON response or log
  - decrypt with tampered ciphertext or wrong AAD fails
  - missing encryption key → startup failure
  - readiness fails when the DB is down

### 11. Next.js ↔ FastAPI wiring

- `next.config.ts`: `async rewrites() { return [{ source: "/api/:path*", destination: \`${process.env.API_INTERNAL_URL}/:path*\` }] }`, with `API_INTERNAL_URL=http://127.0.0.1:8000` in dev. FastAPI routes are mounted without the `/api` prefix, or with it and the rewrite keeps it. Pick one and document it.
- Data fetching: **client components + TanStack Query + openapi-fetch against `/api/...`** for the authenticated dashboard. This keeps cookies first-party and lets the browser send them automatically.
- Server Components that need data must forward the cookie explicitly (`(await cookies()).toString()`) to `API_INTERNAL_URL`. Use this sparingly in the MVP.
- `proxy.ts` (formerly middleware) does an optimistic redirect only. It does **not** perform authorization.
- **SSE caveat (later phase):** streaming through Next's rewrite proxy can be buffered by compression. FastAPI's `EventSourceResponse` already sends `X-Accel-Buffering: no`, `Cache-Control: no-cache` and 15 s keep-alive pings, but verify end-to-end. If rewrites buffer, either set `compress: false` in `next.config` or route `/api/*` through a tiny reverse proxy (Caddy) in front of both apps (LOW confidence; needs a spike in the live-updates phase).

### 12. Component library decision

**Recommendation: shadcn/ui (Tailwind v4, Base UI primitives, default for `npx shadcn init`), one style preset, extended in-repo.**

Why:
- Components are copied into `src/components/ui`, so we own the code. There is no runtime dependency on a styling library, and it is Tailwind-native, which matches the "coherent design system" rule.
- Accessibility (focus management, ARIA, keyboard) comes from Base UI/Radix primitives.
- 21st.dev (listed in CLAUDE.md for component discovery) is a shadcn-compatible registry, so discovered components drop in.
- It has a data-table pattern (TanStack Table) plus charts (Recharts wrapper), which a findings dashboard needs.

Base UI vs Radix: shadcn switched its default to Base UI in July 2026. Radix is "still fully supported" and both coexist. For a greenfield app, take the default (Base UI). **If** a needed 21st.dev/registry component is Radix-only, it can coexist, but prefer porting to keep one primitive family (MEDIUM confidence; revisit during the design-system phase with Hallmark/UI-UX skills).

Rejected:
- MUI and Ant Design: own styling systems that fight Tailwind, and a generic look.
- Mantine: a CSS-modules-based system, so it duplicates Tailwind.
- DaisyUI: class-based theming, weaker a11y primitives.
- Mixing Headless UI + Radix + Base UI: inconsistent APIs.

### 13. Docker Compose on Windows (Docker Desktop + WSL2)

```yaml
# platform/compose.yaml
services:
  postgres:
    image: postgres:18
    environment:
      POSTGRES_USER: aiscp
      POSTGRES_PASSWORD: ${AISCP_DB_PASSWORD:?set in .env}
      POSTGRES_DB: aiscp
    ports: ["127.0.0.1:5432:5432"]          # bind to loopback only
    volumes:
      - pgdata:/var/lib/postgresql          # PG 18 image: mount the parent dir, not .../data
      - ./infra/postgres/init:/docker-entrypoint-initdb.d:ro   # creates aiscp_test
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U aiscp -d aiscp"]
      interval: 5s
      timeout: 3s
      retries: 10
volumes:
  pgdata:
```

Notes:
- **Named volume, never a bind mount for PGDATA** on Windows/OneDrive. Bind mounts across the Windows↔WSL2 boundary are slow and hit permission/fsync issues.
- The **postgres 18+ official image changed its data layout** (PGDATA is version-scoped under `/var/lib/postgresql/18/docker`, and the recommended mount is `/var/lib/postgresql`). Many older tutorials mount `/var/lib/postgresql/data`, which is wrong for 18 (MEDIUM confidence; verify against the image README when writing compose).
- Publish on `127.0.0.1` only, so the dev DB is not exposed on the LAN.
- The API and Next run natively on Windows during dev (fast reload). Only Postgres (and later Redis and the sandbox) run in Docker.

---

## Installation

```bash
# Backend (from platform/backend)
uv init --package --name aiscp --python 3.14
uv add "fastapi>=0.165.2,<0.166" "uvicorn[standard]>=0.56,<0.57" \
       "pydantic>=2.14,<3" "pydantic-settings>=2.16,<3" email-validator \
       "sqlalchemy>=2.1.10,<2.2" "psycopg[binary]>=3.3.9,<3.4" "alembic>=1.20,<1.21" \
       "argon2-cffi>=25.1,<26" "cryptography>=51,<52" "structlog>=26.1,<27" "httpx>=0.29,<0.30"
uv add --dev pytest pytest-cov time-machine ruff mypy pip-audit

# Frontend (from platform/)
npx create-next-app@16.5 web --ts --tailwind --eslint --app --src-dir --import-alias "@/*"
cd web
npm install -D typescript@~6.0.3            # override create-next-app if it pulls 7.x
npx shadcn@latest init                       # Base UI default; add -b radix only by explicit decision
npm install @tanstack/react-query openapi-fetch zod react-hook-form @hookform/resolvers lucide-react
npm install -D openapi-typescript vitest @vitejs/plugin-react vite-tsconfig-paths jsdom \
  @testing-library/react @testing-library/user-event @testing-library/jest-dom \
  @playwright/test prettier prettier-plugin-tailwindcss
npx playwright install chromium
```

## Alternatives Considered

| Recommended | Alternative | When to Use Alternative |
|-------------|-------------|-------------------------|
| Sync SQLAlchemy + psycopg 3 | Async SQLAlchemy + asyncpg | Thousands of concurrent long-lived DB-bound requests, with workers that are also async. Not this MVP. |
| Server-side sessions | JWT (PyJWT 2.15) | Multiple independent backends needing stateless verification, or machine-to-machine API tokens (a later "API keys for CI" feature should use hashed opaque tokens anyway). |
| AES-GCM SecretBox | MultiFernet | You want the least code and accept no ciphertext-to-row binding. |
| argon2-cffi | pwdlib[argon2] | You want FastAPI-docs parity or multi-algorithm migration support. |
| structlog | stdlib `logging` + python-json-logger | You want zero extra deps. You still need a hand-written redaction filter, and contextvars binding is clumsier. |
| Compose Postgres test DB | testcontainers 4.15 | CI runners without a service-container feature, or a need for per-test-session throwaway DBs. |
| mypy --strict | pyright / basedpyright / ty | The editor already runs pyright (fine as a second opinion). Keep one gating checker in CI. |
| Next rewrites (same origin) | CORS with credentials | Frontend and API on different registrable domains in prod. Avoid if at all possible. |
| shadcn/ui (Base UI) | shadcn/ui (Radix, `-b radix`) | A required component ecosystem is Radix-only. |

## What NOT to Use

| Avoid | Why | Use Instead |
|-------|-----|-------------|
| passlib | Unmaintained, broken with bcrypt ≥4.1 and Python 3.13+ (`crypt` removed) | argon2-cffi |
| python-jose | Unmaintained, history of CVEs | Not needed (no JWT). If ever needed, PyJWT. |
| JWT in `localStorage` | XSS token theft, no revocation | HttpOnly session cookie |
| `CORSMiddleware(allow_origins=["*"], allow_credentials=True)` | Credentialed cross-origin access from anywhere | Same-origin via rewrites, no CORS |
| SQLite for tests | Hides PG-specific behaviour (UUID, TIMESTAMPTZ, JSONB, locking) | Real Postgres `aiscp_test` DB |
| `Base.metadata.create_all()` in app startup | Diverges from migrations, masks migration bugs | `alembic upgrade head` (tests too) |
| `@app.on_event("startup")` | Deprecated | `lifespan` |
| `typescript@latest` (7.x) right now | typescript-eslint peer range `<6.1.0`, Next needs opt-in CLI checker | `typescript@~6.0.3` |
| SQLAlchemy 1.x-style `session.query()` / `declarative_base()` | Legacy API | 2.0-style `select()`, `DeclarativeBase`, `Mapped[]` |
| `sqlalchemy2-stubs` / SQLAlchemy mypy plugin | Obsolete for 2.x | Native `Mapped[]` typing |
| pgcrypto for secrets | Keys transit SQL, end up in logs/stats | App-side AES-GCM |
| Mixing MUI/Chakra/Mantine with Tailwind | Two styling systems, inconsistent design | shadcn/ui only |
| Bind-mounting PGDATA from the OneDrive folder | Slow, permissions, sync corruption | Named Docker volume |
| `|| true` in CI, blanket `except Exception: pass` | Hides failures (and the reference repo already has this defect) | Fail the build |

## Stack Patterns by Variant

**If live pipeline updates are added (later phase):**
- Use FastAPI's built-in `EventSourceResponse` + PostgreSQL `LISTEN/NOTIFY` (psycopg async) or short polling of the pipeline table.
- Because PostgreSQL is the source of truth, Redis pub/sub is not needed for SSE at single-user scale.

**If Celery workers are added:**
- Run them in Linux containers (Celery does not support Windows hosts). Reuse the sync service layer and psycopg engine. Use Redis 8.x as the broker only.
- Store task state transitions in PostgreSQL, not in the Celery result backend.

**If the project stays inside OneDrive:**
- Set `UV_PROJECT_ENVIRONMENT` to a path outside OneDrive (or mark `.venv`/`node_modules`/`.next` as "always keep on this device" and expect sync churn).
- **Strong recommendation: move the repo to a non-synced path (e.g. `C:\dev\ai-security-plane`).** OneDrive sync of `node_modules` (~100k files) and `.venv` causes file-lock errors during `npm install`/`uv sync` and Next.js dev rebuilds.

## Version Compatibility

| Package | Compatible With | Notes |
|---------|-----------------|-------|
| fastapi 0.165.2 | starlette 1.10.x, pydantic 2.14, Python ≥3.11 | Pin the minor; read release notes before bumping (frequent breaking minors). |
| sqlalchemy 2.1.10 | psycopg 3.3.x (default dialect), Python ≥3.11, mypy ≥1.7 | No greenlet unless `sqlalchemy[asyncio]`. |
| alembic 1.20.1 | sqlalchemy 2.1 | |
| psycopg[binary] 3.3.9 | CPython 3.10–3.15 win_amd64 wheels | Includes libpq. No system install needed. |
| pydantic-settings 2.16.4 | pydantic 2.14, Python ≥3.11 | |
| next 16.5.1 | react 19.3, node ≥20.9 | `middleware.ts` → `proxy.ts`. Turbopack default. |
| eslint-config-next 16.5.1 | typescript-eslint ^8.56 → **typescript <6.1** | The reason for the TS 6.0.3 pin. |
| vitest 5.1.2 | node ^22.12 / ^24, @vitejs/plugin-react 6.3 | |
| jsdom 31.0.1 | node ^24.15 | Local 24.21 OK. |
| @testing-library/jest-dom 8.0.0 | node ≥22 | |
| tailwindcss 4.3.5 | @tailwindcss/postcss 4.3.5, shadcn 4.24 | |
| postgres:18 image | volume at `/var/lib/postgresql` | Layout change vs ≤17 images. |

## Sources

- PyPI JSON API (`https://pypi.org/pypi/<pkg>/json`): queried 2026-12-08 for all Python versions, `requires_python`, and Windows wheel filenames. HIGH
- npm registry (`npm view`): queried 2026-12-08 for all JS versions, engines, dist-tags and peerDependencies (typescript-eslint `typescript <6.1.0`). HIGH
- Docker Hub tag API: postgres 18.7 / 19.0, python 3.14.10-slim, redis 8.8. HIGH
- [FastAPI SSE docs](https://fastapi.tiangolo.com/tutorial/server-sent-events/): `fastapi.sse.EventSourceResponse` since 0.135, keep-alive and `X-Accel-Buffering`. HIGH
- [FastAPI OAuth2/JWT tutorial](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/): now recommends `pwdlib[argon2]` + PyJWT. HIGH
- [FastAPI release notes](https://fastapi.tiangolo.com/release-notes/) and [0.137.0 release](https://github.com/fastapi/fastapi/releases/tag/0.137.0): frequent breaking minors, router tree refactor. HIGH
- [SQLAlchemy 2.1 migration guide](https://docs.sqlalchemy.org/en/21/changelog/migration_21.html): psycopg default driver, greenlet in `[asyncio]` extra, Python ≥3.11, dataclass/autoflush changes. HIGH
- [shadcn changelog: Base UI as default (July 2026)](https://ui.shadcn.com/docs/changelog/2026-07-base-ui-default) and [shadcn Next.js install](https://ui.shadcn.com/docs/installation/next). HIGH
- [Next.js TypeScript config docs](https://nextjs.org/docs/app/api-reference/config/typescript) / [useTypeScriptCli](https://nextjs.org/docs/app/api-reference/config/next-config-js/useTypeScriptCli): TS 7 requires opt-in CLI checker. MEDIUM (exact 16.5 default unconfirmed)
- [Next.js rewrites docs](https://nextjs.org/docs/app/api-reference/config/next-config-js/rewrites). HIGH for external-destination proxying.
- SSE buffering through Next rewrites: [vercel/next.js discussion #48427](https://github.com/vercel/next.js/discussions/48427), [Medium: Fixing slow SSE in Next.js](https://medium.com/@oyetoketoby80/fixing-slow-sse-server-sent-events-streaming-in-next-js-and-vercel-99f42fbdb996). LOW (community, needs a spike)
- `cryptography` AESGCM / Fernet / MultiFernet APIs, argon2-cffi `PasswordHasher` defaults, structlog `ProcessorFormatter`: training knowledge consistent with current versions. MEDIUM-HIGH (verify signatures via Context7 during Phase 1 implementation)
- postgres 18 image volume layout change: training knowledge. MEDIUM (confirm in the Docker Hub README when writing compose)

---
*Stack research for: AI Security Control Plane (single-user MVP foundation)*
*Researched: 2026-12-08*
