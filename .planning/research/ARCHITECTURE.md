# Architecture Research

**Domain:** AI-assisted application-security control plane (single-user MVP, growing into multi-tenant)
**Researched:** 2026-12-08
**Confidence:** MEDIUM-HIGH. The structure follows the blueprint and CLAUDE.md, and I checked it against the reference code. A few framework-level claims are MEDIUM and are marked inline: SSE through a Next.js rewrite, and sync vs async SQLAlchemy.

---

## Main recommendations (read these first)

1. **Add `organization_id` in the foundation phase.** Create an `organizations` table, seed one row ("personal workspace"), and put `organization_id NOT NULL` on every tenant-owned table from the first migration. Every repository-layer query takes a `Scope`. Adding the column later means backfilling every table and auditing every query. Adding it now costs about one table and one dependency. The blueprint already says "a personal workspace can be an organization with one member" (§4.1).
2. **Use two pipeline kinds, not one long state machine.** The blueprint's linear chain (RECEIVED → … → MERGED) mixes two lifecycles. A *scan pipeline* is system-triggered, short and automatic. A *remediation pipeline* is user-triggered, waits on humans, and can run for days. Model them as separate `pipelines.kind` values, each with its own transition table, and link a remediation to the scan that produced its findings.
3. **Incremental scanning without webhooks.** With a PAT and a local single-user deployment there is no public URL for GitHub webhooks. Incremental scans therefore mean "compare the stored `last_scanned_sha` with the current branch head (via the GitHub API) and scan the range". The user starts this manually, or a periodic poller does. Keep the event-ingestion interface, normalized to a `RepositoryEvent`, so webhooks can be added later without touching the orchestrator.
4. **Untrusted execution never runs in the API process, and the validation worker never holds secrets.** The API only enqueues jobs. The general worker (git, scanning, AI) holds the PAT and AI key only at the moment it uses them. The validation worker runs in a separate process with a separate environment: no `APP_ENCRYPTION_KEY`, no PAT, no AI key. It receives a workspace tarball and a patch artifact, and returns a verdict.
5. **Serve the frontend and backend from the same origin through a Next.js rewrite, with no CORS.** FastAPI owns the session cookie (HttpOnly, SameSite=Lax). Next.js is not a second auth system.

---

## Standard Architecture

### System Overview

```
┌──────────────────────────────────────────────────────────────────────────┐
│ BROWSER  (Next.js App Router UI; never sees secrets; never runs git)      │
└───────────────┬──────────────────────────────────────────────────────────┘
                │ same-origin  /api/*  (cookie: session, HttpOnly, SameSite=Lax)
┌───────────────▼──────────────────────────────────────────────────────────┐
│ NEXT.JS SERVER  (rendering + rewrite /api/:path* -> FastAPI; proxy.ts      │
│                  only does "no cookie -> redirect to /login" UX)          │
└───────────────┬──────────────────────────────────────────────────────────┘
                │ HTTP (loopback / private network)
┌───────────────▼──────────────────────────────────────────────────────────┐
│ FASTAPI CONTROL PLANE  (modular monolith, trusted code only)              │
│  identity | credentials | integrations | projects | pipelines(orchestr.)  │
│  scans | findings | remediation | publishing | audit | health | SSE       │
│  -> writes intent (pipeline + job rows), never executes repo code         │
└───────┬───────────────────────────────┬──────────────────────────────────┘
        │ SQL (source of truth)         │ dispatch(job_id)  (Celery/Redis — transport only)
┌───────▼─────────┐            ┌────────▼───────────────────────────────────┐
│ POSTGRESQL      │◄───────────┤ GENERAL WORKER  (queues: repo_io, scan,     │
│ state, findings,│  results,  │  ai, publish)                               │
│ jobs, events,   │  events    │  git clone/fetch/diff · scanner engines ·   │
│ audit, encrypted│            │  model calls · patch build · PR creation   │
│ credentials     │            │  holds PAT/AI key ONLY during the call      │
└───────▲─────────┘            └────────┬───────────────────────────────────┘
        │                               │ workspace tarball + patch artifact (by ref)
        │                      ┌────────▼───────────────────────────────────┐
        │  verdict only        │ VALIDATION WORKER (queue: validation)       │
        └──────────────────────┤  NO encryption key, NO PAT, NO AI key       │
                               │  drives Docker: disposable container,       │
                               │  --network none, non-root, cpu/mem/pids/    │
                               │  time limits, read-only rootfs, no socket   │
                               └────────┬───────────────────────────────────┘
                                        │ docker run (untrusted repo code)
                               ┌────────▼───────────────────────────────────┐
                               │ SANDBOX CONTAINER (disposable)              │
                               └────────────────────────────────────────────┘
  ARTIFACT STORE (interface; MVP = local content-addressed dir OUTSIDE OneDrive,
  later MinIO/S3): scan reports, patches, validation logs. Postgres stores ref + sha256.
```

### Component Responsibilities

