# Run the Next.js frontend dev server on http://localhost:3000.
# /api/* is proxied to the backend (AISCP_BACKEND_URL, default http://127.0.0.1:8000).
# Usage:  powershell -File platform\scripts\run-frontend.ps1
$ErrorActionPreference = 'Stop'

Push-Location (Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend')
try {
    npm run dev -- --port 3000
    if ($LASTEXITCODE -ne 0) { throw "next dev exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
