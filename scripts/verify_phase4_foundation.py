
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

FILES = [
    "backend/app/core/config.py",
    "backend/app/core/logging.py",
    "backend/app/main.py",
    "backend/app/api/v1/router.py",
    "backend/app/api/v1/endpoints/system.py",
    "backend/app/db/base.py",
    "backend/app/db/session.py",
    "backend/app/models/mixins.py",
    "backend/app/models/enums.py",
    "backend/tests/test_api_v1.py",
    "backend/tests/test_database.py",
    "backend/tests/test_model_foundation.py",
    "scripts/verify_database_connection.py",
]


def main() -> int:
    errors = []

    print("=" * 60)
    print("WORKSPHERE AI - PHASE 4 FOUNDATION VERIFICATION")
    print("=" * 60)

    print("\n1. FOUNDATION FILES")

    for filename in FILES:
        path = ROOT / filename

        if path.is_file() and path.stat().st_size > 0:
            print(f"[PASS] {filename}")
        else:
            errors.append(filename)
            print(f"[FAIL] {filename}")

    checks = [
        (
            "Dependency consistency",
            [sys.executable, "-m", "pip", "check"],
            ROOT,
        ),
        (
            "Infrastructure connectivity",
            [
                sys.executable,
                "scripts/verify_infrastructure.py",
            ],
            ROOT,
        ),
        (
            "Database connectivity",
            [
                sys.executable,
                "scripts/verify_database_connection.py",
            ],
            ROOT,
        ),
        (
            "Backend lint",
            [sys.executable, "-m", "ruff", "check", "."],
            ROOT / "backend",
        ),
        (
            "Backend formatting",
            [
                sys.executable,
                "-m",
                "ruff",
                "format",
                "--check",
                ".",
            ],
            ROOT / "backend",
        ),
        (
            "Backend automated tests",
            [
                sys.executable,
                "-m",
                "pytest",
                "-v",
                "--cov=app",
                "--cov-report=term-missing",
            ],
            ROOT / "backend",
        ),
    ]

    for name, command, cwd in checks:
        print(f"\nCHECK: {name}", flush=True)

        result = subprocess.run(command, cwd=cwd)

        if result.returncode == 0:
            print(f"[PASS] {name}")
        else:
            errors.append(name)
            print(f"[FAIL] {name}")

    print("=" * 60)
    print("PHASE 4 FOUNDATION SUMMARY")
    print("=" * 60)

    print("Expected files:", len(FILES))
    print("Expected automated tests: 22")
    print("Verification checks:", len(checks))
    print("Total verification errors:", len(errors))

    if errors:
        for error in errors:
            print("-", error)

        return 1

    print("[SUCCESS] Phase 4 foundation checks passed.")
    print("Physical database model review remains pending.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