| Component | Owns | Talks to | Must never |
|---|---|---|---|
| Next.js frontend | Rendering, navigation, forms, SSE consumption | FastAPI via same-origin `/api` | Hold tokens or keys, make authorization decisions, call GitHub directly |
| `identity` module | users, organizations, memberships, sessions, login/logout, password hashing | audit | Trust a client-supplied `organization_id` |
| `credentials` module | Encrypted secret storage (AES-256-GCM, keyring with versions, AAD bound to org + credential id + kind) | audit | Return plaintext in any response or log line; have a "get secret" HTTP route |
| `integrations` module | GitHub connection (auth_type=`pat` in MVP, `app` later), token verification, account login | credentials, providers | Embed the PAT in git remote URLs or `.git/config` |
| `providers` package | `SourceControlProvider` Protocol plus the GitHub implementation (REST) | GitHub API | Leak GitHub types into pipeline code |
| `projects` module | Registered repositories: provider ids, default branch, `last_scanned_sha` | integrations, providers | — |
| `pipelines` module (orchestrator) | Pipeline and job rows, transition tables, leases, retries, timeouts, `pipeline_events` | every worker-facing module | Be driven by an LLM; skip states |
| `scans` / `findings` modules | scan_runs, normalized findings, fingerprints, occurrences, baseline/delta correlation | artifact store | Let AI delete or suppress scanner evidence |
| `ai` package | `ModelProvider` interface (Gemini, OpenAI-compatible, Ollama), budgets, timeouts, JSON-schema output validation | credentials (at call time) | Decide pipeline transitions |
| `remediation` module | Remediation requests, patch artifacts, patch verification (paths, context, size) | ai, validation, publishing | Write into a real checkout in place |
| `validation` module and worker | Sandbox runs, statuses PASSED / FAILED / NOT_APPLICABLE / SKIPPED / INFRA_ERROR | Docker | Report PASSED with zero executed checks |
| `publishing` module | Branch from a fresh base SHA, apply patch, commit, push, open PR, `pull_requests` rows | providers, credentials | Force-push, merge (out of MVP scope) |
| `audit` module | Append-only `audit_events` | all | Be updated or deleted through the API |

---

## Recommended Project Structure

```
platform/
├── backend/
│   ├── pyproject.toml              # uv-managed; ruff + mypy/pyright + pytest config
│   ├── alembic.ini
│   ├── alembic/                    # env.py imports models via app.db.base (single metadata)
│   │   └── versions/
│   ├── src/aisec/                  # importable package (src layout prevents CWD import accidents)
│   │   ├── main.py                 # create_app(settings) factory: routers, middleware, handlers
│   │   ├── core/
│   │   │   ├── config.py           # pydantic-settings; one Settings object, env-only secrets
│   │   │   ├── logging.py          # structlog JSON + redaction processor (token/key patterns)
│   │   │   ├── errors.py           # DomainError hierarchy -> problem+json handlers
│   │   │   ├── crypto.py           # AES-GCM encrypt/decrypt, keyring, AAD helpers
│   │   │   ├── passwords.py        # argon2id hashing
│   │   │   ├── ids.py              # uuid.uuid7() (stdlib in Python 3.14)
│   │   │   └── clock.py            # injectable now() for tests
│   │   ├── db/
│   │   │   ├── base.py             # DeclarativeBase, naming convention, mixins (TenantOwned, Timestamps)
│   │   │   └── session.py          # engine + sessionmaker; get_session dependency
│   │   ├── api/
│   │   │   ├── deps.py             # SessionDep, CurrentUser, ScopeDep, service factories
│   │   │   ├── middleware.py       # request-id, origin/CSRF check, security headers
│   │   │   └── v1.py               # include_router for each module
│   │   ├── modules/                # one folder per bounded context, same internal shape
│   │   │   ├── identity/           # models.py schemas.py repository.py service.py router.py
│   │   │   ├── credentials/
│   │   │   ├── integrations/
│   │   │   ├── audit/
│   │   │   ├── health/
│   │   │   ├── projects/           # (repos phase)
│   │   │   ├── pipelines/          # state_machine.py, jobs.py, events.py (SSE), dispatcher.py
│   │   │   ├── scans/              # (scanning phase)
│   │   │   ├── findings/
│   │   │   ├── remediation/        # (AI phase)
│   │   │   ├── validation/         # (Docker phase) — API-side records only
│   │   │   └── publishing/         # (PR phase)
│   │   ├── providers/              # SourceControlProvider Protocol + github/ (httpx client)
│   │   ├── engines/                # PURE libraries: no DB, no settings, no network
│   │   │   ├── diff/               # unified-diff parser (ported, fixed)
│   │   │   ├── rules/              # regex rule engine + rule catalogue (ported, fixed)
│   │   │   ├── normalize/          # tool output -> canonical Finding; fingerprinting
│   │   │   ├── patch/              # structured edits -> unified diff; path/context/size checks
│   │   │   └── sandbox/            # container spec builder (args, limits) — no execution
│   │   ├── ai/                     # ModelProvider Protocol, providers, prompt templates, schemas
│   │   ├── artifacts/              # ArtifactStore Protocol + LocalFsArtifactStore
│   │   └── workers/
│   │       ├── app.py              # Celery app (or chosen queue) — transport config only
│   │       ├── general.py          # task entrypoints: thin, call module services
│   │       └── validation.py       # separate entrypoint, separate env file, no crypto key
│   └── tests/
│       ├── unit/                   # engines/*, state machine, crypto, fingerprints
│       ├── integration/            # real Postgres (testcontainers or compose), Alembic upgrade
│       ├── api/                    # httpx AsyncClient/TestClient + dependency_overrides
│       └── security/               # secret-never-returned, tenant scope, path traversal, sandbox
├── frontend/
│   ├── package.json
│   ├── next.config.ts              # rewrites: /api/:path* -> BACKEND_INTERNAL_URL
│   ├── src/
│   │   ├── proxy.ts                # Next 16 (formerly middleware.ts): cookie-presence redirect only
│   │   ├── app/
│   │   │   ├── (auth)/login/page.tsx
│   │   │   ├── (app)/layout.tsx    # app shell; server-side GET /api/v1/me with forwarded cookie
│   │   │   ├── (app)/page.tsx      # overview
│   │   │   ├── (app)/repositories/[projectId]/...
│   │   │   ├── (app)/findings/[findingId]/page.tsx
│   │   │   ├── (app)/pipelines/[pipelineId]/page.tsx   # SSE timeline
│   │   │   ├── (app)/remediations/[id]/page.tsx        # diff + validation evidence + "Open PR"
│   │   │   └── (app)/settings/{github,ai}/page.tsx
│   │   ├── lib/api/                # generated types from FastAPI OpenAPI + thin fetch client
│   │   ├── components/ui/          # design-system primitives (one library, chosen in UI phase)
│   │   └── features/               # feature components (findings-table, pipeline-timeline, ...)
│   └── tests/
├── sandbox/
│   └── images/                     # pinned validation images (python, node), non-root user
└── infra/
    ├── compose.yaml                # postgres (+ redis when workers land)
    └── env/                        # *.example files only; real .env files gitignored
```

