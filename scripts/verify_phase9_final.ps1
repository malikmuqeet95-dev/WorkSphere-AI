# Run from repository root with .venv active and existing Docker services running.
$ErrorActionPreference = "Stop"

function Assert-Exit([string]$label) {
    if ($LASTEXITCODE -ne 0) { throw "$label failed ($LASTEXITCODE)" }
}

Write-Host "WORKSPHERE AI - PHASE 9 FINAL VERIFICATION"
python scripts/verify_infrastructure.py
Assert-Exit "Infrastructure"
python -m pip check
Assert-Exit "Python package dependencies"
python scripts/phase9_search.py models
Assert-Exit "Local retrieval models"
python scripts/phase9_rerank.py smoke
Assert-Exit "Local cross-encoder"
python scripts/phase9_search.py routes
Assert-Exit "Protected search API"
python scripts/phase8_chat.py routes
Assert-Exit "Conversation and usage API routes"

$previousDb = $env:WORKSPHERE_RUN_DB_TESTS
$previousRedis = $env:WORKSPHERE_RUN_REDIS_TESTS

Push-Location backend
try {
    python -m ruff check .
    Assert-Exit "Backend lint"
    python -m ruff format --check .
    Assert-Exit "Backend formatting"
    python -m alembic -c alembic.ini current
    Assert-Exit "Migration revision"
    python -m alembic -c alembic.ini check
    Assert-Exit "Schema drift"
    $env:WORKSPHERE_RUN_DB_TESTS = "1"
    $env:WORKSPHERE_RUN_REDIS_TESTS = "1"
    python -m pytest -v --cov=app --cov-report=term-missing
    Assert-Exit "Complete backend regression"
}
finally {
    if ($null -eq $previousDb) {
        Remove-Item Env:WORKSPHERE_RUN_DB_TESTS -ErrorAction SilentlyContinue
    } else { $env:WORKSPHERE_RUN_DB_TESTS = $previousDb }
    if ($null -eq $previousRedis) {
        Remove-Item Env:WORKSPHERE_RUN_REDIS_TESTS -ErrorAction SilentlyContinue
    } else { $env:WORKSPHERE_RUN_REDIS_TESTS = $previousRedis }
    Pop-Location
}

Push-Location frontend
try {
    npm run lint
    Assert-Exit "Frontend lint"
    $testFiles = @(Get-ChildItem tests -Filter "*.test.mjs" -File | ForEach-Object { $_.FullName })
    if ($testFiles.Count -eq 0) { throw "No frontend test files found" }
    node --test $testFiles
    Assert-Exit "Frontend tests"
    npm run build
    Assert-Exit "Frontend production build"
    npx tsc --noEmit
    Assert-Exit "Frontend TypeScript"
}
finally { Pop-Location }

git diff --check
Assert-Exit "Git diff"
git status --short
Assert-Exit "Git status"
Write-Host "[SUCCESS] Phase 9 automated checks passed." -ForegroundColor Green
Write-Host "Synthetic live RAG, sparse diagnostic, and browser checks are separate sign-off gates."
