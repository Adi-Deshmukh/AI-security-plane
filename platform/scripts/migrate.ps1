# Apply all Alembic migrations to the development database (AISCP_DATABASE_URL).
# Usage:  powershell -File platform\scripts\migrate.ps1
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-env.ps1')
Push-Location (Join-Path (Split-Path -Parent $PSScriptRoot) 'backend')
try {
    # Never let a leftover test override redirect the dev migration.
    Remove-Item Env:AISCP_MIGRATION_DATABASE_URL -ErrorAction SilentlyContinue
    uv run alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head failed (exit $LASTEXITCODE)" }
} finally {
    Pop-Location
}
