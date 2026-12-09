# Run the AI Security Control Plane background scan worker.
# The worker MUST run as a separate process from the FastAPI server; repository scans never execute inside uvicorn.
# Migrations are handled by run-backend.ps1; this script refuses to start if migrations are behind head.
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-env.ps1')
Push-Location (Join-Path (Split-Path -Parent $PSScriptRoot) 'backend')
try {
    # Never let a leftover test override redirect the dev connection.
    Remove-Item Env:AISCP_MIGRATION_DATABASE_URL -ErrorAction SilentlyContinue
    uv run python -m aiscp.cli worker @args
    if ($LASTEXITCODE -ne 0) { throw "aiscp worker exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
