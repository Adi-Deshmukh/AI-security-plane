# AI Security Control Plane - platform

This directory holds the application itself:

| Path | Contents | Status |
|------|----------|--------|
| `compose.yaml` | Local PostgreSQL 18 (loopback only) | Implemented |
| `infra/postgres/init/` | First-run init script (creates `aiscp_test`, `aiscp_e2e`) | Implemented |
| `scripts/` | Dev environment, database and quality-gate helpers (bash + PowerShell) | Implemented |
| `backend/` | FastAPI backend, Python package `aiscp` | Partially implemented (config + CLI) |
| `frontend/` | Next.js dashboard | Planned |

## Prerequisites

- Python 3.14 and [uv](https://docs.astral.sh/uv/) 0.13+
- Docker Desktop (engine 29+, Compose v2+). On Windows the CLI lives in
  `%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin`; the dev-env scripts add it to `PATH`.
- Node.js (frontend) - Planned

## Environment and secrets (outside the repo and OneDrive)

The real backend env file is **never** stored in the repository or in OneDrive:

```
%USERPROFILE%\.config\aiscp\backend.env
```

The backend reads it through the `AISCP_ENV_FILE` environment variable, and Docker Compose
reads it through `--env-file`. Create it by copying `backend/.env.example` and replacing every
`CHANGE_ME` placeholder. Generate keys/secrets with:

```
python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
```

Back up `AISCP_ENCRYPTION_KEYS`: losing it makes stored secrets undecryptable, and they must be
re-entered.

The Python virtual environment also lives outside OneDrive, at `%USERPROFILE%\.venvs\aiscp`,
selected with `UV_PROJECT_ENVIRONMENT`. Load the dev environment in every new shell:

```bash
source platform/scripts/dev-env.sh        # Git Bash
```

```powershell
. .\platform\scripts\dev-env.ps1          # PowerShell
```

These set `UV_PROJECT_ENVIRONMENT`, `AISCP_ENV_FILE` (unless already set), `PYTHONUTF8=1` and
put the Docker CLI on `PATH`. They contain no secrets.

## Database

```bash
bash platform/scripts/db-up.sh            # or: powershell -File platform\scripts\db-up.ps1
```

Starts `postgres:18` bound to `127.0.0.1:5432` with the named volume `aiscp_pgdata`, waits for
it to be healthy and ensures the `aiscp` (dev), `aiscp_test` and `aiscp_e2e` databases exist.

## Backend

```bash
source platform/scripts/dev-env.sh
cd platform/backend
uv sync                                   # creates the venv at ~/.venvs/aiscp
uv run aiscp check-config                 # validates the env file without printing values
```

Migrations, the API server and `aiscp create-admin` - Planned (later Phase 1 plans).

## Quality gates

```bash
bash platform/scripts/backend-gates.sh    # or: powershell -File platform\scripts\backend-gates.ps1
```

Runs `ruff check`, `ruff format --check`, `mypy --strict` and `pytest`, stopping at the first
failure with a non-zero exit code.

Frontend gates (`eslint`, `tsc --noEmit`, `vitest`) and Playwright E2E - Planned.
