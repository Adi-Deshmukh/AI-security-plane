# Full-stack end-to-end run against an isolated database (D-35). PowerShell twin of e2e.sh.
#
#   1. start Postgres and ensure aiscp_e2e exists (db-up.ps1)
#   2. reset aiscp_e2e: alembic downgrade base + upgrade head (refuses names not ending in _e2e)
#   3. create the admin non-interactively with a random password generated in memory
#   4. start uvicorn (127.0.0.1:8000) and a production Next build (localhost:3000)
#   5. wait for /api/v1/health/ready THROUGH the Next proxy, run smoke-proxy.mjs, then Playwright
#   6. stop both servers in finally, whatever happened
#
# The admin password is never written to disk or printed; it reaches child processes only via
# stdin (create-admin) or a process-scoped environment variable removed in finally.
#
# Usage:  powershell -File platform\scripts\e2e.ps1
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-env.ps1')
$platformDir = Split-Path -Parent $PSScriptRoot
$backendDir = Join-Path $platformDir 'backend'
$frontendDir = Join-Path $platformDir 'frontend'

$E2EEmail = 'e2e-admin@aiscp.example'
$BaseUrl = 'http://localhost:3000'
$BackendPort = 8000
$FrontendPort = 3000
$ReadyTimeoutSeconds = 90

function Say([string]$Message) { Write-Host "[e2e] $Message" }

function Test-PortOpen([int]$Port) {
    foreach ($hostName in @('127.0.0.1', '::1')) {
        $address = [System.Net.IPAddress]::Parse($hostName)
        $client = New-Object System.Net.Sockets.TcpClient($address.AddressFamily)
        try {
            $task = $client.ConnectAsync($address, $Port)
            if ($task.Wait(1000) -and $client.Connected) { return $true }
        } catch [System.AggregateException], [System.Net.Sockets.SocketException] {
            # Connection refused: nothing listening on this address.
        } finally {
            $client.Dispose()
        }
    }
    return $false
}

function Stop-Tree($Process, [string]$Name) {
    if ($null -eq $Process -or $Process.HasExited) { return }
    Say "stopping $Name"
    & taskkill /PID $Process.Id /T /F | Out-Null
    if ($LASTEXITCODE -ne 0) { Say "warning: taskkill failed for $Name (exit $LASTEXITCODE)" }
}

function Invoke-Checked([string]$Description, [scriptblock]$Block) {
    & $Block
    if ($LASTEXITCODE -ne 0) { throw "$Description failed (exit $LASTEXITCODE)" }
}

$logDir = Join-Path ([System.IO.Path]::GetTempPath()) ("aiscp-e2e-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $logDir | Out-Null
$backend = $null
$frontend = $null
$failed = $true
$withE2eDb = @('run', 'python', '-m', 'aiscp.devtools.with_e2e_db', '--')

try {
    foreach ($port in @($BackendPort, $FrontendPort)) {
        if (Test-PortOpen $port) { throw "port $port is already in use; stop the running server first" }
    }

    Say 'starting Postgres'
    Invoke-Checked 'db-up.ps1' { powershell -NoProfile -File (Join-Path $PSScriptRoot 'db-up.ps1') }

    Push-Location $backendDir
    try {
        Say 'resetting the aiscp_e2e database (downgrade base, upgrade head)'
        Invoke-Checked 'alembic downgrade base' { uv @withE2eDb python -m alembic downgrade base }
        Invoke-Checked 'alembic upgrade head' { uv @withE2eDb python -m alembic upgrade head }

        Say "creating the e2e admin ($E2EEmail) with a generated password"
        $bytes = New-Object byte[] 18
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $adminPassword = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
        Invoke-Checked 'create-admin' {
            $adminPassword | uv @withE2eDb python -m aiscp.cli create-admin --email $E2EEmail --password-stdin
        }

        Say "starting uvicorn on 127.0.0.1:$BackendPort"
        $backendArgs = $withE2eDb + @('python', '-m', 'uvicorn', 'aiscp.main:create_app', '--factory',
            '--host', '127.0.0.1', '--port', "$BackendPort", '--no-access-log')
        $backend = Start-Process -FilePath 'uv' -ArgumentList $backendArgs -NoNewWindow -PassThru `
            -RedirectStandardOutput (Join-Path $logDir 'backend.out.log') `
            -RedirectStandardError (Join-Path $logDir 'backend.err.log')
    } finally {
        Pop-Location
    }

    Push-Location $frontendDir
    try {
        Say 'building the frontend (next build)'
        Invoke-Checked 'next build' { npm run build }

        Say "starting next start on localhost:$FrontendPort"
        $frontend = Start-Process -FilePath 'node' `
            -ArgumentList @('node_modules/next/dist/bin/next', 'start', '-p', "$FrontendPort") `
            -NoNewWindow -PassThru `
            -RedirectStandardOutput (Join-Path $logDir 'frontend.out.log') `
            -RedirectStandardError (Join-Path $logDir 'frontend.err.log')

        Say "waiting for $BaseUrl/api/v1/health/ready (timeout ${ReadyTimeoutSeconds}s)"
        $deadline = (Get-Date).AddSeconds($ReadyTimeoutSeconds)
        while ($true) {
            try {
                $resp = Invoke-WebRequest -Uri "$BaseUrl/api/v1/health/ready" -UseBasicParsing -TimeoutSec 5
                if ($resp.StatusCode -eq 200) { break }
            } catch [System.Net.WebException] {
                # Not ready yet (connection refused or 503).
            }
            if ($backend.HasExited) { throw 'uvicorn exited during startup' }
            if ($frontend.HasExited) { throw 'next start exited during startup' }
            if ((Get-Date) -ge $deadline) { throw "stack not ready after ${ReadyTimeoutSeconds}s" }
            Start-Sleep -Seconds 1
        }
        Say 'stack is ready'

        $env:AISCP_SMOKE_PASSWORD = $adminPassword
        $env:AISCP_E2E_PASSWORD = $adminPassword
        $env:AISCP_E2E_EMAIL = $E2EEmail
        $env:AISCP_E2E_BASE_URL = $BaseUrl

        Say 'running the same-origin proxy smoke check'
        Invoke-Checked 'smoke-proxy' { node (Join-Path $PSScriptRoot 'smoke-proxy.mjs') $BaseUrl $E2EEmail }

        Say 'running Playwright'
        Invoke-Checked 'playwright' { npx playwright test }
    } finally {
        Pop-Location
    }
    $failed = $false
} finally {
    foreach ($name in 'AISCP_SMOKE_PASSWORD', 'AISCP_E2E_PASSWORD', 'AISCP_E2E_EMAIL', 'AISCP_E2E_BASE_URL') {
        Remove-Item "Env:$name" -ErrorAction SilentlyContinue
    }
    Stop-Tree $frontend 'next start'
    Stop-Tree $backend 'uvicorn'
    foreach ($port in @($BackendPort, $FrontendPort)) {
        if (Test-PortOpen $port) {
            Say "error: port $port is still in use after shutdown; stop that process manually"
            $failed = $true
        }
    }
    if ($failed) {
        foreach ($log in Get-ChildItem -Path $logDir -Filter '*.log' -ErrorAction SilentlyContinue) {
            if ($log.Length -gt 0) {
                Say "last lines of $($log.Name):"
                Get-Content -Path $log.FullName -Tail 40
            }
        }
        Say 'FAILED'
    } else {
        Say 'PASSED'
    }
    Remove-Item -Recurse -Force -Path $logDir -ErrorAction SilentlyContinue
}
if ($failed) { exit 1 }
