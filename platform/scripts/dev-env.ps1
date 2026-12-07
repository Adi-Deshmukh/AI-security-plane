# Development environment for the AI Security Control Plane (PowerShell).
# Usage:  . .\platform\scripts\dev-env.ps1
# Contains no secrets. Secrets live in the env file outside the repo and OneDrive.

# The Python venv must live outside OneDrive (sync locks and file churn break venvs).
$env:UV_PROJECT_ENVIRONMENT = Join-Path $env:USERPROFILE '.venvs\aiscp'

# Real backend env file (never committed). Respect an explicit override.
if (-not $env:AISCP_ENV_FILE) {
    $env:AISCP_ENV_FILE = Join-Path $env:USERPROFILE '.config\aiscp\backend.env'
}

$env:PYTHONUTF8 = '1'

# Docker Desktop CLI may be missing from PATH in older shells.
$dockerBin = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin'
if ((Test-Path $dockerBin) -and (($env:PATH -split ';') -notcontains $dockerBin)) {
    $env:PATH = "$dockerBin;$env:PATH"
}
Remove-Variable dockerBin
