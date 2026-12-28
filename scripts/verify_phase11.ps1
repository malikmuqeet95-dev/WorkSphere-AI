$ErrorActionPreference = "Stop"
Write-Host "WORKSPHERE AI - PHASE 11 CONSOLIDATED AUTOMATED VERIFICATION"
python scripts/phase11_eval.py dataset
if ($LASTEXITCODE -ne 0) { throw "Dataset verification failed" }
python -m pip check
if ($LASTEXITCODE -ne 0) { throw "Dependency verification failed" }
& "$PSScriptRoot/verify_phase10_final.ps1"
if ($LASTEXITCODE -ne 0) { throw "Prior phase regression failed" }
Write-Host "[SUCCESS] Phase 11 automated verification completed."
Write-Host "Live retrieval, inference, human grading and Langfuse delivery are separate gates."
