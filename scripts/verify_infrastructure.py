import subprocess
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]
CONFIG = dotenv_values(ROOT / ".env")
ERRORS = []


def check(name, action):
    try:
        action()
        print(f"[PASS] {name}")
    except Exception as exc:
        ERRORS.append(name)
        print(f"[FAIL] {name}: {type(exc).__name__}")


def docker_exec(*args):
    result = subprocess.run(
        ["docker", "exec", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return result.stdout.strip()


def check_postgres():
    output = docker_exec(
        "worksphere-postgres",
        "sh",
        "-c",
        'PGPASSWORD="$POSTGRES_PASSWORD" '
        'psql -h 127.0.0.1 -U "$POSTGRES_USER" '
        '-d "$POSTGRES_DB" -tAc "SELECT 1;"',
    )
    if output != "1":
        raise RuntimeError("Unexpected PostgreSQL response")


def check_redis():
    output = docker_exec(
        "worksphere-redis",
        "sh",
        "-c",
        'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli ping',
    )
    if output != "PONG":
        raise RuntimeError("Unexpected Redis response")


def check_qdrant():
    response = httpx.get(
        f"{CONFIG['QDRANT_URL']}/collections",
        headers={
            "api-key": CONFIG["QDRANT_API_KEY"],
        },
        timeout=15,
    )
    response.raise_for_status()

    if response.json().get("status") != "ok":
        raise RuntimeError("Unexpected Qdrant response")


def check_seaweedfs():
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/verify_object_storage.py"),
        ],
        cwd=ROOT,
        timeout=60,
        check=True,
    )


def main():
    print("=" * 60)
    print("WORKSPHERE AI - INFRASTRUCTURE VERIFICATION")
    print("=" * 60)

    check("PostgreSQL authenticated SQL query", check_postgres)
    check("Redis authenticated PING", check_redis)
    check("Qdrant authenticated API request", check_qdrant)
    check("SeaweedFS authenticated S3 connectivity", check_seaweedfs)

    print("-" * 60)
    print("Expected services: 4")
    print("Successful:", 4 - len(ERRORS))
    print("Failed:", len(ERRORS))

    if ERRORS:
        print("[FAILED] Infrastructure verification failed.")
        return 1

    print("[SUCCESS] All infrastructure checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
