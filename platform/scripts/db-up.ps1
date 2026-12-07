# Start the local Postgres 18 container and ensure the dev, test and e2e databases exist.
# Usage:  powershell -File platform\scripts\db-up.ps1
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-env.ps1')
$platformDir = Split-Path -Parent $PSScriptRoot

if (-not (Test-Path -LiteralPath $env:AISCP_ENV_FILE -PathType Leaf)) {
    Write-Error "env file not found at AISCP_ENV_FILE=$($env:AISCP_ENV_FILE). Create it from platform/backend/.env.example (see platform/README.md). It is never generated automatically."
    exit 1
}

$composeArgs = @('compose', '-f', (Join-Path $platformDir 'compose.yaml'), '--env-file', $env:AISCP_ENV_FILE)

& docker @composeArgs up -d --wait
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed (exit $LASTEXITCODE)" }

# The init script only runs on a fresh volume, so ensure the extra databases idempotently.
# Runs inside the container with its own env: no credentials on the host command line.
foreach ($db in @('aiscp_test', 'aiscp_e2e')) {
    $query = 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -tAc "SELECT 1 FROM pg_database WHERE datname=''' + $db + '''"'
    $exists = & docker @composeArgs exec -T postgres sh -c $query
    if ($LASTEXITCODE -ne 0) { throw "database existence check for $db failed (exit $LASTEXITCODE)" }
    if ("$exists".Trim() -ne '1') {
        $create = 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "CREATE DATABASE ' + $db + '"'
        & docker @composeArgs exec -T postgres sh -c $create
        if ($LASTEXITCODE -ne 0) { throw "creating database $db failed (exit $LASTEXITCODE)" }
        Write-Host "created database $db"
    } else {
        Write-Host "database $db already exists"
    }
}

$port = & docker @composeArgs port postgres 5432
if ($LASTEXITCODE -ne 0) { throw "docker compose port failed (exit $LASTEXITCODE)" }
Write-Host "postgres is up on $port"
