# Run at the repository root with .venv active and Docker services running.
$ErrorActionPreference = "Stop"
Write-Host "WORKSPHERE AI - PHASE 10 FINAL VERIFICATION"
python -m pip check
if ($LASTEXITCODE -ne 0) { throw "Dependency verification failed" }
python scripts/phase10_workflows.py routes
if ($LASTEXITCODE -ne 0) { throw "LangGraph or route contract failed" }
python scripts/phase10_tools.py contracts
if ($LASTEXITCODE -ne 0) { throw "Original read-only registry contract failed" }
& "$PSScriptRoot/verify_phase9_final.ps1"
if ($LASTEXITCODE -ne 0) { throw "Full regression failed" }
Write-Host "[SUCCESS] Phase 10 automated checks passed." -ForegroundColor Green
Write-Host "Real synthetic live workflow and manual browser checks remain separate gates."
