# AI Security Control Plane - platform

This directory holds the application itself: single-user login, encrypted settings, GitHub
repository management, worker-based hybrid (LLM + regex pattern) & secret scanning, findings triage, and
scan reports.

| Path | Contents | Status |
|------|----------|--------|
| `compose.yaml` | Local PostgreSQL 18 (loopback only, named volume) | Implemented |
| `infra/postgres/init/` | First-run init script (creates `aiscp_test`, `aiscp_e2e`) | Implemented |
| `scripts/` | Dev environment, database, run, worker, quality-gate and e2e scripts (bash + PowerShell) | Implemented |
| `backend/` | FastAPI backend, scan worker, and pattern engine (`aiscp`) | Implemented (Phases 1–3) |
| `frontend/` | Next.js 16 dashboard (App Router, Tailwind 4, shadcn/ui on Base UI) | Implemented (Phases 1–3) |

What works today (Implemented):

- Health endpoints `GET /api/v1/health/live` and `/ready` (DB reachable, migrations at head).
- Admin creation by CLI, login/logout with server-side sessions, Origin + CSRF token checks,
  DB-backed lockout ([ADR 0003](../docs/adr/0003-session-auth-and-csrf.md)).
- Write-only encrypted credentials (GitHub PAT, AI API key), AI provider config and scanning
  preferences ([ADR 0001](../docs/adr/0001-pat-instead-of-github-app.md),
  [ADR 0002](../docs/adr/0002-secret-encryption-and-key-management.md)).
- Repository connection, validation, sync, and detail metadata (`GET/POST/DELETE /api/v1/repositories`).
- Asynchronous repository scanning via the PostgreSQL worker queue ([ADR 0006](../docs/adr/0006-postgres-job-queue.md)),
  scan cancellation, scan history, JSON/Markdown reports, URL-filtered Findings triage, and ignore/unignore lifecycle.
- Dashboard cards for configuration status, system health, repositories, and open findings by severity.

Planned (not implemented): AI-assisted analysis and remediation, sandbox validation, Pipelines UI
with SSE live logs, webhooks, third-party scanners (Semgrep, Gitleaks, Trivy/OSV), pull-request
creation, GitHub App, multi-user, and key rotation CLI.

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
| `scripts/run-worker.sh` / `.ps1` | Runs `python -m aiscp.cli worker` (claims queued scans from PostgreSQL) |
| `scripts/backend-gates.sh` / `.ps1` | `ruff check`, `ruff format --check`, `mypy --strict`, `alembic upgrade` + `check` on `aiscp_test`, `pytest` |
| `scripts/frontend-gates.sh` / `.ps1` | `eslint`, `tsc --noEmit`, `vitest run`, typography check |
| `scripts/e2e.sh` / `.ps1` | Full-stack end-to-end run (see below) |
| `scripts/smoke-proxy.mjs` | Same-origin API smoke check through the Next proxy (used by e2e) |

## Running the stack locally

```bash
bash platform/scripts/db-up.sh            # once per boot
bash platform/scripts/run-backend.sh      # terminal 1: http://127.0.0.1:8000
bash platform/scripts/run-frontend.sh     # terminal 2: http://localhost:3000
bash platform/scripts/run-worker.sh       # terminal 3: background scan worker
```

## Scanning

### Running the worker

Start the worker alongside the API and frontend:

```bash
bash platform/scripts/run-worker.sh       # or: powershell -File platform\scripts\run-worker.ps1
```

For single-shot local smoke checks, pass `--once`: `uv run python -m aiscp.cli worker --once`.

### Engine scope & honesty

**Hybrid, LLM-led scanner** (quick task 261209-0o7, [ADR 0007](../docs/adr/0007-llm-led-hybrid-scanner.md)).
Status: **Implemented (unverified against live providers until the operator self-test).**

- **AI analysis (`aiscp-llm`).** When an AI provider and API key are configured in Settings and the
  **Code analysis (AI + pattern rules)** category is enabled, the worker sends each eligible source
  file to that provider. The model reports vulnerabilities and confirms or rejects the regex code
  hits for the file ("hints"). Every model finding is checked deterministically: the cited lines
  must exist and the quoted evidence must appear in them, otherwise it is discarded and counted.
  The model can only add or confirm findings; it never changes scan state, finding status or
  ignored findings. An `aiscp-llm` finding is marked fixed only when its evidence line no longer
  exists in the file.
