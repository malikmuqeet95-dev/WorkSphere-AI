# Requires running local FastAPI, Next.js, worker, PostgreSQL, Redis, Qdrant, SeaweedFS.
$ErrorActionPreference = "Stop"
Write-Host "WORKSPHERE AI - LOCAL SYNTHETIC PLAYWRIGHT RELEASE TEST"
if ((Read-Host "Create two new local test accounts/workspaces, upload one fixture and create one approved synthetic request? (yes/no)") -ne "yes") {
    throw "E2E fixture creation not approved"
}
$previous = $env:WORKSPHERE_E2E
$env:WORKSPHERE_E2E = "1"
Push-Location frontend
try {
    npx playwright test --config=playwright.phase12.config.ts
    if ($LASTEXITCODE -ne 0) { throw "Browser release check failed" }
}
finally {
    if ($null -eq $previous) {
        Remove-Item Env:WORKSPHERE_E2E -ErrorAction SilentlyContinue
    } else { $env:WORKSPHERE_E2E = $previous }
    Pop-Location
}
Write-Host "[SUCCESS] Browser release test passed. Synthetic test records remain in the local database."
