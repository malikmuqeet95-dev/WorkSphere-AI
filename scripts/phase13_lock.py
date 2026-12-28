"""Capture the tested Python environment as version constraints, not a Linux lock."""
import importlib.metadata as metadata
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "backend" / "constraints.production.txt"


def snapshot():
    excluded = {"pip", "setuptools", "wheel", "pywin32", "pypiwin32",
                "pywinpty", "win-inet-pton", "wincertstore"}
    versions = {}
    for dist in metadata.distributions():
        name = re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower()
        if name in excluded:
            continue
        if not re.fullmatch(r"[a-z0-9-]+", name) or not re.fullmatch(
            r"[A-Za-z0-9.+!-]+", dist.version
        ):
            raise ValueError("Nonstandard package metadata; review environment")
        if name in versions and versions[name] != dist.version:
            raise ValueError("Multiple installed versions: " + name)
        versions[name] = dist.version
    required = {"fastapi", "alembic", "psycopg", "fastembed", "qdrant-client",
                "langgraph", "langfuse", "pytest", "ruff", "pytest-cov",
                "pytest-asyncio", "httpx", "uvicorn"}
    if not required <= versions.keys():
        raise ValueError("Activate the verified Phase 12 virtual environment")
    return "# Tested environment constraints; platform-only dependencies resolve on Linux.\n" + "".join(
        f"{name}=={version}\n" for name, version in sorted(versions.items())
    )


def main():
    result = snapshot()
    if TARGET.exists():
        if TARGET.read_text(encoding="utf-8") != result:
            raise ValueError("Existing constraints differ; review before replacing")
        print("[UNCHANGED] backend/constraints.production.txt")
    else:
        with TARGET.open("x", encoding="utf-8", newline="\n") as file:
            file.write(result)
        print("[CREATE] backend/constraints.production.txt")
    print("[PASS] Version-only constraints; Linux pip check/build still required")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        raise SystemExit("[FAIL] " + str(exc)) from None