- **Regex rules (`aiscp-pattern-rules`).** The regex engine evaluates individual lines against
  curated code-pattern and secret rules. On its own it performs no data-flow, AST taint-tracking or
  semantic analysis. Secret findings always come from these deterministic rules. Matched secret
  captures (`(?P<secret>...)`) are replaced with `[REDACTED]` before any evidence is persisted,
  logged, included in reports, or sent to the AI provider.
- **Without AI.** If no provider or key is configured, or the key cannot be decrypted, scans run
  the regex rules only and show **Completed with errors** with "AI analysis did not run: ...". A
  provider that rejects the key (401/403) stops AI calls for the rest of the scan; those files keep
  their regex results and get an `ai_error` file error.
- **Limits** (environment, see `.env.example` conventions): `AISCP_SCAN_AI_MAX_FILES` (default 200
  files per scan, files with regex hits first), `AISCP_SCAN_AI_MAX_FILE_CHARS` (60000; larger files
  are skipped by AI), `AISCP_SCAN_AI_REQUEST_TIMEOUT_SECONDS` (120),
  `AISCP_SCAN_AI_MAX_RETRIES` (2), `AISCP_SCAN_AI_CONCURRENCY` (4). Skipped files are counted and
  shown in scan history.
- **Known limitations:** prompt injection inside repository code can suppress LLM findings; model
  output is non-deterministic; expect false positives and false negatives. Dependency scanning
  rules are **Planned (not implemented)**.

**Self-test against the configured provider** (reads the provider config and key from the
configured database, sends 3 synthetic vulnerable snippets, prints only non-secret results):

```bash
cd platform/backend && source ../scripts/dev-env.sh
uv run aiscp ai-selftest          # add --json for machine-readable output
```

Exit codes: `0` ok, `2` not configured / key undecryptable, `3` provider rejected the key,
`1` other provider errors.

### Full vs incremental scans and fallback

- **Full scan:** Acquires a shallow clone of the repository's default branch, evaluates all
  eligible files up to `max_file_size_kb` and `excluded_globs`, and reconciles every finding in the
  organization/repository scope.
- **Incremental scan:** When `last_scanned_sha` exists, fetches only the range since that commit
  and scans added/modified files (removing findings in deleted files). If no baseline commit exists,
  the commit is no longer reachable (for example, force-push rewrite), or changed files exceed the
  diff safety limit, the scan automatically falls back to **Full** and records the reason in
  `fallback_reason`.

### Scan statuses & cancellation

- **Statuses:** `Pending` → `Running` (or `Cancelling…` while cooperative cancel is in flight) →
  terminal `Completed`, `Completed with errors` (failed files logged cleanly alongside partial file
  errors, capped at 50 per scan), `Failed` (fixed redacted failure message; counts omitted as `—`),
  or `Cancelled` (counts omitted as `—`).
- **Cancellation:** Pending scans transition to `Cancelled` immediately (`200`). Running scans
  record `cancel_requested_at` (`202`) and abort at the next safe checkpoint; no partial findings
  from the cancelled run are committed. Cancelling a terminal scan returns `409 Conflict`.

### Planned (not implemented)

SSE live scan logs, webhook-triggered scans, and third-party external scanners (Semgrep, Gitleaks,
Trivy/OSV) are **Planned, not implemented** (see Pipelines placeholder).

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
3. Starts uvicorn, the scan worker (with `AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR` and
   `AISCP_SCAN_TEST_HOLD_SECONDS=8` isolated to the worker process only), and a production Next
   build (`next build` + `next start`). Refuses to start if ports 3000 or 8000 are already in use.
4. Seeds a local bare fixture repository (`e2e-owner/vulnerable-app`) via
   `aiscp.devtools.e2e_scan_fixture`, waits for `worker.started` and `/api/v1/health/ready`, then
   runs `smoke-proxy.mjs`.
5. Runs Playwright (`frontend/e2e/auth-settings.spec.ts` and `scans-findings.spec.ts`, Chromium):
   covers auth/settings secret canaries plus scan cancellation, full scan, finding triage/ignore,
   secret redaction DOM/report canary checks, incremental fixture commit scan, and dashboard counts.
6. Stops worker, frontend, and backend on exit, prints redacted log tails on failure, and fails if
   either port is still in use.

Playwright needs its Chromium build once: `cd platform/frontend && npx playwright install chromium`.
Reports go to `frontend/playwright-report/` and `frontend/test-results/` (both git-ignored).
