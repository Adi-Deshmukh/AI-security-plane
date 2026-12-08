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

    # Schema changes go through Alembic only.
    $createAll = Select-String -Path (Get-ChildItem -Path src -Recurse -File).FullName -Pattern 'create_all' -SimpleMatch
    if ($createAll) {
        $createAll | ForEach-Object { Write-Host $_ }
        throw "create_all found in src/: the schema must change through Alembic migrations only"
    }

    # Migrate aiscp_test and check models vs schema for drift, holding the shared test-DB
    # advisory lock so concurrent gate/test runs cannot interleave. The URL is resolved by the
    # same code the test fixtures use (it must name a *_test database) and is never printed.
    $testUrl = uv run python -c 'from aiscp.devtools.with_db_lock import resolve_test_database_url; print(resolve_test_database_url())'
    if ($LASTEXITCODE -ne 0) { throw "resolving AISCP_TEST_DATABASE_URL failed (exit $LASTEXITCODE)" }
    $env:AISCP_MIGRATION_DATABASE_URL = ($testUrl | Select-Object -Last 1).Trim()
    try {
        uv run python -m aiscp.devtools.with_db_lock -- uv run alembic upgrade head
        if ($LASTEXITCODE -ne 0) { throw "alembic upgrade head (aiscp_test) failed (exit $LASTEXITCODE)" }
        uv run python -m aiscp.devtools.with_db_lock -- uv run alembic check
        if ($LASTEXITCODE -ne 0) { throw "alembic check failed (exit $LASTEXITCODE)" }
    } finally {
        Remove-Item Env:AISCP_MIGRATION_DATABASE_URL -ErrorAction SilentlyContinue
    }

    uv run pytest
    if ($LASTEXITCODE -ne 0) { throw "pytest failed (exit $LASTEXITCODE)" }
} finally {
    Pop-Location
}
