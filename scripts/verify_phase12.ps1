# Run from repository root, with .venv active and all Docker services available.
$ErrorActionPreference = "Stop"
Write-Host "WORKSPHERE AI - PHASE 12 SECURITY AND RELEASE VERIFICATION"
python scripts/phase12_verify.py audit
if ($LASTEXITCODE -ne 0) { throw "Authentication/route audit failed" }
python scripts/phase12_verify.py cases
if ($LASTEXITCODE -ne 0) { throw "Release probe validation failed" }
python -m pip check
if ($LASTEXITCODE -ne 0) { throw "Dependency check failed" }
& "$PSScriptRoot/verify_phase11.ps1"
if ($LASTEXITCODE -ne 0) { throw "Prior phases or full regression failed" }
Write-Host "[SUCCESS] Phase 12 automated backend/frontend regression completed."
Write-Host "Separate required gates: real Redis cache, Playwright, unchanged Phase 11 quality gate, fresh release probes and manual review."