### Structure Rationale

- **`modules/<context>/{router,service,repository,models,schemas}.py`.** Every context has the same shape, so a new module is predictable and no file becomes huge. `router.py` handles HTTP only: parse, `Depends`, call the service, map to a response schema. `service.py` holds business rules, authorization, audit calls and the transaction boundary. `repository.py` holds the SQLAlchemy queries and always takes a `Scope`. Modules call each other through `service` functions, never through another module's repository or models.
- **`engines/` are pure.** The ported scanner, diff parser, patch verifier and sandbox spec builder take inputs and return values. They have no DB, no settings and no network. This makes them unit-testable on fixture repos, reusable from a future CLI or CI adapter (blueprint §4.9), and keeps the "untrusted input in, data out" boundary obvious.
- **`workers/` entrypoints are thin.** A task loads the job row, calls a module service and records the result. Business logic never lives in a Celery task, so swapping the queue later (Celery, Dramatiq, or a Postgres SKIP LOCKED queue) only touches `workers/app.py` and `pipelines/dispatcher.py`.
- **The `src/` layout** stops the package being shadowed by files in the current directory. The reference repo has exactly this class of bug (see the porting table).
- **The Next.js `(app)` route group** shares one authenticated shell layout. `(auth)` is unauthenticated.
- **Keep heavy and churny directories out of OneDrive:** `.venv`, `node_modules`, `.next`, the artifact store and git workspaces. Set `UV_PROJECT_ENVIRONMENT` and `WORKSPACE_ROOT` / `ARTIFACT_ROOT` to `%LOCALAPPDATA%\aisec\...`. OneDrive locking and syncing of cloned repositories breaks `git` and Docker bind mounts on Windows.

---

## Architectural Patterns

### Pattern 1: Scope-first dependency injection (cheap future multi-tenancy)

**What:** Every authenticated request resolves `CurrentUser`, then `Scope(organization_id, user_id)` from the user's single membership. Services and repositories take `scope` as their first argument. Repository methods always filter on `organization_id == scope.organization_id`.
**When to use:** Every tenant-owned read or write, from the foundation phase on.
**Trade-offs:** About one extra argument per call. In return, the later move to multiple orgs becomes "let the user pick a membership" rather than a rewrite.

```python
# api/deps.py
SessionDep = Annotated[Session, Depends(get_session)]

def get_current_user(request: Request, db: SessionDep) -> User:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise Unauthenticated()
    return identity_service.user_for_session_token(db, token)   # hashes token, checks expiry/revocation

CurrentUser = Annotated[User, Depends(get_current_user)]

def get_scope(user: CurrentUser, db: SessionDep) -> Scope:
    m = identity_service.primary_membership(db, user.id)        # MVP: exactly one
    return Scope(organization_id=m.organization_id, user_id=user.id)

ScopeDep = Annotated[Scope, Depends(get_scope)]

# modules/projects/router.py
@router.get("/projects", response_model=list[ProjectOut])
def list_projects(scope: ScopeDep, db: SessionDep):
    return projects_service.list_projects(db, scope)
```

Use `app.dependency_overrides` in tests (for settings, clock, provider fakes). Use FastAPI `Depends` factories rather than a DI container, which would be over-engineering at this size.

### Pattern 2: Postgres-authoritative jobs, queue as transport only

