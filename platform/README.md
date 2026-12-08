# AI Security Control Plane - platform

This directory holds the application itself. Phase 1 (application foundation) delivers a
walking skeleton: single-user login, encrypted settings, and a dashboard shell. It does **not**
scan repositories yet.

| Path | Contents | Status |
|------|----------|--------|
| `compose.yaml` | Local PostgreSQL 18 (loopback only, named volume) | Implemented |
| `infra/postgres/init/` | First-run init script (creates `aiscp_test`, `aiscp_e2e`) | Implemented |
| `scripts/` | Dev environment, database, run, quality-gate and e2e scripts (bash + PowerShell) | Implemented |
| `backend/` | FastAPI backend, Python package `aiscp` | Implemented for Phase 1 (see below) |
| `frontend/` | Next.js 16 dashboard (App Router, Tailwind 4, shadcn/ui on Base UI) | Implemented for Phase 1 (see below) |

What works today (Implemented):

- Health endpoints `GET /api/v1/health/live` and `/ready` (DB reachable, migrations at head).
- Admin creation by CLI, login/logout with server-side sessions, Origin + CSRF token checks,
  DB-backed lockout ([ADR 0003](../docs/adr/0003-session-auth-and-csrf.md)).
- Write-only encrypted credentials (GitHub PAT, AI API key), AI provider config and scanning
  preferences ([ADR 0001](../docs/adr/0001-pat-instead-of-github-app.md),
  [ADR 0002](../docs/adr/0002-secret-encryption-and-key-management.md)).
- Dashboard with backend health and configuration status. Repositories, Findings and
  Pipelines pages are placeholders that say which phase delivers them.

Planned (not implemented): repository connection and scanning, findings, AI analysis and
remediation, sandbox validation, pipelines and live updates, pull-request creation, GitHub App,
multi-user, the key rotation CLI, and "test connection" buttons.

## Prerequisites

