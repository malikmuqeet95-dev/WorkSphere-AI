$ErrorActionPreference = "Stop"

$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

$issues = @()

Write-Host ""
Write-Host "======================================================"
Write-Host "WORKSPHERE AI - PHASE 3 FINAL VERIFICATION"
Write-Host "======================================================"
Write-Host "PROJECT LOCATION: $root"

function Test-CommandResult {
    param(
        [string]$Label,
        [scriptblock]$Command
    )

    Write-Host "`nCHECK: $Label"

    try {
        $global:LASTEXITCODE = 0
        & $Command | Out-Host

        if ($LASTEXITCODE -ne 0) {
            throw "Exit code: $LASTEXITCODE"
        }

        Write-Host "[PASS] $Label" -ForegroundColor Green
        return $true
    }
    catch {
        Write-Host "[FAIL] $Label" -ForegroundColor Red
        Write-Host $_.Exception.Message
        return $false
    }
}

# 1. Required tools

Write-Host "`n1. DEVELOPMENT TOOLS"

foreach ($tool in @(
    "python", "node", "npm", "git",
    "code", "docker", "wsl"
)) {
    if (Get-Command $tool -ErrorAction SilentlyContinue) {
        Write-Host "[PASS] $tool"
    }
    else {
        $issues += "Missing tool: $tool"
    }
}

# 2. Required files

Write-Host "`n2. FOUNDATION FILES"

$files = @(
    ".gitignore",
    ".gitattributes",
    "README.md",
    "CHANGELOG.md",
    ".env",
    ".env.example",
    "docker-compose.yml",
    "backend/requirements.in",
    "backend/requirements-dev.in",
    "backend/requirements-dev.lock.txt",
    "backend/pyproject.toml",
    "backend/app/main.py",
    "backend/app/core/config.py",
    "backend/tests/test_foundation.py",
    "backend/tests/test_config.py",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/tsconfig.json",
    "frontend/.prettierrc.json",
    "frontend/.prettierignore",
    "frontend/.env.example",
    "frontend/.env.local",
    "frontend/src/app/page.tsx",
    "frontend/src/app/layout.tsx",
    "frontend/src/app/status/page.tsx",
    "frontend/src/services/health.ts",
    "scripts/verify_infrastructure.py",
    "scripts/verify_fullstack.py",
    "scripts/verify_phase3.ps1"
)

foreach ($file in $files) {
    if (
        (Test-Path $file -PathType Leaf) -and
        ((Get-Item $file).Length -gt 0)
    ) {
        Write-Host "[PASS] $file"
    }
    else {
        $issues += "Missing or empty file: $file"
    }
}

Write-Host "Expected files: $($files.Count)"

# 3. Python environment

Write-Host "`n3. PYTHON ENVIRONMENT"

$python = Join-Path $root ".venv/Scripts/python.exe"

if (-not (Test-Path $python)) {
    throw "Project virtual environment missing"
}

if (-not (Test-CommandResult "Python 3.12 virtual environment" {
    & $python -c "import sys; print(sys.executable); assert sys.version_info[:2] == (3,12); assert sys.prefix != sys.base_prefix"
})) {
    $issues += "Incorrect Python environment"
}

if (-not (Test-CommandResult "Python dependency consistency" {
    & $python -m pip check
})) {
    $issues += "Python dependency conflicts"
}

$packages = @(
    "fastapi", "uvicorn", "pydantic",
    "pydantic-settings", "python-dotenv",
    "pytest", "pytest-cov", "pytest-asyncio",
    "httpx", "ruff"
)

foreach ($package in $packages) {
    & $python -c "from importlib.metadata import version; print('${package}:', version('${package}'))"

    if ($LASTEXITCODE -ne 0) {
        $issues += "Missing package: $package"
    }
}

# 4. Docker engine

Write-Host "`n4. DOCKER ENGINE"

if (-not (Test-CommandResult "Docker Compose" {
    docker compose version
})) {
    $issues += "Docker Compose unavailable"
}

$dockerOS = docker info --format '{{.OSType}}'

if ($LASTEXITCODE -ne 0 -or $dockerOS -ne "linux") {
    $issues += "Linux Docker engine unavailable"
}
else {
    Write-Host "[PASS] Linux Docker engine"
}

if (-not (Test-CommandResult "Compose configuration" {
    docker compose config --quiet
})) {
    $issues += "Invalid Compose configuration"
}

docker compose ps

# 5. Infrastructure

Write-Host "`n5. INFRASTRUCTURE CONNECTIVITY"

if (-not (Test-CommandResult "Infrastructure smoke tests" {
    & $python scripts/verify_infrastructure.py
})) {
    $issues += "Infrastructure verification failed"
}

# 6. Backend quality

Write-Host "`n6. BACKEND QUALITY CHECKS"

Push-Location backend

