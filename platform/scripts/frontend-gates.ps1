# Frontend quality gates. Exits non-zero on the first failure.
# Usage:  powershell -File platform\scripts\frontend-gates.ps1
$ErrorActionPreference = 'Stop'

Push-Location (Join-Path (Split-Path -Parent $PSScriptRoot) 'frontend')
try {
    npm run lint
    if ($LASTEXITCODE -ne 0) { throw "eslint failed (exit $LASTEXITCODE)" }
    npm run typecheck
    if ($LASTEXITCODE -ne 0) { throw "tsc --noEmit failed (exit $LASTEXITCODE)" }
    npm run test
    if ($LASTEXITCODE -ne 0) { throw "vitest failed (exit $LASTEXITCODE)" }

    # UI-SPEC typography allows weights 400 and 600 only.
    $hits = Get-ChildItem -Path src -Recurse -File | Select-String -Pattern 'font-medium' -SimpleMatch
    if ($hits) {
        $hits | ForEach-Object { Write-Host $_ }
        throw "font-medium found in src/: use font-semibold or font-normal (UI-SPEC typography)"
    }
} finally {
    Pop-Location
}