- Python 3.14 and [uv](https://docs.astral.sh/uv/) 0.13+
- Node.js 24.15+ (below 25) and npm
- Docker Desktop (engine 29+, Compose v2+). On Windows the CLI lives in
  `%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin`; the dev-env scripts add it to `PATH`.

## Environment and secrets (outside the repo and OneDrive)

The real backend env file is **never** stored in the repository or in OneDrive:

```
%USERPROFILE%\.config\aiscp\backend.env
```

The backend reads it through the `AISCP_ENV_FILE` environment variable, and Docker Compose
reads it through `--env-file`. Create it by copying `backend/.env.example` and replacing every
`CHANGE_ME` placeholder. Environment variables override values from the file.

| Key | Required | Purpose |
|-----|----------|---------|
| `AISCP_ENV` | yes | `development`, `test` or `production` (production requires `AISCP_COOKIE_SECURE=true`) |
| `AISCP_DATABASE_URL` | yes | Dev database, `postgresql+psycopg://...@127.0.0.1:5432/aiscp` |
| `AISCP_TEST_DATABASE_URL` | for tests | Must name a database ending in `_test` |
| `AISCP_E2E_DATABASE_URL` | optional | Must end in `_e2e`. Defaults to the test URL with `_test` replaced by `_e2e` |
| `AISCP_ENCRYPTION_KEYS` | yes | Key ring `kid:base64(32 bytes)[,kid:...]` ([ADR 0002](../docs/adr/0002-secret-encryption-and-key-management.md)) |
| `AISCP_ACTIVE_KEY_ID` | yes | Key id used for new encryptions |
| `AISCP_SESSION_SECRET` | yes | base64(32 bytes), separate from every encryption key (CSRF token derivation) |
| `AISCP_COOKIE_SECURE` | no | `true` when served over HTTPS |
| `AISCP_ALLOWED_ORIGINS` | no | Origin allow-list for unsafe requests (default `http://localhost:3000`) |
| `AISCP_ALLOWED_HOSTS` | no | Trusted Host header values (default `localhost,127.0.0.1`) |
| `AISCP_LOG_LEVEL`, `AISCP_LOG_JSON` | no | Logging (defaults `INFO`, JSON on) |
| `POSTGRES_*` | for compose | Container credentials, read by `compose.yaml` through `--env-file` |

Generate keys and secrets with:

```
python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
```

Back up `AISCP_ENCRYPTION_KEYS` outside OneDrive. Losing it makes stored secrets
undecryptable, and they must be re-entered.

The Python virtual environment also lives outside OneDrive, at `%USERPROFILE%\.venvs\aiscp`,
selected with `UV_PROJECT_ENVIRONMENT`. Load the dev environment in every new shell:

```bash
source platform/scripts/dev-env.sh        # Git Bash
```

```powershell
. .\platform\scripts\dev-env.ps1          # PowerShell
```

These set `UV_PROJECT_ENVIRONMENT`, `AISCP_ENV_FILE` (unless already set) and `PYTHONUTF8=1`,
and put the Docker CLI on `PATH`. They contain no secrets.

## Scripts

Every script has a bash (`.sh`) and a PowerShell (`.ps1`) version, and exits non-zero on the
first failure.

| Script | What it does |
|--------|--------------|
| `scripts/dev-env.sh` / `.ps1` | Source it: venv location, env-file path, Docker on `PATH` |
| `scripts/db-up.sh` / `.ps1` | Starts `postgres:18` on `127.0.0.1:5432` (named volume `aiscp_pgdata`) and ensures `aiscp`, `aiscp_test` and `aiscp_e2e` exist |
| `scripts/migrate.sh` / `.ps1` | `alembic upgrade head` on the dev database |
| `scripts/run-backend.sh` / `.ps1` | Migrates the dev database, then runs uvicorn on `127.0.0.1:8000` |
| `scripts/run-frontend.sh` / `.ps1` | Runs `next dev` on `http://localhost:3000` (proxies `/api/*` to the backend) |
| `scripts/backend-gates.sh` / `.ps1` | `ruff check`, `ruff format --check`, `mypy --strict`, `alembic upgrade` + `check` on `aiscp_test`, `pytest` |
| `scripts/frontend-gates.sh` / `.ps1` | `eslint`, `tsc --noEmit`, `vitest run`, typography check |
| `scripts/e2e.sh` / `.ps1` | Full-stack end-to-end run (see below) |
| `scripts/smoke-proxy.mjs` | Same-origin API smoke check through the Next proxy (used by e2e) |

## Running the stack locally

```bash
bash platform/scripts/db-up.sh            # once per boot
bash platform/scripts/run-backend.sh      # terminal 1: http://127.0.0.1:8000
bash platform/scripts/run-frontend.sh     # terminal 2: http://localhost:3000
```

First time only, install dependencies and create the admin (single user):

```bash
source platform/scripts/dev-env.sh
(cd platform/backend && uv sync)
(cd platform/frontend && npm ci)
cd platform/backend && uv run aiscp create-admin --email you@example.com
```

`create-admin` prompts for the password twice (at least 12 characters; common passwords are
rejected). It refuses to run if a user already exists. The password is never accepted on the
command line. For automation, `--password-stdin` reads one line from stdin, like
`docker login --password-stdin`:

```bash
printf '%s\n' "$PASSWORD" | uv run aiscp create-admin --email you@example.com --password-stdin
```

Open http://localhost:3000. The browser only talks to Next.js, which rewrites `/api/*` to
FastAPI, so there is no CORS configuration anywhere.

Other CLI commands: `aiscp check-config` validates the env file without printing values, and
`aiscp export-openapi --out PATH` writes the OpenAPI document (the frontend's
`npm run gen:api` uses it to regenerate `src/lib/api/schema.d.ts`).

## Quality gates

```bash
bash platform/scripts/backend-gates.sh    # or: powershell -File platform\scripts\backend-gates.ps1
bash platform/scripts/frontend-gates.sh   # or: powershell -File platform\scripts\frontend-gates.ps1
```

## End-to-end tests

```bash
bash platform/scripts/e2e.sh              # or: powershell -File platform\scripts\e2e.ps1
```

One command, which:

1. Starts Postgres and resets the isolated **`aiscp_e2e`** database (`alembic downgrade base`
   then `upgrade head`). It refuses any database name not ending in `_e2e`, so the dev
   database is never touched.
2. Creates `e2e-admin@aiscp.example` with a random password that exists only in memory. It is
   passed to child processes via stdin or environment, and never printed or written to disk.
3. Starts uvicorn and a production Next build (`next build` + `next start`). It refuses to start
   if ports 3000 or 8000 are already in use.
4. Waits for `/api/v1/health/ready` through `http://localhost:3000`, then runs
   `smoke-proxy.mjs` (health, 401 without a session, login cookie, `me`, CSRF rejection,
   canary PAT round trip as metadata only, delete, logout, replayed cookie rejected).
5. Runs Playwright (`frontend/e2e/auth-settings.spec.ts`, Chromium): login, sidebar, refresh
   keeps the session, canary GitHub PAT and AI key saved, then checks that neither canary
   appears in any response body, the DOM (`page.content()`) or web storage. It also checks
   dashboard status, token removal, logout, the redirect to `/login`, and lockout after five
   bad passwords.
6. Stops both servers on exit and fails if either port is still in use.

Playwright needs its Chromium build once: `cd platform/frontend && npx playwright install chromium`.
Reports go to `frontend/playwright-report/` and `frontend/test-results/` (both git-ignored).
