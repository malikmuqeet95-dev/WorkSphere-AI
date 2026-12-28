# Run at repository root, using the existing Python venv and local services.
$ErrorActionPreference = "Stop"
Write-Host "WORKSPHERE AI - PHASE 10 STEPS 1-3 VERIFICATION"
python scripts/phase10_tools.py contracts
if ($LASTEXITCODE -ne 0) { throw "Agent contracts failed" }
& "$PSScriptRoot/verify_phase9_final.ps1"
if ($LASTEXITCODE -ne 0) { throw "Full regression failed" }
Write-Host "[SUCCESS] Phase 10 read-only foundation automated verification passed." -ForegroundColor Green
Write-Host "Live synthetic tool smoke remains a separate acceptance gate."
