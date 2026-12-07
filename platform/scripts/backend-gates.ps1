# Backend quality gates. Exits non-zero on the first failure.
# Usage:  powershell -File platform\scripts\backend-gates.ps1
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-env.ps1')
Push-Location (Join-Path (Split-Path -Parent $PSScriptRoot) 'backend')
try {
    uv run ruff check .
    if ($LASTEXITCODE -ne 0) { throw "ruff check failed (exit $LASTEXITCODE)" }
    uv run ruff format --check .
    if ($LASTEXITCODE -ne 0) { throw "ruff format --check failed (exit $LASTEXITCODE)" }
    uv run mypy src tests
    if ($LASTEXITCODE -ne 0) { throw "mypy failed (exit $LASTEXITCODE)" }
    uv run pytest
    if ($LASTEXITCODE -ne 0) { throw "pytest failed (exit $LASTEXITCODE)" }
} finally {
    Pop-Location
}