**What:** Each unit of work is first a `pipeline_jobs` row (`status`, `attempt`, `max_attempts`, `lease_expires_at`, `idempotency_key UNIQUE`, `error_category`). The dispatcher commits the row and then sends only `job_id` to the queue. The worker claims the job with a conditional `UPDATE ... WHERE id=:id AND status IN ('QUEUED','RETRY_WAIT') RETURNING`, does the work, and records the result and the next transition in one transaction. A periodic reaper re-queues expired leases.
**When to use:** All background work. Never trust the Celery result backend or Redis for state.
**Trade-offs:** Slightly more code than "just `.delay()`". In exchange, worker crashes, duplicate deliveries and Redis loss are all recoverable. This is CLAUDE.md's "PostgreSQL is the source of truth" made concrete. Note: for one user and one machine, a Postgres `SKIP LOCKED` queue could remove Redis entirely. That would be a core-tech deviation needing an ADR and approval, and this pattern keeps that switch cheap either way.

### Pattern 3: Deterministic transition table per pipeline kind

**What:** `state_machine.py` declares `ALLOWED: dict[Kind, dict[State, set[State]]]`. The single function `transition(db, pipeline_id, from_, to, actor, reason)` does a conditional update (`WHERE status = :from_`), appends a `pipeline_events` row with a monotonic `sequence`, and appends `audit_events` for sensitive transitions, all in one transaction.

- *Scan pipeline:* `QUEUED → ACQUIRING_SOURCE → SCANNING → NORMALIZING → COMPLETED | COMPLETED_WITH_FINDINGS`. Terminal states: `FAILED`, `CANCELLED`. Optional `AI_TRIAGE` once the AI phase lands.
- *Remediation pipeline:* `REQUESTED → GENERATING_PATCH → PATCH_REJECTED | PATCH_READY → VALIDATING → VALIDATION_FAILED | AWAITING_REVIEW → PUBLISHING → PR_OPEN`. Terminal states: `FAILED`, `CANCELLED`, `DISCARDED`. The transition `AWAITING_REVIEW → PUBLISHING` requires `actor_type='user'` and is rejected for worker or AI actors.

**Trade-offs:** States are stored as `text` plus a CHECK constraint (or as validated Python enums), not native PG enums. Alembic handles changes to native enums poorly, and these state sets will change in every phase.

### Pattern 4: Credentials are write-only through the API

**What:** `PUT /api/v1/settings/github-token` and `PUT /api/v1/settings/ai-provider` accept secrets. `GET` returns only `{configured, provider, model, verified_at, token_kind, account_login}`. Never return last-4 for PATs, because some classic tokens share prefixes; a hash-derived `fingerprint` is enough to tell keys apart. Decryption is a service function, `credentials_service.use(scope, kind, purpose) -> SecretStr`, called only from worker code paths and the "test connection" action. Each call writes an audit event with `purpose`.
**Encryption:** AES-256-GCM with a random 96-bit nonce. AAD is `f"{org_id}:{credential_id}:{kind}"`, which stops ciphertext being swapped between rows. `key_version` is stored per row to allow rotation. The key comes from the `APP_ENCRYPTION_KEYS` environment variable and never from the database.

---

## Data Flow

### Request flow (synchronous, API)

```
Browser action
  → Next.js (same origin) rewrite /api/v1/...
  → FastAPI middleware: request-id, Origin/Sec-Fetch-Site check on unsafe methods
  → router: parse + Depends(Scope)
  → service: authorize, validate, write rows, audit, (optionally) create pipeline + job
  → commit → dispatcher.send(job_id)          # after commit, never before
  ← response schema (never contains secrets)
```

### Background flow (scan)

```
POST /projects/{id}/scans {mode: baseline|incremental}
  → pipelines.create(kind=scan, base_sha?, head_sha resolved via provider)   [API]
  → job repo_io: fetch at immutable head_sha into WORKSPACE_ROOT/<pipeline>  [general worker; PAT via askpass]
  → job scan:   engines.rules + external tools on workspace (no network)     [general worker or tool container]
  → normalize + fingerprint → findings / finding_occurrences / scan_runs     [general worker → Postgres]
  → transition → pipeline_events rows                                         [Postgres]
  → SSE endpoint tails pipeline_events (id > Last-Event-ID) → browser          [API]
```

### Background flow (remediation, then PR)

```
User selects finding(s) → POST /findings/{id}/remediations                      [API]
  → job ai: build bounded context (finding + enclosing function + few files),
            secrets redacted → ModelProvider → JSON-schema-validated edits      [general worker]
  → engines.patch: verify paths (Path.resolve + relative_to, no symlinks,
            allowlisted extensions, size cap, exact original-context match)
            → unified diff artifact (sha256) in ArtifactStore                   [general worker]
  → job validation: tarball(workspace @ source_sha) + patch → disposable container,
            apply patch, run checks + rescan → verdict + bounded, redacted logs   [validation worker]
  → AWAITING_REVIEW: user views diff + evidence in UI
  → User clicks "Open PR" (explicit human action, audited)                      [API]
  → job publish: re-fetch base branch head; if it moved, re-apply patch / re-validate,
            create branch remediation/<finding>-<short>, commit, push (no force),
            create PR via REST; idempotency key = remediation_id                 [general worker]
  → pull_requests row + PR_OPEN event
```

### Key data-flow rules

