import sys

import httpx


CHECKS = [
    (
        "Backend root",
        "http://127.0.0.1:8000/",
        "WorkSphere AI",
    ),
    (
        "Backend health",
        "http://127.0.0.1:8000/health",
        '"status":"ok"',
    ),
    (
        "Backend OpenAPI",
        "http://127.0.0.1:8000/openapi.json",
        "WorkSphere AI",
    ),
    (
        "Frontend landing page",
        "http://localhost:3000/",
        "Intelligently connected.",
    ),
    (
        "Frontend system status",
        "http://localhost:3000/status",
        "System Status",
    ),
]


def main():
    print("=" * 60)
    print("WORKSPHERE AI - FULLSTACK HTTP SMOKE TEST")
    print("=" * 60)

    errors = []

    with httpx.Client(timeout=30) as client:
        for name, url, expected in CHECKS:
            try:
                response = client.get(url)
                response.raise_for_status()

                if expected not in response.text:
                    raise RuntimeError("Expected content missing")

                if name == "Frontend system status":
                    if "text-green-400" not in response.text:
                        raise RuntimeError("Status content missing")

                    if "text-red-400" in response.text:
                        raise RuntimeError("Backend reported offline")

                print(f"[PASS] {name}: HTTP {response.status_code}")

            except Exception as exc:
                errors.append(name)
                print(f"[FAIL] {name}: {type(exc).__name__}")

    print("-" * 60)
    print("Expected checks:", len(CHECKS))
    print("Successful:", len(CHECKS) - len(errors))
    print("Failed:", len(errors))

    if errors:
        return 1

    print("[SUCCESS] Fullstack HTTP smoke checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
