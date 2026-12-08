# Migrate the development database and run the FastAPI backend on 127.0.0.1:8000.
# Usage:  powershell -File platform\scripts\run-backend.ps1   (Postgres must be up: db-up.ps1)
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-env.ps1')
Push-Location (Join-Path (Split-Path -Parent $PSScriptRoot) 'backend')
try {
    # Never let a leftover test override redirect the dev migration.
    Remove-Item Env:AISCP_MIGRATION_DATABASE_URL -ErrorAction SilentlyContinue
    uv run alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head failed (exit $LASTEXITCODE)" }

    uv run uvicorn aiscp.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
    if ($LASTEXITCODE -ne 0) { throw "uvicorn exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