1. **Direction:** the browser talks to the API, and the API writes to Postgres and dispatches a job id. Workers write to Postgres and the artifact store. The SSE endpoint reads Postgres. Workers never call the API, and the API never waits on a worker.
2. **Secrets flow in one direction:** browser → API → encrypted at rest → decrypted inside a worker at the moment of use. They never reach a response, a log, an artifact, a job payload or the validation worker.
3. **Untrusted data flows in one direction:** repository content and AI output enter as data, are validated by deterministic engines, and are executed only inside the sandbox container.

---

## Foundation-phase schema: create now vs later

| Table | Phase | Notes |
|---|---|---|
| `organizations` | **Foundation** | Seed one row on first admin bootstrap. Keeps tenancy cheap later. |
| `users` | **Foundation** | `email`, `password_hash` (argon2id), `is_active`. Bootstrap the single user from env/CLI command, not from an open signup route. |
| `memberships` | **Foundation** | `(organization_id, user_id, role)`, with role fixed to `owner` in the MVP. One small table that makes `get_scope` identical to the future multi-org version. |
| `sessions` | **Foundation** | Opaque random token in the cookie. Store only `sha256(token)`, plus `expires_at`, `revoked_at`, `last_seen_at`, `user_agent`. DB sessions, not JWTs, because they must be revocable. |
| `credentials` | **Foundation** | `organization_id, kind, ciphertext, nonce, key_version, fingerprint, created_by, rotated_at`. |
| `integrations` | **Foundation** (or the start of the repos phase) | `provider='github', auth_type='pat'` (later `'app'`), `credential_id`, `account_login`, `status`, `verified_at`. Makes the later GitHub App migration a new `auth_type`, not a schema change. |
| `ai_provider_configs` | **Foundation** | `provider, model, base_url, credential_id` (null for Ollama). Non-secret config stays readable. |
| `audit_events` | **Foundation** | Append-only, with `organization_id` from day one. Covers login success/failure, credential set/rotate/use, settings changes. |
| `projects` | Repos | `integration_id, provider_repo_id (immutable numeric id), full_name, default_branch, last_scanned_sha, status`. |
| `pipelines`, `pipeline_jobs`, `pipeline_events` | Worker/scan phase | Built together with the state machine. |
| `scan_runs`, `findings`, `finding_occurrences` | Scanning | Unique fingerprint per `(project_id, fingerprint)`. |
| `remediations` (+ artifacts refs) | AI remediation | |
| `validation_runs` | Docker validation | Separate table; one remediation can have many runs. |
| `pull_requests`, `approvals` | PR creation | `approvals` records the human "Open PR" decision against `target_sha`. |
| `project_memberships`, roles beyond owner, `pipeline_configs`/policies | Post-MVP | |

Conventions for every table: UUIDv7 primary keys (`uuid.uuid7()`, stdlib since Python 3.14), `timestamptz`, `created_at`/`updated_at`, an Alembic naming convention set on `MetaData` so constraint names are deterministic, and `organization_id` indexed on tenant-owned tables. Child tables such as `findings` may carry `organization_id` redundantly (denormalized) so scope filters never need a join. PostgreSQL row-level security is optional defense in depth after the MVP.

---

## Frontend ↔ backend communication

**Recommendation: same origin via Next.js `rewrites()`.** `/api/:path*` goes to `BACKEND_INTERNAL_URL/api/:path*`. FastAPI sets the session cookie. No CORS middleware at all (a CORS misconfiguration cannot happen if CORS is off).

- **Cookie:** `__Host-session` in production (requires Secure, Path=/, no Domain), HttpOnly, SameSite=Lax. In dev over http, use a plain name without Secure; switch by setting.
- **CSRF:** SameSite=Lax plus same-origin covers most cases. Also reject unsafe methods in FastAPI whose `Origin` (or `Sec-Fetch-Site`) is not the configured app origin. This is cheap and catches a future misconfiguration.
- **Server Components** that fetch data must call `BACKEND_INTERNAL_URL` directly and forward the incoming cookie header (`cookies()` from `next/headers`). Treat a 401 as a redirect to `/login`. `proxy.ts` (the Next 16 name for middleware) only checks cookie presence for UX. Authorization is always FastAPI's job.
- **SSE through the rewrite (MEDIUM confidence, verify early):** FastAPI has native SSE (`fastapi.sse.EventSourceResponse`, added in 0.135.0). Compression and proxy layers can buffer `text/event-stream`. Mitigate with `compress: false` in `next.config.ts` (or exclude the stream path), and with `Cache-Control: no-cache` and `X-Accel-Buffering: no` on the response. Add a small SSE smoke test through the rewrite in the foundation phase, such as a heartbeat stream, so this risk is retired before the pipeline UI depends on it. Fallback: route `/api/v1/*/events` directly to FastAPI through a production reverse proxy (Caddy), which is still same-origin.
- **Rejected alternatives:** (a) CORS with `credentials: include` across ports: works, but adds CORS and cookie SameSite complexity and two origins to defend. (b) A Next.js BFF holding its own session or tokens: duplicates auth and puts secrets in a second process.
- **Typed client:** generate TypeScript types from FastAPI's OpenAPI schema (e.g. `openapi-typescript`) so contract drift fails the frontend build.

---

## Where untrusted execution sits

