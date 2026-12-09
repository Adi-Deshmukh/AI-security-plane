# Expose the local API to GitHub Actions through a Cloudflare quick tunnel (quick 261210-1uq).
# The push-trigger workflow in each repository calls <tunnel>/api/v1/ci/push. The API only lets
# the tunnel host reach that one path.
#
# Order: run-backend.ps1 / run-worker.ps1 can start before or after this script. When the tunnel
# URL changes, this script updates AISCP_PUBLIC_BASE_URL in the backend env file and tells you to
# restart the backend and worker, then press "Reinstall" on each repository page so the workflows
# point at the new URL.
# Ctrl+C stops the tunnel.
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'dev-env.ps1')

$port = if ($env:AISCP_API_PORT) { $env:AISCP_API_PORT } else { '8000' }

function Find-Cloudflared {
    $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        (Join-Path ${env:ProgramFiles(x86)} 'cloudflared\cloudflared.exe'),
        (Join-Path $env:ProgramFiles 'cloudflared\cloudflared.exe')
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) { return $candidate }
    }
    $winget = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
    if (Test-Path $winget) {
        $found = Get-ChildItem $winget -Recurse -Filter cloudflared.exe -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($found) { return $found.FullName }
    }
    throw 'cloudflared not found. Install it with: winget install --id Cloudflare.cloudflared'
}

function Set-PublicBaseUrl([string]$envFile, [string]$url) {
    # Returns $true when the stored URL changed. Other lines are kept exactly as they are.
    $lines = @()
    if (Test-Path $envFile) { $lines = @(Get-Content -LiteralPath $envFile) }
    $key = 'AISCP_PUBLIC_BASE_URL='
    $current = $lines | Where-Object { $_.StartsWith($key) } | Select-Object -First 1
    if ($current -eq "$key$url") { return $false }
    $kept = @($lines | Where-Object { -not $_.StartsWith($key) })
    $kept += "$key$url"
    # UTF-8 without BOM, LF line endings: the format pydantic-settings reads.
    $text = ($kept -join "`n") + "`n"
    [System.IO.File]::WriteAllText($envFile, $text, (New-Object System.Text.UTF8Encoding $false))
    return $true
}

$exe = Find-Cloudflared
$log = Join-Path $env:TEMP ("aiscp-cloudflared-{0}.log" -f [Guid]::NewGuid().ToString('N'))
Write-Host "Starting Cloudflare quick tunnel -> http://localhost:$port"
$proc = Start-Process -FilePath $exe `
    -ArgumentList @('tunnel', '--no-autoupdate', '--url', "http://localhost:$port", '--logfile', $log) `
    -PassThru -NoNewWindow -RedirectStandardError (Join-Path $env:TEMP 'aiscp-cloudflared.stderr.log')

try {
    $url = $null
    for ($i = 0; $i -lt 60 -and -not $url; $i++) {
        Start-Sleep -Seconds 1
        if ($proc.HasExited) { throw "cloudflared exited with code $($proc.ExitCode). See $log" }
        if (Test-Path $log) {
            $match = Select-String -LiteralPath $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' |
                Select-Object -First 1
            if ($match) { $url = $match.Matches[0].Value }
        }
    }
    if (-not $url) { throw "No tunnel URL after 60 seconds. See $log" }

    Write-Host ''
    Write-Host "Tunnel URL: $url" -ForegroundColor Green
    if (Set-PublicBaseUrl $env:AISCP_ENV_FILE $url) {
        Write-Host "Updated AISCP_PUBLIC_BASE_URL in $env:AISCP_ENV_FILE" -ForegroundColor Yellow
        Write-Host 'The URL changed. Now:' -ForegroundColor Yellow
        Write-Host '  1. Restart run-backend.ps1 and run-worker.ps1 (they read the URL at startup).'
        Write-Host '  2. In the dashboard, press "Reinstall" on each repository page so its workflow'
        Write-Host '     calls the new URL. New repositories install it after their first full scan.'
    } else {
        Write-Host 'AISCP_PUBLIC_BASE_URL is already this URL; nothing to restart.'
    }
    Write-Host ''
    Write-Host "Check: curl.exe -s -o NUL -w '%{http_code}' -X POST $url/api/v1/ci/push   (expect 401)"
    Write-Host 'Tunnel running. Press Ctrl+C to stop.'
    Wait-Process -Id $proc.Id
} finally {
    if (-not $proc.HasExited) {
        Stop-Process -Id $proc.Id -Force
        Write-Host 'Tunnel stopped.'
    }
}