try {
    if (-not (Test-CommandResult "Ruff lint" {
        & $python -m ruff check .
    })) {
        $issues += "Backend lint failed"
    }

    if (-not (Test-CommandResult "Ruff format" {
        & $python -m ruff format --check .
    })) {
        $issues += "Backend format failed"
    }

    if (-not (Test-CommandResult "Backend automated tests" {
        & $python -m pytest -v --cov=app --cov-report=term-missing
    })) {
        $issues += "Backend tests failed"
    }
}
finally {
    Pop-Location
}

# 7. Frontend quality

Write-Host "`n7. FRONTEND QUALITY CHECKS"

Push-Location frontend

try {
    if (-not (Test-CommandResult "ESLint" {
        npm run lint
    })) {
        $issues += "Frontend lint failed"
    }

    if (-not (Test-CommandResult "TypeScript" {
        npm run typecheck
    })) {
        $issues += "TypeScript check failed"
    }

    if (-not (Test-CommandResult "Prettier" {
        npm run format:check
    })) {
        $issues += "Frontend format failed"
    }

    if (-not (Test-CommandResult "Next.js production build" {
        npm run build
    })) {
        $issues += "Frontend build failed"
    }
}
finally {
    Pop-Location
}

# 8. Git and secret protection

Write-Host "`n8. GIT AND SECRET PROTECTION"

git branch --show-current
git remote -v
git log -1 --oneline

if ($LASTEXITCODE -ne 0) {
    $issues += "Git commit history unavailable"
}

$origin = git remote get-url origin 2>$null

if ($LASTEXITCODE -ne 0 -or -not $origin) {
    $issues += "GitHub origin missing"
}

foreach ($secret in @(
    ".env",
    "frontend/.env.local",
    ".venv/Scripts/python.exe"
)) {
    git check-ignore -q -- $secret

    if ($LASTEXITCODE -ne 0) {
        $issues += "Not ignored: $secret"
    }
    else {
        Write-Host "[PASS] Ignored: $secret"
    }

    $tracked = @(git ls-files -- $secret)

    if ($tracked.Count -gt 0) {
        $issues += "Sensitive file tracked by Git: $secret"
    }
}

# 9. Free-first LLM policy

Write-Host "`n9. LLM PROVIDER POLICY"

$tech = Get-Content "docs/TECHNOLOGY_STACK.md" -Raw

if (
    $tech -match "TECH-019: Groq API" -and
    $tech -match "MODEL-001: openai/gpt-oss-120b" -and
    $tech -match "Free-First LLM Policy"
) {
    Write-Host "[PASS] Free-first LLM policy"
}
else {
    $issues += "Technology stack LLM policy requires review"
}

# 10. Baseline preservation

Write-Host "`n10. PROJECT BASELINE"

$baseline = @(
    @{
        Path = "docs/FUNCTIONAL_REQUIREMENTS.md"
        Pattern = "^-\s+\*\*FR-[A-Z]+-\d{3}\*\*"
        Expected = 80
    },
    @{
        Path = "docs/NON_FUNCTIONAL_REQUIREMENTS.md"
        Pattern = "^-\s+\*\*NFR-[A-Z]+-\d{3}\*\*"
        Expected = 40
    },
    @{
        Path = "docs/MASTER_ROADMAP.md"
        Pattern = "^-\s+\*\*P\d{2}-S\d{2}\*\*"
        Expected = 84
    },
    @{
        Path = "docs/FUTURE_BACKLOG.md"
        Pattern = "^-\s+\[\s\]\s+\*\*FB-\d{3}\*\*"
        Expected = 21
    },
    @{
        Path = "docs/ACCEPTANCE_CRITERIA.md"
        Pattern = "^-\s+\[\s\]\s+\*\*AC-\d{3}\*\*"
        Expected = 25
    }
)

foreach ($item in $baseline) {
    $count = @(
        Select-String `
            -Path $item.Path `
            -Pattern $item.Pattern
    ).Count

    Write-Host "$($item.Path): $count/$($item.Expected)"

    if ($count -ne $item.Expected) {
        $issues += "Baseline mismatch: $($item.Path)"
    }
}

# 11. Summary

Write-Host ""
Write-Host "======================================================"
Write-Host "FINAL PHASE 3 VERIFICATION SUMMARY"
Write-Host "======================================================"

Write-Host "Expected foundation files: $($files.Count)"
Write-Host "Expected Python dependencies: 10"
Write-Host "Expected infrastructure services: 4"
Write-Host "Expected backend tests: 8"
Write-Host "TOTAL VERIFICATION ERRORS: $($issues.Count)"

if ($issues.Count -eq 0) {
    Write-Host "[SUCCESS] Phase 3 static and infrastructure checks passed." `
        -ForegroundColor Green

    Write-Host "Run the fullstack HTTP smoke test separately."
    Write-Host "Phase 3 ready for final review."
    exit 0
}
else {
    Write-Host "[FAILED] Verification issues detected." `
        -ForegroundColor Red

    $issues | ForEach-Object {
        Write-Host "- $_" -ForegroundColor Red
    }

    exit 1
}