| Activity | Input trust | Runs in | Isolation required |
|---|---|---|---|
| Login, settings, CRUD, SSE | trusted code, user input | API | Standard input validation |
| PAT "test connection" (GET /user) | trusted | API (short HTTPS call) | Timeout; never log the token |
| `git clone/fetch` of user repos | **untrusted repo data** | general worker | `--no-recurse-submodules`, `-c core.hooksPath=<empty dir>`, `-c protocol.file.allow=never`, no LFS smudge (`GIT_LFS_SKIP_SMUDGE=1`), credentials via `GIT_ASKPASS` / `http.extraHeader` per command (never in the remote URL), up-to-date git binary (git has had clone-time RCE CVEs) |
| Regex rule engine, normalizer, diff parser | untrusted content as data | general worker (pure Python, never imports or executes repo files) | Path containment, file-size and binary caps, symlink skip, timeouts |
| Third-party scanners (Semgrep, Gitleaks, OSV-Scanner) | untrusted content as data | Preferably pinned tool containers with `--network none` and a read-only workspace mount, launched by the worker; otherwise a subprocess with a timeout | Never pass the PAT or AI key in the env |
| LLM calls | untrusted prompt content | general worker | Redact secrets, size-bounded context, JSON-schema output validation, model output never executed |
| Build / test / syntax checks of patched code | **untrusted code** | **sandbox container launched by the validation worker** | `--network none`, `--user` non-root, `--read-only` + tmpfs, `--cap-drop ALL`, `--security-opt no-new-privileges`, `--pids-limit`, `--memory`, `--cpus`, wall-clock kill, no Docker socket, no host home or OneDrive mounts. Copy the workspace in (`docker cp`/tar) rather than bind-mounting host paths on Windows. |
| Push / PR creation | trusted code, AI-derived diff | general worker (publish queue) | Re-verify the patch digest equals what was validated and reviewed |

Honest MVP caveat: whatever process drives Docker effectively has root on the host, because Docker socket access is equivalent to root. That is why the validation worker gets no secrets and no DB encryption key, and its DB credentials, if any, should be limited to its own tables. Better still, it receives a job payload and returns a verdict through the queue so it needs no DB credentials at all. Docker Desktop containers are not a hostile-multi-tenant boundary. For a single user scanning their own repos this is acceptable and should be documented. gVisor or microVMs are post-MVP (PROJECT.md out of scope).

---

## Suggested Build Order (with dependency rationale)

1. **Foundation.** Settings and config, structured logging with redaction, error model (problem+json), DB plus Alembic baseline, organizations/users/memberships/sessions, login/logout/me, credentials (encrypt, write-only) plus GitHub-token and AI-provider settings endpoints, audit_events, `/healthz` (liveness) and `/readyz` (DB check), Next.js shell with login and settings pages, the same-origin rewrite, an SSE smoke test, compose Postgres, and blocking lint, type and test CI.
   *Why first:* every later phase depends on Scope, credentials and audit. Each of them is expensive to retrofit.
2. **Repositories (GitHub provider via PAT).** The `SourceControlProvider` Protocol and GitHub implementation (verify token, list repos, get repo, get branch head, compare commits). `projects` registration by immutable `provider_repo_id`. Repository list and detail UI.
   *Depends on* credentials and integrations. *Unblocks* scanning, which needs a project and a SHA.
3. **Worker and pipeline core plus source acquisition.** `pipelines`, `pipeline_jobs`, `pipeline_events`, the state machine, the dispatcher, the worker process, leases and reaper, secure git fetch at an immutable SHA, and the pipeline status endpoint with SSE.
   *Why separate:* scanning must not run in the API. This phase is the riskiest infrastructure and deserves its own verification (duplicate dispatch, worker crash, retry). It can be the first plan of the scanning phase if the roadmap wants fewer phases.
4. **Scanning (baseline then incremental).** Port and fix the rule engine and diff parser into `engines/`, add the normalizer and fingerprints, and optionally add Gitleaks and Semgrep adapters. Baseline at the default-branch head, then incremental from `last_scanned_sha` to head, with introduced/resolved/persistent classification.
   *Depends on* 3.
5. **Findings dashboard UI.** Findings table with filters, finding detail with evidence, scan history, live pipeline timeline. Severity system and component library chosen here (frontend design skills).
   *Depends on* 4's data shape. It can start on fixtures in parallel with late phase-4 work.
6. **AI remediation (patch proposals).** `ModelProvider` interface, bounded context builder with redaction, structured-edit JSON schema, `engines/patch` verifier, patch artifact with provenance (source SHA, model, prompt version, digest), remediation pipeline up to `PATCH_READY`, diff viewer UI.
   *Depends on* findings and credentials (AI key).
7. **Docker validation.** Validation worker, pinned images, container spec with limits, apply-patch-in-container, syntax checks / declared test command / post-fix rescan, honest statuses, evidence UI.
   *Depends on* 6 (patch artifacts). *Must precede* 8 because publishing requires a validation verdict.
8. **PR creation.** Explicit human "Open PR" action (approval row), publish job with fresh-base check, branch, commit, push without force, REST PR creation, idempotent on remediation id, `pull_requests` UI with link and status.
   *Depends on* 7. Merge stays manual on GitHub.

Ordering principle: each phase consumes only artifacts produced by earlier phases, and every phase ships a vertical slice (API, UI and tests) rather than leaving UI to the end, except that phase 5 groups the main dashboard polish.

