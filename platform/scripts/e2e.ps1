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
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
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
$fixturesDir = Join-Path $logDir 'fixtures'
$workDir = Join-Path $logDir 'work'
$scanWorkdir = Join-Path $logDir 'scan-work'
New-Item -ItemType Directory -Path $logDir, $fixturesDir, $workDir, $scanWorkdir | Out-Null
$backend = $null
$worker = $null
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
        Invoke-Checked 'e2e_scan_fixture reset-audit' { uv @withE2eDb python -m aiscp.devtools.e2e_scan_fixture reset-audit }
        Invoke-Checked 'alembic downgrade base' { uv @withE2eDb python -m alembic downgrade base }
        Invoke-Checked 'alembic upgrade head' { uv @withE2eDb python -m alembic upgrade head }

        Say "creating the e2e admin ($E2EEmail) with a generated password"
        $bytes = New-Object byte[] 18
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $adminPassword = [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
        Invoke-Checked 'create-admin' {
            $adminPassword | uv @withE2eDb python -m aiscp.cli create-admin --email $E2EEmail --password-stdin
        }

        Say 'seeding e2e scan fixture repository'
        $fixtureRaw = (uv @withE2eDb python -m aiscp.devtools.e2e_scan_fixture init --fixtures-dir $fixturesDir --work-dir $workDir)
        if ($LASTEXITCODE -ne 0) { throw "e2e_scan_fixture init failed (exit $LASTEXITCODE)" }
        $fixtureJson = $fixtureRaw | ConvertFrom-Json
        $e2eRepositoryId = [string]$fixtureJson.repository_id
        $pyExe = (uv run python -c 'import sys; print(sys.executable)').Trim()
        $fixtureCmdJson = (@($pyExe, '-m', 'aiscp.devtools.e2e_scan_fixture', 'advance', '--work-dir', $workDir) | ConvertTo-Json -Compress)
        $fixtureCmd2Json = (@($pyExe, '-m', 'aiscp.devtools.e2e_scan_fixture', 'advance-remediation', '--work-dir', $workDir) | ConvertTo-Json -Compress)

        Say "starting uvicorn on 127.0.0.1:$BackendPort"
        $backendArgs = $withE2eDb + @('python', '-m', 'uvicorn', 'aiscp.main:create_app', '--factory',
            '--host', '127.0.0.1', '--port', "$BackendPort", '--no-access-log')
        $backend = Start-Process -FilePath 'uv' -ArgumentList $backendArgs -NoNewWindow -PassThru `
            -RedirectStandardOutput (Join-Path $logDir 'backend.out.log') `
            -RedirectStandardError (Join-Path $logDir 'backend.err.log')

        Say 'starting scan worker'
        $workerOutLog = Join-Path $logDir 'worker.out.log'
        $workerErrLog = Join-Path $logDir 'worker.err.log'
        $workerArgs = $withE2eDb + @('python', '-m', 'aiscp.cli', 'worker')
        try {
            $env:AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR = $fixturesDir
            $env:AISCP_SCAN_WORKDIR_ROOT = $scanWorkdir
            $env:AISCP_SCAN_TEST_HOLD_SECONDS = '8'
            $env:AISCP_REMEDIATION_TEST_FAKE_LLM = 'true'
            $worker = Start-Process -FilePath 'uv' -ArgumentList $workerArgs -NoNewWindow -PassThru `
                -RedirectStandardOutput $workerOutLog `
                -RedirectStandardError $workerErrLog
        } finally {
            Remove-Item Env:AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR -ErrorAction SilentlyContinue
            Remove-Item Env:AISCP_SCAN_WORKDIR_ROOT -ErrorAction SilentlyContinue
            Remove-Item Env:AISCP_SCAN_TEST_HOLD_SECONDS -ErrorAction SilentlyContinue
            Remove-Item Env:AISCP_REMEDIATION_TEST_FAKE_LLM -ErrorAction SilentlyContinue
        }

        $workerDeadline = (Get-Date).AddSeconds($ReadyTimeoutSeconds)
        while ($true) {
            $started = $false
            foreach ($wf in @($workerOutLog, $workerErrLog)) {
                if ((Test-Path $wf) -and (Select-String -Path $wf -Pattern 'worker\.started' -Quiet)) {
                    $started = $true
                    break
                }
            }
            if ($started) { break }
            if ($worker.HasExited) { throw 'worker exited during startup' }
            if ((Get-Date) -ge $workerDeadline) { throw "worker did not log worker.started within ${ReadyTimeoutSeconds}s" }
            Start-Sleep -Milliseconds 500
        }
        Say 'worker is ready'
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
        $env:AISCP_E2E_FIXTURE_CMD = $fixtureCmdJson
        $env:AISCP_E2E_FIXTURE_CMD2 = $fixtureCmd2Json
        $env:AISCP_E2E_FIXTURE_WORK_DIR = $workDir
        $env:AISCP_E2E_REPOSITORY_ID = $e2eRepositoryId

        Say 'running the same-origin proxy smoke check'
        Invoke-Checked 'smoke-proxy' { node (Join-Path $PSScriptRoot 'smoke-proxy.mjs') $BaseUrl $E2EEmail }

        Say 'running Playwright (scans & findings)'
        Invoke-Checked 'playwright scans-findings' { npx playwright test e2e/scans-findings.spec.ts }
        Say 'running Playwright (remediation)'
        Invoke-Checked 'playwright remediation' { npx playwright test e2e/remediation.spec.ts }
        Say 'running Playwright (auth & settings)'
        Invoke-Checked 'playwright auth-settings' { npx playwright test e2e/auth-settings.spec.ts }
    } finally {
        Pop-Location
    }
    $failed = $false
} finally {
    foreach ($name in 'AISCP_SMOKE_PASSWORD', 'AISCP_E2E_PASSWORD', 'AISCP_E2E_EMAIL', 'AISCP_E2E_BASE_URL', 'AISCP_E2E_FIXTURE_CMD', 'AISCP_E2E_FIXTURE_CMD2', 'AISCP_E2E_FIXTURE_WORK_DIR', 'AISCP_E2E_REPOSITORY_ID') {
        Remove-Item "Env:$name" -ErrorAction SilentlyContinue
    }
    Stop-Tree $frontend 'next start'
    Stop-Tree $worker 'worker'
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
                (Get-Content -Path $log.FullName -Tail 50) -replace 'gh[pousr]_[A-Za-z0-9_]{10,}', '[REDACTED]' -replace 'github_pat_[A-Za-z0-9_]{10,}', '[REDACTED]' -replace 'sk-[A-Za-z0-9_-]{12,}', '[REDACTED]' -replace '(AKIA|ASIA)[A-Z0-9]{16}', '[REDACTED]' -replace '(?i)(Bearer|token) [A-Za-z0-9._-]+', '$1 [REDACTED]'
            }
        }
        Say 'FAILED'
    } else {
        Say 'PASSED'
    }
    Remove-Item -Recurse -Force -Path $logDir -ErrorAction SilentlyContinue
}
if ($failed) { exit 1 }