---

## Reference prototype: what to port and known defects (verified by reading the files)

| Component (reference path) | Port? | Verified defects / notes |
|---|---|---|
| `Pre-Prod-Orchestrator/scanner/rules.py` + `findings.py` (VulnRule, RuleHit, ~126 regex rules, CWE/impact/remediation text) | **Yes**, into `engines/rules` | The fingerprint (`rule.id:file:matched_text`) is not project-scoped, and `matched_text` and context are stored raw, so secrets in evidence are not redacted. Keep the line-independent idea, add a project or repo namespace and redact evidence. |
| `scanner/rule_engine.py` | **Yes, with fixes** | `_extract_context` calls `open(file_path)` **relative to the process CWD** when no cache is given, which reads arbitrary host files and leaks them into findings. It must read only through a repo-rooted, containment-checked reader. It also does registry duck-typing via `hasattr` (replace with an explicit interface). |
| `scanner/diff_parser.py` | **Yes, with fixes** | `parse_git_diff` swallows `CalledProcessError` and returns `[]`, so a git failure looks like a clean scan (a false negative reported as success). `walk_repo` opens symlinked files, which can read outside the repo, and has no file-size cap. |
| `scanner/llm_providers.py` (Gemini / Ollama / OpenAI-compatible / none) | **Concept only**; rewrite behind `ModelProvider` | On any provider or parse failure, `_get_fallback_verdict` returns `is_true_positive=True, confidence=0.5`, which cannot be told apart from a real model verdict. Results must carry `source=fallback` / `llm_status=error`. The code reads keys from env and uses broad `except Exception`. `OllamaProvider.prompt_model_selection` is interactive stdin and unusable in a worker. |
| `remediation/remediation_agent.py` (structured edits, original-text verification, enclosing-function context) | **Ideas yes, code no** | **Path traversal:** LLM-supplied `edit.file` is joined as `repo_path / edit.file` with no containment check. **Wrong-file edits:** `_read_file` falls back to `rglob(basename)` and picks the first match. **In-place writes:** `write_changes` writes directly into the checkout. **Partial success shown as success:** it returns `APPLIED` when only some edits applied. The replacement must emit a patch artifact, never write files. |
| `remediation/sandbox_validate.py` | **Ideas yes, code no** | `passed = all(...)` over an empty `checks` list gives **PASSED with nothing validated** (line 63). Containment uses `str(src).startswith(str(repo))` (sibling-prefix bypass). No `--user`, `--memory`, `--cpus`, `--pids-limit`, `--cap-drop` or `--read-only`. Images are unpinned tags. Bind-mounts host paths. |
| `remediation/retry_pipeline.py` | **Concept only** (reset-to-source-SHA between attempts) | Runs `python -m scanner` with `cwd=repo`, so a target repo containing a `scanner/` package is **executed by the host interpreter** (sys.path[0] is the CWD for `-m`). Uses `git reset --hard` / `git clean` on the working checkout. Becomes persisted jobs in `pipelines`. |
| `orchestrator/pipeline.py` (GitOps, PR body builder) | **PR-body template only** | `stage_all` (`git add -A`) commits anything in the tree. PRs are created via the `gh` CLI subprocess. Push failure is logged as a warning and the run continues. Replace with the provider REST API plus explicit file list from the patch. |
| `contracts/finding.schema.json`, `remediation.schema.json` | **Yes, as a starting point** for Pydantic schemas | Missing fields: tool version, source SHA, fingerprint, scan_run id, redacted-evidence flag. Severity enum `INFO..CRITICAL` is fine to keep. |
| `Pre-prod-tester/scripts/capture-diff.py` (`parse_patch`: hunks, added/removed lines, status) | **Parser logic yes**, merged into `engines/diff` | Swallows `CalledProcessError` (patch becomes `""`), `stderr=DEVNULL` hides causes, reads GitHub-event env directly. Keep only the pure parsing. |
| `Pre-Prod-Orchestrator/frontend` (Next 16.3.5, React 19.2, TanStack Table, Recharts, Tailwind 4, Vitest) | **UI reference / version signal only** | Confirms the toolchain works on this machine. Do not copy components wholesale. Pick the design system deliberately in the UI phase. |
| GitHub Actions / Jenkinsfile / static dashboards | **No** (post-MVP integrations) | Contain dis-craft references. Do not carry over. |

Porting rule: copy into `platform/backend/src/aisec/engines/`, write failing tests for each defect above first (TDD), then fix. Never edit `reference/`.

---

## Scaling Considerations

| Scale | Adjustments |
|---|---|
| 1 user, a few to ~20 repos (MVP) | One API process, one general worker, one validation worker, Postgres (+ Redis). SSE polls `pipeline_events` every ~1s per open stream. Local filesystem artifact store. |
| Small team / multi-org | Turn on org switching (memberships already exist), roles, a webhook endpoint (needs public ingress), MinIO/S3 artifacts, Postgres `LISTEN/NOTIFY` or Redis pub/sub for SSE fan-out, split worker queues. |
| SaaS | GitHub App, separate sandbox node pool or account, gVisor/microVMs, KMS-backed keys, RLS, per-tenant quotas. |

**First bottleneck:** sandbox validation (container start plus dependency install), not the API. Bound it with a concurrency limit on the validation queue. **Second:** baseline scans of large repos. Use per-tool timeouts, file-size caps and per-project concurrency of 1.

---

## Anti-Patterns

1. **Running scans in a FastAPI `BackgroundTasks`.** These run in the API process, are lost on restart, and put untrusted input processing beside the secrets. Always create a job row and dispatch it to a worker.
2. **Celery as the state store.** Treating `AsyncResult` or the Redis result backend as pipeline status means Redis eviction or a restart loses state. Keep status in Postgres and send only the job id.
3. **Global (unscoped) repository functions "because single-user".** These guarantee a painful multi-tenant retrofit. Use `Scope` everywhere from the start.
4. **Returning masked secrets that are reversible**, or echoing the submitted secret back in a validation error. Pydantic validation errors echo input by default, so secret fields must use `SecretStr` and a custom error handler must never include `input` for them.
5. **AI output applied to the working tree.** The AI produces a diff artifact. Only deterministic code verifies it, and only the sandbox or publisher applies it, in a fresh workspace.
6. **"Validation passed" from an empty check list or a skipped Docker run.** If Docker is unavailable, the result is `INFRA_ERROR`. If nothing applicable ran, it is `NOT_APPLICABLE`, and publishing policy must treat both as "not validated".
7. **One giant linear pipeline enum** for scan and remediation. See Main recommendation 2.
8. **Putting the PAT in `https://<token>@github.com/...` remotes.** It persists in `.git/config`, in process listings and in error messages.

---

## Integration Points

### External services

| Service | Pattern | Notes |
|---|---|---|
| GitHub REST API (PAT) | `httpx` client inside `providers/github`, with timeouts, rate-limit header handling and a user-agent | Use fine-grained PATs scoped to selected repos with Contents R/W, Pull requests R/W and Metadata R; document this for the user. Identify repos by numeric id, not by name. |
| AI providers (BYO key) | `ModelProvider` Protocol; httpx/official SDKs | Allowlist `base_url` schemes. An OpenAI-compatible `base_url` is an SSRF vector from the API "test connection" call, so restrict the test to HTTPS (and loopback for Ollama when explicitly enabled). |
| Docker Engine (Docker Desktop on Windows) | Validation worker only, via CLI subprocess with an explicit argv list or the docker SDK | Avoid bind-mounting OneDrive paths; copy the workspace in. |

### Internal boundaries

| Boundary | Communication | Notes |
|---|---|---|
| frontend ↔ API | HTTPS JSON + SSE, same origin | OpenAPI-generated types |
| API ↔ workers | Postgres rows + queue message `{job_id}` | No business data in the message |
| general worker ↔ validation worker | Job payload referencing artifact refs (workspace tarball, patch) and a returned verdict | Validation worker never receives secrets |
| module ↔ module | Direct Python calls to `service` functions | No cross-module repository or model imports. Enforce with import-linter later if drift appears. |
| engines ↔ everything | Pure function calls | Engines import nothing from `modules/` |

---

## Sources

- Project blueprint (extracted), sections 3–9, 11.3, 12, 14. HIGH (project-authoritative).
- `.planning/PROJECT.md`, `CLAUDE.md`. HIGH.
- Reference code read directly: `scanner/rule_engine.py`, `scanner/findings.py`, `scanner/diff_parser.py`, `scanner/llm_providers.py`, `remediation/remediation_agent.py`, `remediation/sandbox_validate.py`, `remediation/retry_pipeline.py`, `orchestrator/pipeline.py`, `contracts/finding.schema.json`, `Pre-prod-tester/scripts/capture-diff.py`, `frontend/package.json`. HIGH for the listed defects.
- FastAPI native SSE (`fastapi.sse.EventSourceResponse`, added in 0.135.0): https://fastapi.tiangolo.com/tutorial/server-sent-events/ and https://fastapi.tiangolo.com/reference/sse/. HIGH.
- Python 3.14 `uuid.uuid7()`: https://docs.python.org/3/library/uuid.html. HIGH.
- Next.js 16 `proxy.ts` (renamed middleware): https://nextjs.org/docs/pages/api-reference/file-conventions/proxy. MEDIUM.
- SSE buffering behind compression/proxies: https://github.com/vercel/next.js/discussions/48427, https://github.com/caddyserver/caddy/issues/6293. LOW-MEDIUM, so validate with a smoke test in the foundation phase.
- Semgrep native Windows CLI (beta July 2025, later GA per Semgrep materials): https://docs.semgrep.dev/release-notes/july-2025, https://semgrep.dev/blog/2025/semgrep-community-edition-fall-release-2025. MEDIUM; one docs page still lists WSL, which is part of why containerized scanners are recommended.
- Sync vs async SQLAlchemy: I recommend **sync SQLAlchemy 2.0 + psycopg 3 shared by API and workers**. Services are then single-path code reused by Celery workers, which are sync. The SSE endpoint is an async generator that does short polls via `anyio.to_thread`, so long-lived streams don't pin threadpool threads. MEDIUM; this is a design judgement, so record it as an ADR.

---
*Architecture research for: AI-assisted application-security control plane (MVP)*
*Researched: 2026-12-08*
